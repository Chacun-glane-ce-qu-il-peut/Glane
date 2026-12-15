# Mises à jour via Tor : GitHub et PyPI refusent ou limitent certaines sorties (partagées
# par beaucoup d'utilisateurs). La vérification essaie d'autres circuits avant d'échouer.
import threading

from app import net
from app.controller import UPDATE_ATTEMPTS, Controller
from app.network import Network
from tests.test_controller import FakeGui
from tests.test_network import FakeTor


class PickyUpdater:
    """GitHub refuse les `refused` premières sorties, puis répond."""

    def __init__(self, refused):
        self.refused = refused
        self.asked = []

    def check_app(self, proxy=None):
        self.asked.append(proxy)
        if len(self.asked) <= self.refused:
            raise net.NetError("HTTP Error 403: rate limit exceeded")
        return None

    def check_ytdlp(self, proxy=None):
        return None


def check(settings, updater, tor_on=True):
    network = Network(settings, FakeTor())
    if tor_on:
        network.connect()
    controller = Controller(FakeGui(), None, None, network, None, settings, updater)
    done = threading.Event()
    result = []
    controller.gui.call = lambda function, *args: (result.append(args), done.set())
    controller.check_updates(manual=True, report=lambda message, ok: None)
    assert done.wait(5)
    return result[-1]


def test_refused_tor_exits_are_skipped(settings):
    updater = PickyUpdater(refused=UPDATE_ATTEMPTS - 1)
    assert check(settings, updater) == ("Tout est à jour.", True)
    assert len(set(updater.asked)) == UPDATE_ATTEMPTS                  # chaque fois un autre circuit
    assert all(proxy.endswith("@127.0.0.1:9050") for proxy in updater.asked)


def test_all_tor_exits_refused(settings):
    updater = PickyUpdater(refused=99)
    message, ok = check(settings, updater)
    assert not ok and len(updater.asked) == UPDATE_ATTEMPTS


def test_without_tor_a_single_attempt(settings):
    updater = PickyUpdater(refused=99)
    message, ok = check(settings, updater, tor_on=False)
    assert not ok and updater.asked == [None]
