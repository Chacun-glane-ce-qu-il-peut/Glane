# Directs : ils durent sans fin et ne se reprennent pas. L'enregistrement s'arrête donc quand on
# veut, et ce qui est enregistré est toujours gardé, même coupé, mal converti, ou si Glane plante.
import json
import os
import shutil
import subprocess
import time

import pytest
from yt_dlp.extractor.generic import GenericIE
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.utils import Popen, PostProcessingError

from app import downloader as downloader_module
from app import ydl as ytdlp
from app.downloader import TEMP_DIR_NAME, Downloader
from app.queue_manager import ACTIVE, DONE, ERROR, PAUSED, DownloadItem, DownloadQueue
from tests.media_server import LiveServer, build_live_segment
from tests.test_downloader import audio, probe, video
from tests.test_queue import wait_for

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg introuvable")


@pytest.fixture(scope="module")
def segment(tmp_path_factory):
    return build_live_segment(str(tmp_path_factory.mktemp("live")))


@pytest.fixture
def live(segment):
    with LiveServer(segment) as server:
        yield server


@pytest.fixture
def programs(monkeypatch):
    """Les ffmpeg lancés par yt-dlp pendant le test."""
    started = []
    add = ytdlp.Programs.add
    monkeypatch.setattr(ytdlp.Programs, "add", lambda self, process: (started.append(process), add(self, process)))
    return started


@pytest.fixture
def record(settings, tmp_path):
    """Lance l'enregistrement d'un direct et attend qu'il avance."""
    queue = DownloadQueue(Downloader(settings), lambda item: None, store_path=str(tmp_path / "queue.json"))

    def start(url, spec):
        item = DownloadItem(url, "direct", spec, str(tmp_path / "videos"))
        queue.add(item)
        assert wait_for(lambda: item.live and item.downloaded > 0, timeout=15), item.error
        return queue, item

    yield start
    for item in queue.snapshot():  # rien ne doit continuer après le test
        queue.remove(item.id)
    assert wait_for(lambda: not queue.snapshot())


def length(path):
    result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                            capture_output=True, text=True, check=True)
    return float(result.stdout)


@pytest.mark.parametrize("spec, container, codecs", [
    (video("mkv"), "matroska", ["h264", "aac"]),
    (video("mp4"), "mp4", ["h264", "aac"]),
    (audio("mp3"), "mp3", ["mp3"]),
])
def test_stopping_a_live_keeps_the_recording(record, live, spec, container, codecs):
    queue, item = record(live.url(), spec)
    size = item.downloaded
    assert item.phase == "download" and item.progress is None
    assert wait_for(lambda: item.downloaded > size)          # la taille affichée avance
    queue.pause(item.id)
    assert item.request == "finish"
    assert wait_for(lambda: item.state != ACTIVE, timeout=15)
    assert item.state == DONE and not item.live, item.error
    file_format, found = probe(item.filepath)
    assert container in file_format["format_name"] and found == codecs
    assert length(item.filepath) >= 1
    assert os.listdir(item.dest_dir) == [os.path.basename(item.filepath)]   # aucun fichier partiel oublié


def test_removing_a_live_stops_it_at_once(record, live, programs):
    queue, item = record(live.url(), video("mkv"))
    started = time.monotonic()
    queue.remove(item.id)
    assert wait_for(lambda: not queue.snapshot(), timeout=3)
    assert time.monotonic() - started < 3
    assert programs and all(process.poll() is not None for process in programs)   # ffmpeg ne continue pas
    queue.shutdown()                                         # attend la suppression des fichiers
    assert os.listdir(item.dest_dir) == []


def test_live_can_be_removed_while_it_is_being_finished(record, live):
    queue, item = record(live.url(), video("mkv"))
    live.frozen = True                                       # ffmpeg attend le réseau, donc ne finit pas aussitôt
    queue.pause(item.id)
    queue.remove(item.id)
    assert wait_for(lambda: not queue.snapshot(), timeout=3)
    queue.shutdown()
    assert os.listdir(item.dest_dir) == []


def test_live_stopped_before_anything_was_recorded(record, live, monkeypatch):
    monkeypatch.setattr(downloader_module, "worth_keeping", lambda size, stopped: False)
    queue, item = record(live.url(), video("mkv"))
    queue.pause(item.id)
    assert wait_for(lambda: item.state != ACTIVE, timeout=10)
    assert item.state in (PAUSED, DONE) and not item.error   # rien d'illisible : ni erreur, ni fichier vide


def test_frozen_live_is_still_kept(record, live, monkeypatch):
    monkeypatch.setattr(downloader_module, "FINISH_SECONDS", 1)
    queue, item = record(live.url(), video("mkv"))
    live.frozen = True
    queue.pause(item.id)
    assert wait_for(lambda: item.state != ACTIVE, timeout=10)
    assert item.state == DONE, item.error
    assert length(item.filepath) > 0


def test_closing_finishes_the_recording(record, live, programs):
    queue, item = record(live.url(), audio("mp3"))
    queue.shutdown()
    assert item.state == DONE, item.error
    assert probe(item.filepath)[1] == ["mp3"]
    assert all(process.poll() is not None for process in programs)
    with open(queue.store_path, encoding="utf-8") as f:
        assert json.load(f)[0]["state"] == DONE


class EndlessConversion(PostProcessor):
    """Une conversion trop longue pour attendre sa fin à la fermeture."""

    def run(self, info):
        with Popen(["ffmpeg", "-loglevel", "quiet", "-re", "-f", "lavfi", "-i", "testsrc", "-f", "null", "-"]) as process:
            process.wait()
        raise PostProcessingError("conversion interrompue")


