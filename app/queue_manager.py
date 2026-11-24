# File d'attente des téléchargements : enchaîne les téléchargements, gère
# pause / reprise / annulation et survit à la fermeture de l'appli.
import json
import logging
import os
import threading
import time
import uuid

from app.downloader import PERMANENT_ERRORS, Cancelled, DownloadFailed, explain, remove_temp_dir
from app.i18n import t

log = logging.getLogger(__name__)

QUEUED, ACTIVE, PAUSED, DONE, ERROR = "queued", "active", "paused", "done", "error"

# champs enregistrés dans queue.json
PERSISTED = ("id", "url", "title", "spec", "dest_dir", "via", "state", "progress", "downloaded",
             "total", "error", "filepath", "format_id", "thumbnail", "duration", "added", "keep_title")


class DownloadItem:
    """Un téléchargement de la file."""

    def __init__(self, url, title, spec, dest_dir, via=None, thumbnail="", duration=None,
                 keep_title=False):
        self.id = uuid.uuid4().hex[:12]
        self.url = url
        self.title = title or url
        # Vidéo d'une playlist : le titre donné par la playlist fait foi (comme dans yt-dlp)
        self.keep_title = bool(keep_title and title)
        self.spec = spec
        self.dest_dir = dest_dir
        self.via = via           # None (connexion directe), "tor" ou "proxy"
        self.thumbnail = thumbnail or ""
        self.duration = duration
        self.added = time.time()

        self.state = QUEUED
        self.phase = ""          # extract | download | process (quand state == active)
        self.step = ""           # étape de post-traitement (merge, convert, recode...)
        self.progress = 0.0      # 0..1, None = indéterminé
        self.downloaded = 0
        self.total = None
        self.speed = None
        self.eta = None
        self.file_index = 1
        self.file_count = 1
        self.error = ""
        self.filepath = ""
        self.format_id = None    # formats choisis, mémorisés pour la reprise

        # état d'exécution (non enregistré)
        self.search_proxy = None  # circuit Tor par lequel la recherche a réussi (1re tentative)
        self.request = None      # "pause" | "remove" : demande en attente du worker
        self.interrupted = False  # était en cours quand l'appli a été fermée
        self.cancel_event = threading.Event()
        self.thread = None
        self.rev = 0             # incrémenté à chaque changement (pour le GUI)

    def to_dict(self):
        return {key: getattr(self, key) for key in PERSISTED}

    @classmethod
    def from_dict(cls, data):
        item = cls(data["url"], data.get("title"), data["spec"], data["dest_dir"],
                   via=data.get("via") or ("tor" if data.get("use_tor") else None),  # ancien format
                   thumbnail=data.get("thumbnail"),
                   duration=data.get("duration"), keep_title=bool(data.get("keep_title")))
        for key in ("id", "state", "progress", "downloaded", "total", "error", "filepath",
                    "format_id", "added"):
            if key in data:
                setattr(item, key, data[key])
        if item.state in (ACTIVE, QUEUED):
            # Rien ne redémarre tout seul à l'ouverture : l'utilisateur relance
            item.interrupted = item.state == ACTIVE
            item.state = PAUSED
        return item


