# Module pour la vérification et la gestion des mises à jour
#
# Deux choses se mettent à jour séparément :
#   1. l'appli elle-même : on regarde la dernière "release" du dépôt GitHub indiqué
#      dans config/settings.json. Si l'appli a été installée avec Glane-setup.exe, on
#      télécharge le nouvel installeur (empreinte vérifiée) et on le lance sans question à
#      la fermeture ou quand l'utilisateur clique sur « redémarrer » : il remplace les
#      fichiers puis relance Glane. Sinon (zip portable, sources) on ouvre la page de
#      la release ;
#   2. yt-dlp : les sites changent sans arrêt et yt-dlp sort une version toutes les
#      quelques semaines. Pour ne pas devoir reconstruire l'exécutable à chaque fois,
#      on télécharge la dernière version depuis PyPI dans le dossier utilisateur et
#      on la charge à la place de celle embarquée au prochain démarrage.
import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from importlib import metadata
from pathlib import Path

from app import net, paths
from app.i18n import t

log = logging.getLogger(__name__)

GITHUB_API = "https://api.github.com/repos/{repo}/releases/latest"
GITHUB_REPO_API = "https://api.github.com/repos/{repo}"
PYPI_API = "https://pypi.org/pypi/{package}/json"
PYPI_VERSION_API = "https://pypi.org/pypi/{package}/{version}/json"
ALLOWED_DOWNLOAD_HOSTS = ("https://files.pythonhosted.org/",)

INSTALLER_ASSET = "Glane-setup.exe"   # nom du fichier publié dans chaque release
MAX_INSTALLER_SIZE = 1024 ** 3
MAX_INSTALL_ATTEMPTS = 2              # au-delà, on repasse au lien vers la page de la release


def parse_version(text):
    """'v1.2.3' ou '2026.10.26' -> (1, 2, 3) pour pouvoir comparer."""
    return tuple(int(part) for part in re.findall(r"\d+", str(text or "")))


def is_newer(candidate, current):
    return parse_version(candidate) > parse_version(current)


# ---------------------------------------------------------------- yt-dlp local
def runtime_dir():
    return paths.user_data_dir() / "runtime"