def test_closing_without_time_to_convert_keeps_the_raw_recording(record, live, programs, monkeypatch):
    monkeypatch.setattr(Downloader, "_postprocessors", lambda self, ydl, *args: [EndlessConversion(ydl)])
    queue, item = record(live.url(), audio("mp3"))
    started = time.monotonic()
    queue.shutdown(timeout=3, live_timeout=2)
    assert time.monotonic() - started < 6
    assert item.state == DONE, item.error
    assert probe(item.filepath)[1] == ["h264", "aac"]        # la vidéo enregistrée, à défaut du MP3 demandé
    assert all(process.poll() is not None for process in programs)


def test_live_cut_off_is_kept_and_can_go_on(record, live, programs, monkeypatch):
    monkeypatch.setattr(downloader_module, "MIN_RECORDING", 1000)
    queue, item = record(live.url(), video("mkv"))
    programs[-1].kill()                                      # coupure en plein enregistrement
    assert wait_for(lambda: item.state != ACTIVE, timeout=10)
    name, = os.listdir(item.dest_dir)
    assert item.state == ERROR and "coupé" in item.error and name in item.error
    assert probe(os.path.join(item.dest_dir, name))[1] == ["h264", "aac"]

    queue.resume(item.id)                                    # « Réessayer » : la suite, dans un autre fichier
    assert wait_for(lambda: item.live and item.downloaded > 0, timeout=15), item.error
    queue.pause(item.id)
    assert wait_for(lambda: item.state == DONE, timeout=15), item.error
    assert len(os.listdir(item.dest_dir)) == 2


def test_nothing_is_kept_when_the_live_never_started(record, live, programs):
    queue, item = record(live.url(), video("mkv"))           # moins de MIN_RECORDING : rien d'intéressant
    programs[-1].kill()
    assert wait_for(lambda: item.state != ACTIVE, timeout=10)
    assert item.state == ERROR and "ffmpeg exited" in item.error
    assert os.listdir(item.dest_dir) == [TEMP_DIR_NAME]


class FailingConversion(PostProcessor):
    def run(self, info):
        raise PostProcessingError("encodeur introuvable")


def test_failed_conversion_keeps_the_raw_recording(record, live, monkeypatch):
    monkeypatch.setattr(downloader_module, "MIN_RECORDING", 1000)
    monkeypatch.setattr(Downloader, "_postprocessors", lambda self, ydl, *args: [FailingConversion(ydl)])
    queue, item = record(live.url(), video("mp4"))
    queue.pause(item.id)
    assert wait_for(lambda: item.state != ACTIVE, timeout=10)
    name, = os.listdir(item.dest_dir)
    assert item.state == ERROR and "encodeur introuvable" in item.error and name in item.error
    assert probe(os.path.join(item.dest_dir, name))[1] == ["h264", "aac"]


def test_live_downloaded_without_ffmpeg(record, live, monkeypatch):
    """Certains directs (FLV, radios) sont un seul flux sans fin, que yt-dlp télécharge lui-même."""
    page = {"id": "radio", "title": "Radio", "is_live": True,
            "formats": [{"format_id": "http", "url": live.url("stream.ts"), "ext": "ts", "protocol": "http"}]}
    monkeypatch.setattr(GenericIE, "_real_extract", lambda self, url: dict(page))
    queue, item = record("http://127.0.0.1/radio", video("mkv"))
    size = item.downloaded
    assert wait_for(lambda: item.downloaded > size)
    queue.pause(item.id)
    assert wait_for(lambda: item.state != ACTIVE, timeout=10)
    assert item.state == DONE, item.error
    assert probe(item.filepath)[1] == ["h264", "aac"]
    assert os.listdir(item.dest_dir) == [os.path.basename(item.filepath)]


def crashed_queue(tmp_path, content, live=True):
    """La file telle que Glane la retrouve après un arrêt brutal pendant un téléchargement."""
    item = DownloadItem("http://x/live", "direct", video("mp4"), str(tmp_path / "videos"))
    item.state, item.live = ACTIVE, live
    folder = tmp_path / "videos" / TEMP_DIR_NAME / item.id
    folder.mkdir(parents=True)
    (folder / "Direct du soir.mp4.part").write_bytes(content)
    (folder / "Direct du soir.jpg").write_bytes(b"x" * 5000)
    (tmp_path / "queue.json").write_text(json.dumps([item.to_dict()]), encoding="utf-8")
    return DownloadQueue(None, None, store_path=str(tmp_path / "queue.json")).snapshot()[0]


def test_recording_is_found_again_after_a_crash(tmp_path, segment, monkeypatch):
    monkeypatch.setattr(downloader_module, "MIN_RECORDING", 1000)
    with open(segment, "rb") as f:
        item = crashed_queue(tmp_path, f.read())
    assert item.state == DONE and not item.live and not item.interrupted
    assert os.path.basename(item.filepath) == "Direct du soir.ts"       # le vrai format du fichier
    assert os.listdir(item.dest_dir) == ["Direct du soir.ts"]


@pytest.mark.parametrize("content, live", [(b"x" * 500, True), (b"x" * 5000, False)])
def test_other_downloads_are_only_paused_after_a_crash(tmp_path, monkeypatch, content, live):
    monkeypatch.setattr(downloader_module, "MIN_RECORDING", 1000)
    item = crashed_queue(tmp_path, content, live)
    assert item.state == PAUSED and item.interrupted and not item.live
    assert os.listdir(item.dest_dir) == [TEMP_DIR_NAME]                # la reprise retrouvera ses fichiers
