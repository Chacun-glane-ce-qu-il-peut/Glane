# File d'attente des téléchargements : enchaîne les téléchargements, gère
# pause / reprise / annulation et survit à la fermeture de l'appli.
import json
import logging
import math
import os
import re
import threading
import time
import uuid

from app import presets
from app.downloader import (
    NETWORK_ERRORS,
    PERMANENT_ERRORS,
    Cancelled,
    DownloadFailed,
    explain,
    keep_recording,
    remove_temp_dir,
)
from app.i18n import t

log = logging.getLogger(__name__)

QUEUED, ACTIVE, PAUSED, DONE, ERROR = "queued", "active", "paused", "done", "error"
STATES = (QUEUED, ACTIVE, PAUSED, DONE, ERROR)

# Sans réponse (coupure, box qui redémarre, ordinateur qui sort de veille...), on réessaie après ces
# pauses, en secondes : une coupure de quelques secondes mettait toute la file en erreur.
NETWORK_WAITS = (5, 10, 20, 30, 60, 60)
REAL_PROGRESS = 1024 * 1024  # octets reçus depuis le dernier échec : ça marchait, on repart pour autant d'essais

# champs enregistrés dans queue.json
PERSISTED = ("id", "url", "title", "spec", "dest_dir", "via", "state", "progress", "downloaded", "total",
             "error", "filepath", "format_id", "thumbnail", "duration", "added", "keep_title", "part", "live")


def _number(value, default=None):
    """Nombre lu dans queue.json ; `default` s'il est absurde (texte, négatif, infini...)."""
    valid = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < math.inf
    return value if valid else default


def _text(value):
    return value if isinstance(value, str) else ""


