# Télécharge dans bin/ les programmes externes dont l'appli a besoin sous Windows :
#
#   - ffmpeg + ffprobe : fusion audio / vidéo, conversions, réencodage
#     (builds recommandés par yt-dlp : https://github.com/yt-dlp/FFmpeg-Builds)
#   - Deno : runtime JavaScript exigé par yt-dlp pour YouTube
#     (https://github.com/denoland/deno)
#
#   python fetch_binaries.py
#
# build.py copie ensuite bin/ à côté de l'exécutable : l'utilisateur final n'a rien
# à installer. Chaque archive est vérifiée avec l'empreinte SHA-256 publiée dans la
# release avant d'être extraite.
import hashlib
import io
import json
import os
import re
import sys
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


def expected_sha256(release, asset):
    """Empreinte publiée pour ce fichier : champ `digest` de GitHub, sinon fichier de sommes de contrôle."""
    digest = str(asset.get("digest") or "")
    if digest.startswith("sha256:"):
        return digest[7:].lower()
    name = asset["name"]
    for other in release.get("assets", []):
        if other.get("name") in (name + ".sha256sum", name + ".sha256", "checksums.sha256"):
            text = http_get(other["browser_download_url"]).decode("utf-8", "replace")
            # liste "empreinte  nom" (une ligne par fichier), ou fichier dédié à cette archive
            own_lines = "\n".join(line for line in text.splitlines() if name in line)
            for candidate in (own_lines, text):
                hashes = {found.lower() for found in re.findall(r"\b[0-9a-fA-F]{64}\b", candidate)}
                if len(hashes) == 1:
                    return hashes.pop()
    raise FetchError(f"empreinte SHA-256 introuvable pour {name}")


def download_verified(release, asset):
    expected = expected_sha256(release, asset)
    print(f"  téléchargement de {asset['name']} ({asset.get('size', 0) / 1e6:.0f} Mo)...", flush=True)
    data = http_get(asset["browser_download_url"])
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise FetchError(f"empreinte incorrecte pour {asset['name']} : {actual} au lieu de {expected}")
    return data


def extract(data, wanted, bin_dir):
    """
    Extrait de l'archive les fichiers pour lesquels wanted(chemin) renvoie un nom
    de destination. Seul le nom de fichier est gardé : rien n'est écrit hors de bin/.
    """
    os.makedirs(bin_dir, exist_ok=True)
    written = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            target = wanted(member.filename.replace("\\", "/"))
            if not target:
                continue
            with open(os.path.join(bin_dir, os.path.basename(target)), "wb") as f:
                f.write(archive.read(member))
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


def fetch(bin_dir=BIN_DIR):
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
    for required in ("ffmpeg.exe", "ffprobe.exe", "deno.exe"):
        if not os.path.isfile(os.path.join(bin_dir, required)):
            raise FetchError(f"{required} manquant après extraction")
    return results


def main():
    if sys.platform != "win32" and "--force" not in sys.argv[1:]:
        print("Ce script télécharge les programmes Windows (x64). Sous Linux / macOS, installe ffmpeg, "
              "deno et tor avec le gestionnaire de paquets. (--force pour télécharger quand même.)")
        return 0
    try:
        fetch()
    except FetchError as e:
        print(f"Échec : {e}", file=sys.stderr)
        return 1
    print(f"Terminé : {BIN_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