class DownloadQueue:
    """
    `downloader.download(item, proxy, cancel_event, on_update)` fait le travail ;
    `proxy_for(item)` renvoie le proxy à utiliser (ou lève DownloadFailed, par
    exemple si l'élément exige Tor et que Tor n'est pas connecté).
    """

    def __init__(self, downloader, proxy_for, max_concurrent=lambda: 1, store_path=None, tor_attempts=12):
        self.tor_attempts = tor_attempts
        self.downloader = downloader
        self.proxy_for = proxy_for
        self.max_concurrent = max_concurrent
        self.store_path = store_path
        self.items = []
        self.structure_rev = 0   # incrémenté quand la liste change (ajout / retrait)
        self._lock = threading.RLock()
        self._closing = False
        self.load()

    # -------------------------------------------------------------- lecture
    def snapshot(self):
        with self._lock:
            return list(self.items)

    def get(self, item_id):
        with self._lock:
            for item in self.items:
                if item.id == item_id:
                    return item
        return None

    def counts(self):
        counts = {QUEUED: 0, ACTIVE: 0, PAUSED: 0, DONE: 0, ERROR: 0}
        for item in self.snapshot():
            counts[item.state] += 1
        return counts

    # -------------------------------------------------------------- actions
    def add(self, items):
        """Ajoute un ou plusieurs éléments à la fin de la file et lance ce qui peut l'être."""
        if isinstance(items, DownloadItem):
            items = [items]
        with self._lock:
            self.items.extend(items)
            self.structure_rev += 1
        self.save()
        self._schedule()

    def pause(self, item_id):
        with self._lock:
            item = self.get(item_id)
            if not item or item.request:
                return
            if item.state == ACTIVE:
                item.request = "pause"
                item.cancel_event.set()
            elif item.state == QUEUED:
                item.state = PAUSED
            item.rev += 1
        self.save()

    def resume(self, item_id):
        """Reprend un élément en pause ou relance un élément en erreur."""
        with self._lock:
            item = self.get(item_id)
            if not item or item.request or item.state not in (PAUSED, ERROR):
                return
            item.state = QUEUED
            item.error = ""
            item.interrupted = False
            item.rev += 1
        self.save()
        self._schedule()

    def remove(self, item_id):
        """Retire un élément ; s'il n'est pas terminé, ses fichiers partiels sont supprimés."""
        with self._lock:
            item = self.get(item_id)
            if not item:
                return
            if item.state == ACTIVE:
                item.request = "remove"
                item.cancel_event.set()
                item.rev += 1
                return
            self.items.remove(item)
            self.structure_rev += 1
        if item.state != DONE:
            remove_temp_dir(item.dest_dir, item.id)
        self.save()

    def pause_all(self):
        for item in self.snapshot():
            if item.state in (ACTIVE, QUEUED):
                self.pause(item.id)

    def resume_all(self):
        for item in self.snapshot():
            if item.state in (PAUSED, ERROR):
                self.resume(item.id)

    def clear_done(self):
        with self._lock:
            before = len(self.items)
            self.items = [item for item in self.items if item.state != DONE]
            if len(self.items) != before:
                self.structure_rev += 1
        self.save()

    def reschedule(self):
        """À appeler quand le nombre de téléchargements simultanés change."""
        self._schedule()

    # ------------------------------------------------------------ exécution
    def _schedule(self):
        """Démarre les éléments en attente tant qu'il reste des places libres."""
        with self._lock:
            if self._closing:
                return
            active = sum(1 for item in self.items if item.state == ACTIVE)
            for item in self.items:
                if active >= max(1, self.max_concurrent()):
                    break
                if item.state != QUEUED:
                    continue
                item.state = ACTIVE
                item.phase = "extract"
                item.step = ""
                item.progress = None
                item.speed = item.eta = None
                item.request = None
                item.cancel_event = threading.Event()
                item.rev += 1
                item.thread = threading.Thread(target=self._work, args=(item,), daemon=True,
                                               name=f"download-{item.id}")
                item.thread.start()
                active += 1

    def _update(self, item, **fields):
        for key, value in fields.items():
            setattr(item, key, value)
        item.rev += 1

    def _download(self, item):
        """
        Lance le téléchargement. Via Tor, un échec vient souvent de l'adresse de sortie
        (refusée par le site) : proxy_for donne un nouveau circuit à chaque tentative.
        """
        attempts = self.tor_attempts if item.via == "tor" else 1
        for attempt in range(1, attempts + 1):
            proxy = self.proxy_for(item)
            try:
                return self.downloader.download(item, proxy, item.cancel_event,
                                                lambda **fields: self._update(item, **fields))
            except DownloadFailed as e:
                if item.cancel_event.is_set():
                    raise Cancelled() from None
                if getattr(e, "kind", None) in PERMANENT_ERRORS:
                    raise DownloadFailed(explain(e)) from e  # vidéo supprimée, privée... : inutile d'insister
                if attempt == attempts:
                    if attempts > 1:
                        raise DownloadFailed(t("err.tor_blocked", v=e, n=attempts)) from e
                    raise
                log.info("Échec via Tor (%s), nouvel essai par un autre circuit", e)

    def _work(self, item):
        removed = False
        try:
            path = self._download(item)
            item.filepath = path
            item.state = DONE
            item.progress = 1.0
            try:
                item.total = item.downloaded = os.path.getsize(path)
            except OSError:
                pass
            removed = item.request == "remove"
        except Cancelled:
            removed = item.request == "remove"
            item.state = PAUSED
        except DownloadFailed as e:
            removed = item.request == "remove"
            item.error = str(e)  # le message d'abord : l'interface lit l'état depuis un autre thread
            item.state = ERROR
        except Exception as e:  # bug inattendu : on l'affiche au lieu de bloquer la file
            log.exception("Erreur inattendue pendant le téléchargement de %s", item.url)
            removed = item.request == "remove"
            item.error = t("err.unknown", v=e)
            item.state = ERROR
        finally:
            with self._lock:
                item.phase = item.step = ""
                item.speed = item.eta = None
                item.request = None
                item.thread = None
                if item.progress is None:
                    item.progress = 0.0
                if removed and item in self.items:
                    self.items.remove(item)
                    self.structure_rev += 1
                item.rev += 1
            if removed and item.state != DONE:
                remove_temp_dir(item.dest_dir, item.id)
            self.save()
            self._schedule()

    # ---------------------------------------------------------- persistance
    def save(self):
        if not self.store_path:
            return
        with self._lock:
            data = [item.to_dict() for item in self.items]
            tmp = self.store_path + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.store_path)
            except OSError as e:
                log.warning("Impossible d'enregistrer la file : %s", e)

    def load(self):
        if not self.store_path or not os.path.isfile(self.store_path):
            return
        try:
            with open(self.store_path, encoding="utf-8") as f:
                data = json.load(f)
            self.items = [DownloadItem.from_dict(entry) for entry in data]
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("File de téléchargement illisible : %s", e)
            self.items = []
        self.structure_rev += 1

    def shutdown(self, timeout=5.0):
        """Fermeture de l'appli : met tout en pause proprement et enregistre la file."""
        with self._lock:
            self._closing = True
            threads = []
            for item in self.items:
                if item.state == ACTIVE:
                    if item.request != "remove":
                        item.request = "pause"
                    item.cancel_event.set()
                    if item.thread:
                        threads.append(item.thread)
        deadline = time.time() + timeout
        for thread in threads:
            thread.join(max(0.0, deadline - time.time()))
        self.save()
