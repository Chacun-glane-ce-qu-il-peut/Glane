# yt-dlp adapté à Glane : ce qu'il faut changer à l'intérieur de yt-dlp pour que Tor / le proxy soit
# toujours respecté, que les programmes qu'il lance (ffmpeg...) puissent être arrêtés, que les
# téléchargements interrompus finissent entiers, et que rien d'inhabituel dans les infos d'une vidéo
# ne fasse échouer le téléchargement.
import contextlib
import logging
import os
import threading

from yt_dlp import YoutubeDL
from yt_dlp.downloader import http as http_downloader
from yt_dlp.downloader.fragment import FragmentFD
from yt_dlp.networking import Request
from yt_dlp.networking.exceptions import CertificateVerifyError, HTTPError, TransportError
from yt_dlp.postprocessor import FFmpegExtractAudioPP, FFmpegVideoRemuxerPP
from yt_dlp.utils import DownloadCancelled, Popen, prepend_extension

from app import net, paths
from app.i18n import t

log = logging.getLogger(__name__)


def without_half_emojis(value):
    """
    `value` (texte, liste ou dictionnaire, modifiés sur place) sans moitiés d'emoji : certains sites
    coupent un titre ou une description en plein milieu d'un emoji, et le caractère qui reste ne peut
    être écrit nulle part (nom du fichier, métadonnées...) : le téléchargement échouait.
    """
    if isinstance(value, str):
        return value if value.isascii() else value.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "ignore")
    if isinstance(value, (dict, list)):
        for key, content in list(value.items() if isinstance(value, dict) else enumerate(value)):
            cleaned = without_half_emojis(content)
            if cleaned is not content:
                value[key] = cleaned
    return value


class BypassesProxy(TransportError):
    """Adresse refusée : elle ignorerait le proxy (ftp://, rtmp://...)."""


class Ydl(YoutubeDL):
    """YoutubeDL qui, avec un proxy, refuse les adresses qui l'ignoreraient au lieu d'y aller en direct."""

    def process_ie_result(self, ie_result, *args, **kwargs):  # toutes les infos trouvées passent par ici
        return super().process_ie_result(without_half_emojis(ie_result), *args, **kwargs)

    def urlopen(self, req):
        url = req if isinstance(req, str) else getattr(req, "url", None) or req.full_url
        if self.params.get("proxy") and net.bypasses_proxy(url):
            raise BypassesProxy(t("err.bypasses_proxy"))
        return super().urlopen(req)


def network_error(error):
    """
    La panne de réseau à l'origine d'une erreur de yt-dlp (coupure, site qui ne répond pas...), None si
    elle vient d'ailleurs (réponse du site, certificat refusé...). yt-dlp la range à plusieurs endroits.
    """
    caught = (getattr(error, "exc_info", None) or (None, None))[1]
    for e in (error, caught, getattr(error, "cause", None), getattr(caught, "cause", None)):
        if isinstance(e, TransportError) and not isinstance(e, CertificateVerifyError):
            return e
    return None


# ------------------------------------------------- téléchargements interrompus
MISSING_PIECES = 3    # morceaux qu'une vidéo peut ne pas avoir...
MISSING_SHARE = 0.01  # ... ou part de ses morceaux, si elle est longue


class _OwnHeadersRequest(Request):
    def __init__(self, url, data=None, headers=None, *args, **kwargs):
        super().__init__(url, data, headers and headers.copy(), *args, **kwargs)


def _fix_complete_files():
    """
    Une pause au moment où la fin d'un fichier (ou d'un morceau) arrive le laisse complet, mais sous son nom
    de fichier partiel. À la reprise, le site répond qu'il n'y a rien après (erreur 416), et yt-dlp redemande
    le fichier entier pour comparer les tailles... mais avec les mêmes en-têtes, partagés entre ses deux
    demandes : encore 416, pour toujours. Une copie par demande suffit.
    """
    http_downloader.Request = _OwnHeadersRequest


def _fix_missing_pieces():
    """
    Vidéos en morceaux (HLS, DASH) : quand un morceau reste impossible à télécharger, yt-dlp s'en passe et
    continue. Une coupure de quelques secondes donnait une vidéo « terminée »... dont il manquait la moitié.
    Ici le téléchargement s'arrête, et reprendra à ce morceau. Sauf si le site répond que ce morceau
    n'existe pas (le dernier est parfois compté en trop) : on s'en passe, tant qu'il en manque très peu.
    """
    read = FragmentFD._read_fragment

    def read_or_stop(self, ctx, *args, **kwargs):
        content = read(self, ctx, *args, **kwargs)
        if content is not None or ctx.get("live"):
            return content
        error = ctx.get("last_error")
        ctx["missing"] = ctx.get("missing", 0) + 1
        if (isinstance(error, HTTPError) and error.status == 404
                and ctx["missing"] <= max(MISSING_PIECES, (ctx.get("total_frags") or 0) * MISSING_SHARE)):
            return None
        raise TransportError(f"piece {ctx.get('fragment_index')} not received ({error or 'connection lost'})")

    FragmentFD._read_fragment = read_or_stop


def _fix_open_files():
    """
    Vidéos en morceaux : yt-dlp ne ferme le fichier que si tout s'est bien passé. Après une pause, un retrait
    ou une erreur, il restait ouvert jusqu'à un prochain nettoyage de la mémoire : Windows refusait alors de
    lui donner son nom à la fin de la reprise, ou de l'effacer.
    """
    prepare, download = FragmentFD._prepare_frag_download, FragmentFD.download

    def prepare_and_note(self, ctx, *args, **kwargs):
        prepare(self, ctx, *args, **kwargs)
        self.__dict__.setdefault("opened", []).append(ctx.get("dest_stream"))

    def download_and_close(self, *args, **kwargs):
        try:
            return download(self, *args, **kwargs)
        finally:
            for stream in filter(None, self.__dict__.pop("opened", ())):
                with contextlib.suppress(OSError):  # disque plein : l'erreur est déjà connue
                    stream.close()

    FragmentFD._prepare_frag_download, FragmentFD.download = prepare_and_note, download_and_close


# Rien à voir avec la protection de l'adresse IP : si une future version de yt-dlp est trop différente, mieux
# vaut s'en passer que de refuser cette version (voir load_ytdlp dans updater.py).
for _fix in (_fix_complete_files, _fix_missing_pieces, _fix_open_files):
    try:
        _fix()
    except AttributeError as e:
        log.warning("yt-dlp a changé, sans %s : %s", _fix.__name__, e)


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
        outputs = list(output_path_opts)
        partial = [(prepend_extension(path, "partial") if path else path, opts) for path, opts in outputs]
        try:
            result = super().real_run_ffmpeg(input_path_opts, partial, **kwargs)
            for (written, _), (path, _) in zip(partial, outputs):
                if path:
                    paths.replace(written, path)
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
