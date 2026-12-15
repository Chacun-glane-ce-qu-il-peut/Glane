# Télécharge dans bin/ les programmes externes dont l'appli a besoin sous Windows :
#
#   - ffmpeg + ffprobe : fusion audio / vidéo, conversions, réencodage
#     (builds recommandés par yt-dlp : https://github.com/yt-dlp/FFmpeg-Builds)
#   - Deno : runtime JavaScript exigé par yt-dlp pour YouTube
#     (https://github.com/denoland/deno)
#   - Tor : connexion anonyme ("Tor Expert Bundle", dernière version publiée par
#     le Tor Project : https://www.torproject.org/download/tor/), avec lyrebird et
#     pt_config.json pour les ponts (voir app/bridges.py). En plus de son empreinte,
#     sa signature GPG est vérifiée (gpgv : livré avec Git pour Windows)
#
#   python fetch_binaries.py                      (signature de Tor vérifiée si gpgv est là)
#   python fetch_binaries.py --require-signature  (gpgv obligatoire : utilisé par le workflow)
#   python fetch_binaries.py --no-tor             (sans Tor : pour les tests sur les machines de
#                                                  GitHub, qui ne lancent jamais Tor)
#
# build.py copie ensuite bin/ à côté de l'exécutable : l'utilisateur final n'a rien
# à installer. Chaque archive est vérifiée avec l'empreinte SHA-256 publiée avec elle
# avant d'être extraite. Le workflow le lance à chaque release : les utilisateurs
# reçoivent ainsi des programmes à jour avec chaque mise à jour de l'appli.
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
BIN_DIR = os.path.join(ROOT, "bin")
API = "https://api.github.com/repos/{repo}/releases/{release}"

SOURCES = {
    "ffmpeg": {
        "repo": "yt-dlp/FFmpeg-Builds",
        "release": "tags/latest",
        # "shared" : ffmpeg.exe et ffprobe.exe partagent leurs DLL, 2 à 3 fois plus léger
        "assets": ("master-latest-win64-gpl-shared.zip", "master-latest-win64-gpl.zip"),
    },
    "deno": {
        "repo": "denoland/deno",
        "release": "latest",
        "assets": ("deno-x86_64-pc-windows-msvc.zip",),
    },
}


# Tor : la page des téléchargements de Tor Browser donne le numéro de la dernière
# version, que partage le "Tor Expert Bundle" (tor.exe seul, sans navigateur).
TOR_DOWNLOADS = "https://aus1.torproject.org/torbrowser/update_3/release/downloads.json"
TOR_DIST = "https://dist.torproject.org/torbrowser/{version}/"
TOR_ARCHIVE = "tor-expert-bundle-windows-x86_64-{version}.tar.gz"
TOR_CHECKSUMS = "sha256sums-signed-build.txt"
# Signature du Tor Expert Bundle : clé "Tor Browser Developers (signing key)". Elle est
# récupérée à chaque build par WKD (comme le fait gpg --locate-keys torbrowser@torproject.org)
# et reconnue à l'empreinte de sa clé principale, publiée par le Tor Project :
# https://support.torproject.org/tbb/how-to-verify-signature
TOR_SIGNING_KEY = "EF6E286DDA85EA2A4BA7DE684E2C6E8793298290"
TOR_KEY_URL = ("https://openpgpkey.torproject.org/.well-known/openpgpkey/torproject.org/hu/"
               "kounek7zrdx745qydx6p59t9mqjpuhdf?l=torbrowser")
GPGV_PATHS = (r"C:\Program Files\Git\usr\bin\gpgv.exe",)  # livré avec Git pour Windows


class FetchError(Exception):
    pass


