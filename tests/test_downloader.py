# Tests d'intégration du Downloader : vrais téléchargements depuis un serveur HTTP
# local, vraies conversions ffmpeg (ignorés si ffmpeg est absent).
import json
import os
import subprocess
import threading
import time

import pytest
from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor

from app import presets
from app.downloader import TEMP_DIR_NAME, Cancelled, Downloader, DownloadFailed, _Tracker, move_unique
from app.formatter import Formatter
from app.queue_manager import DownloadItem


def probe(path):
    """(conteneur, [codecs]) du fichier, lus avec ffprobe."""
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name:format=format_name:format_tags=title",
         "-of", "json", path], capture_output=True, text=True, encoding="utf-8", check=True)  # Windows : pas cp1252
    data = json.loads(result.stdout)
    return data["format"], [stream["codec_name"] for stream in data["streams"]]


def video(preset, height=None):
    return presets.make_spec("video", preset, height=height, quality_label=f"{height}p")


def audio(preset, abr=None):
    return presets.make_spec("audio", preset, abr=abr)


class Run:
    """Lance Downloader.download() en notant la progression ; peut interrompre à un moment donné."""

    def __init__(self, downloader, item, stop_at=None):
        self.item = item
        self.updates = []
        self.steps = []
        self.cancel = threading.Event()
        self.stop_at = stop_at  # (phase, progression minimale)
        self.path = None
        self.cancelled = False
        try:
            self.path = downloader.download(item, None, self.cancel, self.on_update)
        except Cancelled:
            self.cancelled = True

    def on_update(self, **fields):
        self.updates.append(fields)
        for key, value in fields.items():
            setattr(self.item, key, value)
        if fields.get("step") and fields["step"] not in self.steps:
            self.steps.append(fields["step"])
        if self.stop_at and fields.get("phase") == self.stop_at[0] and (fields.get("progress") or 0) >= self.stop_at[1]:
            self.cancel.set()


@pytest.fixture
def downloader(settings):
    return Downloader(settings)


@pytest.fixture
def dest(tmp_path):
    return str(tmp_path / "videos")


def temp_files(dest, item):
    folder = os.path.join(dest, TEMP_DIR_NAME, item.id)
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


def test_get_infos_and_tree(downloader, server):
    formatter = Formatter()
    raw = downloader.get_infos(server.url("manifest.mpd"))
    infos = formatter.filter_infos(raw)
    assert infos["type"] == "video" and len(infos["formats"]) == 6
    tree = formatter.formate_formats(infos, simulate=lambda spec: downloader.simulate(raw, spec))
    mp4 = next(n for n in tree.children[0].children if n.name == "mp4")
    assert [(leaf.value, leaf.reencode) for leaf in mp4.children] == [(1080, True), (720, False), (360, False)]


def test_get_infos_playlist(downloader, server):
    infos = Formatter().filter_infos(downloader.get_infos(server.url("feed.xml")))
    assert infos["type"] == "playlist" and len(infos["entries"]) == 5
    assert infos["entries"][0]["title"] == "Épisode 1 : Introduction"
    assert infos["entries"][0]["thumbnail"].endswith("/thumb.jpg")


def test_get_infos_error_is_readable(downloader, server):
    with pytest.raises(DownloadFailed) as error:
        downloader.get_infos(server.url("missing.mp4"))
    assert "404" in str(error.value) and "\x1b" not in str(error.value)
    assert not str(error.value).startswith("ERROR")


def test_mp4_h264_is_not_reencoded(downloader, server, dest):
    run = Run(downloader, DownloadItem(server.url("manifest.mpd"), "x", video("mp4", 720), dest))
    container, codecs = probe(run.path)
    assert run.path == os.path.join(dest, "manifest.mp4")
    assert "mp4" in container["format_name"] and codecs == ["h264", "aac"]
    assert "merge" in run.steps and "recode" not in run.steps
    assert run.item.format_id == "h264-720+aac"
    assert not os.path.exists(os.path.join(dest, TEMP_DIR_NAME))  # dossier temporaire nettoyé


def test_mp4_reencodes_vp9_to_h264(downloader, server, dest):
    run = Run(downloader, DownloadItem(server.url("manifest.mpd"), "x", video("mp4", 1080), dest))
    _, codecs = probe(run.path)
    assert codecs == ["h264", "aac"]
    assert "recode" in run.steps
    recode = [u["progress"] for u in run.updates if u.get("step") == "recode" and u.get("progress") is not None]
    assert recode and recode[-1] > 0.8  # la progression du réencodage est suivie


def test_mkv_keeps_best_streams(downloader, server, dest):
    run = Run(downloader, DownloadItem(server.url("manifest.mpd"), "x", video("mkv", 1080), dest))
    container, codecs = probe(run.path)
    assert run.path.endswith(".mkv") and "matroska" in container["format_name"]
    assert codecs == ["vp9", "opus"]


