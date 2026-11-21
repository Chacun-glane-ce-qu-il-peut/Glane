# Tests de l'updater (les réponses de GitHub / PyPI sont simulées)
import hashlib
import io
import json
import sys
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
    assert app_updater.check_app() == {"version": "99.0.0", "url": "https://example.org/r", "notes": "Nouveautés"}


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


def test_broken_runtime_falls_back_to_bundled(settings, pypi, monkeypatch):
    pypi["wheels"]["yt-dlp"] = make_wheel({"yt_dlp/__init__.py": "raise ImportError('cassé')\n"})
    updater.Updater(settings).install_ytdlp("2099.1.1")
    monkeypatch.setattr(sys, "path", list(sys.path))
    saved = {name: module for name, module in sys.modules.items() if name.split(".")[0] in ("yt_dlp", "yt_dlp_ejs")}
    for name in saved:
        del sys.modules[name]
    try:
        assert updater.load_ytdlp() is None          # la version cassée est abandonnée
        import yt_dlp
        assert hasattr(yt_dlp, "YoutubeDL")           # c'est bien la version normale qui est chargée
        assert not (updater.runtime_dir() / "current.json").exists()
    finally:
        for name in [name for name in sys.modules if name.split(".")[0] in ("yt_dlp", "yt_dlp_ejs")]:
            del sys.modules[name]
        sys.modules.update(saved)