def http_get(url, accept="application/octet-stream"):
    headers = {"Accept": accept, "User-Agent": "fetch-binaries"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"  # évite la limite des requêtes anonymes
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as response:
            return response.read()
    except OSError as e:
        raise FetchError(f"{url} : {e}") from e


def get_release(source):
    url = API.format(repo=source["repo"], release=source["release"])
    return json.loads(http_get(url, accept="application/vnd.github+json"))


def find_asset(release, endings):
    """Premier fichier de la release dont le nom se termine par l'une des fins demandées."""
    for ending in endings:
        for asset in release.get("assets", []):
            if asset.get("name", "").endswith(ending):
                return asset
    raise FetchError(f"aucun fichier {' / '.join(endings)} dans la release {release.get('tag_name')}")


def sha256_in_text(text, name):
    """
    Empreinte de `name` dans un fichier de sommes de contrôle : liste "empreinte  nom"
    (une ligne par fichier) ou fichier dédié à cette seule archive. None si introuvable.
    """
    lines = text.splitlines()
    exact = [line for line in lines if line.split() and line.split()[-1].lstrip("*") == name]
    own = [line for line in lines if name in line]  # chemin complet, nom suivi d'autre chose...
    for candidate in ("\n".join(exact), "\n".join(own), text):
        hashes = {found.lower() for found in re.findall(r"\b[0-9a-fA-F]{64}\b", candidate)}
        if len(hashes) == 1:
            return hashes.pop()
    return None


def expected_sha256(release, asset):
    """Empreinte publiée pour ce fichier : champ `digest` de GitHub, sinon fichier de sommes de contrôle."""
    digest = str(asset.get("digest") or "")
    if digest.startswith("sha256:"):
        return digest[7:].lower()
    name = asset["name"]
    for other in release.get("assets", []):
        if other.get("name") in (name + ".sha256sum", name + ".sha256", "checksums.sha256"):
            text = http_get(other["browser_download_url"]).decode("utf-8", "replace")
            found = sha256_in_text(text, name)
            if found:
                return found
    raise FetchError(f"empreinte SHA-256 introuvable pour {name}")


def download_verified(release, asset):
    expected = expected_sha256(release, asset)
    print(f"  téléchargement de {asset['name']} ({asset.get('size', 0) / 1e6:.0f} Mo)...", flush=True)
    return check_sha256(http_get(asset["browser_download_url"]), expected, asset["name"])


def check_sha256(data, expected, name):
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise FetchError(f"empreinte incorrecte pour {name} : {actual} au lieu de {expected}")
    return data


def find_gpgv():
    found = shutil.which("gpgv")
    return found or next((path for path in GPGV_PATHS if os.path.isfile(path)), None)


def verify_signature(data, signature, key, fingerprint, gpgv):
    """
    Vérifie la signature OpenPGP détachée `signature` de `data` avec la clé publique `key`
    (format binaire). Elle doit venir de la clé principale `fingerprint` ou de l'une de ses
    sous-clés. gpgv ne fait que vérifier : il ne touche à aucun trousseau de l'utilisateur.
    Lève FetchError si la signature est absente, fausse ou d'une autre clé.
    """
    with tempfile.TemporaryDirectory() as folder:
        for name, content in (("key.gpg", key), ("data", data), ("data.asc", signature)):
            with open(os.path.join(folder, name), "wb") as f:
                f.write(content)
        # chemins relatifs : le gpgv de Git pour Windows comprend mal les chemins "C:\..."
        result = subprocess.run([gpgv, "--homedir", ".", "--status-fd", "1", "--keyring", "./key.gpg",
                                 "data.asc", "data"], cwd=folder, capture_output=True)
    status = result.stdout.decode("utf-8", "replace").splitlines()
    signers = set()
    for line in status:
        fields = line.split()
        if fields[:2] == ["[GNUPG:]", "VALIDSIG"]:
            signers.update((fields[2].upper(), fields[-1].upper()))  # sous-clé, clé principale
    good = any(line.startswith("[GNUPG:] GOODSIG ") for line in status)
    if result.returncode != 0 or not good or fingerprint.upper() not in signers:
        detail = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise FetchError(f"signature GPG invalide ({detail[-1] if detail else 'clé inattendue'})")


def check_tor_signature(data, url, require):
    """Signature du Tor Expert Bundle par le Tor Project (voir TOR_SIGNING_KEY)."""
    gpgv = find_gpgv()
    if not gpgv:
        if require:
            raise FetchError("gpgv introuvable : impossible de vérifier la signature de Tor")
        print("  ATTENTION : gpgv introuvable, signature de Tor non vérifiée (empreinte SHA-256 seulement)")
        return False
    verify_signature(data, http_get(url + ".asc"), http_get(TOR_KEY_URL), TOR_SIGNING_KEY, gpgv)
    print(f"  signature vérifiée (clé du Tor Project {TOR_SIGNING_KEY})")
    return True


def archive_members(data):
    """(chemin, lecture du contenu) pour chaque fichier d'une archive .zip ou .tar.gz."""
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for member in archive.infolist():
                if not member.is_dir():
                    yield member.filename, lambda member=member: archive.read(member)
        return
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as archive:
            for member in archive.getmembers():
                if member.isfile():
                    yield member.name, lambda member=member: archive.extractfile(member).read()
    except tarfile.TarError as e:
        raise FetchError(f"archive illisible : {e}") from e


def extract(data, wanted, bin_dir):
    """
    Extrait de l'archive les fichiers pour lesquels wanted(chemin) renvoie un nom
    de destination. Seul le nom de fichier est gardé : rien n'est écrit hors de bin/.
    """
    os.makedirs(bin_dir, exist_ok=True)
    written = []
    for path, read in archive_members(data):
        target = wanted(path.replace("\\", "/"))
        if not target:
            continue
        with open(os.path.join(bin_dir, os.path.basename(target)), "wb") as f:
            f.write(read())
        written.append(os.path.basename(target))
    return sorted(written)


def wanted_ffmpeg(path):
    folder, _, name = path.rpartition("/")
    if folder.endswith("/bin") or folder == "bin":
        return None if name.lower().startswith("ffplay") else name  # ffmpeg, ffprobe et leurs DLL
    if name == "LICENSE.txt":
        return "ffmpeg-LICENSE.txt"  # ffmpeg est sous GPL : sa licence accompagne le binaire
    return None


def wanted_deno(path):
    return path if path.rpartition("/")[2].lower() in ("deno.exe", "deno") else None


TOR_FILES = ("tor.exe", "lyrebird.exe", "pt_config.json")


def wanted_tor(path):
    folder, _, name = path.rpartition("/")
    if name.lower() == "tor.exe" and "pluggable_transports" not in folder:
        return "tor.exe"  # autonome : pas de DLL à côté
    if folder.endswith("pluggable_transports") and name.lower() in ("lyrebird.exe", "pt_config.json"):
        return name.lower()  # ponts : déguisement du trafic, ponts intégrés du Tor Project
    if folder.endswith("docs") and name in ("tor.txt", "lyrebird.txt"):
        return name.replace(".txt", "-LICENSE.txt")
    return None


def fetch_tor(bin_dir, require_signature=False):
    """
    Dernier Tor Expert Bundle pour Windows, vérifié avec l'empreinte et la signature GPG
    publiées par le Tor Project.
    """
    print("tor (torproject.org)", flush=True)
    try:
        version = str(json.loads(http_get(TOR_DOWNLOADS, accept="application/json")).get("version") or "")
    except (ValueError, AttributeError) as e:
        raise FetchError(f"{TOR_DOWNLOADS} : réponse illisible ({e})") from e
    if not re.fullmatch(r"\d+(\.\d+)+", version):
        raise FetchError(f"version de Tor inattendue : {version!r}")
    base = TOR_DIST.format(version=version)
    name = TOR_ARCHIVE.format(version=version)
    expected = sha256_in_text(http_get(base + TOR_CHECKSUMS).decode("utf-8", "replace"), name)
    if not expected:
        raise FetchError(f"empreinte SHA-256 introuvable pour {name}")
    print(f"  téléchargement de {name}...", flush=True)
    data = check_sha256(http_get(base + name), expected, name)
    check_tor_signature(data, base + name, require_signature)
    files = extract(data, wanted_tor, bin_dir)
    missing = [file for file in TOR_FILES if file not in files]
    if missing:
        raise FetchError(f"{', '.join(missing)} absent(s) de {name}")
    print(f"  {version} : {', '.join(files)}")
    return files


def fetch(bin_dir=BIN_DIR, require_signature=False, tor=True):
    """ffmpeg, Deno et, sauf avec `tor=False`, Tor (voir l'en-tête du fichier)."""
    results = {}
    for name, wanted in (("ffmpeg", wanted_ffmpeg), ("deno", wanted_deno)):
        source = SOURCES[name]
        print(f"{name} ({source['repo']})", flush=True)
        release = get_release(source)
        asset = find_asset(release, source["assets"])
        files = extract(download_verified(release, asset), wanted, bin_dir)
        if not files:
            raise FetchError(f"rien à extraire de {asset['name']}")
        print(f"  {release.get('tag_name')} : {', '.join(files)}")
        results[name] = files
    if tor:
        results["tor"] = fetch_tor(bin_dir, require_signature)
    for required in ("ffmpeg.exe", "ffprobe.exe", "deno.exe", *(TOR_FILES if tor else ())):
        if not os.path.isfile(os.path.join(bin_dir, required)):
            raise FetchError(f"{required} manquant après extraction")
    return results


def main():
    args = sys.argv[1:]
    if sys.platform != "win32" and "--force" not in args:
        print("Ce script télécharge les programmes Windows (x64). Sous Linux / macOS, installe ffmpeg, "
              "deno et tor avec le gestionnaire de paquets. (--force pour télécharger quand même.)")
        return 0
    try:
        fetch(require_signature="--require-signature" in args, tor="--no-tor" not in args)
    except FetchError as e:
        print(f"Échec : {e}", file=sys.stderr)
        return 1
    print(f"Terminé : {BIN_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
