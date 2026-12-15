# Tests de fetch_binaries.py (les releases GitHub sont simulées)
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

import pytest

import fetch_binaries


def make_zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def make_tar(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


TOR_VERSION = "15.0.2"
TOR_BASE = fetch_binaries.TOR_DIST.format(version=TOR_VERSION)
TOR_NAME = fetch_binaries.TOR_ARCHIVE.format(version=TOR_VERSION)


@pytest.fixture
def github(monkeypatch):
    """
    Fausses releases : ffmpeg avec checksums.sha256, Deno avec un .sha256sum façon
    PowerShell, Tor avec la liste d'empreintes du Tor Project.
    """
    ffmpeg_zip = make_zip({
        "ffmpeg-master-latest-win64-gpl-shared/bin/ffmpeg.exe": b"ffmpeg",
        "ffmpeg-master-latest-win64-gpl-shared/bin/ffprobe.exe": b"ffprobe",
        "ffmpeg-master-latest-win64-gpl-shared/bin/ffplay.exe": b"ffplay",
        "ffmpeg-master-latest-win64-gpl-shared/bin/avcodec-62.dll": b"dll",
        "ffmpeg-master-latest-win64-gpl-shared/LICENSE.txt": b"GPL",
        "ffmpeg-master-latest-win64-gpl-shared/doc/ffmpeg.html": b"doc",
        "../evil.exe": b"evil",
    })
    deno_zip = make_zip({"deno.exe": b"deno"})
    sha = lambda data: hashlib.sha256(data).hexdigest()
    tor_tar = make_tar({
        "tor/tor.exe": b"tor",
        "tor/tor-gencert.exe": b"gencert",
        "tor/pluggable_transports/lyrebird.exe": b"lyrebird",
        "tor/pluggable_transports/pt_config.json": b"{}",
        "tor/pluggable_transports/conjure-client.exe": b"conjure",
        "docs/tor.txt": b"BSD",
        "docs/lyrebird.txt": b"BSD lyrebird",
        "data/geoip": b"geoip",
        "../evil.exe": b"evil",
    })
    files = {
        fetch_binaries.TOR_DOWNLOADS: json.dumps({"version": TOR_VERSION, "downloads": {}}).encode(),
        TOR_BASE + fetch_binaries.TOR_CHECKSUMS: (
            f"{'1' * 64}  tor-expert-bundle-linux-x86_64-{TOR_VERSION}.tar.gz\n"
            f"{sha(tor_tar)}  {TOR_NAME}\n"
            f"{'2' * 64}  {TOR_NAME}.asc\n").encode(),
        TOR_BASE + TOR_NAME: tor_tar,
        TOR_BASE + TOR_NAME + ".asc": b"signature",
        fetch_binaries.TOR_KEY_URL: b"cle publique",
        "https://dl/ffmpeg-shared.zip": ffmpeg_zip,
        "https://dl/checksums.sha256": (f"{'0' * 64}  ffmpeg-master-latest-linux64-gpl.tar.xz\n"
                                         f"{sha(ffmpeg_zip)}  ffmpeg-master-latest-win64-gpl-shared.zip\n").encode(),
        "https://dl/deno.zip": deno_zip,
        "https://dl/deno.zip.sha256sum": (f"\r\nAlgorithm : SHA256\r\nHash      : {sha(deno_zip).upper()}\r\n"
                                           "Path      : D:\\a\\deno\\deno-x86_64-pc-windows-msvc.zip\r\n").encode(),
    }
    releases = {
        "yt-dlp/FFmpeg-Builds": {"tag_name": "latest", "assets": [
            {"name": "ffmpeg-master-latest-linux64-gpl.tar.xz", "browser_download_url": "https://dl/linux"},
            {"name": "ffmpeg-master-latest-win64-gpl-shared.zip", "browser_download_url": "https://dl/ffmpeg-shared.zip"},
            {"name": "checksums.sha256", "browser_download_url": "https://dl/checksums.sha256"}]},
        "denoland/deno": {"tag_name": "v2.5.0", "assets": [
            {"name": "deno-x86_64-pc-windows-msvc.zip", "browser_download_url": "https://dl/deno.zip"},
            {"name": "deno-x86_64-pc-windows-msvc.zip.sha256sum",
             "browser_download_url": "https://dl/deno.zip.sha256sum"}]},
    }
    signatures = []

    def verify(data, signature, key, fingerprint, gpgv):  # vraie vérification : test_real_gpg_signature
        signatures.append((data, signature, key, fingerprint))
        if data != files[TOR_BASE + TOR_NAME]:
            raise fetch_binaries.FetchError("signature GPG invalide")

    monkeypatch.setattr(fetch_binaries, "get_release", lambda source: releases[source["repo"]])
    monkeypatch.setattr(fetch_binaries, "http_get", lambda url, accept=None: files[url])
    monkeypatch.setattr(fetch_binaries, "find_gpgv", lambda: "gpgv")
    monkeypatch.setattr(fetch_binaries, "verify_signature", verify)
    return {"files": files, "releases": releases, "signatures": signatures}


def test_fetch_extracts_only_what_is_needed(github, tmp_path):
    bin_dir = tmp_path / "bin"
    results = fetch_binaries.fetch(str(bin_dir))
    assert sorted(p.name for p in bin_dir.iterdir()) == [
        "avcodec-62.dll", "deno.exe", "ffmpeg-LICENSE.txt", "ffmpeg.exe", "ffprobe.exe",
        "lyrebird-LICENSE.txt", "lyrebird.exe", "pt_config.json", "tor-LICENSE.txt", "tor.exe"]
    assert (bin_dir / "ffmpeg.exe").read_bytes() == b"ffmpeg"
    assert (bin_dir / "tor.exe").read_bytes() == b"tor"
    assert (bin_dir / "lyrebird.exe").read_bytes() == b"lyrebird"   # ponts Tor ; pas conjure
    assert results["deno"] == ["deno.exe"]
    assert results["tor"] == ["lyrebird-LICENSE.txt", "lyrebird.exe", "pt_config.json", "tor-LICENSE.txt", "tor.exe"]
    assert not (tmp_path / "evil.exe").exists()  # rien n'est écrit hors de bin/


def test_without_tor_nothing_comes_from_the_tor_project(github, tmp_path, monkeypatch):
    """--no-tor (tests sur les machines de GitHub) : ni téléchargement ni fichier de Tor."""
    urls = []
    monkeypatch.setattr(fetch_binaries, "http_get", lambda url, accept=None: urls.append(url) or github["files"][url])
    bin_dir = tmp_path / "bin"
    results = fetch_binaries.fetch(str(bin_dir), tor=False)
    assert sorted(results) == ["deno", "ffmpeg"]
    assert urls and not [url for url in urls if "torproject.org" in url]
    assert sorted(p.name for p in bin_dir.iterdir()) == [
        "avcodec-62.dll", "deno.exe", "ffmpeg-LICENSE.txt", "ffmpeg.exe", "ffprobe.exe"]


@pytest.mark.parametrize("args, expected", [
    ([], {"require_signature": False, "tor": True}),
    (["--require-signature"], {"require_signature": True, "tor": True}),   # build de l'installeur
    (["--no-tor"], {"require_signature": False, "tor": False}),            # tests du workflow
])
def test_command_line(monkeypatch, args, expected):
    calls = []
    monkeypatch.setattr(fetch_binaries, "fetch", lambda **options: calls.append(options) or {})
    monkeypatch.setattr(sys, "argv", ["fetch_binaries.py", "--force", *args])
    assert fetch_binaries.main() == 0
    assert calls == [expected]


def test_github_digest_is_used_when_present(github, tmp_path):
    asset = github["releases"]["denoland/deno"]["assets"][0]
    asset["digest"] = "sha256:" + hashlib.sha256(github["files"]["https://dl/deno.zip"]).hexdigest()
    del github["files"]["https://dl/deno.zip.sha256sum"]  # plus besoin du fichier de somme de contrôle
    fetch_binaries.fetch(str(tmp_path / "bin"))
    assert (tmp_path / "bin" / "deno.exe").is_file()


def test_wrong_checksum_is_rejected(github, tmp_path):
    github["files"]["https://dl/deno.zip"] = make_zip({"deno.exe": b"autre chose"})
    with pytest.raises(fetch_binaries.FetchError, match="empreinte incorrecte"):
        fetch_binaries.fetch(str(tmp_path / "bin"))
    assert not (tmp_path / "bin" / "deno.exe").exists()


def test_missing_checksum_is_rejected(github, tmp_path):
    github["releases"]["denoland/deno"]["assets"].pop()
    with pytest.raises(fetch_binaries.FetchError, match="introuvable"):
        fetch_binaries.fetch(str(tmp_path / "bin"))


def test_static_build_is_used_as_fallback(github):
    release = {"tag_name": "latest", "assets": [{"name": "ffmpeg-master-latest-win64-gpl.zip"}]}
    asset = fetch_binaries.find_asset(release, fetch_binaries.SOURCES["ffmpeg"]["assets"])
    assert asset["name"] == "ffmpeg-master-latest-win64-gpl.zip"
    with pytest.raises(fetch_binaries.FetchError):
        fetch_binaries.find_asset({"assets": []}, fetch_binaries.SOURCES["ffmpeg"]["assets"])


def test_bridges_are_required_in_the_tor_archive(github, tmp_path):
    archive = make_tar({"tor/tor.exe": b"tor", "docs/tor.txt": b"BSD"})  # sans lyrebird ni pt_config.json
    github["files"][TOR_BASE + TOR_NAME] = archive
    checksums = github["files"][TOR_BASE + fetch_binaries.TOR_CHECKSUMS].decode()
    github["files"][TOR_BASE + fetch_binaries.TOR_CHECKSUMS] = checksums.replace(
        checksums.splitlines()[1].split()[0], hashlib.sha256(archive).hexdigest()).encode()
    with pytest.raises(fetch_binaries.FetchError, match="lyrebird.exe, pt_config.json absent"):
        fetch_binaries.fetch(str(tmp_path / "bin"))


def test_wrong_tor_checksum_is_rejected(github, tmp_path):
    github["files"][TOR_BASE + TOR_NAME] = make_tar({"tor/tor.exe": b"autre chose"})
    with pytest.raises(fetch_binaries.FetchError, match="empreinte incorrecte"):
        fetch_binaries.fetch(str(tmp_path / "bin"))
    assert not (tmp_path / "bin" / "tor.exe").exists()


def test_unexpected_tor_version_is_rejected(github, tmp_path):
    github["files"][fetch_binaries.TOR_DOWNLOADS] = json.dumps({"version": "../../evil"}).encode()
    with pytest.raises(fetch_binaries.FetchError, match="version de Tor inattendue"):
        fetch_binaries.fetch(str(tmp_path / "bin"))


def test_sha256_in_text_prefers_the_exact_file_name():
    text = f"{'a' * 64}  tor.tar.gz\n{'b' * 64}  tor.tar.gz.asc\n"
    assert fetch_binaries.sha256_in_text(text, "tor.tar.gz") == "a" * 64
    assert fetch_binaries.sha256_in_text(text, "autre.tar.gz") is None



def test_tor_signature_is_checked_with_the_tor_project_key(github, tmp_path):
    fetch_binaries.fetch(str(tmp_path / "bin"))
    [(data, signature, key, fingerprint)] = github["signatures"]
    assert (signature, key) == (b"signature", b"cle publique")
    assert fingerprint == "EF6E286DDA85EA2A4BA7DE684E2C6E8793298290"


def test_without_gpgv_the_signature_is_required_only_when_asked(github, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_binaries, "find_gpgv", lambda: None)
    with pytest.raises(fetch_binaries.FetchError, match="gpgv introuvable"):
        fetch_binaries.fetch(str(tmp_path / "bin"), require_signature=True)   # workflow
    fetch_binaries.fetch(str(tmp_path / "bin2"))                               # sur un PC : avertissement
    assert (tmp_path / "bin2" / "tor.exe").is_file() and not github["signatures"]


@pytest.fixture
def gpg_key():
    """Vraie clé GPG jetable : (empreinte, clé publique, fonction qui signe)."""
    if sys.platform == "win32" or not (shutil.which("gpg") and shutil.which("gpgv")):
        pytest.skip("gpg / gpgv indisponibles (sous Windows, le workflow vérifie le vrai Tor)")
    home = tempfile.mkdtemp(prefix="g")  # chemin court : gpg-agent y crée sa socket
    env = dict(os.environ, GNUPGHOME=home)
    gpg = lambda *args, **kwargs: subprocess.run(["gpg", "--batch", "--pinentry-mode", "loopback",
                                                  "--passphrase", "", *args], env=env, check=True,
                                                 capture_output=True, **kwargs).stdout
    try:
        gpg("--quick-gen-key", "Test Glane <test@example.org>", "ed25519", "sign", "never")
        fingerprint = [line.split(":")[9] for line in gpg("--with-colons", "--list-keys").decode().splitlines()
                       if line.startswith("fpr:")][0]
        yield fingerprint, gpg("--export"), lambda data: gpg("--detach-sign", "--armor", input=data)
    finally:
        subprocess.run(["gpgconf", "--kill", "gpg-agent"], env=env, capture_output=True)
        shutil.rmtree(home, ignore_errors=True)


def test_real_gpg_signature(gpg_key):
    fingerprint, key, sign = gpg_key
    gpgv = fetch_binaries.find_gpgv()
    data = b"tor expert bundle"
    signature = sign(data)
    fetch_binaries.verify_signature(data, signature, key, fingerprint, gpgv)    # bonne signature
    with pytest.raises(fetch_binaries.FetchError, match="signature GPG invalide"):
        fetch_binaries.verify_signature(b"autre chose", signature, key, fingerprint, gpgv)  # fichier modifié
    with pytest.raises(fetch_binaries.FetchError, match="signature GPG invalide"):
        fetch_binaries.verify_signature(data, signature, key, fetch_binaries.TOR_SIGNING_KEY, gpgv)  # autre clé
    with pytest.raises(fetch_binaries.FetchError, match="signature GPG invalide"):
        fetch_binaries.verify_signature(data, b"pas une signature", key, fingerprint, gpgv)
