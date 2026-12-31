# Lien faux ou sortie Tor refusée : nature des erreurs de yt-dlp
import http.server
import socket
import threading

import pytest
from yt_dlp.networking.exceptions import TransportError

from app.downloader import DownloadFailed, Downloader, classify_error, explain, failure
from app.net import _Quiet
from app.ydl import Ydl


@pytest.mark.parametrize("message, kind", [
    # vrais messages de yt-dlp (après clean_error)
    ("[generic] 'abc' is not a valid URL", "bad_link"),
    ("Unsupported URL: https://example.org/contact", "unsupported"),
    ("[youtube:truncated_id] abc: Incomplete YouTube ID abc. URL https://www.youtube.com/watch?v=abc looks truncated.",
     "bad_link"),
    ("[generic] absent: Unable to download webpage: HTTP Error 404: Not Found", "not_found"),
    ("[vimeo] 123: Unable to download JSON metadata: HTTP Error 410: Gone", "not_found"),
    ("[youtube:tab] PLxxxx: The playlist does not exist.", "not_found"),
    ("[youtube] dQw4w9WgXcQ: Private video. Sign in if you've been granted access to this video", "unavailable"),
    ("[youtube] dQw4w9WgXcQ: Video unavailable. This video has been removed by the uploader", "unavailable"),
    ("[youtube] dQw4w9WgXcQ: Sign in to confirm your age. This video may be inappropriate for some users.",
     "unavailable"),
    ("[youtube] dQw4w9WgXcQ: This video has been removed for violating YouTube's Terms of Service", "unavailable"),
    ("[youtube] dQw4w9WgXcQ: Premieres in 2 hours", "unavailable"),
    ("[youtube] dQw4w9WgXcQ: This live stream recording is not available.", "unavailable"),
    ("[Piracy] This website is no longer supported since it has been determined to be primarily used for piracy. "
     "DO NOT open issues for it", "unavailable"),
    ("[dailymotion] x: This video is DRM protected", "drm"),
    ("[twitch:stream] chaine: The channel is not currently live", "offline"),
    ("[picarto] chaine: Stream is offline", "offline"),
    ("[youtube] dQw4w9WgXcQ: Video unavailable. This content isn’t available.", "youtube_unavailable"),
    ("[youtube] aaaaaaaaaaa: This video is unavailable", "youtube_unavailable"),  # relevé via Tor
    ("[generic] video: Unable to download webpage: HTTPConnection(host='exmaple.org', port=80): "
     "Failed to resolve 'exmaple.org' ([Errno -2] Name or service not known)", "unreachable"),
    ("[generic] video: Unable to download webpage: [WinError 11001] getaddrinfo failed", "unreachable"),
    # sorties Tor refusées : un autre circuit peut marcher
    ("[youtube] dQw4w9WgXcQ: Sign in to confirm you’re not a bot. Use --cookies-from-browser", None),
    ("[youtube] dQw4w9WgXcQ: Video unavailable. The uploader has not made this video available in your country",
     "youtube_unavailable"),
    ("[generic] video: Unable to download webpage: HTTP Error 403: Forbidden", None),
    ("[generic] video: Unable to download webpage: HTTP Error 429: Too Many Requests", None),
    ("unable to download video data: HTTP Error 404: Not Found", None),  # fragment pendant le téléchargement
    # réponses de Tor : elles ressemblent aux erreurs du disque, mais un autre circuit peut marcher
    ("[generic] video: Unable to download webpage: [Errno 5] Connection refused", None),
    ("[generic] video: Unable to download webpage: [Errno 2] connection not allowed by ruleset", None),
    ("[generic] video: Unable to download webpage: [WinError 10013] An attempt was made to access a socket", None),
    # pannes sur cet ordinateur : aucun circuit n'y changera rien
    ("unable to write data: [Errno 28] No space left on device", "disk_full"),
    ("Unable to download video: [Errno 28] No space left on device: 'video.mp4.part'", "disk_full"),
    ("[WinError 112] Espace insuffisant sur le disque", "disk_full"),
    ("unable to open for writing: [Errno 13] Permission denied: 'video.mp4.part'", "local"),
    ("[WinError 21] Le périphérique n’est pas prêt: 'E:\\\\'", "local"),
    ("[Errno 13] Permission denied: '/media/cle'", "local"),
    ("Postprocessing: audio conversion failed: Conversion failed!", "local"),
])
def test_classify_error(message, kind):
    assert classify_error(message)[0] == kind


def test_youtube_video_id_is_kept():
    assert classify_error("[youtube] dQw4w9WgXcQ: Video unavailable")[1] == "dQw4w9WgXcQ"
    # quelle que soit l'erreur de YouTube (via Tor : « robot », 429...)
    assert classify_error("[youtube] dQw4w9WgXcQ: Sign in to confirm you’re not a bot")[1] == "dQw4w9WgXcQ"
    assert classify_error("[generic] x: Unable to download webpage: HTTP Error 403")[1] is None


