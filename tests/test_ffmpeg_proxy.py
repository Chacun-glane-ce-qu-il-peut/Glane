# Fuite d'adresse IP par ffmpeg (corrigée en 1.4.2) : quand yt-dlp confie un téléchargement
# à ffmpeg (directs, certains flux HLS), ffmpeg ignorait le proxy SOCKS (Tor) et allait
# chercher la vidéo en direct. Ici, le site « media.invalid » n'existe pas sur Internet :
# seuls nos faux proxys (un SOCKS comme Tor, un HTTP comme son tunnel) savent le joindre.
# Un téléchargement qui réussit est donc forcément passé par eux, jamais en direct.
import http.server
import os
import re
import socket
import threading

import pytest

from app import presets
from app.downloader import FFMPEG_DEAD_END_PROXY, Downloader, DownloadFailed, ffmpeg_proxy
from app.network import Network
from app.queue_manager import DownloadItem
from tests.test_network import FakeTor

HOST = "media.invalid"


def serve(handler):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def file_handler(folder, seen, prefix=""):
    """Sert les fichiers de `folder`, avec les requêtes Range (ffmpeg en a besoin pour un MP4)."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            name = self.path.split(HOST, 1)[-1] if prefix else self.path
            seen.append(name)
            path = os.path.join(folder, os.path.basename(name.split("?")[0]))
            if not os.path.isfile(path):
                self.send_error(404)
                return
            size = os.path.getsize(path)
            start, end = 0, size - 1
            match = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            if match:
                start, end = int(match.group(1)), int(match.group(2) or size - 1)
            self.send_response(206 if match else 200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if match:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with open(path, "rb") as f:
                f.seek(start)
                try:
                    self.wfile.write(f.read(end - start + 1))
                except (BrokenPipeError, ConnectionResetError):
                    pass  # ffmpeg ferme parfois la connexion avant la fin (il a ce qu'il veut)

        do_HEAD = do_GET

        def log_message(self, *args):
            pass

    return Handler


def socks_proxy(target):
    """Mini proxy SOCKS5 (comme Tor) : seul chemin vers media.invalid pour yt-dlp."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()

    def pipe(source, sink):
        try:
            while data := source.recv(65536):
                sink.sendall(data)
        except OSError:
            pass
        finally:
            sink.close()

    def handle(client):
        client.recv(64)
        client.sendall(b"\x05\x02")                        # identifiant / mot de passe
        auth = client.recv(600)
        client.sendall(b"\x01\x00")
        request = client.recv(600)
        host = request[5:5 + request[4]].decode()
        if host != HOST:
            client.sendall(b"\x05\x04\x00\x01" + bytes(6))   # hôte injoignable
            client.close()
            return
        remote = socket.create_connection(target)
        client.sendall(b"\x05\x00\x00\x01" + bytes(6))
        threading.Thread(target=pipe, args=(client, remote), daemon=True).start()
        threading.Thread(target=pipe, args=(remote, client), daemon=True).start()

    def accept():
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=handle, args=(client,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    return listener


@pytest.fixture
def site(media):
    """(proxy SOCKS pour yt-dlp, proxy HTTP pour ffmpeg, requêtes vues par le proxy HTTP)."""
    origin = serve(file_handler(media, []))
    socks = socks_proxy(origin.server_address)
    through_http_proxy = []
    http_proxy = serve(file_handler(media, through_http_proxy, prefix=True))
    yield (f"socks5h://glane:x@127.0.0.1:{socks.getsockname()[1]}",
           f"http://127.0.0.1:{http_proxy.server_address[1]}", through_http_proxy)
    socks.close()
    origin.shutdown()
    http_proxy.shutdown()


def download_with_ffmpeg(settings, tmp_path, monkeypatch, socks, ffmpeg_proxy_for):
    """Téléchargement de media.invalid via le proxy SOCKS, en forçant yt-dlp à le confier à ffmpeg."""
    downloader = Downloader(settings, ffmpeg_proxy_for=ffmpeg_proxy_for)
    base_opts = downloader.base_opts
    monkeypatch.setattr(downloader, "base_opts",
                        lambda proxy=None: {**base_opts(proxy), "external_downloader": {"default": "ffmpeg"}})
    item = DownloadItem(f"http://{HOST}/clip.mp4", "x", presets.make_spec("video", "mp4"), str(tmp_path / "videos"))
    return downloader.download(item, socks, threading.Event(), lambda **fields: None)


def test_ffmpeg_goes_through_the_http_proxy(settings, tmp_path, monkeypatch, site):
    socks, http_proxy, through_http_proxy = site
    path = download_with_ffmpeg(settings, tmp_path, monkeypatch, socks, lambda proxy: http_proxy)
    assert os.path.getsize(path) > 0
    assert any(request.endswith("/clip.mp4") for request in through_http_proxy)  # ffmpeg est passé par le proxy


def test_ffmpeg_fails_instead_of_going_direct(settings, tmp_path, monkeypatch, site):
    # proxy SOCKS sans équivalent HTTP : impasse, le téléchargement échoue (pas de connexion directe)
    socks, http_proxy, through_http_proxy = site
    with pytest.raises(DownloadFailed) as error:
        download_with_ffmpeg(settings, tmp_path, monkeypatch, socks, lambda proxy: FFMPEG_DEAD_END_PROXY)
    assert through_http_proxy == []
    assert "SOCKS" in str(error.value)  # message clair, pas « ffmpeg exited with code 1 »


@pytest.mark.parametrize("proxy, tunnel, expected", [
    (None, None, None),                                                          # connexion directe demandée
    ("socks5h://c1:x@127.0.0.1:9050", "http://127.0.0.1:9080", "http://127.0.0.1:9080"),  # Tor : son tunnel
    ("http://user:mdp@proxy.example:3128", None, "http://user:mdp@proxy.example:3128"),     # proxy HTTP : lui-même
    ("socks5://user:mdp@proxy.example:1080", None, FFMPEG_DEAD_END_PROXY),       # SOCKS perso : impasse
    ("https://proxy.example:443", None, FFMPEG_DEAD_END_PROXY),                  # ffmpeg n'accepte que http://
])
def test_ffmpeg_proxy_choice(proxy, tunnel, expected):
    assert ffmpeg_proxy(proxy, tunnel) == expected


def test_network_gives_ffmpeg_the_tor_tunnel(settings):
    tor = FakeTor()
    network = Network(settings, tor)
    network.connect()
    assert network.ffmpeg_proxy(tor.new_circuit_url()) == "http://127.0.0.1:9080"
    assert network.ffmpeg_proxy("socks5h://autre:x@10.0.0.1:1080") == FFMPEG_DEAD_END_PROXY
    network.disconnect()
    assert network.ffmpeg_proxy("socks5h://c1:x@127.0.0.1:9050") == FFMPEG_DEAD_END_PROXY  # Tor arrêté : impasse


def test_without_the_fix_ffmpeg_tried_to_go_direct(settings, tmp_path, monkeypatch, site):
    # ancien comportement (jusqu'à 1.4.1) : sans -http_proxy, ffmpeg ignore le proxy SOCKS et
    # tente le direct ; ici le site n'existe pas en direct, donc il échoue, mais sur Internet
    # il l'aurait trouvé : c'était la fuite d'adresse IP
    socks, http_proxy, through_http_proxy = site
    downloader_opts = Downloader.base_opts
    monkeypatch.setattr(Downloader, "base_opts", lambda self, proxy=None: {
        key: value for key, value in downloader_opts(self, proxy).items() if key != "external_downloader_args"})
    with pytest.raises(DownloadFailed):
        download_with_ffmpeg(settings, tmp_path, monkeypatch, socks, lambda proxy: http_proxy)
    assert through_http_proxy == []   # ffmpeg n'est pas passé par le proxy
