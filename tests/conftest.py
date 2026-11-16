import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import i18n  # noqa: E402
from tests.media_server import MediaServer, build_media  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_app(tmp_path, monkeypatch):
    """Chaque test a son propre dossier de données et l'interface en français."""
    monkeypatch.setenv("WEBVIDDL_DATA_DIR", str(tmp_path / "data"))
    i18n.set_language("fr")


@pytest.fixture
def settings():
    from app.settings import Settings
    return Settings()


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    """Fichiers média de test générés une seule fois (nécessite ffmpeg)."""
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg / ffprobe introuvables")
    return build_media(str(tmp_path_factory.mktemp("media")), duration=6)


@pytest.fixture
def server(media):
    with MediaServer(media) as media_server:
        yield media_server
