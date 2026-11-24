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


# ------------------------------------------------- lien faux ou sortie Tor refusée
class FailingDownloader:
    """Chaque recherche échoue avec la même erreur ; `exists` : réponse de YouTube (oEmbed)."""

    def __init__(self, error, exists=None):
        self.error = error
        self.exists = exists
        self.attempts = 0
        self.checks = []

    def get_infos(self, url, proxy, playlist):
        self.attempts += 1
        raise self.error

    def youtube_video_exists(self, video_id, proxy):
        self.checks.append((video_id, proxy))
        return self.exists


def search(settings, error, exists=None):
    """Recherche via Tor qui échoue avec `error` : (essais, vérifications YouTube, message affiché)."""
    from app.downloader import failure

    network = Network(settings, FakeTor())
    network.connect()
    downloader = FailingDownloader(failure(Exception(error)), exists)
    gui = FakeGui()
    controller = Controller(gui, downloader, None, network, None, settings, None)
    done = threading.Event()
    controller._search = (lambda search: lambda *args: (search(*args), done.set()))(controller._search)
    controller.event_on_click_search("http://x/lien", False, token=1)
    assert done.wait(5)
    message = [args for name, args in gui.calls if name == "search_done"][0][3]
    return downloader.attempts, downloader.checks, message


def test_wrong_link_stops_at_once(settings):
    attempts, checks, message = search(settings, "ERROR: [generic] 'lien' is not a valid URL")
    assert attempts == 1                                  # pas 12 circuits pour rien
    assert "ne mène à aucune vidéo" in message and "circuits" not in message


def test_page_without_video_is_confirmed_by_a_second_circuit(settings):
    # « Unsupported URL » : lien faux, ou page anti-robots montrée à cette sortie Tor
    attempts, checks, message = search(settings, "ERROR: Unsupported URL: http://x/lien")
    assert attempts == 2
    assert "ne mène à aucune vidéo" in message


def test_youtube_video_that_does_not_exist(settings):
    attempts, checks, message = search(settings, "ERROR: [youtube] aaaaaaaaaaa: Video unavailable", exists=False)
    assert attempts == 1
    assert "n'existe pas" in message
    assert checks == [("aaaaaaaaaaa", "socks5h://c2:x@127.0.0.1:9050")]  # demandé par un autre circuit Tor


def test_youtube_refusing_the_tor_exit_is_retried(settings):
    attempts, checks, message = search(settings, "ERROR: [youtube] aaaaaaaaaaa: Video unavailable", exists=True)
    assert attempts == 12                                 # la vidéo existe : c'est la sortie Tor
    assert len(checks) == 1                               # une seule vérification
    assert "12 circuits" in message


def test_youtube_check_without_answer_keeps_retrying(settings):
    attempts, checks, message = search(settings, "ERROR: [youtube] aaaaaaaaaaa: Video unavailable", exists=None)
    assert attempts == 12


def test_unknown_site_is_confirmed_by_a_second_circuit(settings):
    attempts, checks, message = search(
        settings, "ERROR: [generic] lien: Unable to download webpage: Failed to resolve 'exmaple.org'")
    assert attempts == 2
    assert "Site introuvable" in message


def test_private_video_stops_at_once(settings):
    attempts, checks, message = search(settings, "ERROR: [youtube] aaaaaaaaaaa: Private video. Sign in if...")
    assert attempts == 1
    assert message.startswith("Vidéo inaccessible : [youtube] aaaaaaaaaaa: Private video")
