# Mode strict : rien ne se connecte sans Tor ou le proxy (recherche, miniatures,
# téléchargements, mises à jour). Désactivé par défaut.
import threading

import pytest

from app.controller import Controller
from app.downloader import DownloadFailed
from app.network import TOR, Network
from app.queue_manager import DownloadItem
from tests.test_controller import FakeGui
from tests.test_network import FakeTor


class FakeUpdater:
    """Note par quel proxy les mises à jour ont été vérifiées."""

    def __init__(self):
        self.checked = []
        self.done = threading.Event()

    def check_app(self, proxy=None):
        self.checked.append(proxy)
        return None

    def check_ytdlp(self, proxy=None):
        self.done.set()
        return None

    def cleanup_ytdlp(self):
        pass


def direct_item(tmp_path):
    return DownloadItem("http://x/1", "video", {"label": "MP4"}, str(tmp_path))  # via=None : en direct


@pytest.fixture
def strict(settings):
    settings.set("strict_anon", True)
    return settings


def test_off_by_default(settings, tmp_path):
    network = Network(settings, FakeTor())
    assert not network.strict
    via, routes = network.search_routes()
    assert via is None and routes[0]() is None  # recherche en direct possible
    assert network.proxy_for(direct_item(tmp_path)) is None
    assert network.proxy_for_thumbnail(None) is None


def test_nothing_goes_direct(strict, tmp_path):
    network = Network(strict, FakeTor())
    with pytest.raises(DownloadFailed, match="Mode strict : active Tor"):
        network.search_routes()
    with pytest.raises(DownloadFailed, match="Mode strict"):
        network.proxy_for(direct_item(tmp_path))
    assert network.proxy_for_thumbnail(None) is False  # miniature non chargée


def test_once_connected_everything_goes_through_tor(strict, tmp_path):
    network = Network(strict, FakeTor())
    network.connect()
    via, routes = network.search_routes()
    assert via == TOR and routes[0]().startswith("socks5h://")
    # un téléchargement prévu en direct passe par Tor (plus protégé), jamais en direct
    assert network.proxy_for(direct_item(tmp_path)).startswith("socks5h://")
    assert network.proxy_for_thumbnail(None) == "socks5h://127.0.0.1:9050"


def make_controller(settings):
    updater = FakeUpdater()
    gui = FakeGui()
    controller = Controller(gui, None, None, Network(settings, FakeTor()), None, settings, updater)
    return controller, updater, gui


def test_update_check_waits_for_the_connection(strict):
    controller, updater, gui = make_controller(strict)
    controller.start()                                   # démarrage : Tor pas encore activé
    assert controller.updates_waiting and updater.checked == []
    controller._switch_anon(True)                        # l'utilisateur active Tor
    assert updater.done.wait(5)
    [proxy] = updater.checked
    assert proxy.startswith("socks5h://") and proxy.endswith("@127.0.0.1:9050")  # vérifié par un circuit Tor
    assert not controller.updates_waiting


def test_manual_update_check_explains_why_it_waits(strict):
    controller, updater, gui = make_controller(strict)
    reports = []
    controller.gui.call = lambda function, *args: reports.append(args)
    controller.check_updates(manual=True, report=lambda message, ok: None)
    assert reports == [("Mode strict : connecte Tor (ou ton proxy) pour vérifier les mises à jour.", False)]
    assert updater.checked == []


def test_status_says_nothing_connects(strict):
    controller, updater, gui = make_controller(strict)
    assert controller.off_status() == "Mode strict — rien ne se connecte tant que l'interrupteur est coupé"
    strict.set("strict_anon", False)
    assert controller.off_status() == "Tor désactivé — connexion directe"


def test_turning_strict_off_runs_the_waiting_check(strict):
    controller, updater, gui = make_controller(strict)
    controller.start()
    assert controller.updates_waiting
    strict.set("strict_anon", False)
    controller.strict_changed()
    assert updater.done.wait(5)
    assert updater.checked == [None]  # plus de mode strict : vérification directe, comme avant
