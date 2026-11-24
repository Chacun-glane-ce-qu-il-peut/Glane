# Construit l'exécutable autonome avec PyInstaller, puis l'installeur Windows.
#
#   python build.py              -> dist/Glane/ (dossier : démarre vite, recommandé)
#   python build.py --installer  -> en plus, dist/Glane-setup.exe (Windows, Inno Setup 6)
#   python build.py --onefile    -> dist/Glane(.exe) (un seul fichier, démarrage plus lent)
#
# Si un dossier bin/ existe à la racine du projet (ffmpeg, ffprobe, deno, tor, lyrebird), il est
# copié à côté de l'exécutable : l'utilisateur final n'a alors rien à installer.
# `python fetch_binaries.py` remplit ce dossier ; `--require-bin` fait échouer le
# build s'il manque un programme (utilisé pour les releases).
#
# L'installeur (installer/glane.iss) installe Glane pour l'utilisateur, sans droits
# administrateur, et sert aussi aux mises à jour automatiques : l'appli le télécharge
# et le lance sans poser de question (voir app/updater.py).
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
NAME = "Glane"
REQUIRED_BINARIES = ("ffmpeg", "ffprobe", "deno", "tor", "lyrebird")
REQUIRED_FILES = ("pt_config.json",)  # ponts Tor intégrés (voir app/bridges.py)
ISCC_PATHS = (  # emplacements habituels d'Inno Setup 6 (installation pour tous / pour l'utilisateur)
    os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Inno Setup 6", "ISCC.exe"),
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Inno Setup 6", "ISCC.exe"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Inno Setup 6", "ISCC.exe"),
)


def app_version():
    with open(os.path.join(ROOT, "config", "settings.json"), encoding="utf-8") as f:
        return json.load(f)["version"]


def find_iscc():
    found = shutil.which("iscc") or next((path for path in ISCC_PATHS if os.path.isfile(path)), None)
    if not found:
        sys.exit("Inno Setup 6 introuvable (https://jrsoftware.org/isdl.php, ou : choco install innosetup)")
    return found


def build_installer():
    """dist/Glane/ -> dist/Glane-setup.exe, avec la version de config/settings.json."""
    version = app_version()
    script = os.path.join(ROOT, "installer", "glane.iss")
    subprocess.run([find_iscc(), f"/DAppVersion={version}", script], cwd=ROOT, check=True)
    print(f"Installeur : {os.path.join(ROOT, 'dist', NAME + '-setup.exe')} (version {version})")


def main():
    args = sys.argv[1:]
    onefile = "--onefile" in args
    if onefile and "--installer" in args:
        sys.exit("--installer s'utilise avec le dossier dist/Glane/, pas avec --onefile")
    bin_dir = os.path.join(ROOT, "bin")
    if "--require-bin" in args:
        extension = ".exe" if sys.platform == "win32" else ""
        missing = [name for name in [n + extension for n in REQUIRED_BINARIES] + list(REQUIRED_FILES)
                   if not os.path.isfile(os.path.join(bin_dir, name))]
        if missing:
            sys.exit(f"bin/ incomplet, il manque : {', '.join(missing)} (lance python fetch_binaries.py)")
    data = lambda source, target: ["--add-data", f"{source}{os.pathsep}{target}"]
    command = [
        sys.executable, "-m", "PyInstaller", "main.py",
        "--name", NAME,
        "--noconfirm", "--clean",
        "--windowed",                       # pas de console
        "--onefile" if onefile else "--onedir",
        "--icon", os.path.join("assets", "icon.ico"),
        *data("config", "config"),
        *data("assets", "assets"),
        "--collect-data", "customtkinter",  # thèmes et polices de customtkinter
        "--collect-data", "yt_dlp_ejs",     # scripts JS dont yt-dlp a besoin pour YouTube
        "--copy-metadata", "yt-dlp",        # l'updater lit la version de yt-dlp embarquée
        "--hidden-import", "PIL._tkinter_finder",  # utilisé par les images Tk, non détecté tout seul
    ]
    subprocess.run(command, cwd=ROOT, check=True)

    # programmes externes (ffmpeg, deno, tor...)
    if os.path.isdir(bin_dir):
        target = os.path.join(ROOT, "dist", "bin" if onefile else os.path.join(NAME, "bin"))
        shutil.copytree(bin_dir, target, dirs_exist_ok=True)
        print(f"bin/ copié dans {target}")
    print("Terminé :", os.path.join(ROOT, "dist"))

    if "--installer" in args:
        build_installer()


if __name__ == "__main__":
    main()
