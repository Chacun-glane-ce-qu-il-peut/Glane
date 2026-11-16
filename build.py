# Construit l'exécutable autonome avec PyInstaller.
#
#   python build.py            -> dist/WebVidDL/ (dossier : démarre vite, recommandé)
#   python build.py --onefile  -> dist/WebVidDL(.exe) (un seul fichier, démarrage plus lent)
#
# Si un dossier bin/ existe à la racine du projet (ffmpeg, ffprobe, deno...), il est
# copié à côté de l'exécutable : l'utilisateur final n'a alors rien à installer.
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
NAME = "WebVidDL"
TOR_DIR = os.path.join("tor bundle", "tor-expert-bundle-windows-x86_64-14.5.3", "tor")


def main():
    onefile = "--onefile" in sys.argv[1:]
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
    if sys.platform == "win32" and os.path.isdir(os.path.join(ROOT, TOR_DIR)):
        command += data(TOR_DIR, TOR_DIR)   # tor.exe embarqué
    subprocess.run(command, cwd=ROOT, check=True)

    # programmes externes fournis par le développeur (ffmpeg, deno...)
    bin_dir = os.path.join(ROOT, "bin")
    if os.path.isdir(bin_dir):
        target = os.path.join(ROOT, "dist", "bin" if onefile else os.path.join(NAME, "bin"))
        shutil.copytree(bin_dir, target, dirs_exist_ok=True)
        print(f"bin/ copié dans {target}")
    print("Terminé :", os.path.join(ROOT, "dist"))


if __name__ == "__main__":
    main()
