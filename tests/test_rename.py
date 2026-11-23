# L'appli s'appelait WebVidDL : ses données doivent être reprises sous le nom Glane
import json
import os
import sys

import pytest

from app import paths
from app.downloader import LEGACY_TEMP_DIR_NAME, TEMP_DIR_NAME, make_temp_dir, remove_temp_dir, temp_dir_for


@pytest.fixture
def config_base(tmp_path, monkeypatch):
    monkeypatch.delenv("GLANE_DATA_DIR", raising=False)
    monkeypatch.setattr(paths, "_config_base", lambda: tmp_path / "config")
    (tmp_path / "config").mkdir()
    return tmp_path / "config"


def test_old_data_folder_is_taken_over(config_base):
    old = config_base / "WebVidDL"
    (old / "runtime").mkdir(parents=True)
    (old / "settings.json").write_text(json.dumps({"download_dir": "/videos", "anon_mode": "proxy"}))
    (old / "queue.json").write_text("[]")

    folder = paths.user_data_dir()
    assert folder == config_base / "Glane"
    assert json.loads((folder / "settings.json").read_text())["anon_mode"] == "proxy"
    assert (folder / "queue.json").is_file() and (folder / "runtime").is_dir()
    assert not old.exists()
    assert paths.user_data_dir() == folder  # les appels suivants ne bougent plus rien


def test_new_install_and_existing_glane_folder(config_base):
    assert paths.user_data_dir() == config_base / "Glane"  # première installation
    (config_base / "WebVidDL").mkdir()                    # ancien dossier réapparu (vieille version lancée)
    assert paths.user_data_dir() == config_base / "Glane"  # le dossier Glane n'est jamais écrasé
    assert (config_base / "WebVidDL").is_dir()


@pytest.mark.skipif(sys.platform == "win32", reason="renommer un dossier ouvert ne se simule pas ainsi")
def test_old_folder_kept_if_it_cannot_be_renamed(config_base, monkeypatch):
    old = config_base / "WebVidDL"
    old.mkdir()

    def refuse(self, target):
        raise PermissionError("dossier utilisé")

    monkeypatch.setattr(type(old), "rename", refuse)
    assert paths.user_data_dir() == old  # rien n'est perdu : on continue avec l'ancien dossier


def test_paused_download_from_old_version_is_resumed(tmp_path):
    legacy = tmp_path / LEGACY_TEMP_DIR_NAME / "abc123"
    legacy.mkdir(parents=True)
    (legacy / "video.mp4.part").write_bytes(b"x" * 10)

    assert temp_dir_for(str(tmp_path), "abc123") == str(legacy)       # reprend les fichiers partiels
    assert make_temp_dir(str(tmp_path), "abc123") == str(legacy)
    assert temp_dir_for(str(tmp_path), "new456") == os.path.join(str(tmp_path), TEMP_DIR_NAME, "new456")

    remove_temp_dir(str(tmp_path), "abc123")
    assert not (tmp_path / LEGACY_TEMP_DIR_NAME).exists()  # ancien dossier vide supprimé