def test_explain_wrong_links_in_plain_words():
    assert "ne mène à aucune vidéo" in explain(DownloadFailed("[generic] 'x' is not a valid URL", "bad_link"))
    assert "ne mène à aucune vidéo" in explain(DownloadFailed("Unsupported URL: x", "unsupported"))
    assert "n'existe pas" in explain(DownloadFailed("HTTP Error 404", "not_found"))
    assert explain(DownloadFailed("Private video", "unavailable")) == "Vidéo inaccessible : Private video"
    assert explain(DownloadFailed("HTTP Error 403: Forbidden")) == "HTTP Error 403: Forbidden"


@pytest.fixture
def web(tmp_path):
    """Petit site local : une page sans vidéo, le reste en 404."""
    (tmp_path / "page.html").write_text("<html><body>pas de vidéo ici</body></html>")
    handler = lambda *args: http.server.SimpleHTTPRequestHandler(*args, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.RequestHandlerClass.log_message = lambda *args: None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.mark.parametrize("path, kind", [("/absent.html", "not_found"), ("/page.html", "unsupported")])
def test_real_search_errors_are_classified(settings, web, path, kind):
    with pytest.raises(DownloadFailed) as error:
        Downloader(settings).get_infos(web + path)
    assert error.value.kind == kind


def test_no_answer(settings):
    """Site qui ne répond pas, Internet coupé... : ça peut marcher un peu plus tard."""
    with socket.socket() as busy:          # port réservé, mais personne n'écoute
        busy.bind(("127.0.0.1", 0))
        with pytest.raises(DownloadFailed) as error:
            Downloader(settings).get_infos(f"http://127.0.0.1:{busy.getsockname()[1]}/video.mp4")
    assert error.value.kind == "network" and explain(error.value).startswith("Pas de réponse")


def test_address_that_ignores_the_proxy(settings):
    """Refusé par Glane lui-même : ce n'est pas une panne, réessayer n'y changerait rien."""
    with Ydl({"proxy": "socks5h://127.0.0.1:9", "quiet": True, "logger": _Quiet()}) as ydl:
        with pytest.raises(TransportError) as error:
            ydl.urlopen("ftp://192.0.2.1/video.mp4")
    assert failure(error.value).kind == "local"


def test_text_that_is_not_a_link(settings):
    with pytest.raises(DownloadFailed) as error:
        Downloader(settings).get_infos("abc")
    assert error.value.kind == "bad_link"


def test_copy_protected_site(settings):
    """yt-dlp connaît ces sites : il refuse sans même s'y connecter, et essayer 12 circuits Tor n'y changerait rien."""
    with pytest.raises(DownloadFailed) as error:
        Downloader(settings).get_infos("https://www.disneyplus.com/play/x")
    assert error.value.kind == "drm" and "DRM" in explain(error.value)


# ------------------------------------------- la vidéo YouTube existe-t-elle ?
@pytest.fixture
def youtube(monkeypatch):
    """
    Faux YouTube local qui répond comme le vrai via Tor (workflow de diagnostic,
    novembre 2026) : miniature 404 si la vidéo n'existe pas ; oEmbed 400 dans ce cas,
    403 quand il refuse la sortie Tor. `answers[(service, id)]` : code HTTP à renvoyer.
    """
    import app.downloader as downloader_module

    answers = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            service = "thumbnail" if self.path.startswith("/vi/") else "oembed"
            video_id = self.path.split("/")[2] if service == "thumbnail" else self.path.split("%3D")[-1]
            code = answers.get((service, video_id), 200)
            self.send_response(code)
            self.end_headers()
            self.wfile.write(b"{}" if code == 200 else b"")

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setattr(downloader_module, "YOUTUBE_THUMBNAIL", base + "/vi/{id}/default.jpg")
    monkeypatch.setattr(downloader_module, "YOUTUBE_OEMBED", base + "/oembed?")
    yield answers
    server.shutdown()


@pytest.mark.parametrize("thumbnail, oembed, expected", [
    (200, 403, True),    # la miniature suffit : vidéo réelle
    (404, 403, False),   # miniature absente : la vidéo n'existe pas
    (500, 400, False),   # miniature sans réponse nette : oEmbed dit « n'existe pas »
    (500, 200, True),
    (500, 403, None),    # personne ne sait : on continue d'essayer d'autres circuits
])
def test_youtube_video_exists(settings, youtube, thumbnail, oembed, expected):
    youtube[("thumbnail", "aaaaaaaaaaa")] = thumbnail
    youtube[("oembed", "aaaaaaaaaaa")] = oembed
    assert Downloader(settings).youtube_video_exists("aaaaaaaaaaa") is expected
