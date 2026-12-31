# Tests du formatter et des presets (aucun accès réseau)
import pytest

from app import i18n, presets
from app.downloader import Downloader
from app.formatter import Formatter


def fmt(format_id, ext, width, height, vcodec, acodec, tbr, fps=30, size=None, dynamic_range="SDR"):
    data = {"format_id": format_id, "ext": ext, "url": "http://x/" + format_id, "vcodec": vcodec,
            "acodec": acodec, "tbr": tbr, "protocol": "https", "filesize": size}
    if width:
        data.update(width=width, height=height, fps=fps, dynamic_range=dynamic_range, vbr=tbr)
    else:
        data.update(abr=tbr, resolution="audio only")
    return data


@pytest.fixture
def youtube_like():
    """Une liste de formats qui ressemble à ce que renvoie YouTube."""
    return {
        "id": "abc", "title": "Test", "extractor": "youtube", "extractor_key": "Youtube",
        "webpage_url": "http://x", "duration": 200, "uploader": "Moi", "upload_date": "20240312",
        "thumbnails": [{"url": "http://x/small.jpg", "width": 120}, {"url": "http://x/mid.jpg", "width": 480},
                       {"url": "http://x/big.jpg", "width": 1920}],
        "formats": [
            fmt("sb0", "mhtml", 160, 90, "none", "none", 0),
            fmt("140", "m4a", 0, 0, "none", "mp4a.40.2", 129, size=3_000_000),
            fmt("251", "webm", 0, 0, "none", "opus", 140, size=3_200_000),
            fmt("18", "mp4", 640, 360, "avc1.42001E", "mp4a.40.2", 500, size=9_000_000),
            fmt("136", "mp4", 1280, 720, "avc1.4d401f", "none", 1500, size=30_000_000),
            fmt("247", "webm", 1280, 720, "vp9", "none", 1200, size=25_000_000),
            fmt("299", "mp4", 1920, 1080, "avc1.640028", "none", 3000, fps=60, size=60_000_000),
            fmt("303", "webm", 1920, 1080, "vp9", "none", 2500, fps=60, size=50_000_000),
            fmt("313", "webm", 3840, 2160, "vp9", "none", 16000, size=300_000_000),
            fmt("337", "webm", 3840, 2160, "vp9.2", "none", 18000, fps=60, size=350_000_000,
                dynamic_range="HDR10"),
        ],
    }


@pytest.fixture
def tree(youtube_like, settings):
    formatter = Formatter()
    downloader = Downloader(settings)
    infos = formatter.filter_infos(youtube_like)
    return formatter.formate_formats(infos, simulate=lambda spec: downloader.simulate(youtube_like, spec))


def node(tree, *names):
    current = tree
    for name in names:
        current = next(child for child in current.children if child.name == name)
    return current


def test_formatting_helpers():
    formatter = Formatter()
    assert formatter.formate_duration(59) == "0:59"
    assert formatter.formate_duration(3725) == "1:02:05"
    assert formatter.formate_date("20240312") == "12/03/2024"
    assert formatter.formate_size(1536) == "1,5 Ko"
    assert formatter.formate_size(5 * 1024 ** 3) == "5,0 Go"
    i18n.set_language("en")
    assert formatter.formate_date("20240312") == "03/12/2024"
    assert formatter.formate_size(1536) == "1.5 KB"


def test_filter_infos_drops_storyboards_and_picks_thumbnail(youtube_like):
    infos = Formatter().filter_infos(youtube_like)
    assert infos["type"] == "video"
    assert all(f["ext"] != "mhtml" for f in infos["formats"])
    assert infos["thumbnail"] == "http://x/mid.jpg"  # ni la vignette, ni la 1920 px


def test_tree_structure(tree):
    assert [child.name for child in tree.children] == ["video", "audio"]
    assert [child.name for child in node(tree, "video").children] == ["mp4", "mkv", "webm"]
    assert [child.name for child in node(tree, "audio").children] == ["mp3", "m4a", "opus", "flac", "wav", "original"]
    assert [leaf.label for leaf in node(tree, "video", "mp4").children] == ["2160p (4K)", "1080p60", "720p", "360p"]


def test_mp4_preset_prefers_h264_and_flags_reencode(tree):
    leaves = {leaf.value: leaf for leaf in node(tree, "video", "mp4").children}
    assert leaves[1080].selection == "299+140" and not leaves[1080].reencode
    assert leaves[1080].filesize == 63_000_000 and not leaves[1080].approx
    assert leaves[360].selection == "18"  # fichier déjà assemblé : rien à fusionner
    # pas de H.264 en 4K : on prend le VP9 SDR (pas le HDR) et on prévient qu'il sera réencodé
    assert leaves[2160].selection == "313+140" and leaves[2160].reencode


