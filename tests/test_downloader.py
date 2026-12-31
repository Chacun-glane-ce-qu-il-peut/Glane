# Tests d'intégration du Downloader : vrais téléchargements depuis un serveur HTTP
# local, vraies conversions ffmpeg (ignorés si ffmpeg est absent).
import gc
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import pytest
from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor

from app import presets
from app.downloader import (
    TEMP_DIR_NAME,
    Cancelled,
    Downloader,
    DownloadFailed,
    LowerQuality,
    _PrepareJobPP,
    _Tracker,
    explain,
    move_unique,
    output_template,
    remove_partial_files,
)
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


def test_quality_missing_at_download_time(downloader, server, dest):
    """YouTube retire parfois des qualités : une vidéo choisie en 720p arrivait en 360p, affichée « 720p »."""
    raw = downloader.get_infos(server.url("manifest.mpd"))
    tree = Formatter().formate_formats(Formatter().filter_infos(raw), lambda spec: downloader.simulate(raw, spec))
    chosen = next(leaf.spec for leaf in tree.children[0].children[0].children if leaf.value == 720)

    def download(spec, *answers):
        server.swaps["manifest.mpd"] = list(answers)
        item = DownloadItem(server.url("manifest.mpd"), "x", dict(spec), dest)
        path = Run(downloader, item).path
        assert not server.swaps["manifest.mpd"]
        result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=height",
                                 "-of", "csv=p=0", path], capture_output=True, text=True, check=True)
        return int(result.stdout.strip().strip(",")), item.spec["label"], item.spec["instead_of"]

    assert download(chosen) == (720, "MP4 · 720p", None)
    assert download(chosen, "manifest_360.mpd") == (720, "MP4 · 720p", None)  # redemandée : c'est la bonne
    assert download(chosen, "manifest_360.mpd", "manifest_360.mpd") == (360, "MP4 · 360p", "720p")
    # playlist : « au plus 2160p », sans savoir ce que chaque vidéo propose
    assert download(video("mkv", 2160), "manifest_360.mpd") == (360, "MKV · 360p", None)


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


@pytest.mark.skipif(sys.platform == "win32", reason="Windows interdit ces caractères dans un nom de dossier")
def test_folder_with_special_characters(downloader, server, tmp_path):
    """yt-dlp « corrigeait » le nom du dossier choisi : il travaillait dans un autre, qui restait là ensuite."""
    dest = tmp_path / 'Films : "été" ? <2026>. '
    path = Run(downloader, DownloadItem(server.url("clip.mp4"), "x", video("mkv"), str(dest))).path
    assert os.listdir(dest) == ["clip.mkv"] == [os.path.basename(path)]
    assert [folder.name for folder in tmp_path.iterdir() if folder.name.startswith("Films")] == [dest.name]


def test_names_reserved_by_windows(downloader, server, dest):
    reserved = [title for title in ("Nul", "CON.cert", "aux ", "lpt1", "Contes", "Nul !", "Le con", "com", "")
                if output_template(dest, title).startswith("_")]
    assert reserved == ["Nul", "CON.cert", "aux ", "lpt1"]
    run = Run(downloader, DownloadItem(server.url("clip.mp4"), "Nul", video("mkv"), dest, keep_title=True))
    assert os.listdir(dest) == ["_Nul.mkv"]
    assert probe(run.path)[0]["tags"]["title"] == "Nul"      # le vrai titre reste dans les métadonnées


def test_long_titles_in_a_deep_folder(monkeypatch):
    """Windows refuse les chemins de plus de 259 caractères."""
    def limit(folder):
        return int(re.search(r"\.(\d+)B", output_template(folder, "x")).group(1))

    deep = "C:\\" + "d" * 117
    monkeypatch.setattr(sys, "platform", "linux")
    assert limit(deep) == 150
    monkeypatch.setattr(sys, "platform", "win32")
    assert limit("C:\\Users\\Moi\\Downloads\\.glane-tmp\\0123456789ab") == 150
    longest = ".fhls-audio-128000-Audio.mp4.part-Frag12345.part"
    assert limit(deep) < 150 and len(deep) + len("\\_") + limit(deep) + len(longest) <= 259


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


def frame_count(path):
    result = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
                             "stream=nb_read_packets", "-of", "csv=p=0", path], capture_output=True, text=True, check=True)
    return int(result.stdout.strip().strip(","))


@pytest.mark.parametrize("answer", [0, 403])   # connexion coupée, puis lien expiré
def test_video_in_pieces_is_never_cut_short(downloader, server, dest, answer):
    """yt-dlp saute les morceaux qu'il ne peut pas télécharger : une coupure donnait une vidéo « terminée » trouée."""
    pieces = [f"piece{n:02d}.ts" for n in range(99) if os.path.isfile(os.path.join(server.folder, f"piece{n:02d}.ts"))]
    assert len(pieces) == 13
    item = DownloadItem(server.url("pieces.m3u8"), "x", video("mkv"), dest)
    server.errors.update(dict.fromkeys(pieces[5:], answer))
    with pytest.raises(DownloadFailed) as error:
        Run(downloader, item)
    assert error.value.kind == "network" and explain(error.value).startswith("Pas de réponse")
    assert not os.listdir(dest) or os.listdir(dest) == [TEMP_DIR_NAME]

    server.errors.clear()
    server.requests.clear()
    assert frame_count(Run(downloader, item).path) == 150
    assert [name for name, _ in server.requests if name in pieces] == pieces[5:]   # reprise au morceau manquant


