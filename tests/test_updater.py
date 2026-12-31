# Tests de l'updater (les réponses de GitHub / PyPI sont simulées)
import hashlib
import http.server
import io
import json
import os
import subprocess
import sys
import threading
import time
import zipfile

import pytest

from app import net, updater


def make_wheel(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


@pytest.fixture
def pypi(monkeypatch):
    """Faux PyPI : yt-dlp 2099.1.1 (qui exige yt-dlp-ejs 9.9.9) et son composant."""
    wheels = {
        "yt-dlp": make_wheel({
            "yt_dlp/__init__.py": "",
            "yt_dlp/version.py": "__version__ = '2099.01.01'\n",
            "yt_dlp-2099.1.1.dist-info/METADATA":
                "Name: yt-dlp\nRequires-Dist: yt-dlp-ejs==9.9.9; extra == \"default\"\n",
        }),
        "yt-dlp-ejs": make_wheel({"yt_dlp_ejs/__init__.py": ""}),
    }
    state = {"latest": "2099.1.1", "corrupt": False, "wheels": wheels}

    def fake_json(url, **kwargs):
        if "api.github.com" in url:
            if url.endswith("/releases/latest"):
                if state.get("release") is None:
                    raise net.NetError("HTTP Error 404: Not Found")
                return state["release"]
            if state.get("private"):  # dépôt privé : GitHub répond 404 aux visiteurs anonymes
                raise net.NetError("HTTP Error 404: Not Found")
            return {"full_name": "x"}
        package = url.split("/pypi/")[1].split("/")[0]
        data = wheels[package]
        digest = "0" * 64 if state["corrupt"] else hashlib.sha256(data).hexdigest()
        return {"info": {"version": state["latest"]},
                "urls": [{"packagetype": "sdist", "filename": f"{package}.tar.gz", "url": "x"},
                         {"packagetype": "bdist_wheel", "filename": f"{package}-py3-none-any.whl",
                          "url": f"https://files.pythonhosted.org/{package}.whl",
                          "digests": {"sha256": digest}}]}

    def fake_get(url, **kwargs):
        return wheels[url.rsplit("/", 1)[1].removesuffix(".whl")]

    monkeypatch.setattr(net, "http_get_json", fake_json)
    monkeypatch.setattr(net, "http_get", fake_get)
    return state


def test_version_comparison():
    assert updater.parse_version("v1.2.3") == (1, 2, 3)
    assert updater.is_newer("1.10.0", "1.9.9")
    assert updater.is_newer("2026.11.01", "2026.10.26")
    assert not updater.is_newer("1.0.0", "1.0.0")
    assert not updater.is_newer("", "1.0.0")


def test_check_app(settings, pypi):
    app_updater = updater.Updater(settings)
    assert app_updater.check_app() is None  # aucune release publiée
    pypi["release"] = {"tag_name": "v" + settings.version, "html_url": "https://example.org/r"}
    assert app_updater.check_app() is None  # déjà à jour
    pypi["release"] = {"tag_name": "v99.0.0", "html_url": "https://example.org/r", "body": "Nouveautés"}
    assert app_updater.check_app() == {"version": "99.0.0", "url": "https://example.org/r", "notes": "Nouveautés",
                                       "installer": None}


def test_private_repository_is_reported(settings, pypi):
    pypi["private"] = True
    with pytest.raises(net.NetError, match="introuvable ou privé"):
        updater.Updater(settings).check_app()


def test_install_ytdlp_and_activate(settings, pypi, monkeypatch):
    app_updater = updater.Updater(settings)
    assert app_updater.check_ytdlp() == "2099.1.1"
    assert updater.activate_runtime() is None  # rien d'installé pour l'instant

    app_updater.install_ytdlp("2099.1.1")
    folder = updater.runtime_dir() / "yt-dlp-2099.1.1"
    assert (folder / "yt_dlp" / "version.py").is_file()
    assert (folder / "yt_dlp_ejs" / "__init__.py").is_file()  # le composant exigé est installé avec
    assert json.loads((updater.runtime_dir() / "current.json").read_text())["version"] == "2099.1.1"

    monkeypatch.setattr(sys, "path", list(sys.path))
    assert updater.activate_runtime() == "2099.1.1"
    assert sys.path[0] == str(folder)


def test_runtime_older_than_bundled_is_ignored(settings, pypi, monkeypatch):
    updater.Updater(settings).install_ytdlp("2099.1.1")
    monkeypatch.setattr(updater, "bundled_ytdlp_version", lambda: "2100.1.1")  # l'appli a été mise à jour
    monkeypatch.setattr(sys, "path", list(sys.path))
    before = list(sys.path)
    assert updater.activate_runtime() is None
    assert sys.path == before


def test_corrupted_download_is_rejected(settings, pypi):
    pypi["corrupt"] = True
    with pytest.raises(net.NetError):
        updater.Updater(settings).install_ytdlp("2099.1.1")
    assert not (updater.runtime_dir() / "current.json").exists()
    assert not (updater.runtime_dir() / "yt-dlp-2099.1.1").exists()


def test_unsafe_archive_is_rejected(settings, pypi):
    pypi["wheels"]["yt-dlp"] = make_wheel({"../evil.py": "", "yt_dlp/__init__.py": ""})
    with pytest.raises(net.NetError):
        updater.Updater(settings).install_ytdlp("2099.1.1")
    assert not (updater.runtime_dir().parent / "evil.py").exists()


@pytest.mark.parametrize("files", [
    {"yt_dlp/__init__.py": "raise ImportError('cassé')\n"},
    # elle se charge, mais Glane n'y retrouve pas ce dont il a besoin (yt-dlp réorganisé un jour)
    {"yt_dlp/__init__.py": "class YoutubeDL: pass\n", "yt_dlp/version.py": "__version__ = '2099.01.01'\n"},
    # pareil, mais l'échec n'arrive qu'à la fin : app.ydl, lui, s'est chargé avec cette version
    {"yt_dlp/__init__.py": "class YoutubeDL: pass\n", "yt_dlp/version.py": "__version__ = '2099.01.01'\n",
     "yt_dlp/networking/__init__.py": "class Request: pass\n",
     "yt_dlp/networking/exceptions.py": "class TransportError(Exception): pass\nclass HTTPError(Exception): pass\n"
                                        "class CertificateVerifyError(TransportError): pass\n",
     "yt_dlp/downloader/__init__.py": "", "yt_dlp/downloader/http.py": "",
     "yt_dlp/downloader/fragment.py": "class FragmentFD: pass\n",
     "yt_dlp/postprocessor/__init__.py": "class FFmpegExtractAudioPP: pass\nclass FFmpegVideoRemuxerPP: pass\n"
                                         "EmbedThumbnailPP = FFmpegMetadataPP = 'plus une classe'\n",
     "yt_dlp/postprocessor/common.py": "class PostProcessor: pass\n",
     "yt_dlp/postprocessor/ffmpeg.py": "class FFmpegPostProcessor: pass\n",
     "yt_dlp/utils.py": "class DownloadCancelled(Exception): pass\nclass PostProcessingError(Exception): pass\n"
                        "class Popen: pass\ndef prepend_extension(): pass\n"},
])
def test_unusable_runtime_falls_back_to_bundled(settings, pypi, files):
    pypi["wheels"]["yt-dlp"] = make_wheel(files)
    updater.Updater(settings).install_ytdlp("2099.1.1")
    # dans un autre processus, comme au démarrage de Glane : yt-dlp n'y est pas encore chargé
    code = ("from app import updater; print(updater.load_ytdlp()); from app.downloader import ytdlp; import yt_dlp; "
            "print(yt_dlp.version.__version__, issubclass(ytdlp.Ydl, yt_dlp.YoutubeDL))")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assert result.stdout.split() == ["None", updater.loaded_ytdlp_version(), "True"]  # la version livrée avec Glane
    assert not (updater.runtime_dir() / "current.json").exists()


def test_update_keeps_the_version_in_use(settings, pypi, monkeypatch):
    """
    yt-dlp ouvre ses fichiers au fur et à mesure (un par site) : supprimer la version chargée
    pendant que Glane tourne faisait échouer les recherches suivantes jusqu'au redémarrage.
    """
    import yt_dlp

    def load(version):
        folder = updater.runtime_dir() / f"yt-dlp-{version}"
        monkeypatch.setattr(yt_dlp, "__file__", str(folder / "yt_dlp" / "__init__.py"))
        monkeypatch.setattr(updater, "loaded_ytdlp_version", lambda: version)

    def folders():
        return sorted(entry.name for entry in updater.runtime_dir().iterdir() if entry.is_dir())

    app_updater = updater.Updater(settings)
    app_updater.install_ytdlp("2099.1.1")
    load("2099.1.1")
    app_updater.install_ytdlp("2099.2.2")
    assert folders() == ["yt-dlp-2099.1.1", "yt-dlp-2099.2.2"]  # l'ancienne sert encore
    app_updater.install_ytdlp("2099.3.3")
    assert folders() == ["yt-dlp-2099.1.1", "yt-dlp-2099.3.3"]  # celle du milieu n'a jamais servi

    load("2099.3.3")                                            # démarrage suivant
    (updater.runtime_dir() / "yt-dlp-2099.4.4.tmp").mkdir()     # installation interrompue
    app_updater.cleanup_ytdlp()
    assert folders() == ["yt-dlp-2099.3.3"]


def test_cleanup_without_any_downloaded_version(settings):
    updater.Updater(settings).cleanup_ytdlp()  # premier lancement : pas de dossier, pas d'erreur
    assert not updater.runtime_dir().exists()


def test_installed_version_is_not_downloaded_again(settings, pypi):
    """Une version déjà installée attend le prochain démarrage : elle n'est pas proposée à nouveau."""
    from app.controller import Controller
    from app.network import Network
    from tests.test_network import FakeTor

    app_updater = updater.Updater(settings)
    app_updater.install_ytdlp("2099.1.1")
    assert app_updater.check_ytdlp() is None and updater.pending_ytdlp_version() == "2099.1.1"
    controller = Controller(RecordingGui(), None, None, Network(settings, FakeTor()), None, settings, app_updater)
    assert controller._check_ytdlp_update([lambda: None]) == \
        "yt-dlp 2099.1.1 installé — redémarre l'appli pour l'utiliser"
    pypi["latest"] = "2099.2.2"                # une version encore plus récente, elle, est proposée
    assert app_updater.check_ytdlp() == "2099.2.2"


def test_two_updates_at_once(settings, pypi, monkeypatch):
    """Vérification du démarrage et bouton des réglages en même temps : un seul téléchargement."""
    downloads, errors = [], []
    fake_get = net.http_get

    def slow_get(url, **kwargs):
        downloads.append(url)
        time.sleep(0.1)
        return fake_get(url, **kwargs)

    def install():
        try:
            app_updater.install_ytdlp("2099.1.1")
        except Exception as e:
            errors.append(e)

    monkeypatch.setattr(net, "http_get", slow_get)
    app_updater = updater.Updater(settings)
    threads = [threading.Thread(target=install) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert errors == []
    assert len(downloads) == 2                 # yt-dlp et son composant, une seule fois
    assert updater.pending_ytdlp_version() == "2099.1.1"


# ------------------------------------------------------- mise à jour de l'appli
INSTALLER = b"MZ faux installeur de Glane 99.0.0"
INSTALLER_SHA = hashlib.sha256(INSTALLER).hexdigest()


def release_with_installer(settings, **asset):
    repo = settings.app_info["github_repo"]
    return {"tag_name": "v99.0.0", "html_url": "https://example.org/r", "assets": [
        {"name": "Glane-windows.zip", "browser_download_url": f"https://github.com/{repo}/releases/download/v99.0.0/Glane-windows.zip"},
        {"name": "Glane-setup.exe", "size": len(INSTALLER), "digest": "sha256:" + INSTALLER_SHA,
         "browser_download_url": f"https://github.com/{repo}/releases/download/v99.0.0/Glane-setup.exe", **asset},
    ]}


@pytest.fixture
def fake_download(monkeypatch):
    """net.http_download simulé : écrit `content` et renvoie son empreinte."""
    state = {"content": INSTALLER, "calls": 0}

    def download(url, path, **kwargs):
        state["calls"] += 1
        with open(path, "wb") as f:
            f.write(state["content"])
        if kwargs.get("on_progress"):
            kwargs["on_progress"](len(state["content"]), len(state["content"]))
        return hashlib.sha256(state["content"]).hexdigest()

    monkeypatch.setattr(net, "http_download", download)
    return state


def test_check_app_finds_the_installer(settings, pypi):
    pypi["release"] = release_with_installer(settings)
    update = updater.Updater(settings).check_app()
    assert update["installer"] == {
        "url": f"https://github.com/{settings.app_info['github_repo']}/releases/download/v99.0.0/Glane-setup.exe",
        "sha256": INSTALLER_SHA, "size": len(INSTALLER)}


@pytest.mark.parametrize("asset", [
    {"browser_download_url": "https://evil.example/Glane-setup.exe"},   # ailleurs que dans le dépôt
    {"digest": None},                                                    # pas d'empreinte publiée
    {"digest": "md5:1234"},
])
def test_unexpected_installer_is_ignored(settings, pypi, asset):
    pypi["release"] = release_with_installer(settings, **asset)
    update = updater.Updater(settings).check_app()
    assert update["version"] == "99.0.0" and update["installer"] is None  # on se contente du lien


def test_self_update_only_when_installed(settings, pypi, monkeypatch):
    pypi["release"] = release_with_installer(settings)
    app_updater = updater.Updater(settings)
    update = app_updater.check_app()
    assert not updater.is_installed()          # tests : pas lancé depuis Glane-setup.exe
    assert not app_updater.can_self_update(update)
    monkeypatch.setattr(updater, "is_installed", lambda: True)
    assert app_updater.can_self_update(update)
    assert not app_updater.can_self_update(dict(update, installer=None))


def test_download_installer(settings, fake_download):
    update = {"version": "99.0.0", "installer": {"url": "https://x", "sha256": INSTALLER_SHA, "size": 0}}
    app_updater = updater.Updater(settings)
    path = app_updater.download_installer(update)
    assert path == updater.update_dir() / "Glane-setup-99.0.0.exe"
    assert path.read_bytes() == INSTALLER
    assert app_updater.download_installer(update) == path  # déjà là et intact : pas retéléchargé
    assert fake_download["calls"] == 1


def test_corrupted_installer_is_rejected(settings, fake_download):
    fake_download["content"] = b"autre chose"
    update = {"version": "99.0.0", "installer": {"url": "https://x", "sha256": INSTALLER_SHA, "size": 0}}
    with pytest.raises(net.NetError, match="checksum"):
        updater.Updater(settings).download_installer(update)
    assert list(updater.update_dir().iterdir()) == []  # ni installeur ni morceau de téléchargement


def test_launch_installer(settings, monkeypatch, tmp_path):
    launched = []
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kwargs: launched.append(args))
    installer = tmp_path / "Glane-setup-99.0.0.exe"
    updater.launch_installer(installer, "99.0.0", relaunch=True)
    assert launched[0][0] == str(installer)
    assert {"/SILENT", "/SUPPRESSMSGBOXES", "/NOCANCEL", "/RELAUNCH=1"} <= set(launched[0])
    updater.launch_installer(installer, "99.0.0", relaunch=False)   # à la fermeture : pas de relance
    assert "/RELAUNCH=1" not in launched[1]
    assert updater.install_attempts("99.0.0") == 2


def test_failed_installs_fall_back_to_the_release_page(settings, pypi, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kwargs: None)
    monkeypatch.setattr(updater, "is_installed", lambda: True)
    pypi["release"] = release_with_installer(settings)
    app_updater = updater.Updater(settings)
    update = app_updater.check_app()
    for _ in range(updater.MAX_INSTALL_ATTEMPTS):  # l'installeur a été lancé, mais la version n'a pas changé
        assert app_updater.can_self_update(update)
        updater.launch_installer("Glane-setup.exe", "99.0.0", relaunch=True)
    assert not app_updater.can_self_update(update)


def test_cleanup_after_update(settings):
    folder = updater.update_dir()
    folder.mkdir(parents=True)
    for name in ("Glane-setup-1.0.0.exe", f"Glane-setup-{settings.version}.exe", "Glane-setup-99.0.0.exe",
                 "Glane-setup-99.0.0.exe.part", "install.log"):
        (folder / name).write_bytes(b"x")
    (folder / "attempts.json").write_text(json.dumps({"version": settings.version, "attempts": 1}))
    # premier lancement après la mise à jour : la version installée est signalée, une seule fois
    assert updater.cleanup_updates(settings.version) == settings.version
    assert updater.cleanup_updates(settings.version) is None
    # l'installeur déjà appliqué est supprimé ; celui d'une version plus récente est gardé
    assert sorted(p.name for p in folder.iterdir()) == ["Glane-setup-99.0.0.exe", "install.log"]


def test_failed_update_is_not_reported_as_done(settings):
    folder = updater.update_dir()
    folder.mkdir(parents=True)
    (folder / "attempts.json").write_text(json.dumps({"version": "99.0.0", "attempts": 1}))
    assert updater.cleanup_updates(settings.version) is None   # toujours l'ancienne version
    assert updater.install_attempts("99.0.0") == 1               # l'essai reste compté


def test_http_download(tmp_path):
    """Vrai téléchargement HTTP local, par morceaux, avec l'empreinte du contenu."""
    content = bytes(range(256)) * 4000  # ~1 Mo : plusieurs morceaux
    (tmp_path / "setup.exe").write_bytes(content)
    handler = lambda *args: http.server.SimpleHTTPRequestHandler(*args, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.RequestHandlerClass.log_message = lambda *args: None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    progress = []
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/setup.exe"
        digest = net.http_download(url, tmp_path / "out.exe", on_progress=lambda done, total: progress.append((done, total)))
        with pytest.raises(net.NetError):
            net.http_download(url, tmp_path / "small.exe", max_bytes=1000)
    finally:
        server.shutdown()
    assert digest == hashlib.sha256(content).hexdigest()
    assert (tmp_path / "out.exe").read_bytes() == content
    assert progress[-1] == (len(content), len(content)) and len(progress) > 1


# ------------------------------------------- mise à jour de l'appli : contrôleur
class FakeUpdater:
    def __init__(self, path):
        self.path = path

    def download_installer(self, update, proxy=None, on_progress=None):
        on_progress(50, 100)
        return self.path


class RecordingGui:
    def __init__(self):
        self.calls = []

    def call(self, function, *args):
        self.calls.append((function.__name__, args))

    def __getattr__(self, name):
        def method(*args):
            pass
        method.__name__ = name
        return method


def test_ready_update_is_installed_on_closing(settings, monkeypatch, tmp_path):
    from app.controller import Controller

    launched = []
    monkeypatch.setattr(updater, "launch_installer", lambda *args: launched.append(args))

    class Queue:
        def shutdown(self, timeout):
            pass

    class Network:
        def disconnect(self):
            pass

    gui = RecordingGui()
    controller = Controller(gui, None, None, Network(), Queue(), settings, FakeUpdater(tmp_path / "setup.exe"))
    controller.event_on_closing()
    assert launched == []  # rien de prêt : fermeture normale
    assert controller.relaunch_after_update() is False     # relancé à ce moment-là : il s'ouvre lui-même
    controller._reopen = False

    controller._prepare_app_update({"version": "99.0.0", "url": "u", "installer": {}}, [lambda: None])
    shown = [args[0] for name, args in gui.calls if name == "show_app_update"]
    assert shown[-1]["installer_path"] == str(tmp_path / "setup.exe")
    assert any("50 %" in args[0] for name, args in gui.calls if name == "show_notice")

    controller.event_on_closing(restart_for_update=True)   # clic sur « redémarrer »
    controller.event_on_closing()                          # simple fermeture
    assert controller.relaunch_after_update()              # Glane relancé pendant qu'il se ferme :
    controller.event_on_closing()                          # ...l'installeur le rouvrira
    assert launched == [(str(tmp_path / "setup.exe"), "99.0.0", True),
                        (str(tmp_path / "setup.exe"), "99.0.0", False),
                        (str(tmp_path / "setup.exe"), "99.0.0", True)]