def test_mkv_preset_takes_best_streams(tree):
    leaves = {leaf.value: leaf for leaf in node(tree, "video", "mkv").children}
    assert leaves[2160].selection == "313+251"
    assert leaves[1080].selection == "303+251"
    assert not any(leaf.reencode for leaf in leaves.values())


def test_audio_presets(tree):
    mp3 = node(tree, "audio", "mp3")
    assert [leaf.value for leaf in mp3.children] == [320, 256, 192, 128]
    assert mp3.children[0].filesize == 320 * 125 * 200
    # M4A et Opus existent déjà dans la source : une seule qualité, sans réencodage
    assert [leaf.selection for leaf in node(tree, "audio", "m4a").children] == ["140"]
    assert [leaf.selection for leaf in node(tree, "audio", "opus").children] == ["251"]
    assert node(tree, "audio", "m4a").children[0].spec["abr"] is None


def test_default_quality(tree):
    formatter = Formatter()
    assert formatter.default_leaf(node(tree, "video", "mp4")).value == 1080
    assert formatter.default_leaf(node(tree, "video", "mp4"), remembered=720).value == 720
    assert formatter.default_leaf(node(tree, "audio", "mp3")).value == 192


def test_playlist_tree_is_generic():
    formatter = Formatter()
    infos = formatter.filter_infos({
        "_type": "playlist", "title": "Ma playlist", "id": "PL1",
        "entries": [{"url": "http://x/1", "title": "Un", "duration": 60}, None,
                    {"url": "http://x/2", "title": "Deux", "duration": 40}],
    })
    assert infos["type"] == "playlist" and len(infos["entries"]) == 2 and infos["duration"] == 100
    tree = formatter.formate_formats(infos, simulate=None)
    labels = [leaf.label for leaf in node(tree, "video", "mp4").children]
    assert labels[0] == "Meilleure" and "1080p" in labels
    assert formatter.default_leaf(node(tree, "video", "mp4")).value == 1080
    assert node(tree, "audio", "mp3").children[0].filesize == 320 * 125 * 100


def test_tree_without_ffmpeg(youtube_like, settings):
    formatter = Formatter()
    downloader = Downloader(settings)
    infos = formatter.filter_infos(youtube_like)
    tree = formatter.formate_formats(infos, simulate=lambda spec: downloader.simulate(youtube_like, spec),
                                     has_ffmpeg=False)
    assert [child.name for child in node(tree, "video").children] == ["direct"]
    assert [leaf.selection for leaf in node(tree, "video", "direct").children] == ["18"]
    assert [child.name for child in node(tree, "audio").children] == ["original"]


def test_format_options():
    spec = presets.make_spec("video", "mp4", height=1080, quality_label="1080p")
    assert spec["label"] == "MP4 · 1080p"
    options = presets.format_options(spec)
    assert options["merge_output_format"] == "mp4"
    assert options["format_sort"][0] == "res:1080" and "vcodec:h264" in options["format_sort"]
    assert presets.format_options(presets.make_spec("video", "mkv"))["format_sort"][0] == "res"
    assert presets.target_ext(presets.make_spec("audio", "original")) is None
    assert presets.audio_quality(presets.make_spec("audio", "mp3", abr=320)) == 320


def test_videos_sharing_the_same_page():
    """Une page avec plusieurs vidéos : chacune est retrouvée par sa place dans la page."""
    inline = lambda n, url="http://x/page": {"id": f"v{n}", "title": f"Vidéo {n}", "webpage_url": url}
    infos = {"_type": "playlist", "id": "page", "original_url": "http://x/page?ref=1", "webpage_url": "http://x/page",
             "entries": [inline(1), None, inline(3), inline(4, "http://x/seule"),
                         {"_type": "url", "id": "v5", "url": "http://x/page"}]}
    entries = Formatter().filter_infos(infos, playlist=True)["entries"]
    assert [(entry["url"], entry["part"]) for entry in entries] == [
        ("http://x/page?ref=1", {"index": 1, "id": "v1", "playlist": True}),
        ("http://x/page?ref=1", {"index": 3, "id": "v3", "playlist": True}),   # les vidéos absentes comptent
        ("http://x/seule", None),                                              # elle a son propre lien
        ("http://x/page", None),
    ]


def test_video_in_several_parts():
    infos = {"_type": "multi_video", "id": "x", "title": "Émission", "webpage_url": "http://x/1",
             "entries": [{"id": "a", "title": "Partie 1", "webpage_url": "http://x/1", "formats": []},
                         {"id": "b", "title": "Partie 2", "webpage_url": "http://x/1", "formats": []}]}
    result = Formatter().filter_infos(infos)
    assert result["type"] == "playlist"
    assert [entry["part"]["index"] for entry in result["entries"]] == [1, 2]