@pytest.mark.parametrize("preset, abr, extension, codec", [
    ("mp3", 192, ".mp3", "mp3"),
    ("m4a", None, ".m4a", "aac"),      # déjà en AAC : simple copie
    ("opus", None, ".opus", "opus"),   # déjà en Opus : simple copie
    ("flac", None, ".flac", "flac"),
    ("wav", None, ".wav", "pcm_s16le"),
    ("original", None, ".opus", "opus"),
])
def test_audio_presets(downloader, server, dest, preset, abr, extension, codec):
    run = Run(downloader, DownloadItem(server.url("manifest.mpd"), "x", audio(preset, abr), dest))
    _, codecs = probe(run.path)
    assert run.path.endswith(extension) and codecs[0] == codec


def test_web_page_title_thumbnail_and_metadata(downloader, server, dest):
    run = Run(downloader, DownloadItem(server.url("page.html"), "x", audio("mp3", 192), dest))
    assert os.path.basename(run.path).startswith("Clip d'été – démo n°1")  # accents conservés
    container, codecs = probe(run.path)
    assert container["tags"]["title"].startswith("Clip d'été")
    assert codecs == ["mp3", "mjpeg"]  # la miniature est intégrée comme pochette
    assert run.item.title.startswith("Clip d'été")


def test_existing_files_are_never_overwritten(downloader, server, dest):
    first = Run(downloader, DownloadItem(server.url("clip.mp4"), "x", video("mp4"), dest))
    second = Run(downloader, DownloadItem(server.url("clip.mp4"), "x", video("mp4"), dest))
    assert os.path.basename(first.path) == "clip.mp4"
    assert os.path.basename(second.path) == "clip (2).mp4"
    assert os.path.getsize(first.path) > 0 and os.path.getsize(second.path) > 0


def test_playlist_title_is_kept(downloader, server, dest):
    item = DownloadItem(server.url("clip.mp4?episode=1"), "Épisode 1 : Introduction", video("mp4"), dest,
                        keep_title=True)
    run = Run(downloader, item)
    assert os.path.basename(run.path).startswith("Épisode 1")
    assert item.title == "Épisode 1 : Introduction"


def test_pause_and_resume_download(downloader, server, dest):
    server.rate = 400_000  # ~3 s pour la vidéo : le temps de mettre en pause
    item = DownloadItem(server.url("manifest.mpd"), "x", video("mp4", 720), dest)
    paused = Run(downloader, item, stop_at=("download", 0.4))
    assert paused.cancelled
    assert temp_files(dest, item) == ["manifest.fh264-720.mp4.part"]  # le fichier partiel est gardé
    assert not os.path.exists(os.path.join(dest, "manifest.mp4"))
    partial = os.path.getsize(os.path.join(dest, TEMP_DIR_NAME, item.id, "manifest.fh264-720.mp4.part"))

    server.rate = 0
    before = len(server.requests)
    resumed = Run(downloader, item)
    assert not resumed.cancelled and probe(resumed.path)[1] == ["h264", "aac"]
    # la reprise redemande la vidéo à partir de l'octet où elle s'était arrêtée, pas depuis 0
    offsets = dict(server.requests[before:])
    assert offsets["v_h264_720.mp4"] == partial > 0
    assert os.path.getsize(resumed.path) > os.path.getsize(os.path.join(server.folder, "v_h264_720.mp4"))


def test_pause_during_reencode_does_not_download_again(downloader, server, dest):
    item = DownloadItem(server.url("manifest.mpd"), "x", video("mp4", 1080), dest)
    paused = Run(downloader, item, stop_at=("process", 0.3))
    assert paused.cancelled
    assert temp_files(dest, item) == ["manifest.mp4"]  # fusionné, pas encore réencodé

    before = len(server.requests)
    resumed = Run(downloader, item)
    assert probe(resumed.path)[1] == ["h264", "aac"]
    assert [name for name, _ in server.requests[before:]] == ["manifest.mpd"]  # aucun flux retéléchargé


def test_network_failure_then_retry(downloader, server, dest, monkeypatch):
    item = DownloadItem(server.url("manifest.mpd"), "x", video("mp4", 720), dest)
    os.rename(os.path.join(server.folder, "a_aac.m4a"), os.path.join(server.folder, "a_aac.off"))
    try:
        with pytest.raises(DownloadFailed):
            Run(downloader, item)
    finally:
        os.rename(os.path.join(server.folder, "a_aac.off"), os.path.join(server.folder, "a_aac.m4a"))
    assert "manifest.fh264-720.mp4" in temp_files(dest, item)  # la vidéo déjà téléchargée est gardée

    before = len(server.requests)
    retried = Run(downloader, item)
    assert probe(retried.path)[1] == ["h264", "aac"]
    assert "v_h264_720.mp4" not in [name for name, _ in server.requests[before:]]


