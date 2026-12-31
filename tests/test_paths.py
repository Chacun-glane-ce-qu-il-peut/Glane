# Tests de app/paths.py : ouverture du dossier d'une vidéo, déplacement de fichiers, chemins pour Tor
import ctypes
import os
import subprocess
from types import SimpleNamespace

import pytest

from app import paths
from app.tor_proxy import TorProxy


@pytest.fixture
def launched(monkeypatch):
    """Commandes et dossiers ouverts, sans rien lancer. Fait croire à Glane qu'il est sous Windows."""
    calls = []
    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "Popen", lambda command, **options: calls.append(command))
    monkeypatch.setattr(os, "startfile", calls.append, raising=False)
    return calls


def test_open_folder_selects_the_file(tmp_path, launched):
    """Virgule dans un nom sans espace : entre guillemets, sinon l'explorateur ouvre « Documents »."""
    video = tmp_path / "Un,deux,trois.mp4"
    video.touch()
    assert paths.open_in_file_manager(str(video))
    assert launched == [f'explorer /select,"{video}"']


def test_open_folder_of_a_file_that_is_gone(tmp_path, launched):
    folder = tmp_path / "vidéos"
    folder.mkdir()
    assert paths.open_in_file_manager(str(folder / "supprimée.mp4"))
    assert paths.open_in_file_manager(str(folder))
    assert launched == [str(folder), str(folder)]
    folder.rmdir()                                   # disque débranché, dossier supprimé...
    assert not paths.open_in_file_manager(str(folder / "supprimée.mp4"))
    assert len(launched) == 2


@pytest.mark.parametrize("platform, failures, moved", [("win32", 3, True), ("win32", 99, False), ("linux", 1, False)])
def test_replace_insists_on_windows(tmp_path, monkeypatch, platform, failures, moved):
    """Un antivirus garde un instant les fichiers qui viennent d'être écrits : on réessaie."""
    source, target = tmp_path / "source", tmp_path / "cible"
    source.write_text("x")
    attempts, real = [], os.replace

    def busy(a, b):
        attempts.append(a)
        if len(attempts) <= failures:
            raise PermissionError(13, "utilisé par un autre processus")
        real(a, b)

    monkeypatch.setattr(paths.sys, "platform", platform)
    monkeypatch.setattr(paths.os, "replace", busy)
    if moved:
        paths.replace(source, target, pause=0)
    else:
        with pytest.raises(PermissionError):
            paths.replace(source, target, pause=0)
    assert target.exists() == moved
    assert len(attempts) == {"win32": min(failures + 1, 15), "linux": 1}[platform]


def test_tor_gets_paths_it_can_read(tmp_path, monkeypatch):
    """Sous Windows, tor.exe n'ouvre pas un dossier dont le nom est écrit dans un autre alphabet."""
    folder = tmp_path / "Łukasz Жук"
    folder.mkdir()
    assert os.path.samefile(paths.ascii_path(folder), folder)      # avec le vrai Windows, dans le workflow

    def short_name(path, buffer, size):
        buffer.value = path.replace("Łukasz Жук", "UKASZ~1")
        return len(buffer.value)

    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=SimpleNamespace(GetShortPathNameW=short_name)),
                        raising=False)
    command = TorProxy().command("tor.exe", folder / "tor", folder / "torrc")
    assert all(argument.isascii() for argument in command) and str(tmp_path / "UKASZ~1" / "tor") in command
    assert paths.ascii_path("C:\\Users\\Marie") == "C:\\Users\\Marie"
    monkeypatch.setattr(ctypes.windll.kernel32, "GetShortPathNameW", lambda *args: 0)   # pas de nom court : tant pis
    assert paths.ascii_path(folder) == str(folder)
