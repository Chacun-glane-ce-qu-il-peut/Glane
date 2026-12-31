# yt-dlp adapté à Glane : rien ne contourne Tor ou le proxy, et les programmes qu'il lance
# (ffmpeg...) s'arrêtent quand on le demande.
import copy
import http.server
import os
import socket
import subprocess
import sys
import threading
import time

import pytest
from yt_dlp.extractor.generic import GenericIE
from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor
from yt_dlp.utils import DownloadCancelled, Popen, PostProcessingError

from app import net, presets
from app import ydl as ytdlp
from app.downloader import Downloader, DownloadFailed, failure
from app.formatter import Formatter
from app.queue_manager import DownloadItem
from tests.test_ffmpeg_proxy import HOST, serve, socks_proxy
from tests.test_formatter import fmt

DEAD_PROXY = "socks5h://glane:x@127.0.0.1:9"  # aucun proxy n'écoute là : tout ce qui réussit est passé à côté


def test_future_ytdlp_built_differently_is_still_used():
    """Ces réparations de yt-dlp ne protègent pas l'adresse IP : elles ne doivent pas bloquer ses mises à jour."""
    code = ("from yt_dlp.downloader.fragment import FragmentFD; read = FragmentFD._read_fragment\n"
            "del FragmentFD._prepare_frag_download\n"
            "from app import downloader; print(FragmentFD._read_fragment is not read)")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assert result.stdout.strip() == "True"  # les autres sont faites quand même
    assert "sans _fix_open_files" in result.stderr


# ---------------------------------------------------- adresses qui ignorent le proxy
@pytest.mark.parametrize("url, bypasses", [
    ("https://example.org/v.mp4", False), ("HTTP://example.org", False), ("//example.org/v", False),
    ("httpss://example.org", False), ("wss://example.org/live", False), ("example.org/video", False),
    ("ytsearch:chat", False), ("data:application/x-mpegurl,abc", False), ("", False), (None, False),
    ("ftp://example.org/v.mp4", True), ("FTP://example.org", True), ("  ftps://example.org", True),
    ("rtmp://example.org/live", True), ("rtsp://example.org", True), ("mms://example.org", True),
])
def test_only_web_addresses_go_through_the_proxy(url, bypasses):
    assert net.bypasses_proxy(url) is bypasses


@pytest.fixture
def trap():
    """Un « site » qui note chaque connexion directe (celles qui révèlent l'adresse IP)."""
    listener = socket.create_server(("127.0.0.1", 0))
    visits = []

    def accept():
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            visits.append(1)
            client.close()

    threading.Thread(target=accept, daemon=True).start()
    yield f"127.0.0.1:{listener.getsockname()[1]}", visits
    listener.close()


def test_ftp_link_never_goes_direct(settings, tmp_path, trap):
    address, visits = trap
    url = f"ftp://{address}/video.mp4"
    downloader = Downloader(settings)
    item = DownloadItem(url, "x", presets.make_spec("video", "mp4"), str(tmp_path / "videos"))
    for attempt in (lambda: downloader.get_infos(url, DEAD_PROXY),
                    lambda: downloader.download(item, DEAD_PROXY, threading.Event(), lambda **fields: None)):
        with pytest.raises(DownloadFailed, match="ne pas révéler ton adresse IP") as error:
            attempt()
        assert error.value.kind == "local"                  # inutile d'essayer 12 circuits Tor
    assert downloader.get_image(url, DEAD_PROXY) is None    # miniature
    with pytest.raises(net.NetError):
        net.http_download(url, str(tmp_path / "file"), proxy=DEAD_PROXY)
    with pytest.raises(Exception, match="FTP"):             # et partout ailleurs dans yt-dlp
        ytdlp.Ydl({"quiet": True, "proxy": DEAD_PROXY}).urlopen(url)
    assert visits == []


def test_page_with_an_ftp_video_never_goes_direct(settings, trap):
    address, visits = trap
    body = f'<html><title>Page</title><body><video src="ftp://{address}/video.mp4"></video></body></html>'.encode()

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    origin = serve(Page)
    tor = socks_proxy(origin.server_address)
    try:
        with pytest.raises(DownloadFailed, match="ne pas révéler ton adresse IP"):
            Downloader(settings).get_infos(f"http://{HOST}/page", f"socks5h://glane:x@127.0.0.1:{tor.getsockname()[1]}")
    finally:
        tor.close()
        origin.shutdown()
    assert visits == []


