# Connexion anonyme malmenée : Tor coupé au milieu d'une recherche ou d'une mise à jour,
# connexion annulée ou réglages modifiés pendant qu'elle se fait, proxy muet...
# Deux règles à vérifier : rien ne repart jamais en direct, et l'interrupteur dit toujours vrai.
import queue
import threading
import time

import pytest

from app import net
from app.controller import Controller
from app.downloader import DownloadFailed, failure
from app.network import PROXY, TOR, Network, NetworkError, Superseded
from app.queue_manager import DownloadItem
from tests.test_controller import FakeGui
from tests.test_network import FakeTor


class SlowTor(FakeTor):
    """Tor qui met du temps à se connecter : attend `ready`, ou l'annulation."""

    def __init__(self):
        super().__init__()
        self.ready = threading.Event()
        self.started = threading.Event()
        self.starts = 0

    def start(self, on_progress=None, bridges=None, cancelled=None):
        from app.tor_proxy import TorError

        self.starts += 1
        self.started.set()
        if on_progress:
            on_progress(10)
        while not self.ready.wait(0.02):
            if cancelled():
                raise TorError("Connexion à Tor annulée.")
        super().start(on_progress, bridges)


class LiveGui(FakeGui):
    """Exécute les appels dans le thread du test, comme process_ui_calls dans le vrai GUI."""

    def __init__(self):
        super().__init__()
        self.pending = queue.Queue()
        self.statuses = []   # ce que l'interrupteur a affiché : (message, état)

    def call(self, function, *args):
        self.pending.put((function, args))

    def set_anon_status(self, message, state):
        self.statuses.append((message, state))

    def wait_for(self, condition, timeout=5):
        deadline = time.monotonic() + timeout
        while not condition():
            assert time.monotonic() < deadline, f"rien après {timeout} s (états affichés : {self.statuses})"
            self.settle(0.02)

    def settle(self, duration=0.3):
        """Traite tout ce qui arrive pendant `duration` secondes."""
        deadline = time.monotonic() + duration
        while (left := deadline - time.monotonic()) > 0:
            try:
                function, args = self.pending.get(timeout=left)
            except queue.Empty:
                return
            function(*args)

    @property
    def state(self):
        return self.statuses[-1][1] if self.statuses else None


def make(settings, tor=None, updater=None, downloader=None):
    gui = LiveGui()
    network = Network(settings, tor or FakeTor())
    return Controller(gui, downloader, None, network, None, settings, updater), gui, network


# --------------------------------------------------- Tor coupé en pleine action
def test_dead_tor_still_shown_as_connected(settings):
    """Tor vient de s'arrêter et l'interface ne l'a pas encore vu : rien ne part en direct."""
    network = Network(settings, FakeTor())
    network.connect()
    network.tor.running = False
    via, routes = network.search_routes()
    assert via == TOR
    for route in routes:
        with pytest.raises(DownloadFailed, match="Tor n'est pas connecté"):
            route()
    assert network.proxy_for_thumbnail(None) is None        # rien n'exigeait Tor : comme sans Tor
    assert network.proxy_for_thumbnail(TOR) is False
    settings.set("strict_anon", True)
    assert network.proxy_for_thumbnail(None) is False


@pytest.mark.parametrize("cut", ["disconnect", "stop"])
def test_tor_cut_during_a_search_never_goes_direct(settings, cut):
    """Tor coupé (par l'utilisateur, ou tout seul) pendant la recherche : pas d'essai ni de question en direct."""
    network = Network(settings, FakeTor())
    network.connect()

    class Downloader:
        proxies, checks = [], []

        def get_infos(self, url, proxy, playlist):
            self.proxies.append(proxy)
            (network.disconnect if cut == "disconnect" else network.tor.stop)()
            raise failure(Exception("ERROR: [youtube] aaaaaaaaaaa: Video unavailable"))

        def youtube_video_exists(self, video_id, proxy):
            self.checks.append(proxy)

    controller = Controller(FakeGui(), Downloader(), None, network, None, settings, None)
    controller._active_search = 1
    with pytest.raises(DownloadFailed, match="Tor n'est pas connecté"):
        controller._get_infos("http://x/lien", False, 1)
    assert Downloader.proxies == ["socks5h://c1:x@127.0.0.1:9050"]
    assert Downloader.checks == []


class CutUpdater:
    """GitHub refuse la 1re sortie, et Tor est coupé à ce moment-là."""

    def __init__(self, cut):
        self.cut = cut
        self.asked = []

    def check_app(self, proxy=None):
        self.asked.append(proxy)
        self.cut()
        raise net.NetError("HTTP Error 403: rate limit exceeded")

    def check_ytdlp(self, proxy=None):
        self.asked.append(proxy)


