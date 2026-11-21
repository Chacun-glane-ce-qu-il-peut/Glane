# Tests du controller : annulation de la recherche
import threading
import time

from app.controller import Controller
from app.downloader import DownloadFailed
from app.network import Network
from tests.test_network import FakeTor


class FakeGui:
    def __init__(self):
        self.calls = []

    def call(self, function, *args):
        self.calls.append((function.__name__, args))

    def __getattr__(self, name):  # méthodes appelées via call() : on ne garde que le nom
        def method(*args):
            pass
        method.__name__ = name
        return method


class BlockedDownloader:
    """Chaque recherche échoue après un court délai (sortie Tor refusée)."""

    def __init__(self):
        self.attempts = 0

    def get_infos(self, url, proxy, playlist):
        self.attempts += 1
        time.sleep(0.05)
        raise DownloadFailed("Video unavailable")


def make_controller(settings):
    network = Network(settings, FakeTor())
    network.connect()  # Tor "connecté" : 12 circuits à essayer
    downloader = BlockedDownloader()
    gui = FakeGui()
    controller = Controller(gui, downloader, None, network, None, settings, None)
    return controller, downloader, gui


def test_cancel_stops_trying_other_circuits(settings):
    controller, downloader, gui = make_controller(settings)
    controller.event_on_click_search("http://x/faux", False, token=1)
    time.sleep(0.12)
    controller.cancel_search()
    time.sleep(0.3)
    assert 1 <= downloader.attempts <= 3     # n'est pas allé jusqu'aux 12 circuits
    assert not [name for name, _ in gui.calls if name == "search_done"]  # aucun résultat affiché


def test_without_cancel_all_circuits_are_tried(settings):
    controller, downloader, gui = make_controller(settings)
    done = threading.Event()
    controller._search = (lambda search: lambda *args: (search(*args), done.set()))(controller._search)
    controller.event_on_click_search("http://x/faux", False, token=1)
    assert done.wait(5)
    assert downloader.attempts == 12
    results = [args for name, args in gui.calls if name == "search_done"]
    assert len(results) == 1 and "12 circuits" in results[0][3]


def test_new_search_replaces_the_previous_one(settings):
    controller, downloader, gui = make_controller(settings)
    controller.event_on_click_search("http://x/1", False, token=1)
    time.sleep(0.08)
    controller.event_on_click_search("http://x/2", False, token=2)  # la 1re s'arrête d'elle-même
    time.sleep(0.15)
    controller.cancel_search()
    time.sleep(0.2)
    assert downloader.attempts <= 6
