# Fait le lien entre le GUI et le reste (Downloader, file d'attente, connexion anonyme, mises à jour)
import logging
import queue
import threading
import time
import webbrowser

from app import paths, updater
from app.downloader import PERMANENT_ERRORS, DownloadFailed, explain
from app.i18n import t
from app.net import NetError
from app.network import TOR, Network, NetworkError, describe_proxy, normalize_proxy
from app.queue_manager import DownloadItem

log = logging.getLogger(__name__)

THUMBNAIL_CACHE_SIZE = 400
# Via Tor, GitHub et PyPI refusent ou limitent certaines sorties (partagées par beaucoup
# d'utilisateurs) : une vérification de mise à jour essaie jusqu'à ce nombre de circuits.
UPDATE_ATTEMPTS = 3


class SearchCancelled(Exception):
    """L'utilisateur a cliqué sur Annuler (ou lancé une autre recherche)."""


class Controller:
    def __init__(self, gui, downloader, formatter, network, download_queue, settings, app_updater):
        self.gui = gui
        self.downloader = downloader
        self.formatter = formatter
        self.network = network
        self.queue = download_queue
        self.settings = settings
        self.updater = app_updater

        self.ready_update = None    # nouvelle version téléchargée, installée à la fermeture
        self.updates_waiting = False  # mode strict : vérification remise à la prochaine connexion
        self._app_update_lock = threading.Lock()
        self._active_search = None  # token de la recherche en cours (None : aucune)
        self._thumbnails = {}     # (url, taille) -> image PIL
        self._thumbnail_jobs = queue.Queue()
        threading.Thread(target=self._thumbnail_worker, daemon=True, name="thumbnails").start()

    def _thread(self, target, *args):
        threading.Thread(target=target, args=args, daemon=True).start()

    # ------------------------------------------------------------------ proxy
    def proxy_for(self, item):
        """Proxy à utiliser pour un élément de la file (voir Network.proxy_for)."""
        return self.network.proxy_for(item)

    # -------------------------------------------------------------- recherche
    def event_on_click_search(self, url, playlist, token):
        self._active_search = token
        self._thread(self._search, url, playlist, token)

    def cancel_search(self):
        """
        Annule la recherche en cours. yt-dlp ne sait pas interrompre une requête déjà
        partie : le thread finit tout seul en arrière-plan, mais son résultat est ignoré
        et il n'essaie plus d'autre circuit Tor.
        """
        self._active_search = None

    def _check_cancel(self, token):
        if self._active_search != token:
            raise SearchCancelled()

    def _get_infos(self, url, playlist, token):
        """
        Infos de la vidéo. Via Tor, beaucoup de sites refusent certaines adresses de
        sortie ("Video unavailable", "Sign in to confirm...") : on réessaie alors par
        d'autres circuits avant d'abandonner. Mais pas pour un lien faux : inutile de
        faire attendre 12 essais (voir _give_up). Renvoie (infos, via, proxy).
        """
        via, routes = self.network.search_routes()
        doubts = {}  # vérifications déjà faites pendant cette recherche
        for attempt, route in enumerate(routes, 1):
            self._check_cancel(token)
            proxy = route()
            if via is not None and not proxy:
                raise DownloadFailed(t("err.tor_off" if via == TOR else "err.proxy_off"))
            try:
                return self.downloader.get_infos(url, proxy, playlist), via, proxy
            except DownloadFailed as e:
                self._check_cancel(token)
                reason = self._give_up(e, via, proxy, doubts)
                if reason:
                    raise DownloadFailed(reason) from e
                if attempt == len(routes):
                    if via == TOR and doubts.get("youtube") is True:
                        raise DownloadFailed(t("err.tor_youtube_refused", n=len(routes))) from e
                    if via == TOR:
                        raise DownloadFailed(t("err.tor_blocked", v=e, n=len(routes))) from e
                    raise
                self.gui.call(self.gui.set_search_text, t("search.tor_retry", i=attempt + 1, n=len(routes)), token)

    def _give_up(self, error, via, proxy, doubts):
        """
        Message à afficher tout de suite si un autre circuit Tor ne changera rien (lien
        faux, vidéo inexistante ou privée...), sinon None : on essaie le circuit suivant.
        """
        kind = getattr(error, "kind", None)
        if kind in PERMANENT_ERRORS:
            return explain(error)
        video_id = getattr(error, "video_id", None)
        if video_id and doubts.get("youtube") is None:
            # Erreur de YouTube : vidéo inexistante, ou sortie Tor refusée ? Via Tor, YouTube
            # répond souvent « robot » sans même dire si la vidéo existe. On le lui demande
            # par un autre circuit (ou la même connexion hors Tor), à chaque échec tant que
            # la réponse n'est pas nette.
            check_proxy = self.network.tor.new_circuit_url() if via == TOR else proxy
            doubts["youtube"] = self.downloader.youtube_video_exists(video_id, check_proxy)
            if doubts["youtube"] is False:
                return t("err.not_found")
        if kind in ("unreachable", "unsupported"):
            # site introuvable (faute de frappe... ou sortie Tor en panne), page sans vidéo
            # (lien faux... ou page anti-robots montrée à cette sortie) : deux circuits
            # différents qui donnent la même réponse, c'est le lien.
            doubts[kind] = doubts.get(kind, 0) + 1
            if via != TOR or doubts[kind] >= 2:
                return explain(error)
        return None

    def _search(self, url, playlist, token):
        try:
            # Call the downloader to get video info
            infos, via, proxy = self._get_infos(url, playlist, token)
            filtered_infos = self.formatter.filter_infos(infos)  # Filter the info to keep only the needed ones
            if filtered_infos["type"] == "playlist" and not filtered_infos["entries"]:
                raise DownloadFailed(t("search.empty_playlist"))
            if filtered_infos["type"] == "video" and not filtered_infos["formats"]:
                raise DownloadFailed(t("search.no_formats"))
            tree = self.formatter.formate_formats(
                filtered_infos,
                simulate=lambda spec: self.downloader.simulate(infos, spec),
                has_ffmpeg=self.downloader.has_ffmpeg())
            if not tree.children:
                raise DownloadFailed(t("search.no_formats"))
        except SearchCancelled:
            return
        except DownloadFailed as e:
            self.gui.call(self.gui.search_done, token, None, None, str(e) or t("search.failed"))
            return
        except Exception as e:
            log.exception("Erreur inattendue pendant la recherche")
            self.gui.call(self.gui.search_done, token, None, None, t("err.unknown", v=e))
            return
        if self._active_search == token:
            self._active_search = None
        filtered_infos["via"] = via
        filtered_infos["proxy"] = proxy
        self.gui.call(self.gui.search_done, token, filtered_infos, tree)
        if via == TOR:
            self._thread(self._show_exit_ip, proxy)  # chaque recherche Tor a sa propre sortie

        # la miniature arrive après : elle ne retarde pas l'affichage des infos
        if filtered_infos["thumbnail"]:
            from app.gui import THUMBNAIL_SIZE
            image = self._load_thumbnail(filtered_infos["thumbnail"], proxy, THUMBNAIL_SIZE)
            if image is not None:
                self.gui.call(self.gui.draw_video_thumbnail, image, token)

    # ---------------------------------------------------------- téléchargement
    def event_on_download(self, infos, spec):
        """Ajoute la vidéo (ou toutes les vidéos de la playlist) à la file. Renvoie le nombre d'éléments."""
        dest_dir = self.settings.download_dir
        # la connexion de la recherche, ou celle activée depuis : jamais moins protégé
        via = infos.get("via") or self.network.active
        if infos["type"] == "playlist":
            items = [DownloadItem(entry["url"], entry["title"] or entry["url"], dict(spec), dest_dir,
                                  via=via, thumbnail=entry["thumbnail"], duration=entry["duration"],
                                  keep_title=True)
                     for entry in infos["entries"]]
        else:
            items = [DownloadItem(infos["url"], infos["title"], dict(spec), dest_dir, via=via,
                                  thumbnail=infos["thumbnail"], duration=infos["duration"])]
        for item in items:
            item.search_proxy = infos.get("proxy") if via == TOR else None
        self.queue.add(items)
        return len(items)

    def open_folder(self, item):
        paths.open_in_file_manager(item.filepath or item.dest_dir)

    def open_url(self, url):
        webbrowser.open(url)

    # -------------------------------------------------------------- miniatures
    def _load_thumbnail(self, url, proxy, size):
        key = (url, size)
        if key in self._thumbnails:
            return self._thumbnails[key]
        data = self.downloader.get_image(url, proxy)
        if not data:
            return None
        try:
            image = self.formatter.formate_image(data, size)
        except Exception as e:  # image illisible
            log.info("Miniature illisible : %s", e)
            return None
        if len(self._thumbnails) >= THUMBNAIL_CACHE_SIZE:
            self._thumbnails.pop(next(iter(self._thumbnails)))
        self._thumbnails[key] = image
        return image

    def request_thumbnail(self, url, via, size, callback):
        """Charge une miniature en arrière-plan puis appelle callback(image) dans le thread du GUI."""
        self._thumbnail_jobs.put((url, via, size, callback))

    def _thumbnail_worker(self):
        while True:
            url, via, size, callback = self._thumbnail_jobs.get()
            proxy = self.network.proxy_for_thumbnail(via)
            if proxy is False:
                continue  # pas de requête en direct pour un élément demandé via Tor / le proxy
            image = self._load_thumbnail(url, proxy, size)
            if image is not None:
                self.gui.call(callback, image)

    # ------------------------------------------------------ connexion anonyme
    def event_on_anon_switch(self, on):
        self._thread(self._switch_anon, on)

    def _switch_anon(self, on):
        status = lambda message, state: self.gui.call(self.gui.set_anon_status, message, state)
        mode = self.network.mode
        if not on:
            self.network.disconnect()
            status(self.off_status(), "off")
            return

        def progress(percent):
            if mode == TOR:
                status(t("tor.bootstrap", v=percent) if percent is not None else t("tor.checking"), "busy")

        status(t("tor.starting" if mode == TOR else "proxy.connecting"), "busy")
        try:
            ip = self.network.connect(on_progress=progress)
        except NetworkError as e:
            status(str(e), "error")
            return
        if self.network.mode != mode:
            # le mode a été changé dans les réglages pendant la connexion
            self.network.disconnect()
            status(t("set.anon.changed"), "off")
            return
        if mode == TOR:
            status(self.tor_status(ip), "on")
        else:
            status(t("proxy.on", v=ip, p=describe_proxy(self.network.proxy_url)), "on")
        if self.updates_waiting and self.settings.get("auto_update"):
            self.check_updates()  # mode strict : la vérification du démarrage, maintenant par Tor / le proxy

    def anon_settings_changed(self):
        """Mode ou adresse du proxy modifiés dans les réglages : on coupe la connexion en cours."""
        was_connected = self.network.active is not None
        if was_connected:
            self._thread(self.network.disconnect)
        message = t("set.anon.changed") if was_connected else self.off_status()
        self.gui.set_anon_status(message, "off")
        self.gui.refresh_anon_mode()

    def test_proxy(self, text, report):
        """Teste une adresse de proxy (réglages) ; report(message, ok) dans le thread du GUI."""
        def work():
            try:
                ip = Network.check_proxy(normalize_proxy(text))
                self.gui.call(report, t("set.proxy.ok", v=ip), True)
            except NetworkError as e:
                self.gui.call(report, str(e), False)
        self._thread(work)

    def off_status(self):
        """État affiché quand l'interrupteur est coupé : connexion directe, ou rien du tout (mode strict)."""
        return t("strict.off") if self.network.strict else t(f"{self.network.mode}.off")

    def strict_changed(self):
        """Mode strict activé / désactivé dans les réglages."""
        if self.network.active is None:
            self.gui.set_anon_status(self.off_status(), "off")
        if not self.network.strict and self.updates_waiting and self.settings.get("auto_update"):
            self.check_updates()  # plus de raison d'attendre une connexion

    def tor_status(self, ip):
        """
        « Connecté via Tor · IP de sortie : … · pont … » : le même texte à la connexion et
        après chaque recherche (nouveau circuit, nouvelle IP de sortie, même pont).
        """
        text = t("tor.on", v=ip) if ip else t("tor.on_unverified")
        if self.network.bridge:
            text += t("tor.via_bridge", v=t(f"bridge.{self.network.bridge}"))
        return text

    def _show_exit_ip(self, proxy):
        """Affiche l'IP de sortie du circuit qui vient de servir (elle change à chaque recherche)."""
        tor_ip = self.network.tor.test_tor_connexion(proxy)
        if tor_ip and self.network.active == TOR and self.network.connected:
            self.gui.call(self.gui.set_anon_exit_ip, self.tor_status(tor_ip))

    def watch_network(self):
        """Appelé régulièrement par le GUI : détecte un Tor qui s'est arrêté tout seul."""
        if self.network.lost():
            self.network.disconnect()
            self.gui.set_anon_status(t("tor.stopped"), "error")

    # ---------------------------------------------------------- mises à jour
    def versions_text(self):
        return t("set.versions", app=self.settings.app_name, v=self.settings.version,
                 y=updater.loaded_ytdlp_version())

    def check_updates(self, manual=False, report=None):
        """
        Vérifie les mises à jour de l'appli et de yt-dlp en arrière-plan.
        `report(message, ok)` reçoit le résultat (vérification manuelle depuis les réglages).
        Mode strict sans Tor ni proxy connecté : rien ne part. La vérification automatique
        attend la prochaine connexion ; une demande manuelle explique pourquoi elle n'a pas lieu.
        """
        if self.network.strict and self.network.current() is None:
            if report:
                self.gui.call(report, t("strict.updates"), False)
            else:
                self.updates_waiting = True
            return
        self.updates_waiting = False
        self._thread(self._check_updates, manual, report)

    def _update_routes(self):
        """Proxys à essayer pour les mises à jour : via Tor, un nouveau circuit (une autre sortie) à chaque essai."""
        if self.network.active == TOR and self.network.tor.running:
            return [self.network.tor.new_circuit_url for _ in range(UPDATE_ATTEMPTS)]
        proxy = self.network.current()
        return [lambda: proxy]

    @staticmethod
    def _first_route_that_works(action, routes):
        """(action(proxy), proxy) pour le premier proxy qui marche ; sinon relève la dernière erreur."""
        error = None
        for route in routes:
            proxy = route()
            try:
                return action(proxy), proxy
            except (NetError, OSError) as e:
                error = e
                log.info("Mise à jour : échec par ce circuit (%s), essai suivant", e)
        raise error

    def _check_updates(self, manual, report):
        routes = self._update_routes()
        messages, ok = [], True
        try:
            app_update, proxy = self._first_route_that_works(self.updater.check_app, routes)
            if app_update and self.ready_update and self.ready_update["version"] == app_update["version"]:
                messages.append(t("upd.app_ready", v=app_update["version"]))  # déjà téléchargée
            elif app_update and self.updater.can_self_update(app_update):
                # appli installée : on télécharge l'installeur sans attendre la suite
                self._thread(self._prepare_app_update, app_update, proxy)
                messages.append(t("upd.app_downloading", v=app_update["version"]))
            elif app_update:
                self.gui.call(self.gui.show_app_update, app_update)
                messages.append(t("upd.app", v=app_update["version"]))
        except NetError as e:
            log.info("Vérification de mise à jour de l'appli impossible : %s", e)
            messages.append(t("upd.failed", v=e))
            ok = False
        try:
            version, proxy = self._first_route_that_works(self.updater.check_ytdlp, routes)
            if version:
                self.gui.call(self.gui.show_notice, t("upd.ytdlp_downloading", v=version), 0)
                # d'abord par la sortie qui vient de marcher avec PyPI, puis d'autres
                self._first_route_that_works(lambda p: self.updater.install_ytdlp(version, p),
                                             [lambda: proxy, *routes])
                self.gui.call(self.gui.show_notice, t("upd.ytdlp_done", v=version), 20000)
                messages.append(t("upd.ytdlp_done", v=version))
        except (NetError, OSError) as e:
            log.info("Mise à jour de yt-dlp impossible : %s", e)
            self.gui.call(self.gui.clear_notice)
            messages.append(t("upd.failed", v=e))
            ok = False
        if report:
            self.gui.call(report, "\n".join(messages) or t("upd.none"), ok)

    def _prepare_app_update(self, update, proxy):
        """
        Télécharge l'installeur de la nouvelle version en arrière-plan. Une fois prêt, la
        barre d'état propose de redémarrer ; sinon il s'installera à la fermeture.
        En cas d'échec, on revient au lien vers la page de la release.
        """
        version = update["version"]
        if self.ready_update and self.ready_update["version"] == version:
            return
        if not self._app_update_lock.acquire(blocking=False):
            return  # déjà en cours (vérification manuelle pendant celle du démarrage)
        shown = [None]

        def progress(received, total):
            percent = int(received * 100 / total) if total else None
            if percent != shown[0]:
                shown[0] = percent
                text = t("upd.app_downloading", v=version) + (f" {percent} %" if percent is not None else "")
                self.gui.call(self.gui.show_notice, text, 0)

        try:
            self.gui.call(self.gui.show_notice, t("upd.app_downloading", v=version), 0)
            # par la sortie qui a marché pour la vérification, puis d'autres si besoin (Tor)
            routes = [lambda: proxy, *self._update_routes()[1:]]
            path, _ = self._first_route_that_works(
                lambda p: self.updater.download_installer(update, p, on_progress=progress), routes)
        except (NetError, OSError) as e:
            log.warning("Téléchargement de Glane %s impossible : %s", version, e)
            self.gui.call(self.gui.clear_notice)
            self.gui.call(self.gui.show_app_update, update)
            return
        finally:
            self._app_update_lock.release()
        self.ready_update = dict(update, installer_path=str(path))
        self.gui.call(self.gui.clear_notice)
        self.gui.call(self.gui.show_app_update, self.ready_update)

    def _install_ready_update(self, relaunch):
        """Lance l'installeur téléchargé (l'appli doit se fermer juste après)."""
        update = self.ready_update
        if not update:
            return
        try:
            updater.launch_installer(update["installer_path"], update["version"], relaunch)
        except OSError as e:
            log.warning("Impossible de lancer l'installeur de Glane %s : %s", update["version"], e)

    # -------------------------------------------------------------- fermeture
    def start(self):
        """Après la création de la fenêtre : vérification des mises à jour au démarrage."""
        if updater.cleanup_updates(self.settings.version):
            # premier lancement après une mise à jour automatique : on le dit
            self.gui.show_notice(t("upd.app_installed", v=self.settings.version), 15000)
        self.gui.refresh_anon_mode()
        self.gui.set_anon_status(self.off_status(), "off")
        if self.settings.get("auto_update"):
            self.check_updates()

    def event_on_closing(self, restart_for_update=False):
        """
        Fermeture de l'appli. Si une nouvelle version est prête, elle s'installe
        maintenant ; `restart_for_update` : l'utilisateur a demandé à redémarrer, Glane
        est relancé une fois la mise à jour installée.
        """
        started = time.monotonic()
        # met en pause les téléchargements en cours et enregistre la file
        self.queue.shutdown(timeout=4.0)
        paused = time.monotonic()
        # stop le tor lancé par l'appli (son tor.exe fait partie des fichiers remplacés)
        self.network.disconnect()
        stopped = time.monotonic()
        self._install_ready_update(relaunch=restart_for_update)
        log.info("Fermeture : file en pause en %.1f s, Tor arrêté en %.1f s%s", paused - started,
                 stopped - paused, ", installeur lancé" if self.ready_update else "")