def fake_page(monkeypatch, *formats):
    """Fait croire à yt-dlp que la page contient une vidéo avec ces formats."""
    page = {"id": "x", "title": "Titre", "formats": list(formats)}
    monkeypatch.setattr(GenericIE, "_real_extract", lambda self, url: {**page, "formats": [dict(f) for f in formats]})


def test_other_formats_of_the_video_are_still_offered(settings, monkeypatch):
    fake_page(monkeypatch,
              {"format_id": "rtmp", "url": "rtmp://x/live", "ext": "flv", "protocol": "rtmp", "height": 1080},
              {"format_id": "web", "url": "http://x/v.mp4", "ext": "mp4", "height": 720})
    downloader = Downloader(settings)
    formats = lambda proxy: [f["format_id"] for f in downloader.get_infos("http://127.0.0.1/page", proxy)["formats"]]
    assert formats(DEAD_PROXY) == ["web"]
    assert sorted(formats(None)) == ["rtmp", "web"]         # connexion directe : aucun problème


def test_live_that_would_close_glane_is_refused(settings, tmp_path, monkeypatch):
    """
    À la fin d'un direct « websocket_frag » (TwitCasting), yt-dlp envoie un signal d'arrêt à son
    propre processus, donc à Glane : l'appli se fermait d'un coup.
    """
    fake_page(monkeypatch, {"format_id": "ws", "url": "wss://x/live", "ext": "mp4", "protocol": "websocket_frag"})
    downloader = Downloader(settings)
    item = DownloadItem("http://127.0.0.1/live", "x", presets.make_spec("video", "mp4"), str(tmp_path / "videos"))
    with pytest.raises(DownloadFailed, match="ne sait pas enregistrer"):
        downloader.get_infos(item.url)
    with pytest.raises(DownloadFailed, match="ne sait pas enregistrer"):
        downloader.download(item, None, threading.Event(), lambda **fields: None)


