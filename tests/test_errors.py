# Lien faux ou sortie Tor refusée : nature des erreurs de yt-dlp
import http.server
import threading

import pytest

from app.downloader import DownloadFailed, Downloader, classify_error, explain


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
    ("[youtube] dQw4w9WgXcQ: Video unavailable. This content isn’t available.", "youtube_unavailable"),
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
])
def test_classify_error(message, kind):
    assert classify_error(message)[0] == kind


def test_youtube_video_id_is_kept():
    assert classify_error("[youtube] dQw4w9WgXcQ: Video unavailable")[1] == "dQw4w9WgXcQ"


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


def test_text_that_is_not_a_link(settings):
    with pytest.raises(DownloadFailed) as error:
        Downloader(settings).get_infos("abc")
    assert error.value.kind == "bad_link"
