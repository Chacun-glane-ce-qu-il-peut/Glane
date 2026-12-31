# Module qui encapsule l'utilisation de yt-dlp
import copy
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

from yt_dlp.postprocessor import EmbedThumbnailPP, FFmpegMetadataPP
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor
from yt_dlp.utils import DownloadCancelled, Popen, PostProcessingError

from app import net, paths, presets, ydl as ytdlp
from app.i18n import t

log = logging.getLogger(__name__)

TEMP_DIR_NAME = ".glane-tmp"
LEGACY_TEMP_DIR_NAME = ".webviddl-tmp"  # ancien nom : fichiers partiels des téléchargements en pause
# Windows réserve ces noms à des périphériques, même suivis d'une extension (« Nul.mp4 »)
RESERVED_NAMES = re.compile(r"(con|prn|aux|nul|com[1-9]|lpt[1-9]) *(\.|$)", re.IGNORECASE)
# La vidéo existe-t-elle ? Mesuré via Tor (workflow de diagnostic, novembre 2026) : la
# miniature répond 404 pour une vidéo inexistante et 200 sinon, quelle que soit la sortie
# Tor ; oEmbed refuse la plupart des sorties Tor (403) et répond 400 pour une vidéo inexistante.
YOUTUBE_THUMBNAIL = "https://i.ytimg.com/vi/{id}/default.jpg"
YOUTUBE_OEMBED = "https://www.youtube.com/oembed?"

# nom du post-processeur yt-dlp -> étape affichée dans la file
PP_STEPS = {
    "Merger": "merge",
    "ExtractAudio": "convert",
    "VideoRemuxer": "remux",
    "Metadata": "metadata",
    "EmbedThumbnail": "thumbnail",
    "MoveFiles": "finish",
}

WATCH_SECONDS = 0.2           # délai de réaction à une pause pendant que ffmpeg travaille
FINISH_SECONDS = 10           # temps laissé à ffmpeg pour terminer l'enregistrement d'un direct
MIN_RECORDING = 1024 * 1024   # direct coupé : en dessous, il n'y a rien d'intéressant à garder
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".avif", ".gif")
# fichiers que ffmpeg est en train d'écrire (fusion, conversion...) : incomplets s'il est interrompu
UNFINISHED = (".temp", ".partial", ".recode")


class DownloadFailed(Exception):
    """
    Erreur à afficher telle quelle à l'utilisateur. `kind` dit si un autre circuit Tor
    peut aider (voir classify_error) ; `video_id` : identifiant YouTube concerné.
    """

    def __init__(self, message="", kind=None, video_id=None):
        super().__init__(message)
        self.kind = kind
        self.video_id = video_id


class LowerQuality(DownloadFailed):
    """La qualité annoncée par la recherche manque : à redemander une fois (voir _PrepareJobPP)."""


class Cancelled(DownloadCancelled):
    """Levée dans les hooks de yt-dlp pour interrompre proprement (pause / annulation)."""


class RecordingStopped(Cancelled):
    """Levée dans les hooks pour arrêter l'enregistrement d'un direct et garder ce qui est enregistré."""