@pytest.mark.parametrize("page", ["clip.mp4", "pieces.m3u8"])
def test_pause_just_as_the_end_arrives(downloader, server, dest, page):
    """
    Un fichier (ou un morceau) reçu en entier mais encore sous son nom de fichier partiel : la reprise
    échouait pour toujours (erreur 416), ou sautait ce morceau, laissant un trou dans la vidéo.
    """
    server.rate = 400_000
    item = DownloadItem(server.url(page), "x", video("mkv"), dest)
    assert Run(downloader, item, stop_at=("download", 0.4)).cancelled
    folder = os.path.join(dest, TEMP_DIR_NAME, item.id)
    partial, source = "clip.mp4.part", "clip.mp4"
    if page == "pieces.m3u8":
        with open(os.path.join(folder, "pieces.mp4.ytdl"), encoding="utf-8") as f:
            received = json.load(f)["downloader"]["current_fragment"]["index"]
        for name in os.listdir(folder):
            if "Frag" in name:
                os.remove(os.path.join(folder, name))
        partial, source = f"pieces.mp4.part-Frag{received + 1}.part", f"piece{received:02d}.ts"
    shutil.copy(os.path.join(server.folder, source), os.path.join(folder, partial))
    server.rate = 0
    assert frame_count(Run(downloader, item).path) == 150


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="Linux seulement")
@pytest.mark.parametrize("page", ["clip.mp4", "manifest.mpd", "pieces.m3u8"])
def test_nothing_stays_open_after_a_pause(downloader, server, dest, page):
    """Windows refuse de renommer ou d'effacer un fichier ouvert : la reprise échouait à la toute fin."""
    server.rate = 400_000
    item = DownloadItem(server.url(page), "x", video("mkv"), dest)
    gc.disable()  # sinon Python finit par fermer le fichier lui-même, on ne sait pas quand
    try:
        assert Run(downloader, item, stop_at=("download", 0.2)).cancelled
        links = [os.path.join("/proc/self/fd", fd) for fd in os.listdir("/proc/self/fd")]
        assert not [link for link in links if os.path.islink(link) and dest in os.readlink(link)]
    finally:
        gc.enable()


def test_chosen_format_gone_after_a_pause(downloader, server, dest):
    """À la reprise, le fichier commencé en 720p était continué en 360p : une vidéo faite de deux moitiés."""
    server.rate = 400_000
    item = DownloadItem(server.url("master.m3u8"), "x", video("mkv", 720), dest)
    assert Run(downloader, item, stop_at=("download", 0.4)).cancelled and item.format_id == "1500"
    assert "master.mp4.part" in temp_files(dest, item)

    server.rate = 0
    server.requests.clear()
    server.swaps["master.m3u8"] = ["master_360.m3u8"] * 10
    assert frame_count(Run(downloader, item).path) == 150 and item.format_id == "600"
    pieces = [name for name, _ in server.requests if name.endswith(".ts")]
    assert pieces == [f"piece{n:02d}.ts" for n in range(13)]  # tous redemandés, depuis le début


def test_partial_files_of_the_old_format_are_removed(tmp_path):
    kept = ["3.fin.mp4", "3.fin.jpg", "t.part2.mp4", "t.f137.mp4"]
    partial = ["3.fin.mp4.part", "3.fin.mp4.ytdl", "3.fin.mp4.part-Frag3", "3.fin.mp4.part-Frag3.part"]
    for name in kept + partial:
        (tmp_path / name).touch()
    remove_partial_files(tmp_path, "137+140")  # chaque fichier porte le nom de son format
    assert sorted(os.listdir(tmp_path)) == sorted(kept + partial)
    remove_partial_files(tmp_path, "22")
    assert sorted(os.listdir(tmp_path)) == sorted(kept)

    with pytest.raises(DownloadFailed) as error:  # plutôt une erreur qu'une vidéo faite de deux moitiés
        remove_partial_files(tmp_path / "absent", "22")
    assert error.value.kind == "local"


def test_almost_the_same_quality_is_not_reported(dest):
    spec = {**video("mp4", 1080), "expected": 1080, "label": "MP4 · 1080p"}
    item = DownloadItem("https://exemple.com", "x", spec, dest)
    job = _PrepareJobPP(None, item, None, picky=True)
    job.check_quality([{"width": 1920, "height": 1072, "vcodec": "vp9"}, {"vcodec": "none", "acodec": "opus"}])
    assert (item.spec["label"], item.spec["instead_of"]) == ("MP4 · 1072p", None)
    with pytest.raises(LowerQuality):
        job.check_quality([{"width": 1280, "height": 720, "fps": 60, "vcodec": "vp9"}])
    job.picky = False
    job.check_quality([{"width": 1280, "height": 720, "fps": 60, "vcodec": "vp9"}])
    assert (item.spec["label"], item.spec["instead_of"]) == ("MP4 · 720p60", "1080p")
    job.check_quality([{"vcodec": "h264"}])  # résolution inconnue : rien de plus à dire
    assert (item.spec["label"], item.spec["instead_of"]) == ("MP4 · 720p60", "1080p")


def test_pieces_that_do_not_exist(downloader, server, dest):
    """Morceaux annoncés par le site mais inexistants (souvent le dernier) : on s'en passe, s'il en manque peu."""
    item = DownloadItem(server.url("pieces.m3u8"), "x", video("mkv"), dest)
    server.errors["piece12.ts"] = 404
    assert frame_count(Run(downloader, item).path) == 144
    server.errors.update({f"piece{n:02d}.ts": 404 for n in range(5, 13)})
    with pytest.raises(DownloadFailed) as error:
        Run(downloader, DownloadItem(server.url("pieces.m3u8"), "x", video("mkv"), dest))
    assert error.value.kind == "network"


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
