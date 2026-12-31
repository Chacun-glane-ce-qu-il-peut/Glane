# Presets de téléchargement : traduit un choix "type / format / qualité"
# (un dictionnaire "spec") en options pour yt-dlp et ffmpeg.
#
# Une spec ressemble à :
#   {"kind": "video", "preset": "mp4", "height": 1080, "abr": None, "label": "MP4 · 1080p"}
#   {"kind": "audio", "preset": "mp3", "height": None, "abr": 320, "label": "MP3 · 320 kbps"}
# Avec en plus "expected" : résolution annoncée par la recherche, quand on la connaît ; et "instead_of" :
# la qualité choisie (« 1080p »), quand le site n'en propose plus qu'une moins bonne ("label" dit la vraie).
#
# Contrairement à un identifiant de format (137, 251...), une spec est valable pour
# n'importe quelle vidéo : elle peut donc s'appliquer à toute une playlist.

VIDEO_PRESETS = ("mp4", "mkv", "webm")
AUDIO_PRESETS = ("mp3", "m4a", "opus", "flac", "wav", "original")

PRESET_NAMES = {
    "mp4": "MP4", "mkv": "MKV", "webm": "WebM", "direct": "Original",
    "mp3": "MP3", "m4a": "M4A", "opus": "Opus", "flac": "FLAC", "wav": "WAV",
    "original": "Audio",
}

# Résolutions / débits proposés quand on ne connaît pas les formats (playlist)
GENERIC_HEIGHTS = (2160, 1440, 1080, 720, 480, 360)
MP3_BITRATES = (320, 256, 192, 128)
AAC_BITRATES = (256, 192, 128)
OPUS_BITRATES = (160, 128, 96)

# Conteneurs dans lesquels on sait intégrer une miniature
THUMBNAIL_EXTS = {"mp3", "m4a", "mp4", "mkv", "opus", "flac"}
THUMBNAIL_NEEDS_MUTAGEN = {"opus", "flac"}


def make_label(preset, quality_label=""):
    """« MP4 · 1080p »"""
    return " · ".join(filter(None, (PRESET_NAMES.get(preset, preset.upper()), quality_label)))


def make_spec(kind, preset, height=None, abr=None, quality_label=""):
    return {"kind": kind, "preset": preset, "height": height, "abr": abr, "label": make_label(preset, quality_label)}


def is_valid(spec):
    """Vrai pour une spec utilisable (celle lue dans queue.json peut être abîmée)."""
    return (isinstance(spec, dict) and spec.get("kind") in ("video", "audio") and spec.get("preset") in PRESET_NAMES
            and all(spec.get(key) is None or isinstance(spec[key], (int, float))
                    for key in ("height", "abr", "expected")))


def resolution(formats):
    """Résolution des flux choisis (le plus petit côté : 1080 aussi pour une vidéo verticale), None si inconnue."""
    sides = [side for fmt in formats or [] if has_video(fmt) for side in (fmt.get("width"), fmt.get("height")) if side]
    return min(sides, default=None)


def resolution_label(res, fps=None):
    label = f"{res}p"
    if fps and fps >= 50:
        label += str(round(fps))
    if res == 2160:
        label += " (4K)"
    return label


def quality_label(formats, fallback=None):
    """Label de la qualité des flux choisis (« 1080p60 »), `fallback` si leur résolution est inconnue."""
    res = resolution(formats)
    return resolution_label(res, max(fmt.get("fps") or 0 for fmt in formats)) if res else fallback


def format_options(spec):
    """Options yt-dlp de sélection des flux pour une spec."""
    preset = spec["preset"]
    # "res:1080" = la plus grande résolution <= 1080p (le plus petit côté est
    # utilisé, donc ça marche aussi pour les vidéos verticales)
    res = f"res:{spec['height']}" if spec.get("height") else "res"

    if spec["kind"] == "video":
        if preset == "mp4":
            # À résolution égale on préfère H.264 + AAC : pas de réencodage
            return {
                "format": "bv*+ba/b",
                "format_sort": [res, "hdr:SDR", "vcodec:h264", "acodec:aac"],
                "merge_output_format": "mp4",
            }
        if preset == "webm":
            return {
                "format": "bv*[ext=webm]+ba[ext=webm]/b[ext=webm]",
                "format_sort": [res, "hdr:SDR"],
                "merge_output_format": "webm",
            }
        if preset == "direct":  # sans ffmpeg : un seul fichier déjà assemblé
            return {"format": "b", "format_sort": [res, "hdr:SDR"]}
        return {  # mkv : meilleurs flux quels que soient les codecs
            "format": "bv*+ba/b",
            "format_sort": [res, "hdr:SDR"],
            "merge_output_format": "mkv",
        }

    sort = {"m4a": ["acodec:aac"], "opus": ["acodec:opus"]}.get(preset, [])
    return {"format": "ba/b", "format_sort": sort}


def target_ext(spec):
    """Extension du fichier final, None si elle dépend de la source."""
    preset = spec["preset"]
    if preset in ("direct", "original"):
        return None
    return preset


def audio_quality(spec):
    """Débit (kbps) passé à ffmpeg quand un réencodage audio est nécessaire."""
    abr = spec.get("abr")
    if abr:
        return abr
    return {"mp3": 192, "m4a": 192, "opus": 160}.get(spec["preset"])


def is_h264(vcodec):
    vcodec = (vcodec or "").lower()
    return vcodec.startswith(("avc", "h264"))


def is_aac(acodec):
    acodec = (acodec or "").lower()
    return acodec.startswith(("mp4a", "aac"))


def is_opus(acodec):
    return (acodec or "").lower().startswith("opus")


def has_video(fmt):
    return fmt.get("vcodec") != "none" and fmt.get("resolution") != "audio only"


def has_audio(fmt):
    return fmt.get("acodec") != "none"


def needs_video_reencode(spec, formats):
    """Vrai si on sait déjà que le preset MP4 devra réencoder la vidéo."""
    if spec["preset"] != "mp4":
        return False
    for fmt in formats:
        vcodec = fmt.get("vcodec")
        if vcodec and vcodec != "none" and not is_h264(vcodec):
            return True
    return False
