# Tests de la connexion anonyme : Tor ou le proxy de l'utilisateur
import pytest

from app import net
from app.downloader import DownloadFailed
from app.network import PROXY, TOR, Network, NetworkError, describe_proxy, normalize_proxy
from app.queue_manager import DownloadItem


class FakeTor:
    """Imite TorProxy sans lancer de processus."""

    def __init__(self):
        self.running = False
        self.port = 9050
        self.count = 0
        self.bridges = None  # options des ponts reçues au dernier démarrage

    @property
    def proxy_url(self):
        return "socks5h://127.0.0.1:9050" if self.running else None

    @property
    def http_tunnel_url(self):
        return "http://127.0.0.1:9080" if self.running else None

    def start(self, on_progress=None, bridges=None, cancelled=None):
        self.running = True
        self.bridges = bridges

    def stop(self):
        self.running = False

    def new_circuit_url(self):
        self.count += 1
        return f"socks5h://c{self.count}:x@127.0.0.1:9050" if self.running else None

    def test_tor_connexion(self, proxy=None):
        return "185.0.0.1"


@pytest.mark.parametrize("text, expected", [
    ("serveur.example:1080", "socks5h://serveur.example:1080"),
    ("  10.0.0.1:1080  ", "socks5h://10.0.0.1:1080"),
    ("socks5://moi:secret@serveur.example:1080", "socks5h://moi:secret@serveur.example:1080"),
    ("SOCKS5H://serveur.example:1080/", "socks5h://serveur.example:1080"),
    ("socks4://serveur.example:1080", "socks4a://serveur.example:1080"),
    ("http://proxy.example:8080", "http://proxy.example:8080"),
    ("https://moi:p%40ss@proxy.example:443", "https://moi:p%40ss@proxy.example:443"),
    ("[2001:db8::1]:1080", "socks5h://[2001:db8::1]:1080"),
    # caractères spéciaux dans l'identifiant ou le mot de passe : codés, sinon ils couperaient l'adresse
    ("socks5://moi:p[a]ss@serveur.example:1080", "socks5h://moi:p%5Ba%5Dss@serveur.example:1080"),
    ("moi:a#b/c?d+e@serveur.example:1080", "socks5h://moi:a%23b%2Fc%3Fd%2Be@serveur.example:1080"),
    ("http://moi:un@deux:trois@proxy.example:80", "http://moi:un%40deux%3Atrois@proxy.example:80"),
])
def test_normalize_proxy(text, expected):
    assert normalize_proxy(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "serveur.example", "ftp://serveur.example:21",
                                  "socks5://serveur.example:99999", "http://proxy.example:8080/chemin",
                                  "socks5://serveur.example:abc", "http://ser veur.example:80", "://serveur:80",
                                  # crochets mal placés (adresse IPv6)
                                  "[::1:1080", "socks5://[abc]:1080", "http://[::1", "socks5://moi:x@[::1:1080"])
def test_normalize_proxy_rejects_bad_addresses(text):
    with pytest.raises(NetworkError):
        normalize_proxy(text)


def test_describe_proxy_hides_credentials():
    assert describe_proxy("socks5h://moi:secret@serveur.example:1080") == "serveur.example:1080"
    assert describe_proxy("socks5h://[2001:db8::1]:1080") == "[2001:db8::1]:1080"


def test_tor_is_the_default_mode(settings):
    network = Network(settings, FakeTor())
    assert network.mode == TOR and network.active is None
    assert network.search_routes()[0] is None  # pas connecté : connexion directe
    assert network.connect() == "185.0.0.1"
    via, routes = network.search_routes()
    assert via == TOR and len(routes) == 12
    assert len({route() for route in routes[:3]}) == 3  # un circuit différent par essai


def test_proxy_mode(settings, monkeypatch):
    seen = []
    monkeypatch.setattr(net, "exit_ip", lambda proxy=None, timeout=20: seen.append(proxy) or "203.0.113.7")
    settings.set("anon_mode", PROXY)
    network = Network(settings, FakeTor())
    with pytest.raises(NetworkError):
        network.connect()  # aucune adresse saisie
    settings.set("custom_proxy", "socks5://moi:secret@serveur.example:1080")
    assert network.connect() == "203.0.113.7"
    assert seen == ["socks5h://moi:secret@serveur.example:1080"]  # vérifié avant d'être activé
    assert network.active == PROXY and network.current() == "socks5h://moi:secret@serveur.example:1080"
    via, routes = network.search_routes()
    assert via == PROXY and [route() for route in routes] == [network.proxy_url]  # un seul essai

    item = DownloadItem("http://x/1", "video", {"label": "MP4"}, "/tmp", via=PROXY)
    assert network.proxy_for(item) == network.proxy_url
    assert network.proxy_for_thumbnail(PROXY) == network.proxy_url
    network.disconnect()
    with pytest.raises(DownloadFailed):
        network.proxy_for(item)  # jamais de retour en connexion directe
    assert network.proxy_for_thumbnail(PROXY) is False
    assert network.proxy_for_thumbnail(None) is None


def test_unreachable_proxy_is_not_activated(settings, monkeypatch):
    def fail(proxy=None, timeout=20):
        raise net.NetError("Connection refused")

    monkeypatch.setattr(net, "exit_ip", fail)
    settings.set("anon_mode", PROXY)
    settings.set("custom_proxy", "127.0.0.1:1")
    network = Network(settings, FakeTor())
    with pytest.raises(NetworkError, match="Connection refused"):
        network.connect()
    assert network.active is None and network.current() is None


def test_tor_item_fails_when_only_the_proxy_is_connected(settings, monkeypatch):
    monkeypatch.setattr(net, "exit_ip", lambda proxy=None, timeout=20: "203.0.113.7")
    settings.set("anon_mode", PROXY)
    settings.set("custom_proxy", "serveur.example:1080")
    network = Network(settings, FakeTor())
    network.connect()
    tor_item = DownloadItem("http://x/1", "video", {"label": "MP4"}, "/tmp", via=TOR)
    with pytest.raises(DownloadFailed):
        network.proxy_for(tor_item)  # pas de bascule silencieuse de Tor vers le proxy


def test_real_proxy_round_trip(server, settings):
    """Le proxy de l'utilisateur est réellement utilisé pour la recherche (mini proxy SOCKS5 local)."""
    from app.downloader import Downloader
    from tests.test_tor import socks5_server

    seen = []
    listener = socks5_server(seen)
    try:
        settings.set("custom_proxy", f"socks5://m+o#i:secret@127.0.0.1:{listener.getsockname()[1]}")
        url = normalize_proxy(settings.get("custom_proxy"))
        infos = Downloader(settings).get_infos(server.url("clip.mp4").replace("127.0.0.1", "localhost"), url)
        assert infos["title"] == "clip"
        assert seen and set(seen) == {"m+o#i"}  # l'identifiant arrive tel quel, caractères spéciaux compris
    finally:
        listener.close()