@pytest.mark.parametrize("strict", [False, True])
def test_tor_cut_during_an_update_check_never_goes_direct(settings, strict):
    settings.set("strict_anon", strict)
    updater = CutUpdater(lambda: None)
    controller, gui, network = make(settings, updater=updater)
    network.connect()
    updater.cut = network.disconnect
    reports = []
    controller.check_updates(manual=True, report=lambda message, ok: reports.append((message, ok)))
    gui.wait_for(lambda: reports)
    [(message, ok)] = reports
    assert not ok and "Tor n'est pas connecté" in message and message.count("\n") == 0  # dit une seule fois
    assert updater.asked == ["socks5h://c1:x@127.0.0.1:9050"]                           # et jamais None


def test_app_update_started_through_tor_stays_on_tor(settings):
    """L'installeur commencé par Tor n'est jamais fini en direct si Tor est coupé."""
    asked = []

    class Updater:
        def download_installer(self, update, proxy=None, on_progress=None):
            asked.append(proxy)
            network.disconnect()
            raise net.NetError("Connection reset")

    controller, gui, network = make(settings, updater=Updater())
    network.connect()
    routes = controller._update_routes()
    controller._prepare_app_update({"version": "99.0.0", "url": "u", "installer": {}},
                                   controller._starting_with("socks5h://c1:x@127.0.0.1:9050", routes))
    assert asked == ["socks5h://c1:x@127.0.0.1:9050"]
    assert controller.ready_update is None


def test_unexpected_update_error_is_reported(settings):
    """Une erreur imprévue ne laisse pas « Recherche de mises à jour… » affiché pour toujours."""
    class Updater:
        def check_app(self, proxy=None):
            raise KeyError("bug")

        def check_ytdlp(self, proxy=None):
            raise AttributeError("autre bug")

    controller, gui, _ = make(settings, updater=Updater())
    reports = []
    controller.check_updates(manual=True, report=lambda message, ok: reports.append((message, ok)))
    gui.wait_for(lambda: reports)
    [(message, ok)] = reports
    assert not ok and "bug" in message and "autre bug" in message


# ------------------------------------------- connexion annulée ou réglages changés
def test_switching_off_cancels_the_connection(settings):
    controller, gui, network = make(settings, SlowTor())
    controller.event_on_anon_switch(True)
    gui.wait_for(lambda: ("Connexion au réseau Tor… 10 %", "busy") in gui.statuses)
    controller.event_on_anon_switch(False)
    gui.wait_for(lambda: gui.state == "off")
    network.tor.ready.set()                                  # trop tard : la connexion est abandonnée
    gui.settle()
    assert network.active is None and not network.tor.running
    assert [state for _, state in gui.statuses if state != "busy"] == ["off"]   # ni erreur, ni « on »


def test_bridge_changed_while_connecting(settings):
    """Pont choisi pendant la connexion : elle est abandonnée, au lieu de réussir sans le pont."""
    controller, gui, network = make(settings, SlowTor())
    controller.event_on_anon_switch(True)
    assert network.tor.started.wait(5)
    controller.anon_settings_changed(TOR)
    assert gui.statuses[-1] == ("Connexion modifiée : réactive l'interrupteur pour te connecter.", "off")
    network.tor.ready.set()
    gui.settle()
    assert gui.state == "off" and network.active is None and not network.tor.running

    controller.event_on_anon_switch(True)                    # l'utilisateur le réactive : ça marche
    gui.wait_for(lambda: gui.state == "on")
    assert network.active == TOR and network.tor.running


def test_proxy_address_does_not_matter_while_tor_is_used(settings):
    """Modifier l'adresse du proxy ne coupe pas Tor, ni un pont le proxy ; changer de mode, si."""
    controller, gui, network = make(settings)
    controller.event_on_anon_switch(True)
    gui.wait_for(lambda: gui.state == "on")
    controller.anon_settings_changed(PROXY)
    gui.settle(0.2)
    assert gui.state == "on" and network.active == TOR
    controller.anon_settings_changed()                       # Tor -> proxy (ou l'inverse)
    gui.wait_for(lambda: network.active is None)
    assert gui.state == "off"


def test_old_request_never_touches_the_newer_connection(settings):
    """Une demande dépassée, même exécutée en dernier, ne coupe ni ne remplace la connexion suivante."""
    network = Network(settings, FakeTor())
    old, new = network.new_request(), network.new_request()
    assert network.connect(request=new) == "185.0.0.1"
    with pytest.raises(Superseded):
        network.connect(request=old)
    network.disconnect(old)
    assert network.active == TOR and network.tor.running
    network.disconnect()                                     # une vraie déconnexion, elle, coupe
    assert network.active is None and not network.tor.running