def clean_error(error):
    """Message d'erreur yt-dlp sans couleurs ANSI ni préfixe 'ERROR:'."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(error)).strip()
    text = re.sub(r"^(ERROR:\s*)+", "", text)
    text = re.sub(r";? please report this issue on .*$", "", text, flags=re.S)
    text = re.sub(r"\s*\(caused by .*\)\s*$", "", text, flags=re.S)
    text = re.sub(r"\s+", " ", text)
    if isinstance(error, str):
        return text  # message vide de yt-dlp : vide (et non « str »)
    return text or type(error).__name__


# Nature des erreurs de yt-dlp, pour savoir si un autre circuit Tor peut aider.
# Les messages sont ceux de yt-dlp (en anglais), après clean_error.
ERROR_KINDS = (
    # le lien ne mène à aucune vidéo
    ("bad_link", r"is not a valid URL|Incomplete YouTube ID|looks truncated"),
    # page chargée, mais sans vidéo : lien faux... ou page anti-robots servie à la sortie Tor
    ("unsupported", r"Unsupported URL"),
    # la page, la vidéo, la playlist ou la chaîne n'existe pas (ou plus). « Unable » avec une
    # majuscule : la page elle-même ; « unable to download video data » (un morceau de la
    # vidéo, pendant le téléchargement) peut se réessayer
    ("not_found", r"(?-i:Unable to download) [\w ]+: HTTP Error (404|410)\b|(playlist|channel) does not exist"),
    # site ou vidéo protégés contre la copie (Netflix, Disney+...)
    ("drm", r"DRM protect"),
    # chaîne qui ne diffuse rien en ce moment
    ("offline", r"is not currently live|\bis offline\b"),
    # la vidéo existe, mais personne ne peut la voir ainsi, quel que soit le circuit
    ("unavailable", r"Private video|(video|playlist) is private|removed by the uploader|removed for violating"
                    r"|has been terminated|copyright claim|members-only|Join this channel|Premium members"
                    r"|requires payment|confirm your age|live event (will begin|has ended)|Premieres in"
                    r"|live stream recording is not available|will not be supported|primarily used for piracy"),
    # « This video is unavailable » de YouTube : vidéo inexistante... ou sortie Tor refusée
    ("youtube_unavailable", r"\[youtube\] [0-9A-Za-z_-]{11}: (Video|This video is) unavailable"),
    # site introuvable : faute de frappe dans l'adresse... ou sortie Tor en panne
    ("unreachable", r"Failed to resolve|Name or service not known|getaddrinfo failed"
                    r"|nodename nor servname|host unreachable"),
    # disque plein (pour ffmpeg, voir failure)
    ("disk_full", r"\[Errno (28|122)\]|\[WinError (39|112)\]|No space left on device"),
    # panne sur cet ordinateur : conversion impossible, dossier protégé ou débranché... (le numéro seul
    # ne suffit pas : « [Errno 5] Connection refused » est une réponse de Tor)
    ("local", r"^Postprocessing: |unable to (open for writing|write data|rename file|create directory)"
              r"|\[Errno \d+\] (No such file|Input/output error|Permission denied|File too large|Read-only file"
              r"|File name too long)|\[WinError (2|3|5|19|21|32|206)\]"),
)
# erreurs pour lesquelles un autre circuit Tor ne changera rien
PERMANENT_ERRORS = ("bad_link", "not_found", "drm", "offline", "unavailable", "disk_full", "local")
# pannes de réseau : ça peut marcher un peu plus tard (« network » : voir failure)
NETWORK_ERRORS = ("unreachable", "network")
# identifiant de la vidéo dans les erreurs de yt-dlp pour YouTube : "[youtube] <id>: ..."
YOUTUBE_ERROR_ID = r"\[youtube\] ([0-9A-Za-z_-]{11}):"


def classify_error(text):
    """
    Nature d'une erreur de yt-dlp : (kind, video_id). kind vaut l'un des noms de
    ERROR_KINDS, ou None pour les autres erreurs, souvent une sortie Tor refusée
    ("Sign in to confirm you're not a bot", 403, 429...) : là, un autre circuit peut marcher.
    video_id : identifiant YouTube si l'erreur vient de YouTube, quelle qu'elle soit (via
    Tor, YouTube peut répondre « robot » avant même de dire que la vidéo n'existe pas).
    """
    match = re.search(YOUTUBE_ERROR_ID, text)
    video_id = match.group(1) if match else None
    for kind, pattern in ERROR_KINDS:
        if re.search(pattern, text, re.IGNORECASE):
            return kind, video_id
    return None, video_id


def failure(error):
    """DownloadFailed d'une erreur de yt-dlp, avec sa nature (voir classify_error)."""
    text = clean_error(error)
    kind, video_id = classify_error(text)
    if kind in (None, "local") and ytdlp.disk_full():
        kind = "disk_full"
    if kind is None:
        lost = ytdlp.network_error(error)
        if isinstance(lost, ytdlp.BypassesProxy):
            kind = "local"
        elif lost or "[download] Got error:" in text:  # yt-dlp a insisté (option « retries »), sans succès
            kind = "network"
    return DownloadFailed(text.removeprefix("Postprocessing: "), kind, video_id)


def local_failure(error):
    """Comme failure(), pour une panne survenue sur cet ordinateur : inutile d'essayer un autre circuit."""
    result = failure(error)
    result.kind = result.kind or "local"
    return result


def explain(error):
    """Message pour l'utilisateur d'une erreur classée : en clair pour les liens faux."""
    kind = getattr(error, "kind", None)
    if kind == "unsupported":
        kind = "bad_link"
    if kind in ("bad_link", "not_found", "drm", "offline", "unreachable", "network", "disk_full"):
        return t(f"err.{kind}")
    if kind == "unavailable":
        return t("err.unavailable", v=error)
    return str(error)


class _Logger:
    """Redirige les messages de yt-dlp vers le logging de l'appli (pas de print)."""

    def debug(self, msg):
        if not msg.startswith("[debug]"):
            log.debug("%s", msg)

    def info(self, msg):
        log.debug("%s", msg)

    def warning(self, msg):
        if clean_error(msg):
            log.warning("%s", clean_error(msg))

    def error(self, msg):
        if clean_error(msg):
            log.error("%s", clean_error(msg))


class _Tracker:
    """Transforme les hooks de yt-dlp en une progression unique pour un élément de la file."""

    def __init__(self, on_update, cancel_event, finish_event):
        self.on_update = on_update
        self.cancel_event = cancel_event
        self.finish_event = finish_event   # direct : arrêter l'enregistrement et garder le fichier
        self.sizes = []   # taille attendue de chaque fichier (vidéo, audio)
        self.index = 0    # fichier en cours
        self.live = None  # infos yt-dlp du direct enregistré (None : ce n'est pas un direct)
        self._lock = threading.Lock()

    def check_cancel(self):
        if self.cancel_event.is_set():
            raise Cancelled()

    def set_formats(self, formats):
        self.sizes = [f.get("filesize") or f.get("filesize_approx") for f in formats]
        self.index = 0

    def file_growing(self, index, size):
        """
        ffmpeg télécharge lui-même (direct, certains flux) et yt-dlp ne donne aucune progression :
        on montre au moins la taille du fichier. `index` : fichier observé, peut-être fini entre-temps.
        """
        with self._lock:
            if size and index == self.index:
                self.on_update(phase="download", step="", progress=None, downloaded=size, total=None, speed=None,
                               eta=None, file_index=index + 1, file_count=max(1, len(self.sizes)))

    def progress_hook(self, d):
        self.check_cancel()
        status = d.get("status")
        count = max(1, len(self.sizes))
        if status == "downloading":
            if self.live and self.finish_event.is_set():
                raise RecordingStopped()
            current = d.get("downloaded_bytes") or 0
            current_total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if count > 1 and self.index < count and all(self.sizes):
                sizes = list(self.sizes)
                if current_total:
                    sizes[self.index] = current_total
                total = sum(sizes)
                done = sum(sizes[:self.index]) + current
            else:
                total, done = current_total, current
            progress = min(1.0, done / total) if total else None
            speed = d.get("speed")
            # le fichier peut dépasser la taille annoncée, qui n'est parfois qu'une estimation
            eta = max(0, total - done) / speed if (speed and total) else d.get("eta")
            self.on_update(phase="download", step="", progress=progress, downloaded=done, total=total,
                           speed=speed, eta=eta, file_index=min(self.index + 1, count), file_count=count)
        elif status == "finished":
            if self.index < len(self.sizes):
                self.sizes[self.index] = d.get("total_bytes") or d.get("downloaded_bytes") or self.sizes[self.index]
            with self._lock:
                self.index += 1

    def postprocessor_hook(self, d):
        self.check_cancel()
        name = str(d.get("postprocessor"))
        step = "finish" if name.startswith("Fixup") else PP_STEPS.get(name)
        if step and d.get("status") == "started":
            self.on_update(phase="process", step=step, progress=None, speed=None, eta=None)

    def processing(self, step, progress, eta=None):
        self.on_update(phase="process", step=step, progress=progress, speed=None, eta=eta)


class _UsableFormatsPP(PostProcessor):
    """
    Exécuté avant le choix des formats : écarte ceux que Glane ne peut pas télécharger.
      - « websocket_frag » (certains directs) : à la fin, yt-dlp envoie un signal d'arrêt à son propre
        processus, donc à Glane, qui se fermait d'un coup ; et ce téléchargement ignore le proxy ;
      - avec Tor ou un proxy, ceux qui l'ignorent (ftp://, rtmp://...).
    """

    @classmethod
    def pp_key(cls):
        return "UsableFormats"

    def run(self, info):
        if info.get("_type", "video") != "video":  # simple lien d'une playlist
            return [], info
        formats = info.get("formats")
        candidates = [info] if formats is None else formats  # adresse unique : pas de liste de formats
        reason = None
        usable = []
        for fmt in candidates:
            if fmt.get("protocol") == "websocket_frag":
                reason = reason or t("err.live_unsupported")
            elif self.get_param("proxy") and net.bypasses_proxy(fmt.get("url")):
                reason = t("err.bypasses_proxy")
            else:
                usable.append(fmt)
        if reason and not usable:
            raise DownloadFailed(reason, "local")
        if formats is not None:
            info["formats"] = usable
        return [], info


def output_template(folder, title):
    """
    Nom du fichier, sous la forme voulue par yt-dlp : le titre, coupé à 150 octets. Moins si le dossier
    est profond : Windows refuse les chemins de plus de 259 caractères, et les fichiers partiels ont un
    nom plus long que le fichier final (« titre.f137.mp4.part-Frag123.part »).
    """
    limit = 150
    if sys.platform == "win32":
        limit = max(40, min(limit, 259 - len(folder) - 60))
    return f"{'_' if RESERVED_NAMES.match(title) else ''}%(title).{limit}B.%(ext)s"


class _PrepareJobPP(PostProcessor):
    """
    Exécuté juste après le choix des formats, avant le téléchargement :
      - mémorise les formats choisis (pour reprendre exactement les mêmes après une pause)
      - remonte le titre / la durée / la miniature / la vraie qualité à la file d'attente
      - choisit le nom du fichier, une fois le titre connu
      - signale un direct : il s'enregistre jusqu'à ce qu'on l'arrête
    `picky` : lève LowerQuality si la qualité annoncée par la recherche manque.
    """

    def __init__(self, ydl, item, tracker, picky=False):
        super().__init__(ydl)
        self.item = item
        self.tracker = tracker
        self.picky = picky

    @classmethod
    def pp_key(cls):
        return "PrepareJob"

    def check_quality(self, formats):
        """
        YouTube ne donne pas toujours toutes les qualités : une vidéo choisie en 1080p arrivait parfois en
        360p, toujours affichée « 1080p ». Faute de mieux, on la prend, mais en disant sa vraie qualité.
        """
        spec = self.item.spec
        found, expected = presets.resolution(formats), spec.get("expected")
        if spec["kind"] != "video" or not found:
            return
        label, instead_of = presets.quality_label(formats), None
        if expected and found < expected * 0.95:  # (1072 au lieu de 1080 : la même qualité)
            if self.picky:
                raise LowerQuality(label)
            instead_of = presets.resolution_label(expected)
        self.item.spec = {**spec, "label": presets.make_label(spec["preset"], label), "instead_of": instead_of}

    def run(self, info):
        formats = info.get("requested_formats") or [info]
        self.tracker.set_formats(formats)
        part = self.item.part
        if part and part["id"] != info.get("id") and self.item.title != info.get("title"):
            raise DownloadFailed(t("err.page_changed"), "local")  # ce n'est plus la vidéo choisie
        self.check_quality(formats)
        if part or info.get("playlist_index") is None:  # une seule vidéo (cas normal)
            if info.get("format_id"):
                self.item.format_id = str(info["format_id"])
            updates = {"duration": info.get("duration") or self.item.duration}
            if self.item.keep_title:
                info["title"] = self.item.title  # sert aussi au nom du fichier
            elif info.get("title"):
                updates["title"] = info["title"]
            if info.get("thumbnail") and not self.item.thumbnail:
                updates["thumbnail"] = info["thumbnail"]
            self.tracker.on_update(**updates)
        params = self._downloader.params
        params["outtmpl"]["default"] = output_template(params["paths"]["home"], str(info["title"]))
        if info.get("is_live"):
            if self.tracker.finish_event.is_set() and not self.tracker.live:
                raise RecordingStopped()  # arrêt demandé avant même de commencer
            self.tracker.live = dict(info)
            self.tracker.on_update(live=True, downloaded=0, total=None)
            # Un direct ne se reprend pas : reconnecté, yt-dlp recommencerait le fichier à zéro et
            # perdrait ce qui est enregistré. Mieux vaut s'arrêter là (voir Downloader._run).
            params["retries"] = 0
        return [], info


class _CompatRecodePP(FFmpegPostProcessor):
    """
    Preset "MP4 (compatible)" : garantit H.264 + AAC dans un conteneur MP4.
    Seuls les flux qui ne sont pas déjà au bon codec sont réencodés ; on lance
    ffmpeg nous-mêmes pour afficher la progression et pouvoir l'interrompre.
    """

    def __init__(self, ydl, tracker):
        super().__init__(ydl)
        self.tracker = tracker

    @classmethod
    def pp_key(cls):
        return "CompatRecode"

    def probe(self, path, info):
        """(codec vidéo, format de pixel, codec audio, durée) du fichier."""
        try:
            meta = self.get_metadata_object(path)
        except Exception as e:  # ffprobe absent : on se fie aux infos de yt-dlp
            log.warning("ffprobe indisponible (%s)", e)
            vcodec, acodec = info.get("vcodec"), info.get("acodec")
            return (None if vcodec == "none" else vcodec, None,
                    None if acodec == "none" else acodec, info.get("duration"))
        vcodec = pix_fmt = acodec = None
        for stream in meta.get("streams", []):
            if stream.get("codec_type") == "video" and not vcodec:
                if (stream.get("disposition") or {}).get("attached_pic"):
                    continue
                vcodec, pix_fmt = stream.get("codec_name"), stream.get("pix_fmt")
            elif stream.get("codec_type") == "audio" and not acodec:
                acodec = stream.get("codec_name")
        try:
            duration = float(meta.get("format", {}).get("duration"))
        except (TypeError, ValueError):
            duration = info.get("duration")
        return vcodec, pix_fmt, acodec, duration

    def run(self, info):
        path = info["filepath"]
        vcodec, pix_fmt, acodec, duration = self.probe(path, info)
        recode_video = bool(vcodec) and not (presets.is_h264(vcodec) and pix_fmt in (None, "yuv420p", "yuvj420p"))
        recode_audio = bool(acodec) and not (presets.is_aac(acodec) or acodec == "mp3")
        stem, ext = os.path.splitext(path)
        if not recode_video and not recode_audio and ext.lower() == ".mp4":
            return [], info

        self.check_version()
        output = f"{stem}.recode.mp4"
        cmd = [self.executable, "-y", "-hide_banner", "-loglevel", "error", "-nostdin", "-nostats",
               "-progress", "pipe:1", "-i", self._ffmpeg_filename_argument(path),
               "-map", "0:v:0?", "-map", "0:a:0?", "-dn", "-sn"]
        if recode_video:
            cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
        else:
            cmd += ["-c:v", "copy"]
        cmd += ["-c:a", "aac", "-b:a", "192k"] if recode_audio else ["-c:a", "copy"]
        cmd += ["-movflags", "+faststart", self._ffmpeg_filename_argument(output)]
        self.write_debug(f"ffmpeg command line: {cmd}")

        step = "recode" if recode_video else ("convert" if recode_audio else "remux")
        self.tracker.processing(step, 0.0 if duration else None)
        started = time.monotonic()
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as errors:
            proc = Popen(cmd, text=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors)
            try:
                for line in proc.stdout:
                    self.tracker.check_cancel()
                    key, _, value = line.strip().partition("=")
                    if key in ("out_time_us", "out_time_ms") and duration and value.lstrip("-").isdigit():
                        progress = min(1.0, max(0.0, int(value) / 1_000_000 / duration))
                        elapsed = time.monotonic() - started
                        eta = elapsed / progress * (1 - progress) if progress > 0.01 else None
                        self.tracker.processing(step, progress, eta)
                returncode = proc.wait()
            except BaseException:
                proc.kill()
                proc.wait()
                _remove_file(output)
                raise
            errors.seek(0)
            stderr = errors.read().strip()

        if returncode != 0:
            _remove_file(output)
            if "Unknown encoder" in stderr:
                raise PostProcessingError(t("err.encoder"))
            raise PostProcessingError(t("err.recode", v=stderr.splitlines()[-1] if stderr else returncode))

        new_path = f"{stem}.mp4"
        paths.replace(output, new_path)
        if os.path.abspath(new_path) != os.path.abspath(path):
            _remove_file(path)
        info["filepath"] = new_path
        info["ext"] = "mp4"
        return [], info


class _SafeEmbedThumbnailPP(EmbedThumbnailPP):
    """Une miniature impossible à intégrer ne doit pas faire échouer le téléchargement."""

    @classmethod
    def pp_key(cls):
        return "EmbedThumbnail"

    def run(self, info):
        try:
            return super().run(info)
        except DownloadCancelled:
            raise
        except Exception as e:
            log.warning("Miniature non intégrée : %s", clean_error(e))
            return [], info


def _remove_file(path):
    try:
        os.remove(path)
    except OSError:
        pass


def temp_dir_for(dest_dir, item_id):
    """Dossier des fichiers partiels d'un téléchargement (dans le dossier de destination)."""
    folder = os.path.join(dest_dir, TEMP_DIR_NAME, item_id)
    legacy = os.path.join(dest_dir, LEGACY_TEMP_DIR_NAME, item_id)
    if os.path.isdir(legacy) and not os.path.isdir(folder):
        return legacy  # téléchargement mis en pause avant le changement de nom : on le reprend
    return folder


def make_temp_dir(dest_dir, item_id):
    """Crée le dossier des fichiers partiels (caché sous Windows, comme sous Linux / macOS)."""
    folder = temp_dir_for(dest_dir, item_id)
    os.makedirs(folder, exist_ok=True)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(os.path.dirname(folder), 0x02)  # caché
        except Exception:
            pass
    return folder


def remove_partial_files(folder, format_id):
    """
    Avant de remplacer le format `format_id` : efface les fichiers commencés, que yt-dlp continuerait avec
    les données du nouveau. Rien à craindre avec plusieurs formats (« 137+140 ») : leur nom est dans
    celui des fichiers (« titre.f137.mp4.part »).
    """
    if "+" in format_id:
        return
    try:
        for name in os.listdir(folder):
            if re.search(r"\.(part(-Frag\d+(\.part)?)?|ytdl)$", name):
                os.remove(os.path.join(folder, name))
    except OSError as e:
        raise local_failure(e) from e


def remove_temp_dir(dest_dir, item_id):
    """Supprime les fichiers partiels d'un téléchargement (et le dossier parent s'il est vide)."""
    shutil.rmtree(temp_dir_for(dest_dir, item_id), ignore_errors=True)
    for name in (TEMP_DIR_NAME, LEGACY_TEMP_DIR_NAME):
        try:
            os.rmdir(os.path.join(dest_dir, name))
        except OSError:  # pas vide (autres téléchargements en pause) ou inexistant
            pass


_move_lock = threading.Lock()


def move_unique(source, dest_dir, name=None):
    """Déplace sans jamais écraser : "Titre (2).mp4" si "Titre.mp4" existe déjà."""
    stem, ext = os.path.splitext(name or os.path.basename(source))
    # un seul déplacement à la fois : deux téléchargements finis en même temps trouvaient le
    # même nom libre, et le second effaçait le fichier du premier
    with _move_lock:
        target = os.path.join(dest_dir, stem + ext)
        n = 2
        while os.path.exists(target):
            target = os.path.join(dest_dir, f"{stem} ({n}){ext}")
            n += 1
        paths.replace(source, target)
    return target


def _is_mpegts(path):
    """Contenu MPEG-TS (enregistrement brut de la plupart des directs) : un octet 0x47 tous les 188 octets."""
    with open(path, "rb") as f:
        start = f.read(189)
    return start[:1] == start[188:189] == b"G"


def worth_keeping(size, stopped):
    """Enregistrement à garder ? Dès qu'il contient quelque chose si on l'a arrêté, sinon à partir de MIN_RECORDING."""
    return size >= (10_000 if stopped else MIN_RECORDING)


def keep_recording(dest_dir, item_id, stopped=False):
    """
    Sauve l'enregistrement d'un direct qui n'a pas pu être fini (conversion impossible, Glane arrêté
    brutalement...) : déplace le fichier brut dans le dossier de destination. Renvoie son chemin, ou
    None s'il n'y a rien à garder. Lève OSError si le déplacement échoue (disque débranché...).
    """
    candidates = []
    with os.scandir(temp_dir_for(dest_dir, item_id)) as entries:
        for entry in entries:
            stem, ext = os.path.splitext(entry.name.removesuffix(".part"))
            if entry.is_file() and ext.lower() not in IMAGE_EXTS and not stem.endswith(UNFINISHED):
                candidates.append((entry.stat().st_size, entry.path, stem, ext))
    size, source, stem, ext = max(candidates, default=(0, "", "", ""))
    if not worth_keeping(size, stopped):
        return None
    if _is_mpegts(source):  # nommé .mp4 par yt-dlp, qui comptait le convertir ensuite
        ext = ".ts"
    path = move_unique(source, dest_dir, stem + ext)
    remove_temp_dir(dest_dir, item_id)
    return path


# ffmpeg ne sait pas utiliser un proxy SOCKS (Tor, ou celui de l'utilisateur) : quand yt-dlp
# lui confie un téléchargement (directs, certains flux HLS), il ignorait le proxy et allait
# chercher la vidéo en direct, avec la vraie adresse IP. On lui donne donc toujours un proxy
# HTTP explicite (-http_proxy) : celui de Tor (son tunnel HTTP), celui de l'utilisateur s'il
# est HTTP, sinon cette impasse : le téléchargement échoue au lieu de révéler l'adresse IP.
# (Seule une variable no_proxy du système, rare sous Windows, pourrait encore l'en dispenser.)
FFMPEG_DEAD_END_PROXY = "http://127.0.0.1:9"


def ffmpeg_proxy(proxy, tor_tunnel=None):
    """Proxy HTTP à imposer à ffmpeg pour ce proxy (None : connexion directe demandée)."""
    if not proxy:
        return None
    if tor_tunnel:
        return tor_tunnel
    if proxy.lower().startswith("http://"):
        return proxy
    return FFMPEG_DEAD_END_PROXY


class Downloader:
    def __init__(self, settings, ffmpeg_proxy_for=None):
        self.settings = settings
        # proxy -> proxy HTTP pour ffmpeg (Network.ffmpeg_proxy connaît le tunnel de Tor)
        self.ffmpeg_proxy_for = ffmpeg_proxy_for or ffmpeg_proxy
        self._sim_ydl = None
        self._sim_lock = threading.Lock()

    # ------------------------------------------------------------- options
    def has_ffmpeg(self):
        return bool(paths.find_ffmpeg())

    def base_opts(self, proxy=None):
        """Options yt-dlp communes à la recherche et au téléchargement."""
        opts = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "color": "no_color",
            "logger": _Logger(),
            "socket_timeout": 30,
            **net.tls_opts(),
        }
        if proxy:  # None = connexion directe (ou proxy système)
            opts["proxy"] = proxy
            # ffmpeg aussi, quand yt-dlp lui confie un téléchargement : jamais en direct
            opts["external_downloader_args"] = {"ffmpeg_i": ["-http_proxy", self.ffmpeg_proxy_for(proxy)]}
        ffmpeg = paths.find_ffmpeg()
        if ffmpeg:
            opts["ffmpeg_location"] = ffmpeg
        runtimes = paths.find_js_runtimes()
        if runtimes:  # nécessaires à yt-dlp pour YouTube
            opts["js_runtimes"] = {name: {"path": path} for name, path in runtimes.items()}
        return opts

    # ------------------------------------------------------------ recherche
    def get_infos(self, url, proxy=None, playlist=False):
        """
        Récupère les infos d'une vidéo, ou d'une playlist (extraction "à plat" :
        on liste seulement les vidéos, sans interroger chacune d'elles).
        """
        opts = self.base_opts(proxy)
        opts.update({
            "noplaylist": not playlist,
            "extract_flat": "in_playlist",
            "skip_download": True,
        })
        self._check_url(url, proxy)
        try:
            with ytdlp.supervised(proxy), ytdlp.Ydl(opts) as ydl:
                ydl.add_post_processor(_UsableFormatsPP(ydl), when="pre_process")
                info = ydl.extract_info(url, download=False)
                if info is None:
                    raise DownloadFailed(t("search.failed"))
                return info
        except DownloadFailed:
            raise
        except Exception as e:
            log.info("Recherche échouée pour %s : %s", url, e)
            raise failure(e) from e

    @staticmethod
    def _check_url(url, proxy):
        if proxy and net.bypasses_proxy(url):
            raise DownloadFailed(t("err.bypasses_proxy"), "local")

    def youtube_video_exists(self, video_id, proxy=None):
        """
        Demande à YouTube si la vidéo existe : True / False, ou None si on ne sait pas.
        D'abord sa miniature (serveur d'images de YouTube, qui ne filtre pas les sorties
        Tor), puis oEmbed (petite API d'intégration) si la miniature ne répond pas.
        Passe par `proxy`, comme la recherche : jamais en direct si elle passait par Tor.
        """
        oembed = YOUTUBE_OEMBED + urllib.parse.urlencode(
            {"format": "json", "url": f"https://www.youtube.com/watch?v={video_id}"})
        for url, missing in ((YOUTUBE_THUMBNAIL.format(id=video_id), ("404",)), (oembed, ("400", "404"))):
            try:
                net.http_get(url, proxy=proxy, timeout=15, max_bytes=1024 * 1024)
                return True
            except net.NetError as e:
                if any(f"HTTP Error {code}" in str(e) for code in missing):
                    return False
                log.info("Pas de réponse nette de %s pour %s : %s", url.split("/")[2], video_id, e)
        return None

    def simulate(self, info, spec):
        """
        Formats que yt-dlp choisirait pour cette spec, sans rien télécharger
        (sert à estimer la taille et à savoir si un réencodage sera nécessaire).
        """
        options = presets.format_options(spec)
        with self._sim_lock:
            if self._sim_ydl is None:
                # Aucune connexion ici : yt-dlp essaie sinon de télécharger les formats dont il doute
                # (TikTok, vidéos YouTube récentes), et le faisait en direct même avec Tor.
                self._sim_ydl = ytdlp.Ydl({"quiet": True, "no_warnings": True, "logger": net._Quiet(),
                                           "check_formats": False, "proxy": FFMPEG_DEAD_END_PROXY})
            ydl = self._sim_ydl
            ydl.params["format"] = options["format"]
            ydl.params["format_sort"] = options["format_sort"]
            ydl.params["merge_output_format"] = options.get("merge_output_format")
            try:
                ydl.format_selector = ydl.build_format_selector(options["format"])
                candidate = copy.deepcopy(info)
                candidate.pop("requested_formats", None)  # sélection de la recherche initiale
                if candidate.get("formats"):  # « __working » : résultat des essais faits par la recherche
                    candidate["formats"] = [f for f in candidate["formats"] if f.get("__working") is not False]
                result = ydl.process_video_result(candidate, download=False)
            except Exception:
                return None
        if not result:
            return None
        return result.get("requested_formats") or [result]

    def get_image(self, url, proxy=None):
        """Télécharge une miniature (par le même proxy que le reste : pas de fuite hors Tor)."""
        try:
            return net.http_get(url, proxy=proxy, timeout=15, max_bytes=16 * 1024 * 1024)
        except net.NetError as e:
            log.info("Miniature indisponible : %s", e)
            return None

    # -------------------------------------------------------- téléchargement
    def download(self, item, proxy, cancel_event, on_update):
        """
        Télécharge un élément de la file et renvoie le chemin du fichier final.

        - `cancel_event` : quand il est levé, le téléchargement s'arrête aussitôt
          (exception Cancelled). Les fichiers partiels restent dans le dossier
          temporaire de l'élément : relancer download() reprend où on en était.
        - `item.finish_event` : pour un direct, arrête l'enregistrement et garde le fichier.
          Avec `cancel_event` en plus, le fichier est gardé tel quel, sans conversion.
        - `on_update(**champs)` : appelé pour mettre à jour la progression.
        """
        if not self.has_ffmpeg() and item.spec["preset"] not in ("direct", "original"):
            raise DownloadFailed(t("err.ffmpeg"), "local")
        self._check_url(item.url, proxy)

        tracker = _Tracker(on_update, cancel_event, item.finish_event)
        try:
            temp_dir = make_temp_dir(item.dest_dir, item.id)
        except OSError as e:
            raise local_failure(e) from e

        on_update(phase="extract", step="", progress=None, speed=None, eta=None, live=False)
        done = threading.Event()
        with ytdlp.supervised(proxy) as programs:
            watcher = threading.Thread(target=self._watch, args=(programs, tracker, done), daemon=True,
                                       name=f"watch-{item.id}")
            watcher.start()
            try:
                return self._download(item, proxy, tracker, temp_dir)
            finally:
                done.set()
                watcher.join(5)

    @staticmethod
    def _watch(programs, tracker, done):
        """
        Pendant un téléchargement, dans son propre thread : yt-dlp attend la fin de ffmpeg sans appeler
        ses hooks, qui ne peuvent alors ni l'arrêter, ni suivre ce qu'il télécharge.
        """
        deadline = None
        while not done.wait(WATCH_SECONDS):
            if tracker.cancel_event.is_set():
                programs.stop()
                return
            index = tracker.index
            process, path = programs.download()
            if process is None:
                continue
            if not (tracker.live and tracker.finish_event.is_set()):
                try:
                    tracker.file_growing(index, os.path.getsize(path))
                except OSError:  # pas encore créé
                    pass
            elif deadline is None:
                deadline = time.monotonic() + FINISH_SECONDS
                ytdlp.finish(process)
            elif time.monotonic() > deadline:  # ffmpeg attend le réseau : ce qui est enregistré suffit
                ytdlp.kill(process)

    def _download(self, item, proxy, tracker, temp_dir):
        pinned, picky = bool(item.format_id), True
        try:
            while True:
                try:
                    info, cut = self._run(item, proxy, tracker, temp_dir, pinned, picky and not pinned)
                    break
                except LowerQuality as e:
                    log.info("Qualité annoncée absente (%s proposé) : nouvel essai", e)
                    picky = False
                except DownloadFailed as e:
                    # Les formats mémorisés avant la pause n'existent plus : on en rechoisit
                    if not (pinned and "format is not available" in str(e).lower()):
                        raise
                    remove_partial_files(temp_dir, item.format_id)
                    item.format_id, pinned = None, False
            final_path = self._collect_result(info, item.dest_dir)
        except (Cancelled, DownloadFailed) as e:
            return self._keep_raw_recording(item, tracker, e)
        remove_temp_dir(item.dest_dir, item.id)
        if cut:
            reason = explain(cut).rstrip(".")
            raise DownloadFailed(t("err.live_cut", v=reason, f=os.path.basename(final_path)), "local") from cut
        return final_path

    @staticmethod
    def _keep_raw_recording(item, tracker, error):
        """
        Direct enregistré mais pas fini (conversion impossible, Glane qui se ferme...) : on garde le
        fichier brut. Relève `error` si ce n'est pas un direct ou s'il n'y a rien à garder.
        """
        stopped = tracker.finish_event.is_set()
        if not tracker.live or (isinstance(error, Cancelled) and not stopped):
            raise error
        try:
            path = keep_recording(item.dest_dir, item.id, stopped)
        except OSError as e:
            log.warning("Enregistrement non déplacé : %s", e)
            raise error from e
        if not path:  # arrêté avant d'avoir rien enregistré : simplement en pause
            raise Cancelled() if stopped else error
        if isinstance(error, Cancelled):
            return path
        raise DownloadFailed(t("err.live_raw", v=explain(error), f=os.path.basename(path)), "local") from error

    def _run(self, item, proxy, tracker, temp_dir, pinned, picky):
        spec = item.spec
        options = presets.format_options(spec)
        final_ext = presets.target_ext(spec)
        opts = self.base_opts(proxy)
        opts.update({
            "format": item.format_id if pinned else options["format"],
            "format_sort": [] if pinned else options["format_sort"],
            # Tout se passe dans le dossier temporaire de l'élément : aucun risque de
            # collision avec les fichiers de l'utilisateur ou un autre téléchargement.
            "paths": {"home": temp_dir},  # (nom du fichier : voir _PrepareJobPP)
            "noplaylist": True,
            "continuedl": True,         # reprend les fichiers .part
            "updatetime": False,        # date du fichier = date du téléchargement
            "retries": 10,
            "fragment_retries": 10,
            # corrige le conteneur (HLS...) même si le fichier a été téléchargé avant une pause
            "fixup": "force",
            "progress_hooks": [tracker.progress_hook],
            "postprocessor_hooks": [tracker.postprocessor_hook],
        })
        if options.get("merge_output_format"):
            opts["merge_output_format"] = options["merge_output_format"]
        if final_ext:
            opts["final_ext"] = final_ext
        embed_thumbnail = self._can_embed_thumbnail(spec)
        if embed_thumbnail:
            opts["writethumbnail"] = True
        if item.part:  # une vidéo parmi celles d'une page : la même extraction que la recherche, et elle seule
            opts["noplaylist"] = not item.part["playlist"]
            opts["playlist_items"] = str(item.part["index"])

        cut = None  # direct coupé avant la fin : erreur à signaler, une fois le fichier fini
        try:
            with ytdlp.Ydl(opts) as ydl:
                ydl.add_post_processor(_UsableFormatsPP(ydl), when="pre_process")
                ydl.add_post_processor(_PrepareJobPP(ydl, item, tracker, picky), when="video")
                for pp in self._postprocessors(ydl, spec, tracker, embed_thumbnail):
                    ydl.add_post_processor(pp, when="post_process")
                try:
                    info = ydl.extract_info(item.url, download=True)
                    tracker.check_cancel()
                except Exception as e:
                    reason = failure(e)
                    info = self._finish_recording(ydl, tracker)
                    if not info:
                        raise
                    if not tracker.finish_event.is_set():
                        cut = reason
        except DownloadFailed:
            raise
        except DownloadCancelled:
            raise Cancelled() from None
        except Exception as e:
            if tracker.cancel_event.is_set():
                raise Cancelled() from None
            log.info("Téléchargement échoué pour %s : %s", item.url, e)
            if proxy and self.ffmpeg_proxy_for(proxy) == FFMPEG_DEAD_END_PROXY and "ffmpeg exited" in str(e):
                # flux confié à ffmpeg, bloqué pour ne pas sortir en direct (voir FFMPEG_DEAD_END_PROXY)
                raise DownloadFailed(t("err.ffmpeg_socks"), "local") from e
            raise failure(e) from e
        if not info:
            raise DownloadFailed(t("err.no_file"), "local")
        if item.part and info.get("entries") == []:
            raise DownloadFailed(t("err.page_changed"), "local")  # la page contient moins de vidéos
        return info, cut

    @staticmethod
    def _finish_recording(ydl, tracker):
        """
        Enregistrement d'un direct arrêté avant la fin (coupure, arrêt demandé...) : le fichier partiel
        est utilisable. On le donne à yt-dlp comme un fichier déjà téléchargé, pour qu'il le finisse
        normalement (conversion, métadonnées...). Renvoie ses infos, None s'il n'y a rien à garder.
        """
        info = tracker.live
        if not info or tracker.cancel_event.is_set():
            return None
        path = ydl.prepare_filename(info)
        try:
            if not worth_keeping(os.path.getsize(path + ".part"), tracker.finish_event.is_set()):
                return None
            paths.replace(path + ".part", path)
        except OSError:  # rien d'enregistré (ou enregistrement déjà fini : c'est la suite qui a échoué)
            return None
        ydl.process_info(info)
        return {"requested_downloads": [info]}

    def _can_embed_thumbnail(self, spec):
        if not self.settings.get("embed_thumbnail") or not self.has_ffmpeg():
            return False
        ext = presets.target_ext(spec)
        if ext not in presets.THUMBNAIL_EXTS:
            return False
        if ext in presets.THUMBNAIL_NEEDS_MUTAGEN:
            try:
                import mutagen  # noqa: F401
            except ImportError:
                return False
        return True

    def _postprocessors(self, ydl, spec, tracker, embed_thumbnail):
        """Post-traitements ffmpeg, dans l'ordre où ils doivent s'exécuter."""
        if not self.has_ffmpeg():
            return []
        pps = []
        preset = spec["preset"]
        if spec["kind"] == "audio":
            codec = "best" if preset == "original" else preset
            pps.append(ytdlp.ExtractAudioPP(ydl, preferredcodec=codec,
                                            preferredquality=presets.audio_quality(spec)))
        elif preset == "mp4":
            pps.append(_CompatRecodePP(ydl, tracker))
        elif preset == "mkv":
            pps.append(ytdlp.VideoRemuxerPP(ydl, preferedformat="mkv"))
        if self.settings.get("embed_metadata"):
            pps.append(FFmpegMetadataPP(ydl, add_metadata=True, add_chapters=True))
        if embed_thumbnail:
            pps.append(_SafeEmbedThumbnailPP(ydl, already_have_thumbnail=False))
        return pps

    @staticmethod
    def _collect_result(info, dest_dir):
        """Déplace le(s) fichier(s) terminé(s) vers le dossier de destination."""
        videos = [info]
        if info.get("_type") in ("playlist", "multi_video"):
            videos = [entry for entry in (info.get("entries") or []) if entry]
        final_paths = []
        for video in videos:
            for download in video.get("requested_downloads") or []:
                path = download.get("filepath")
                if path and os.path.isfile(path):
                    try:
                        final_paths.append(move_unique(path, dest_dir))
                    except OSError as e:
                        raise local_failure(e) from e
        if not final_paths:
            raise DownloadFailed(t("err.no_file"), "local")
        return final_paths[-1]