def _read_current():
    try:
        with open(runtime_dir() / "current.json", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _downloaded_ytdlp():
    """(version, dossier) du yt-dlp téléchargé par l'updater, (None, None) s'il n'y en a pas."""
    current = _read_current()
    folder = runtime_dir() / str(current.get("folder", ""))
    if current.get("version") and (folder / "yt_dlp" / "__init__.py").is_file():
        return str(current["version"]), folder
    return None, None


def pending_ytdlp_version():
    """Version de yt-dlp déjà téléchargée qui servira au prochain démarrage, None s'il n'y en a pas."""
    version, _ = _downloaded_ytdlp()
    return version if version and is_newer(version, loaded_ytdlp_version()) else None


def bundled_ytdlp_version():
    """Version de yt-dlp livrée avec l'appli, sans importer yt-dlp."""
    try:
        return metadata.version("yt-dlp")
    except metadata.PackageNotFoundError:
        return None


def activate_runtime():
    """
    À appeler au tout début de main(), avant le premier `import yt_dlp` : si une
    version de yt-dlp plus récente que celle embarquée a été téléchargée, on met
    son dossier en tête de sys.path pour que ce soit elle qui soit importée.
    """
    version, folder = _downloaded_ytdlp()
    if not version:
        return None
    bundled = bundled_ytdlp_version()
    if bundled and not is_newer(version, bundled):
        return None  # l'appli a été mise à jour depuis : sa version est plus récente
    sys.path.insert(0, str(folder))
    return version


def load_ytdlp():
    """
    Importe yt-dlp (la version téléchargée si elle existe) et les modules de Glane qui
    s'appuient dessus. Si cette version ne se charge pas (téléchargement abîmé, trop
    différente de celle que Glane connaît...), on la désactive et on revient à celle
    livrée avec l'appli : l'appli démarre toujours.
    """
    version = activate_runtime()
    try:
        import app.downloader  # noqa: F401  (importe yt-dlp)
    except Exception:
        if version is None:
            raise
        log.exception("yt-dlp %s inutilisable, retour à la version embarquée", version)
        folder = str(runtime_dir() / str(_read_current().get("folder", "")))
        sys.path[:] = [entry for entry in sys.path if entry != folder]
        for name in [name for name in sys.modules if name.split(".")[0] in ("yt_dlp", "yt_dlp_ejs")
                     or name in ("app.downloader", "app.ydl")]:
            del sys.modules[name]
        vars(sys.modules["app"]).pop("ydl", None)  # sinon « from app import ydl » redonnerait l'ancien module
        try:
            os.remove(runtime_dir() / "current.json")
        except OSError:
            pass
        import app.downloader  # noqa: F401
        version = None
    return version


def loaded_ytdlp_version():
    from yt_dlp.version import __version__
    return __version__


# ------------------------------------------------------- installeur de l'appli
def update_dir():
    return paths.user_data_dir() / "update"


def is_installed():
    """
    True quand l'appli a été installée par Glane-setup.exe (le désinstalleur est à côté
    de l'exécutable) : elle peut alors se mettre à jour toute seule. Le zip portable et
    `python main.py` se contentent de prévenir.
    """
    return sys.platform == "win32" and paths.is_frozen() and any(paths.app_dir().glob("unins*.exe"))


def _installer_name(version):
    return f"Glane-setup-{re.sub(r'[^0-9A-Za-z.-]', '', version)}.exe"


def _read_attempts():
    try:
        with open(update_dir() / "attempts.json", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def install_attempts(version):
    """Nombre de fois où l'installeur de `version` a été lancé sans que la version change."""
    data = _read_attempts()
    return int(data.get("attempts", 0)) if data.get("version") == version else 0


def launch_installer(path, version, relaunch):
    """
    Lance l'installeur sans question. Il attend que Glane soit fermé (mutex de
    single_instance.py), remplace
    les fichiers puis relance Glane si `relaunch`. L'appelant doit se fermer juste après.
    /SILENT (et non /VERYSILENT) : une petite fenêtre de progression reste affichée pendant
    l'installation. Sans elle, l'utilisateur croit que Glane a planté et le relance au
    moment où ses fichiers sont remplacés ("Failed to load Python DLL").
    """
    folder = update_dir()
    folder.mkdir(parents=True, exist_ok=True)
    attempts = install_attempts(version) + 1  # lu avant d'ouvrir le fichier en écriture (qui le vide)
    with open(folder / "attempts.json", "w", encoding="utf-8") as f:
        json.dump({"version": version, "attempts": attempts}, f)
    args = [str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCANCEL",
            f"/LOG={folder / 'install.log'}"]
    if relaunch:
        args.append("/RELAUNCH=1")
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     close_fds=True, creationflags=flags)
    log.info("Installeur de Glane %s lancé (relance : %s)", version, relaunch)


def cleanup_updates(current_version):
    """
    Au démarrage : supprime les installeurs déjà appliqués (version installée ou plus
    ancienne) et les téléchargements interrompus. Un installeur plus récent est gardé :
    il resservira sans être téléchargé à nouveau.
    Renvoie la version installée si l'appli vient d'être mise à jour par son installeur
    (premier lancement après la mise à jour), sinon None.
    """
    folder = update_dir()
    if not folder.is_dir():
        return None
    for entry in folder.iterdir():
        match = re.fullmatch(r"Glane-setup-(.+)\.exe", entry.name)
        if entry.name.endswith(".part") or (match and not is_newer(match.group(1), current_version)):
            try:
                entry.unlink()
            except OSError:
                pass
    attempts = _read_attempts()
    if not attempts or is_newer(attempts.get("version"), current_version):
        return None  # rien de lancé, ou l'installation n'a pas abouti (on réessaiera)
    try:
        os.remove(folder / "attempts.json")
    except OSError:
        pass
    if parse_version(attempts.get("version")) == parse_version(current_version):
        log.info("Mise à jour vers %s appliquée", current_version)
        return current_version
    return None


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Updater:
    def __init__(self, settings):
        self.settings = settings
        self._ytdlp_lock = threading.Lock()  # une seule installation (ou ménage) à la fois

    # ------------------------------------------------------------- l'appli
    def check_app(self, proxy=None):
        """
        Renvoie {'version', 'url', 'notes'} si une version plus récente de l'appli
        est publiée sur GitHub, sinon None. Lève net.NetError si GitHub est injoignable.
        """
        repo = self.settings.app_info.get("github_repo")
        if not repo:
            return None
        try:
            release = net.http_get_json(GITHUB_API.format(repo=repo), proxy=proxy, timeout=15,
                                        headers={"Accept": "application/vnd.github+json"})
        except net.NetError as e:
            if "HTTP Error 404" not in str(e):
                raise
            # 404 : soit aucune release n'est encore publiée, soit le dépôt est privé
            # (GitHub répond 404 aux visiteurs anonymes) ou n'existe pas.
            try:
                net.http_get_json(GITHUB_REPO_API.format(repo=repo), proxy=proxy, timeout=15,
                                  headers={"Accept": "application/vnd.github+json"})
            except net.NetError as repo_error:
                if "HTTP Error 404" in str(repo_error):
                    raise net.NetError(t("upd.repo_unreachable", v=repo)) from e
                raise
            return None
        tag = release.get("tag_name") or ""
        if not is_newer(tag, self.settings.version):
            return None
        return {
            "version": tag.lstrip("vV"),
            "url": release.get("html_url") or f"https://github.com/{repo}/releases/latest",
            "notes": release.get("body") or "",
            "installer": self._installer_asset(release, repo),
        }

    @staticmethod
    def _installer_asset(release, repo):
        """
        Glane-setup.exe de la release, avec l'empreinte SHA-256 que GitHub calcule pour
        chaque fichier publié. None s'il manque, ou si son adresse ou son empreinte sont
        inattendues : on se contente alors d'ouvrir la page de la release.
        """
        prefix = f"https://github.com/{repo}/releases/download/".lower()
        for asset in release.get("assets") or []:
            if asset.get("name") != INSTALLER_ASSET:
                continue
            url = str(asset.get("browser_download_url") or "")
            digest = str(asset.get("digest") or "").lower()
            if url.lower().startswith(prefix) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                return {"url": url, "sha256": digest[7:], "size": int(asset.get("size") or 0)}
            log.warning("Installeur de la release ignoré (adresse ou empreinte inattendue) : %s", url)
        return None

    def can_self_update(self, update):
        """La nouvelle version peut-elle s'installer toute seule (sinon : lien vers la release) ?"""
        if not (update and update.get("installer") and is_installed()):
            return False
        if install_attempts(update["version"]) >= MAX_INSTALL_ATTEMPTS:
            log.warning("L'installation de %s a déjà échoué, voir %s", update["version"],
                        update_dir() / "install.log")
            return False
        return True

    def download_installer(self, update, proxy=None, on_progress=None):
        """
        Télécharge l'installeur de la nouvelle version dans le dossier utilisateur et
        vérifie son empreinte SHA-256. Renvoie son chemin. S'il est déjà là (téléchargé
        lors d'un lancement précédent) et intact, il n'est pas téléchargé à nouveau.
        Lève net.NetError.
        """
        info = update["installer"]
        folder = update_dir()
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / _installer_name(update["version"])
        if target.is_file() and _sha256_file(target) == info["sha256"]:
            return target
        part = target.with_name(target.name + ".part")
        try:
            digest = net.http_download(info["url"], part, proxy=proxy, timeout=60,
                                       max_bytes=MAX_INSTALLER_SIZE, on_progress=on_progress)
            if digest != info["sha256"]:
                raise net.NetError(f"checksum mismatch for {INSTALLER_ASSET} {update['version']}")
            paths.replace(part, target)
        finally:
            try:
                part.unlink()
            except OSError:
                pass
        log.info("Installeur de Glane %s téléchargé : %s", update["version"], target)
        return target

    # -------------------------------------------------------------- yt-dlp
    def check_ytdlp(self, proxy=None):
        """Version de yt-dlp à installer : celle de PyPI, si elle est plus récente que la nôtre (sinon None)."""
        data = net.http_get_json(PYPI_API.format(package="yt-dlp"), proxy=proxy, timeout=15)
        latest = data.get("info", {}).get("version")
        # déjà téléchargée, elle attend le prochain démarrage : inutile de recommencer
        if latest and is_newer(latest, pending_ytdlp_version() or loaded_ytdlp_version()):
            return latest
        return None

    def install_ytdlp(self, version, proxy=None):
        """
        Télécharge yt-dlp `version` (et le composant yt-dlp-ejs qui va avec) depuis
        PyPI dans le dossier utilisateur. Pris en compte au prochain démarrage.
        """
        folder_name = f"yt-dlp-{version}"
        target = runtime_dir() / folder_name
        staging = runtime_dir() / f"{folder_name}.tmp"
        with self._ytdlp_lock:
            if pending_ytdlp_version() == version:
                return version  # installée entre-temps par une autre vérification
            shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir(parents=True, exist_ok=True)
            try:
                wheel = self._download_wheel("yt-dlp", version, proxy)
                self._extract(wheel, staging)
                ejs_version = self._required_ejs_version(wheel)
                if ejs_version:
                    self._extract(self._download_wheel("yt-dlp-ejs", ejs_version, proxy), staging)
                if not (staging / "yt_dlp" / "__init__.py").is_file():
                    raise net.NetError("invalid yt-dlp package")
                shutil.rmtree(target, ignore_errors=True)
                paths.replace(staging, target)
            finally:
                shutil.rmtree(staging, ignore_errors=True)

            current = runtime_dir() / "current.json"
            part = current.with_name("current.json.tmp")
            with open(part, "w", encoding="utf-8") as f:
                json.dump({"version": version, "folder": folder_name}, f)
            paths.replace(part, current)
            self._remove_old_versions()
        log.info("yt-dlp %s installé dans %s", version, target)
        return version

    def cleanup_ytdlp(self):
        """Au démarrage : supprime les versions de yt-dlp remplacées et les installations interrompues."""
        with self._ytdlp_lock:
            self._remove_old_versions()

    def _remove_old_versions(self):
        """
        Supprime les versions de yt-dlp qui ne servent plus. Celle qui est chargée reste jusqu'au
        prochain démarrage : yt-dlp va chercher certains de ses fichiers (un par site) au moment
        où il en a besoin, donc tant que Glane tourne.
        """
        import yt_dlp

        keep = {Path(yt_dlp.__file__).resolve().parent.parent}
        if pending_ytdlp_version():
            keep.add(_downloaded_ytdlp()[1].resolve())
        try:
            entries = list(runtime_dir().iterdir())
        except OSError:
            return  # rien n'a jamais été téléchargé
        for entry in entries:
            if entry.is_dir() and entry.resolve() not in keep:
                shutil.rmtree(entry, ignore_errors=True)

    def _download_wheel(self, package, version, proxy):
        """Télécharge le .whl (pur Python) d'un paquet et vérifie son empreinte SHA-256."""
        data = net.http_get_json(PYPI_VERSION_API.format(package=package, version=version),
                                 proxy=proxy, timeout=15)
        for file in data.get("urls", []):
            if file.get("packagetype") == "bdist_wheel" and file.get("filename", "").endswith("-none-any.whl"):
                break
        else:
            raise net.NetError(f"no wheel found for {package} {version}")
        if not str(file.get("url", "")).startswith(ALLOWED_DOWNLOAD_HOSTS):
            raise net.NetError("unexpected download host")
        content = net.http_get(file["url"], proxy=proxy, timeout=60)
        if hashlib.sha256(content).hexdigest() != file.get("digests", {}).get("sha256"):
            raise net.NetError(f"checksum mismatch for {package} {version}")
        return content

    def _extract(self, wheel, folder):
        root = os.path.realpath(folder)
        with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
            for name in archive.namelist():
                destination = os.path.realpath(os.path.join(root, name))
                if not destination.startswith(root + os.sep):
                    raise net.NetError("unsafe path in package")
            archive.extractall(root)

    def _required_ejs_version(self, wheel):
        """Version de yt-dlp-ejs exigée par cette version de yt-dlp (lue dans METADATA)."""
        with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
            for name in archive.namelist():
                if name.endswith(".dist-info/METADATA"):
                    text = archive.read(name).decode("utf-8", "replace")
                    match = re.search(r"^Requires-Dist: yt-dlp-ejs==([\w.]+)", text, re.M)
                    return match.group(1) if match else None
        return None