class DownloadItem:
    """Un téléchargement de la file."""

    def __init__(self, url, title, spec, dest_dir, via=None, thumbnail="", duration=None,
                 keep_title=False, part=None):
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
        # Vidéo d'une page qui en contient plusieurs : {"index", "id", "playlist"} pour la retrouver
        # (`url` est alors celle de la page, voir Formatter.filter_entry)
        self.part = part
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
        self.live = False        # direct en cours d'enregistrement

        # état d'exécution (non enregistré)
        self.search_proxy = None  # circuit Tor par lequel la recherche a réussi (1re tentative)
        self.request = None      # "pause" | "finish" | "remove" : demande en attente du worker
        self.interrupted = False  # était en cours quand l'appli a été fermée
        self.cancel_event = threading.Event()   # arrêter tout de suite
        self.finish_event = threading.Event()   # direct : terminer l'enregistrement et garder le fichier
        self.thread = None
        self.rev = 0             # incrémenté à chaque changement (pour le GUI)

    def to_dict(self):
        return {key: getattr(self, key) for key in PERSISTED}

    @classmethod
    def from_dict(cls, data):
        """Élément lu dans queue.json. Lève ValueError s'il est inutilisable ; le reste est corrigé."""
        spec, part = data.get("spec"), data.get("part")
        via = data.get("via") or ("tor" if data.get("use_tor") else None)  # ancien format
        if via not in (None, "tor", "proxy"):  # surtout pas « connexion directe » par défaut
            raise ValueError(f"connexion inconnue : {via!r}")
        if not (_text(data.get("url")) and _text(data.get("dest_dir")) and presets.is_valid(spec)):
            raise ValueError("élément incomplet")
        item = cls(data["url"], _text(data.get("title")), spec, data["dest_dir"], via=via,
                   thumbnail=_text(data.get("thumbnail")), duration=_number(data.get("duration")),
                   keep_title=bool(data.get("keep_title")),
                   part=part if isinstance(part, dict) and {"index", "id", "playlist"} <= set(part) else None)
        if re.fullmatch(r"\w+", _text(data.get("id"))):  # sert de nom de dossier
            item.id = data["id"]
        item.state = data.get("state") if data.get("state") in STATES else PAUSED
        item.progress = min(1.0, _number(data.get("progress"), 0.0))
        item.downloaded = _number(data.get("downloaded"), 0)
        item.total = _number(data.get("total"))
        item.error = _text(data.get("error"))
        item.filepath = _text(data.get("filepath"))
        item.format_id = _text(data.get("format_id")) or None
        item.added = _number(data.get("added"), item.added)
        item.live = data.get("live") is True
        if item.state in (ACTIVE, QUEUED):
            # Rien ne redémarre tout seul à l'ouverture : l'utilisateur relance
            item.interrupted = item.state == ACTIVE
            item.state = PAUSED
        return item

    def finished(self, path):
        """Le fichier final est prêt."""
        self.filepath = path
        self.progress = 1.0
        self.interrupted = False
        try:
            self.total = self.downloaded = os.path.getsize(path)
        except OSError:
            pass
        self.state = DONE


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
        self._workers = []       # threads des téléchargements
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
        self.save()
        self._schedule()

    @staticmethod
    def _pause(item):
        """Un direct ne peut pas être repris : l'enregistrement s'arrête là, et le fichier est gardé."""
        if item.request or item.state not in (ACTIVE, QUEUED):
            return
        if item.state == QUEUED:
            item.state = PAUSED
        elif item.live:
            item.request = "finish"
            item.finish_event.set()
        else:
            item.request = "pause"
            item.cancel_event.set()
        item.rev += 1

    @staticmethod
    def _resume(item):
        """Reprend un élément en pause ou relance un élément en erreur."""
        if item.request or item.state not in (PAUSED, ERROR):
            return
        item.state = QUEUED
        item.error = ""
        item.interrupted = False
        item.rev += 1

    def pause(self, item_id):
        self._each(self._pause, [self.get(item_id)])

    def resume(self, item_id):
        self._each(self._resume, [self.get(item_id)])
        self._schedule()

    def pause_all(self):
        self._each(self._pause, self.snapshot())

    def resume_all(self):
        self._each(self._resume, self.snapshot())
        self._schedule()

    def _each(self, action, items):
        """En une fois, avec un seul enregistrement : la file peut contenir des centaines d'éléments."""
        with self._lock:
            for item in items:
                if item:
                    action(item)
        self.save()

    def remove(self, item_id):
        """Retire un élément ; s'il n'est pas terminé, ses fichiers partiels sont supprimés."""
        with self._lock:
            item = self.get(item_id)
            if not item:
                return
            if item.state == ACTIVE:
                item.request = "remove"
                item.finish_event.clear()  # direct : l'enregistrement aussi est abandonné
                item.cancel_event.set()
                item.rev += 1
                return
            self.items.remove(item)
        if item.state != DONE:
            remove_temp_dir(item.dest_dir, item.id)
        self.save()

    def clear_done(self):
        with self._lock:
            self.items = [item for item in self.items if item.state != DONE]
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
                item.live = False
                item.cancel_event = threading.Event()
                item.finish_event = threading.Event()
                item.rev += 1
                item.thread = threading.Thread(target=self._work, args=(item,), daemon=True,
                                               name=f"download-{item.id}")
                item.thread.start()
                self._workers = [worker for worker in self._workers if worker.is_alive()] + [item.thread]
                active += 1

    def _update(self, item, **fields):
        for key, value in fields.items():
            setattr(item, key, value)
        item.rev += 1
        if fields.get("live"):
            self.save()  # même après un arrêt brutal, on saura qu'il y a un enregistrement à sauver (voir load)

    def _download(self, item):
        """
        Lance le téléchargement. Via Tor, un échec vient souvent de l'adresse de sortie
        (refusée par le site) : proxy_for donne un nouveau circuit à chaque tentative.
        Sinon, on ne réessaie qu'après une coupure (voir NETWORK_WAITS).
        """
        attempt, received = 0, item.downloaded
        while True:
            attempt += 1
            proxy = self.proxy_for(item)
            try:
                return self.downloader.download(item, proxy, item.cancel_event,
                                                lambda **fields: self._update(item, **fields))
            except DownloadFailed as e:
                if item.cancel_event.is_set():
                    raise Cancelled() from None
                kind = getattr(e, "kind", None)
                if kind in PERMANENT_ERRORS:
                    raise DownloadFailed(explain(e)) from e  # vidéo supprimée, privée... : inutile d'insister
                progressed = item.downloaded >= received + REAL_PROGRESS
                if progressed:
                    attempt, received = 1, item.downloaded
                if item.via == "tor":  # à lire après proxy_for, qui peut le changer
                    if attempt >= self.tor_attempts:
                        raise DownloadFailed(t("err.tor_blocked", v=e, n=attempt)) from e
                    log.info("Échec via Tor (%s), nouvel essai par un autre circuit", e)
                elif (kind in NETWORK_ERRORS or progressed) and attempt <= len(NETWORK_WAITS):
                    log.info("Téléchargement coupé (%s), nouvel essai dans %s s", e, NETWORK_WAITS[attempt - 1])
                    self._wait(item, NETWORK_WAITS[attempt - 1])
                else:
                    raise DownloadFailed(explain(e)) from e

    def _wait(self, item, seconds):
        """Compte à rebours avant un nouvel essai, que la pause et le retrait interrompent."""
        for left in range(seconds, 0, -1):
            self._update(item, phase="wait", step="", speed=None, eta=left)
            if item.cancel_event.wait(1):
                raise Cancelled()

    def _work(self, item):
        path, state, error = None, PAUSED, ""
        try:
            path = self._download(item)
        except Cancelled:
            pass
        except DownloadFailed as e:
            state, error = ERROR, str(e)
        except Exception as e:  # bug inattendu : on l'affiche au lieu de bloquer la file
            log.exception("Erreur inattendue pendant le téléchargement de %s", item.url)
            state, error = ERROR, t("err.unknown", v=e)
        with self._lock:
            removed = item.request == "remove"
            if path:
                item.finished(path)
            else:
                item.error = error  # le message d'abord : l'interface lit l'état depuis un autre thread
                item.state = state
            item.phase = item.step = ""
            item.speed = item.eta = None
            item.request = None
            item.live = False
            item.thread = None
            if item.progress is None:
                item.progress = 0.0
            if removed and item in self.items:
                self.items.remove(item)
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
                    json.dump(data, f, indent=1)  # accents codés (\u00e9) : aucun texte n'est impossible à écrire
                os.replace(tmp, self.store_path)
            except OSError as e:
                log.warning("Impossible d'enregistrer la file : %s", e)

    def load(self):
        if not self.store_path or not os.path.isfile(self.store_path):
            return
        try:
            with open(self.store_path, encoding="utf-8") as f:
                entries = json.load(f)
        except (OSError, ValueError) as e:
            log.warning("File de téléchargement illisible : %s", e)
            entries = []
        for entry in entries if isinstance(entries, list) else []:
            try:
                item = DownloadItem.from_dict(entry)
            except (ValueError, TypeError, AttributeError) as e:  # les autres éléments sont gardés
                log.warning("Élément de la file illisible, ignoré : %s", e)
                continue
            if item.live:
                self._recover_recording(item)
            self.items.append(item)

    @staticmethod
    def _recover_recording(item):
        """Glane s'est arrêté brutalement pendant l'enregistrement d'un direct : on garde le fichier."""
        item.live = False
        try:
            path = keep_recording(item.dest_dir, item.id)
        except OSError as e:
            log.warning("Enregistrement interrompu non récupéré : %s", e)
            return
        if path:
            item.finished(path)

    def shutdown(self, timeout=5.0, live_timeout=25.0):
        """
        Fermeture de l'appli : met tout en pause proprement et enregistre la file. L'enregistrement
        d'un direct est terminé (conversion comprise) ; au bout de `live_timeout` secondes, il est
        gardé tel quel.
        """
        started = time.monotonic()

        def wait(threads, seconds):
            for thread in threads:
                thread.join(max(0.0, started + seconds - time.monotonic()))

        with self._lock:
            self._closing = True
            active = [item for item in self.items if item.state == ACTIVE and item.thread]
            for item in active:
                self._pause(item)
            lives = [item for item in active if item.request == "finish"]
            live_threads = [item.thread for item in lives]
            # y compris ceux d'éléments déjà retirés de la liste, qui suppriment leurs fichiers
            threads = [worker for worker in self._workers if worker not in live_threads]
        wait(threads, timeout)
        wait(live_threads, live_timeout)
        for item in lives:
            item.cancel_event.set()  # plus le temps de convertir : le fichier est gardé tel quel
        wait(live_threads, live_timeout + timeout)
        self.save()
