# Chemins de l'application : ressources embarquées, dossier de données
# utilisateur et recherche des programmes externes (ffmpeg, tor, runtime JS).
import os
import shutil
import sys
import time
from pathlib import Path

APP_NAME = "Glane"
LEGACY_APP_NAME = "WebVidDL"  # ancien nom : ses données sont reprises au premier lancement
JS_RUNTIMES = ("deno", "node", "bun", "quickjs")  # ordre de préférence de yt-dlp


def is_frozen():
    """True quand l'appli tourne depuis l'exécutable PyInstaller."""
    return bool(getattr(sys, "frozen", False))


def resource_dir():
    """Dossier des ressources en lecture seule (config/, assets/)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def app_dir():
    """Dossier qui contient l'exécutable (ou la racine du projet)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _config_base():
    """Dossier où chaque système range les données des applications."""
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def user_data_dir():
    """Dossier inscriptible par utilisateur (réglages, file, logs, mises à jour)."""
    override = os.environ.get("GLANE_DATA_DIR")
    if override:
        path = Path(override)
    else:
        base = _config_base()
        path = base / APP_NAME
        legacy = base / LEGACY_APP_NAME
        if not path.exists() and legacy.is_dir():
            # L'appli s'appelait WebVidDL : on reprend ses réglages, sa file, Tor...
            try:
                legacy.rename(path)
            except OSError:  # dossier utilisé (ancienne version encore ouverte...) : on le garde tel quel
                path = legacy
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_download_dir():
    downloads = Path.home() / "Downloads"
    return str(downloads if downloads.is_dir() else Path.home())


def _exe(name):
    return name + ".exe" if sys.platform == "win32" else name


_binary_cache = {}
BINARY_CACHE_SECONDS = 10


def find_binary(name):
    """
    Cherche un programme dans bin/ (à côté de l'appli) puis dans le PATH.
    Le résultat est gardé quelques secondes : l'interface le demande souvent.
    """
    cached = _binary_cache.get(name)
    if cached and time.monotonic() - cached[0] < BINARY_CACHE_SECONDS:
        return cached[1]
    found = None
    for base in (app_dir() / "bin", resource_dir() / "bin", app_dir()):
        candidate = base / _exe(name)
        if candidate.is_file():
            found = str(candidate)
            break
    found = found or shutil.which(name)
    _binary_cache[name] = (time.monotonic(), found)
    return found


def find_ffmpeg():
    return find_binary("ffmpeg")


def find_ffprobe():
    return find_binary("ffprobe")


def find_js_runtimes():
    """Runtimes JavaScript utilisables par yt-dlp (nécessaires pour YouTube)."""
    found = {}
    for name in JS_RUNTIMES:
        path = find_binary("qjs" if name == "quickjs" else name)
        if path:
            found[name] = path
    return found


def find_tor():
    """tor.exe du dossier bin/ (Windows, mis à jour à chaque release), sinon le tor du système."""
    return find_binary("tor")


def ascii_path(path):
    """
    `path` pour tor.exe, qui ne lit que l'alphabet du système : avec un nom d'utilisateur écrit dans un
    autre (« Łukasz » sous un Windows français), il ne trouvait pas ses fichiers et ne démarrait jamais.
    Windows donne aussi à chaque dossier un nom court, sans accents (« C:\\Users\\UKASZ~1 »).
    """
    path = str(path)
    if sys.platform != "win32" or path.isascii():
        return path
    import ctypes

    short = ctypes.create_unicode_buffer(1024)
    length = ctypes.windll.kernel32.GetShortPathNameW(path, short, len(short))
    return short.value if 0 < length < len(short) else path


def find_lyrebird():
    """lyrebird : déguise le trafic vers les ponts Tor (obfs4, Snowflake, meek, WebTunnel)."""
    return find_binary("lyrebird")


def find_pt_config():
    """pt_config.json du Tor Project (ponts intégrés), livré dans bin/ avec tor.exe."""
    for base in (app_dir() / "bin", resource_dir() / "bin"):
        candidate = base / "pt_config.json"
        if candidate.is_file():
            return str(candidate)
    return None


def replace(source, target, attempts=15, pause=0.2):
    """
    os.replace, en insistant un peu : sous Windows, un antivirus (ou l'indexation) garde un
    instant les fichiers qui viennent d'être écrits, et les déplacer est alors refusé.
    """
    for attempt in range(1, attempts + 1):
        try:
            return os.replace(source, target)
        except PermissionError:
            if attempt == attempts or sys.platform != "win32":
                raise
            time.sleep(pause)


def open_in_file_manager(path):
    """
    Ouvre le dossier, en sélectionnant le fichier si possible. Fichier déplacé ou supprimé entre-temps :
    seulement son dossier. Renvoie False si lui non plus n'existe plus.
    """
    import subprocess

    path = os.path.abspath(path)
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    if not os.path.isdir(folder):
        return False
    try:
        if sys.platform == "win32":
            if os.path.isfile(path):
                # chemin toujours entre guillemets : l'explorateur s'arrêterait à la première virgule
                subprocess.Popen(f'explorer /select,"{path}"')
            else:
                os.startfile(folder)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path] if os.path.isfile(path) else ["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])
    except OSError:
        pass
    return True