def test_sizes_are_computed_without_any_connection(settings, trap):
    """
    Après une recherche, l'estimation des tailles faisait télécharger à yt-dlp un bout des
    formats dont il doute (TikTok, vidéos YouTube récentes), en direct même avec Tor.
    """
    address, visits = trap
    infos = {"id": "x", "title": "t", "extractor": "tiktok", "extractor_key": "TikTok", "webpage_url": "http://x",
             "duration": 10, "formats": [
                 {**fmt(str(height), "mp4", height * 16 // 9, height, "avc1", "mp4a.40.2", height, size=height * 1000),
                  "url": f"http://{address}/{height}", "__needs_testing": True} for height in (360, 720, 1080)]}
    infos["formats"][2]["__working"] = False                # essayé pendant la recherche : il ne marche pas
    downloader, formatter = Downloader(settings), Formatter()
    tree = formatter.formate_formats(formatter.filter_infos(infos), lambda spec: downloader.simulate(infos, spec))
    mp4 = tree.children[0].children[0]
    assert [(leaf.label, leaf.filesize) for leaf in mp4.children] == [("720p", 720_000), ("360p", 360_000)]
    assert visits == []


# ------------------------------------------------------------------ textes abîmés
HALF_EMOJI = "\ud83d"  # ce qui reste d'un emoji quand un site coupe un titre en plein milieu


def test_half_emojis_are_removed():
    texts = {"abc": "abc", "été 😀": "été 😀", "Chat" + HALF_EMOJI: "Chat", HALF_EMOJI + "日本": "日本",
             HALF_EMOJI: "", "a" + HALF_EMOJI + "\ude00": "a😀"}      # les deux moitiés réunies : un vrai emoji
    assert {text: ytdlp.without_half_emojis(text) for text in texts} == texts
    info = {"title": "a" + HALF_EMOJI, "chapters": [{"title": HALF_EMOJI + "b", "start_time": 0}], "formats": None}
    ytdlp.without_half_emojis(info)
    assert info == {"title": "a", "chapters": [{"title": "b", "start_time": 0}], "formats": None}


def test_download_with_half_emojis_everywhere(settings, server, tmp_path, monkeypatch):
    """Ni le nom du fichier, ni les métadonnées données à ffmpeg ne peuvent contenir un caractère incomplet."""
    page = {"id": "x", "title": "Chat" + HALF_EMOJI, "description": "Un chat " + HALF_EMOJI, "uploader": HALF_EMOJI,
            "artists": ["Moi" + HALF_EMOJI], "chapters": [{"start_time": 0, "end_time": 5, "title": "Un" + HALF_EMOJI}],
            "formats": [{"format_id": "a", "url": server.url("clip.mp4"), "ext": "mp4",
                         "vcodec": "h264", "acodec": "aac"}]}
    monkeypatch.setattr(GenericIE, "_real_extract", lambda self, url: copy.deepcopy(page))
    item = DownloadItem("http://127.0.0.1/page", "x", presets.make_spec("video", "mp4"), str(tmp_path / "videos"))
    path = Downloader(settings).download(item, None, threading.Event(), lambda **fields: None)
    assert os.listdir(item.dest_dir) == ["Chat.mp4"] == [os.path.basename(path)]


@pytest.mark.parametrize("container", [list, iter])
def test_playlist_titles_with_half_emojis(settings, monkeypatch, container):
    monkeypatch.setattr(GenericIE, "_real_extract", lambda self, url: {
        "_type": "playlist", "id": "p", "title": "Liste" + HALF_EMOJI,
        "entries": container([{"_type": "url", "url": f"http://127.0.0.1/{n}", "title": f"Vidéo {n} {HALF_EMOJI}"}
                              for n in range(2)])})
    infos = Formatter().filter_infos(Downloader(settings).get_infos("http://127.0.0.1/p", playlist=True), True)
    assert infos["title"] == "Liste"
    assert [entry["title"] for entry in infos["entries"]] == ["Vidéo 0 ", "Vidéo 1 "]


# --------------------------------------------------------- programmes lancés par yt-dlp
def python(code, *args):
    return Popen([sys.executable, "-c", code, *args])


SLEEP = "import time; time.sleep(30)"


def test_programs_that_ignore_the_proxy_look_missing():
    for path in ("phantomjs", "C:/outils/PhantomJS.exe", "/usr/bin/rtmpdump"):
        with pytest.raises(FileNotFoundError):              # comme s'il n'était pas installé
            ytdlp.Programs(proxied=True).check([path, "-v"])
        ytdlp.Programs(proxied=False).check([path, "-v"])
    ytdlp.Programs(proxied=True).check(["ffmpeg", "-version"])


def test_ffmpeg_is_stopped_with_the_download():
    with ytdlp.supervised(None) as programs:
        working, question = python(SLEEP, "-i", "video.mp4"), python(SLEEP, "-bsfs")
        started = time.monotonic()
        programs.stop()
        assert working.wait() != 0 and time.monotonic() - started < 5
        # une question (« quelle version ? ») n'est pas coupée : yt-dlp croirait ffmpeg absent
        assert question.poll() is None
        question.kill()
        question.wait()
        with pytest.raises(DownloadCancelled):              # et plus rien ne démarre
            python(SLEEP)
    python("pass").wait()                                   # hors du téléchargement, tout est normal


def test_pausing_never_makes_ffmpeg_look_missing(monkeypatch):
    """yt-dlp retient pour toute la session si ffmpeg est installé : une pause ne doit pas fausser la réponse."""
    monkeypatch.setattr(FFmpegPostProcessor, "_version_cache", {None: None})
    with ytdlp.supervised(None) as programs:
        programs.stop()
        with pytest.raises(DownloadCancelled):
            FFmpegPostProcessor().available
    assert set(FFmpegPostProcessor._version_cache) == {None}


def test_other_threads_are_not_affected():
    with ytdlp.supervised(DEAD_PROXY) as programs:
        programs.stop()
        codes = []
        thread = threading.Thread(target=lambda: codes.append(python("pass").wait()))
        thread.start()
        thread.join(10)
        assert codes == [0]


@pytest.mark.parametrize("code, kind", [(228, "disk_full"), (1, "local")])
def test_full_disk_is_recognised_from_ffmpeg(code, kind):
    with ytdlp.supervised(None):
        python(f"import sys; sys.exit({code})", "-i", "video.mp4").wait()
        assert failure(PostProcessingError("Postprocessing: Conversion failed!")).kind == kind
    assert failure(PostProcessingError("Postprocessing: Conversion failed!")).kind == "local"
