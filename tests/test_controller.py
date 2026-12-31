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
    """
    Chaque recherche échoue avec la même erreur. `exists` : réponse de YouTube à « la vidéo
    existe-t-elle ? » (True / False / None), ou liste de réponses successives.
    """

    def __init__(self, error, exists=None):
        self.error = error
        self.answers = list(exists) if isinstance(exists, list) else None
        self.exists = exists
        self.attempts = 0
        self.checks = []

    def get_infos(self, url, proxy, playlist):
        self.attempts += 1
        raise self.error

    def youtube_video_exists(self, video_id, proxy):
        self.checks.append((video_id, proxy))
        return self.answers.pop(0) if self.answers is not None else self.exists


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
    assert len(checks) == 1                               # réponse nette : plus besoin de redemander
    assert message.startswith("La vidéo semble exister, mais YouTube a refusé les 12 sorties Tor")


def test_message_seen_through_tor_for_a_video_that_does_not_exist(settings):
    # message réel, relevé via Tor (workflow de diagnostic, novembre 2026)
    attempts, checks, message = search(settings, "ERROR: [youtube] aaaaaaaaaaa: This video is unavailable",
                                       exists=False)
    assert attempts == 1
    assert checks == [("aaaaaaaaaaa", "socks5h://c2:x@127.0.0.1:9050")]  # par un autre circuit Tor
    assert "n'existe pas" in message


def test_bot_check_on_a_video_that_does_not_exist(settings):
    # via Tor, YouTube répond « robot » avant même de dire que la vidéo n'existe pas
    attempts, checks, message = search(
        settings, "ERROR: [youtube] aaaaaaaaaaa: Sign in to confirm you’re not a bot. Use --cookies-from-browser",
        exists=False)
    assert attempts == 1
    assert "n'existe pas" in message


def test_youtube_check_is_asked_again_until_the_answer_is_clear(settings):
    attempts, checks, message = search(settings, "ERROR: [youtube] aaaaaaaaaaa: Video unavailable",
                                       exists=[None, None, False])
    assert attempts == 3                                  # 2 réponses incertaines, puis « n'existe pas »
    assert len({proxy for _, proxy in checks}) == 3       # chaque fois par un nouveau circuit Tor
    assert "n'existe pas" in message


def test_youtube_check_without_answer_keeps_retrying(settings):
    attempts, checks, message = search(settings, "ERROR: [youtube] aaaaaaaaaaa: Video unavailable", exists=None)
    assert attempts == 12
    assert "12 circuits" in message                       # on ne sait pas : message d'avant


def test_unknown_site_is_confirmed_by_a_second_circuit(settings):
    attempts, checks, message = search(
        settings, "ERROR: [generic] lien: Unable to download webpage: Failed to resolve 'exmaple.org'")
    assert attempts == 2
    assert "Site introuvable" in message


def test_private_video_stops_at_once(settings):
    attempts, checks, message = search(settings, "ERROR: [youtube] aaaaaaaaaaa: Private video. Sign in if...")
    assert attempts == 1
    assert message.startswith("Vidéo inaccessible : [youtube] aaaaaaaaaaa: Private video")


def test_bridge_stays_shown_when_the_exit_ip_changes(settings):
    # après une recherche, nouveau circuit, nouvelle IP de sortie : le pont reste affiché
    network = Network(settings, FakeTor())
    network.connect()
    network.bridge = "obfs4"
    gui = FakeGui()
    controller = Controller(gui, None, None, network, None, settings, None)
    controller._show_exit_ip("socks5h://c7:x@127.0.0.1:9050")
    [(name, (text,))] = gui.calls
    assert name == "set_anon_exit_ip"
    assert text == "Connecté via Tor · IP de sortie : 185.0.0.1 · pont obfs4"
    network.bridge = None                                   # sans pont : pas de mention
    assert controller.tor_status("185.0.0.1") == "Connecté via Tor · IP de sortie : 185.0.0.1"


def test_videos_of_the_same_page_are_told_apart(settings, tmp_path):
    controller = make_controller(settings)[0]
    added = []
    controller.queue = type("Queue", (), {"add": lambda self, items: added.extend(items)})()
    part = {"index": 2, "id": "b", "playlist": False}
    entry = {"title": "Vidéo", "duration": 3, "thumbnail": None}
    controller.event_on_download({"type": "playlist", "via": None, "entries": [
        {**entry, "url": "http://x/page", "part": part}, {**entry, "url": "http://x/seule", "part": None}]},
        {"kind": "video", "preset": "mp4"})
    assert [(item.url, item.part) for item in added] == [("http://x/page", part), ("http://x/seule", None)]
