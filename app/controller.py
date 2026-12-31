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
from app.network import TOR, Network, NetworkError, Superseded, describe_proxy, normalize_proxy
from app.queue_manager import DownloadItem

log = logging.getLogger(__name__)

THUMBNAIL_CACHE_SIZE = 400
# Via Tor, GitHub et PyPI refusent ou limitent certaines sorties (partagées par beaucoup
# d'utilisateurs) : une vérification de mise à jour essaie jusqu'à ce nombre de circuits.
UPDATE_ATTEMPTS = 3
# échecs ordinaires d'une mise à jour : réseau, disque, Tor ou proxy coupé en cours de route
UPDATE_ERRORS = (NetError, DownloadFailed, OSError)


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
        self._reopen = False        # Glane a été relancé pendant qu'il se fermait
        self.updates_waiting = False  # mode strict : vérification remise à la prochaine connexion
        self._app_update_lock = threading.Lock()
        self._active_search = None  # token de la recherche en cours (None : aucune)
        self._connecting = None     # mode (Tor, proxy) en cours de connexion (thread du GUI seulement)
        self._thumbnails = {}     # (url, taille) -> image PIL
        self._thumbnail_jobs = queue.Queue()
        self._thumbnail_lock = threading.Lock()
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
            proxy = route()  # DownloadFailed si Tor ou le proxy a été coupé : jamais de suite en direct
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
                    raise DownloadFailed(explain(e)) from e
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
            check_proxy = self.network.tor_circuit() if via == TOR else proxy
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
            # Filter the info to keep only the needed ones
            filtered_infos = self.formatter.filter_infos(infos, playlist)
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
                                  keep_title=True, part=entry["part"])
                     for entry in infos["entries"]]
        else:
            items = [DownloadItem(infos["url"], infos["title"], dict(spec), dest_dir, via=via,
                                  thumbnail=infos["thumbnail"], duration=infos["duration"])]
        for item in items:
            item.search_proxy = infos.get("proxy") if via == TOR else None
        self.queue.add(items)
        return len(items)

    def open_folder(self, item):
        if not paths.open_in_file_manager(item.filepath or item.dest_dir):
            self.gui.show_notice(t("err.folder_missing"))

    def open_url(self, url):
        webbrowser.open(url)

    # -------------------------------------------------------------- miniatures
    def _load_thumbnail(self, url, proxy, size):
        key = (url, size)
        with self._thumbnail_lock:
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
        with self._thumbnail_lock:  # la recherche et la file chargent des miniatures en même temps
            if len(self._thumbnails) >= THUMBNAIL_CACHE_SIZE:
                self._thumbnails.pop(next(iter(self._thumbnails)))
            self._thumbnails[key] = image
        return image

    def request_thumbnail(self, url, via, size, callback):
        """Charge une miniature en arrière-plan puis appelle callback(image) dans le thread du GUI."""
        self._thumbnail_jobs.put((url, via, size, callback))

    def _thumbnail_worker(self):
        while True:
            job = self._thumbnail_jobs.get()
            try:
                self._handle_thumbnail(job)
            except Exception:  # une miniature en échec ne doit pas empêcher les suivantes
                log.exception("Erreur inattendue pendant le chargement d'une miniature")

    def _handle_thumbnail(self, job):
        url, via, size, callback = job
        proxy = self.network.proxy_for_thumbnail(via)
        if proxy is False:
            return  # jamais en direct pour un élément demandé via Tor / le proxy : la file la redemandera
        image = self._load_thumbnail(url, proxy, size)
        if image is not None:
            self.gui.call(callback, image)

    # ------------------------------------------------------ connexion anonyme
    def event_on_anon_switch(self, on):
        self._connecting = self.network.mode if on else None
        # le numéro est pris ici, dans l'ordre des clics : les threads, eux, démarrent quand ils peuvent
        self._thread(self._switch_anon, on, self.network.new_request())

    def _switch_anon(self, on, request=None):
        request = request or self.network.new_request()
        status = lambda message, state: self.gui.call(self._show_anon_status, request, message, state)
        try:
            if on:
                status(self._connect_anon(request, status), "on")
            else:
                self.network.disconnect(request)
                status(self.off_status(), "off")
                return
        except Superseded:
            return  # connexion annulée ou réglages changés entre-temps : l'action suivante s'affiche
        except NetworkError as e:
            status(str(e), "error")
            return
        except Exception as e:  # bug inattendu : l'interrupteur ne doit jamais rester bloqué
            log.exception("Erreur inattendue pendant la connexion")
            status(t("err.unknown", v=e), "error")
            return
        if self.updates_waiting and self.settings.get("auto_update"):
            self.check_updates()  # mode strict : la vérification du démarrage, maintenant par Tor / le proxy

    def _connect_anon(self, request, status):
        """Active Tor ou le proxy (selon les réglages) et renvoie le message à afficher."""
        mode = self.network.mode

        def progress(percent):
            if mode == TOR:
                status(t("tor.bootstrap", v=percent) if percent is not None else t("tor.checking"), "busy")

        status(t("tor.starting" if mode == TOR else "proxy.connecting"), "busy")
        ip = self.network.connect(on_progress=progress, request=request)
        if mode == TOR:
            return self.tor_status(ip)
        return t("proxy.on", v=ip, p=describe_proxy(self.network.user_proxy()))

    def _show_anon_status(self, request, message, state):
        """
        État d'une (dé)connexion, dans le thread du GUI. Celui d'une demande dépassée (annulée,
        réglages modifiés...) n'est pas affiché : il contredirait la suivante.
        """
        if not self.network.is_current(request):
            return
        if state != "busy":
            self._connecting = None
        self.gui.set_anon_status(message, state)

    def anon_settings_changed(self, mode=None):
        """
        Connexion modifiée dans les réglages : le choix entre Tor et le proxy (`mode` None), ou un
        réglage de l'un des deux (pont de Tor, adresse du proxy). Si une connexion s'en servait,
        ou était en train de se faire avec, elle est coupée : elle garderait l'ancien réglage.
        """
        used = self.network.active or self._connecting
        if mode is None:
            self.gui.refresh_anon_mode()
        elif mode != used:
            return  # servira à la prochaine connexion
        if used:
            self._connecting = None
            self._thread(self.network.disconnect, self.network.new_request())
        self.gui.set_anon_status(t("set.anon.changed") if used else self.off_status(), "off")

    def test_proxy(self, text, report):
        """Teste une adresse de proxy (réglages) ; report(message, ok) dans le thread du GUI."""
        def work():
            try:
                message, ok = t("set.proxy.ok", v=Network.check_proxy(normalize_proxy(text))), True
            except NetworkError as e:
                message, ok = str(e), False
            except Exception as e:  # bug inattendu : le bouton « Tester » ne doit jamais rester bloqué
                log.exception("Erreur inattendue pendant le test du proxy")
                message, ok = t("err.unknown", v=e), False
            self.gui.call(report, message, ok)
        self._thread(work)

    def off_status(self):
        """État affiché quand l'interrupteur est coupé : connexion directe, ou rien du tout (mode strict)."""
        return t("strict.off") if self.network.strict else t(f"{self.network.mode}.off")

    def strict_changed(self):
        """Mode strict activé / désactivé dans les réglages."""
        if self.network.active is None and not self._connecting:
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
            self._connecting = None
            self.network.disconnect()
            self.gui.set_anon_status(t("tor.stopped_strict" if self.network.strict else "tor.stopped"), "error")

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
        """
        Proxys à essayer pour les mises à jour (voir Network.routes) : via Tor, un nouveau circuit
        (une autre sortie) à chaque essai. Lève DownloadFailed en mode strict sans connexion.
        """
        return self.network.routes(UPDATE_ATTEMPTS, "strict.updates")[1]

    @staticmethod
    def _first_route_that_works(action, routes):
        """
        (action(proxy), proxy) pour le premier proxy qui marche ; sinon relève la dernière erreur.
        Une connexion coupée en cours de route est une erreur comme une autre : rien ne part en direct.
        """
        for attempt, route in enumerate(routes, 1):
            try:
                proxy = route()
                return action(proxy), proxy
            except UPDATE_ERRORS as e:
                if attempt == len(routes):
                    raise
                log.info("Mise à jour : échec par ce circuit (%s), essai suivant", e)

    def _check_updates(self, manual, report):
        messages, ok, routes = [], True, None
        for check in (self._check_app_update, self._check_ytdlp_update):
            try:
                # choisies une fois pour toutes : commencée par Tor, la vérification ne finit pas en direct
                routes = routes or self._update_routes()
                message = check(routes)
            except Exception as e:
                if not isinstance(e, UPDATE_ERRORS):  # bug inattendu : on le dit au lieu de rester bloqué
                    log.exception("Erreur inattendue pendant la vérification des mises à jour")
                log.info("Vérification ou mise à jour impossible : %s", e)
                message, ok = t("upd.failed", v=e), False
            if message and message not in messages:  # même panne pour les deux : une seule ligne
                messages.append(message)
        if report:
            self.gui.call(report, "\n".join(messages) or t("upd.none"), ok)

    def _check_app_update(self, routes):
        """Cherche une nouvelle version de Glane. Renvoie le message pour l'utilisateur, None si rien de neuf."""
        update, proxy = self._first_route_that_works(self.updater.check_app, routes)
        if not update:
            return None
        version = update["version"]
        if self.ready_update and self.ready_update["version"] == version:
            return t("upd.app_ready", v=version)  # déjà téléchargée
        if self.updater.can_self_update(update):
            # appli installée : on télécharge l'installeur sans attendre la suite
            self._thread(self._prepare_app_update, update, self._starting_with(proxy, routes))
            return t("upd.app_downloading", v=version)
        self.gui.call(self.gui.show_app_update, update)
        return t("upd.app", v=version)

    def _check_ytdlp_update(self, routes):
        """Cherche et installe une nouvelle version de yt-dlp. Renvoie le message pour l'utilisateur, ou None."""
        version, proxy = self._first_route_that_works(self.updater.check_ytdlp, routes)
        if not version:
            installed = updater.pending_ytdlp_version()  # déjà installée, mais pas encore utilisée
            return t("upd.ytdlp_done", v=installed) if installed else None
        self.gui.call(self.gui.show_notice, t("upd.ytdlp_downloading", v=version), 0)
        try:
            self._first_route_that_works(lambda p: self.updater.install_ytdlp(version, p),
                                         self._starting_with(proxy, routes))
        except Exception:
            self.gui.call(self.gui.clear_notice)
            raise
        self.gui.call(self.gui.show_notice, t("upd.ytdlp_done", v=version), 20000)
        return t("upd.ytdlp_done", v=version)

    @staticmethod
    def _starting_with(proxy, routes):
        """`routes`, en commençant par la sortie Tor (ou le proxy) qui vient de marcher."""
        return [lambda: proxy, *routes] if proxy else routes

    def _prepare_app_update(self, update, routes):
        """
        Télécharge l'installeur de la nouvelle version en arrière-plan, par les proxys `routes`
        (voir _update_routes). Une fois prêt, la barre d'état propose de redémarrer ; sinon il
        s'installera à la fermeture.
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
            path, _ = self._first_route_that_works(
                lambda p: self.updater.download_installer(update, p, on_progress=progress), routes)
        except Exception as e:
            log.warning("Téléchargement de Glane %s impossible : %s", version, e,
                        exc_info=not isinstance(e, UPDATE_ERRORS))
            self.gui.call(self.gui.clear_notice)
            self.gui.call(self.gui.show_app_update, update)
            return
        finally:
            self._app_update_lock.release()
        self.ready_update = dict(update, installer_path=str(path))
        self.gui.call(self.gui.clear_notice)
        self.gui.call(self.gui.show_app_update, self.ready_update)

    def relaunch_after_update(self):
        """
        Glane est relancé pendant qu'il se ferme. Si une mise à jour va s'installer, il ne doit pas
        s'ouvrir maintenant (l'installation attendrait) : c'est l'installeur qui le rouvrira.
        Renvoie False s'il n'y a pas de mise à jour.
        """
        self._reopen = True
        return self.ready_update is not None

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
        self._thread(self.updater.cleanup_ytdlp)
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
        self._install_ready_update(relaunch=restart_for_update or self._reopen)
        log.info("Fermeture : file en pause en %.1f s, Tor arrêté en %.1f s%s", paused - started,
                 stopped - paused, ", installeur lancé" if self.ready_update else "")