def test_requires_ffmpeg_for_conversion(downloader, server, dest, monkeypatch):
    monkeypatch.setattr("app.paths.find_ffmpeg", lambda: None)
    with pytest.raises(DownloadFailed) as error:
        Run(downloader, DownloadItem(server.url("manifest.mpd"), "x", audio("mp3", 192), dest))
    assert "ffmpeg" in str(error.value)
    # sans ffmpeg, le fichier fourni par le site reste téléchargeable tel quel
    run = Run(downloader, DownloadItem(server.url("clip.mp4"), "x", video("direct"), dest))
    assert os.path.basename(run.path) == "clip.mp4"


@pytest.mark.parametrize("page, spec, kept", [
    ("clip.mp4", audio("mp3"), ["clip.mp4"]),
    ("clip.mp4", video("mkv"), ["clip.mp4"]),
    ("manifest.mpd", video("mp4", 720), ["manifest.fh264-720.mp4", "manifest.faac.m4a"]),
])
def test_pause_during_a_conversion(downloader, server, dest, monkeypatch, page, spec, kept):
    """
    La pause restait sans effet jusqu'à la fin de la conversion ; et une conversion interrompue
    (Glane ou l'ordinateur arrêté) laissait un fichier tronqué, pris ensuite pour le résultat.
    """
    item = DownloadItem(server.url(page), "Clip", spec, dest)
    cancel, timers = threading.Event(), []

    def on_update(**fields):
        if fields.get("phase") == "process" and not timers:
            timers.append(threading.Timer(0.7, cancel.set))   # ffmpeg a déjà écrit une partie du fichier
            timers[0].start()
            timers.append(time.monotonic())

    real = FFmpegPostProcessor.real_run_ffmpeg
    with monkeypatch.context() as patch:
        # « -re » : ffmpeg travaille à la vitesse de lecture, donc 6 s pour ces fichiers
        patch.setattr(FFmpegPostProcessor, "real_run_ffmpeg", lambda self, inputs, outputs, **kwargs: real(
            self, [(path, ["-re", *opts]) for path, opts in inputs], outputs, **kwargs))
        with pytest.raises(Cancelled):
            downloader.download(item, None, cancel, on_update)
    assert time.monotonic() - timers[1] < 3
    final = presets.target_ext(spec)
    files = temp_files(dest, item)
    assert set(kept) <= set(files)                                   # rien à télécharger de nouveau
    assert not [name for name in files if name not in kept and name.endswith(final) and ".temp." not in name]

    server.requests.clear()
    path = Run(downloader, item).path                                # « Reprendre »
    result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                            capture_output=True, text=True, check=True)
    assert path.endswith(final) and float(result.stdout) > 5.8       # le fichier entier
    assert {name for name, _ in server.requests} <= {page}           # seulement la page, pas les vidéos
    assert len(server.requests) <= 1
    assert temp_files(dest, item) == []


def test_page_with_several_videos(downloader, server, dest):
    """Chaque élément de la file prenait toutes les vidéos de la page, et n'en montrait qu'une."""
    infos = Formatter().filter_infos(downloader.get_infos(server.url("article.html")))
    assert infos["type"] == "playlist" and len(infos["entries"]) == 2
    items = [DownloadItem(entry["url"], entry["title"], video("mp4"), dest, keep_title=True, part=entry["part"])
             for entry in infos["entries"]]
    paths = [Run(downloader, item).path for item in items]
    assert sorted(os.listdir(dest)) == sorted(os.path.basename(path) for path in paths) and len(set(paths)) == 2
    assert [probe(path)[1] for path in paths] == [["h264", "aac"], ["h264"]]    # la première, puis la deuxième

    # la page a changé : jamais une autre vidéo à la place de celle choisie
    for part in ({**items[1].part, "id": "autre"}, {**items[1].part, "index": 5}):
        item = DownloadItem(server.url("article.html"), "Autre titre", video("mp4"), dest, part=part)
        with pytest.raises(DownloadFailed, match="a changé depuis la recherche"):
            Run(downloader, item)


def test_files_finished_together_are_never_overwritten(tmp_path):
    """Deux téléchargements finis en même temps choisissaient le même nom : le second effaçait le premier."""
    target = tmp_path / "videos"
    target.mkdir()
    for n in range(60):
        sources = []
        for worker in range(3):
            source = tmp_path / str(worker) / f"video{n}.mp4"
            source.parent.mkdir(exist_ok=True)
            source.write_text(f"{n}-{worker}")
            sources.append(str(source))
        ready = threading.Barrier(3)
        threads = [threading.Thread(target=lambda source=source: (ready.wait(), move_unique(source, str(target))))
                   for source in sources]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    contents = {path.read_text() for path in target.iterdir()}
    assert len(contents) == len(os.listdir(target)) == 180


def test_progress_when_the_size_was_underestimated():
    updates = []
    tracker = _Tracker(lambda **fields: updates.append(fields), threading.Event(), threading.Event())
    tracker.set_formats([{}])
    tracker.progress_hook({"status": "downloading", "downloaded_bytes": 1200, "total_bytes_estimate": 1000, "speed": 100})
    assert updates[-1]["progress"] == 1.0 and updates[-1]["eta"] == 0    # et non « reste -2 s »
