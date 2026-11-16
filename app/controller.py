# Fait le lien entre le GUI et le reste (Downloader, file d'attente, Tor, mises à jour)
import logging
import queue
import threading
import webbrowser

from app import paths, updater
from app.downloader import DownloadFailed
from app.i18n import t
from app.net import NetError
from app.queue_manager import DownloadItem
from app.tor_proxy import TorError

log = logging.getLogger(__name__)

THUMBNAIL_CACHE_SIZE = 400
TOR_ATTEMPTS = 12  # circuits Tor différents essayés avant d'abandonner (pas infini : le lien peut être réellement mort)


class Controller:
    def __init__(self, gui, downloader, formatter, tor_proxy, download_queue, settings, app_updater):
        self.gui = gui
        self.downloader = downloader
        self.formatter = formatter
        self.tor_proxy = tor_proxy
        self.queue = download_queue
        self.settings = settings
        self.updater = app_updater

        self.tor_wanted = False   # l'utilisateur a activé Tor et la connexion a réussi
        self._thumbnails = {}     # (url, taille) -> image PIL
        self._thumbnail_jobs = queue.Queue()
        threading.Thread(target=self._thumbnail_worker, daemon=True, name="thumbnails").start()

    def _thread(self, target, *args):
        threading.Thread(target=target, args=args, daemon=True).start()

    # ------------------------------------------------------------------ proxy
    def proxy_for(self, item):
        """
        Proxy à utiliser pour un élément de la file. Un téléchargement demandé via
        Tor ne repasse jamais en connexion directe : si Tor est arrêté, il échoue.
        """
        if not item.use_tor:
            return None
        if not self.tor_proxy.running:
            raise DownloadFailed(t("err.tor_off"))
        # 1re tentative : le circuit par lequel la recherche vient de réussir (sortie
        # acceptée par le site). Ensuite : un nouveau circuit à chaque tentative.
        proxy, item.search_proxy = getattr(item, "search_proxy", None), None
        if proxy and proxy.endswith(f":{self.tor_proxy.port}"):
            return proxy
        return self.tor_proxy.new_circuit_url()

    # -------------------------------------------------------------- recherche
    def event_on_click_search(self, url, playlist, token):
        self._thread(self._search, url, playlist, token)

    def _get_infos(self, url, playlist, token):
        """
        Infos de la vidéo. Via Tor, beaucoup de sites refusent certaines adresses de
        sortie ("Video unavailable", "Sign in to confirm...") : on réessaie alors par
        d'autres circuits avant d'abandonner.
        """
        if not self.tor_proxy.running:
            return self.downloader.get_infos(url, None, playlist), None
        for attempt in range(1, TOR_ATTEMPTS + 1):
            proxy = self.tor_proxy.new_circuit_url()
            if not proxy:
                raise DownloadFailed(t("err.tor_off"))
            try:
                return self.downloader.get_infos(url, proxy, playlist), proxy
            except DownloadFailed as e:
                if attempt == TOR_ATTEMPTS:
                    raise DownloadFailed(t("err.tor_blocked", v=e, n=TOR_ATTEMPTS)) from e
                self.gui.call(self.gui.set_search_text, t("search.tor_retry", i=attempt + 1, n=TOR_ATTEMPTS), token)

    def _search(self, url, playlist, token):
        proxy = None
        try:
            # Call the downloader to get video info
            infos, proxy = self._get_infos(url, playlist, token)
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
        except DownloadFailed as e:
            self.gui.call(self.gui.search_done, token, None, None, str(e) or t("search.failed"))
            return
        except Exception as e:
            log.exception("Erreur inattendue pendant la recherche")
            self.gui.call(self.gui.search_done, token, None, None, t("err.unknown", v=e))
            return
        filtered_infos["use_tor"] = bool(proxy)
        filtered_infos["proxy"] = proxy
        self.gui.call(self.gui.search_done, token, filtered_infos, tree)
        if proxy:
            self._thread(self._show_exit_ip, proxy)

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
        use_tor = bool(infos.get("use_tor")) or self.tor_proxy.running
        if infos["type"] == "playlist":
            items = [DownloadItem(entry["url"], entry["title"] or entry["url"], dict(spec), dest_dir,
                                  use_tor=use_tor, thumbnail=entry["thumbnail"], duration=entry["duration"],
                                  keep_title=True)
                     for entry in infos["entries"]]
        else:
            items = [DownloadItem(infos["url"], infos["title"], dict(spec), dest_dir, use_tor=use_tor,
                                  thumbnail=infos["thumbnail"], duration=infos["duration"])]
        for item in items:
            item.search_proxy = infos.get("proxy")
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

    def request_thumbnail(self, url, use_tor, size, callback):
        """Charge une miniature en arrière-plan puis appelle callback(image) dans le thread du GUI."""
        self._thumbnail_jobs.put((url, use_tor, size, callback))

    def _thumbnail_worker(self):
        while True:
            url, use_tor, size, callback = self._thumbnail_jobs.get()
            proxy = self.tor_proxy.proxy_url
            if use_tor and not proxy:
                continue  # pas de requête hors Tor pour un élément demandé via Tor
            image = self._load_thumbnail(url, proxy if use_tor else None, size)
            if image is not None:
                self.gui.call(callback, image)

    # -------------------------------------------------------------------- Tor
    def event_on_tor_switch(self, tor_on):
        self._thread(self._switch_tor, tor_on)

    def _switch_tor(self, tor_on):
        status = lambda message, state: self.gui.call(self.gui.set_tor_status, message, state)
        if not tor_on:
            self.tor_wanted = False
            self.tor_proxy.stop()
            status(t("tor.off"), "off")
            return
        status(t("tor.starting"), "busy")
        try:
            self.tor_proxy.start(on_progress=lambda percent: status(t("tor.bootstrap", v=percent), "busy"))
        except TorError as e:
            status(str(e), "error")
            return
        # test la connexion tor et affiche l'IP de sortie
        status(t("tor.checking"), "busy")
        tor_ip = self.tor_proxy.test_tor_connexion()
        self.tor_wanted = True
        status(t("tor.on", v=tor_ip) if tor_ip else t("tor.on_unverified"), "on")

    def _show_exit_ip(self, proxy):
        """Affiche l'IP de sortie du circuit qui vient de servir (elle change à chaque recherche)."""
        tor_ip = self.tor_proxy.test_tor_connexion(proxy)
        if tor_ip and self.tor_wanted and self.tor_proxy.running:
            self.gui.call(self.gui.set_tor_exit_ip, t("tor.on", v=tor_ip))

    def watch_tor(self):
        """Appelé régulièrement par le GUI : détecte un Tor qui s'est arrêté tout seul."""
        if self.tor_wanted and not self.tor_proxy.running:
            self.tor_wanted = False
            self.tor_proxy.stop()
            self.gui.set_tor_status(t("tor.stopped"), "error")

    # ---------------------------------------------------------- mises à jour
    def versions_text(self):
        return t("set.versions", app=self.settings.app_name, v=self.settings.version,
                 y=updater.loaded_ytdlp_version())

    def check_updates(self, manual=False, report=None):
        """
        Vérifie les mises à jour de l'appli et de yt-dlp en arrière-plan.
        `report(message, ok)` reçoit le résultat (vérification manuelle depuis les réglages).
        """
        self._thread(self._check_updates, manual, report)

    def _check_updates(self, manual, report):
        proxy = self.tor_proxy.proxy_url
        messages, ok = [], True
        try:
            app_update = self.updater.check_app(proxy)
            if app_update:
                self.gui.call(self.gui.show_app_update, app_update)
                messages.append(t("upd.app", v=app_update["version"]))
        except NetError as e:
            log.info("Vérification de mise à jour de l'appli impossible : %s", e)
            messages.append(t("upd.failed", v=e))
            ok = False
        try:
            version = self.updater.check_ytdlp(proxy)
            if version:
                self.gui.call(self.gui.show_notice, t("upd.ytdlp_downloading", v=version), 0)
                self.updater.install_ytdlp(version, proxy)
                self.gui.call(self.gui.show_notice, t("upd.ytdlp_done", v=version), 20000)
                messages.append(t("upd.ytdlp_done", v=version))
        except (NetError, OSError) as e:
            log.info("Mise à jour de yt-dlp impossible : %s", e)
            self.gui.call(self.gui.clear_notice)
            messages.append(t("upd.failed", v=e))
            ok = False
        if report:
            self.gui.call(report, "\n".join(messages) or t("upd.none"), ok)

    # -------------------------------------------------------------- fermeture
    def start(self):
        """Après la création de la fenêtre : vérification des mises à jour au démarrage."""
        if self.settings.get("auto_update"):
            self.check_updates()

    def event_on_closing(self):
        # met en pause les téléchargements en cours et enregistre la file
        self.queue.shutdown(timeout=4.0)
        # stop le tor lancé par l'appli
        self.tor_proxy.stop()
