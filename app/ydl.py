# yt-dlp adapté à Glane : ce qu'il faut changer à l'intérieur de yt-dlp pour que Tor / le proxy soit
# toujours respecté et que les programmes qu'il lance (ffmpeg...) puissent être arrêtés.
import contextlib
import os
import threading

from yt_dlp import YoutubeDL
from yt_dlp.networking.exceptions import TransportError
from yt_dlp.postprocessor import FFmpegExtractAudioPP, FFmpegVideoRemuxerPP
from yt_dlp.utils import DownloadCancelled, Popen, prepend_extension

from app import net
from app.i18n import t


class Ydl(YoutubeDL):
    """YoutubeDL qui, avec un proxy, refuse les adresses qui l'ignoreraient au lieu d'y aller en direct."""

    def urlopen(self, req):
        url = req if isinstance(req, str) else getattr(req, "url", None) or req.full_url
        if self.params.get("proxy") and net.bypasses_proxy(url):
            raise TransportError(t("err.bypasses_proxy"))
        return super().urlopen(req)


# ------------------------------------------------- programmes lancés par yt-dlp
# yt-dlp lance ffmpeg (directs, fusions, conversions...) et attend qu'il ait fini, sans appeler
# ses hooks : une pause, un retrait ou la fermeture de Glane restaient sans effet, et ffmpeg
# continuait parfois après la fermeture. Toute l'exécution passe par la classe Popen de yt-dlp :
# on y note les ffmpeg lancés, pour pouvoir les arrêter.
_local = threading.local()   # .programs : programmes suivis dans ce thread

# Programmes auxquels yt-dlp ne donne pas le proxy : avec Tor ou un proxy, il les croit absents.
NO_PROXY_PROGRAMS = ("phantomjs", "rtmpdump", "mplayer", "mpv")
# Code de sortie de ffmpeg quand le disque est plein : -28 (ENOSPC), vu de Linux puis de Windows
NO_SPACE_CODES = (228, 4294967268)


class Programs:
    """Programmes lancés par yt-dlp pendant un téléchargement (ou une recherche)."""

    def __init__(self, proxied=False):
        self.proxied = proxied
        self.last = None    # dernier ffmpeg lancé
        self._working = []  # ffmpeg en train de télécharger ou de convertir
        self._stopped = False
        self._lock = threading.Lock()

    def check(self, args):
        """Avant de lancer un programme : refuse ceux qui se connecteraient sans le proxy."""
        if self._stopped:
            raise DownloadCancelled
        program = args if isinstance(args, str) else str(args[0])
        name = os.path.splitext(os.path.basename(program))[0].lower()
        if self.proxied and name in NO_PROXY_PROGRAMS:
            raise FileNotFoundError(f"{name} ne sait pas passer par le proxy")

    def add(self, process):
        # Seulement ffmpeg au travail (-i fichier) : les autres finissent seuls, très vite. Arrêter
        # une simple question (ffmpeg -bsfs) ferait croire à yt-dlp que ffmpeg n'est pas installé.
        if isinstance(process.args, str) or "-i" not in process.args:
            return
        with self._lock:
            self.last = process
            self._working = [p for p in self._working if p.poll() is None] + [process]
            stopped = self._stopped
        if stopped:
            kill(process)

    def _running(self):
        with self._lock:
            return [p for p in self._working if p.poll() is None]

    def stop(self):
        """Arrête tout de suite ce qui tourne ; plus rien ne pourra être lancé."""
        with self._lock:
            self._stopped = True
        for process in self._running():
            kill(process)

    def download(self):
        """(ffmpeg, fichier) quand yt-dlp lui a confié le téléchargement lui-même, sinon (None, None)."""
        for process in self._running():
            target = str(process.args[-1])
            if target.startswith("file:") and target.endswith(".part"):
                return process, target[len("file:"):]
        return None, None


def kill(process):
    with contextlib.suppress(OSError):  # déjà en train de s'arrêter
        process.kill()


def finish(process):
    """Demande à ffmpeg de terminer proprement son fichier (touche « q »), comme le fait yt-dlp pour un direct."""
    try:
        process.stdin.write(b"q")
        process.stdin.flush()
    except (OSError, ValueError, AttributeError):  # déjà terminé, ou sans entrée : arrêt net
        kill(process)


@contextlib.contextmanager
def supervised(proxy):
    """Suit les programmes que yt-dlp lance dans ce thread pendant ce bloc."""
    previous = getattr(_local, "programs", None)
    programs = _local.programs = Programs(proxied=bool(proxy))
    try:
        yield programs
    finally:
        _local.programs = previous


def disk_full():
    """
    Le dernier ffmpeg lancé par yt-dlp dans ce thread s'est-il arrêté faute de place ? Son message
    n'arrive pas jusqu'à nous : yt-dlp n'en garde que la fin (« Conversion failed! »).
    """
    programs = getattr(_local, "programs", None)
    return bool(programs and programs.last and programs.last.returncode in NO_SPACE_CODES)


_popen_init = Popen.__init__


def _tracked_init(self, args, *remaining, **kwargs):
    programs = getattr(_local, "programs", None)
    if programs:
        programs.check(args)
    _popen_init(self, args, *remaining, **kwargs)
    if programs:
        programs.add(self)


Popen.__init__ = _tracked_init


# ------------------------------------------------------ conversions interrompues
class _WholeFiles:
    """
    Certaines conversions de yt-dlp écrivent directement sous le nom final. Interrompues (pause, arrêt
    de l'ordinateur...), elles laissaient un fichier tronqué, que la reprise prenait pour le résultat.
    Ici ffmpeg écrit à côté, et le fichier ne prend son nom qu'une fois complet.
    """

    def real_run_ffmpeg(self, input_path_opts, output_path_opts, **kwargs):
        partial = [(prepend_extension(path, "partial") if path else path, opts) for path, opts in output_path_opts]
        try:
            result = super().real_run_ffmpeg(input_path_opts, partial, **kwargs)
            for (written, _), (path, _) in zip(partial, output_path_opts):
                if path:
                    os.replace(written, path)
            return result
        except BaseException:
            for written, _ in partial:
                if written:
                    with contextlib.suppress(OSError):
                        os.remove(written)
            raise


# Les noms comptent : yt-dlp en tire celui de l'étape (« ExtractAudio »), voir PP_STEPS dans downloader.py
class ExtractAudioPP(_WholeFiles, FFmpegExtractAudioPP):
    pass


class VideoRemuxerPP(_WholeFiles, FFmpegVideoRemuxerPP):
    pass