def test_silent_proxy_does_not_block_closing(settings, monkeypatch):
    """Vérification d'un proxy qui ne répond pas (jusqu'à 40 s) : fermer Glane ne l'attend pas."""
    release = threading.Event()
    monkeypatch.setattr(net, "exit_ip", lambda proxy=None, timeout=20: release.wait(20))
    settings.set("anon_mode", PROXY)
    settings.set("custom_proxy", "serveur.example:1080")
    controller, gui, network = make(settings)
    controller.event_on_anon_switch(True)
    gui.wait_for(lambda: ("Connexion au proxy…", "busy") in gui.statuses)
    started = time.monotonic()
    network.disconnect()
    assert time.monotonic() - started < 2
    release.set()
    gui.settle()
    assert network.active is None and gui.state == "busy"    # rien d'autre affiché : Glane se ferme


@pytest.mark.parametrize("address", ["[::1:1080", "socks5://[abc]:1080", "http://ser veur:80"])
def test_mistyped_proxy_address_releases_the_switch(settings, address):
    settings.set("anon_mode", PROXY)
    settings.set("custom_proxy", address)
    controller, gui, network = make(settings)
    controller.event_on_anon_switch(True)
    gui.wait_for(lambda: gui.state == "error")
    assert gui.statuses[-1][0].startswith("Adresse incomplète")
    results = []
    controller.test_proxy(address, lambda message, ok: results.append((message, ok)))
    gui.wait_for(lambda: results)
    assert results[0][0].startswith("Adresse incomplète") and not results[0][1]


def test_unexpected_error_releases_the_switch(settings, monkeypatch):
    controller, gui, network = make(settings)
    monkeypatch.setattr(network.tor, "test_tor_connexion", lambda proxy=None: 1 / 0)
    controller.event_on_anon_switch(True)
    gui.wait_for(lambda: gui.state == "error")
    assert network.active is None and not network.tor.running   # Tor lancé pour rien : arrêté
    monkeypatch.setattr(Network, "check_proxy", staticmethod(lambda url: 1 / 0))
    results = []
    controller.test_proxy("serveur.example:1080", lambda message, ok: results.append(ok))
    gui.wait_for(lambda: results)
    assert results == [False]


def test_tor_stopping_by_itself_is_shown(settings):
    controller, gui, network = make(settings)
    network.connect()
    controller.watch_network()
    assert gui.statuses == []                                # tout va bien
    network.tor.running = False
    controller.watch_network()
    assert gui.state == "error" and "connexion directe" in gui.statuses[-1][0]
    assert network.active is None
    settings.set("strict_anon", True)
    network.connect()
    network.tor.running = False
    controller.watch_network()
    assert "plus rien ne se connecte" in gui.statuses[-1][0]


# ------------------------------------------------------- mode strict, miniatures
def test_strict_mode_item_stays_on_the_connection_used(settings, tmp_path):
    """Prévu en direct, envoyé par Tor (mode strict) : il y reste, avec les 12 essais de Tor."""
    settings.set("strict_anon", True)
    network = Network(settings, FakeTor())
    network.connect()
    item = DownloadItem("http://x/1", "video", {"label": "MP4"}, str(tmp_path))
    assert network.proxy_for(item) and item.via == TOR
    settings.set("strict_anon", False)                       # mode strict désactivé, puis Tor coupé
    network.disconnect()
    with pytest.raises(DownloadFailed, match="Tor n'est pas connecté"):
        network.proxy_for(item)


def test_broken_thumbnail_does_not_stop_the_next_ones(settings):
    class Downloader:
        def get_image(self, url, proxy):
            if url == "cassée":
                raise RuntimeError("inattendu")
            return b"image"

    class Formatter:
        def formate_image(self, data, size):
            return data

    gui = LiveGui()
    controller = Controller(gui, Downloader(), Formatter(), Network(settings, FakeTor()), None, settings, None)
    received = []
    for url in ("cassée", "bonne"):
        controller.request_thumbnail(url, None, (88, 50), received.append)
    gui.wait_for(lambda: received)
    assert received == [b"image"]


def test_connect_reports_errors_only_for_the_current_request(settings):
    """L'échec d'une connexion déjà abandonnée ne s'affiche pas (il contredirait la suivante)."""
    from app.tor_proxy import TorError

    class FailingTor(SlowTor):
        def start(self, on_progress=None, bridges=None, cancelled=None):
            self.started.set()
            self.ready.wait(5)
            raise TorError("Tor n'a pas pu démarrer")

    network = Network(settings, FailingTor())
    raised = []
    request = network.new_request()

    def connect():
        try:
            network.connect(request=request)
        except NetworkError as e:
            raised.append(type(e))

    thread = threading.Thread(target=connect)
    thread.start()
    assert network.tor.started.wait(5)
    network.new_request()                                    # l'utilisateur est passé à autre chose
    network.tor.ready.set()
    thread.join(5)
    assert raised == [Superseded]
