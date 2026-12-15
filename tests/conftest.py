import ipaddress
import os
import shutil
import socket
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import i18n  # noqa: E402
from tests.media_server import MediaServer, build_media  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_app(tmp_path, monkeypatch):
    """Chaque test a son propre dossier de données et l'interface en français."""
    monkeypatch.setenv("GLANE_DATA_DIR", str(tmp_path / "data"))
    i18n.set_language("fr")


def _ip(host):
    try:
        return ipaddress.ip_address(str(host).split("%")[0])
    except ValueError:
        return None


def _local(host):
    if isinstance(host, bytes):
        host = host.decode(errors="replace")
    if host in (None, "", "localhost"):
        return True
    ip = _ip(host)
    return ip is not None and (ip.is_loopback or ip.is_unspecified)


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    """
    Les tests n'utilisent jamais Internet, chez toi comme sur les machines de GitHub :
    vidéos, serveurs, proxys et « Tor » y sont simulés sur la machine elle-même (127.0.0.1).
    Une connexion (ou une recherche DNS) vers l'extérieur est bloquée et fait échouer le test.
    """
    attempts = []

    def guard(real_connect):
        def connect(self, address):
            if isinstance(address, tuple) and not _local(address[0]):
                attempts.append(address[0])
                raise ConnectionRefusedError(f"test sans Internet : connexion à {address[0]} bloquée")
            return real_connect(self, address)
        return connect

    real_getaddrinfo = socket.getaddrinfo

    def getaddrinfo(host, *args, **kwargs):
        if not _local(host) and _ip(host) is None:   # un nom à chercher sur Internet
            attempts.append(host)
            raise socket.gaierror(socket.EAI_NONAME, f"test sans Internet : {host} bloqué")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guard(socket.socket.connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guard(socket.socket.connect_ex))
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    yield attempts
    assert not attempts, f"ce test a essayé de sortir sur Internet : {attempts}"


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
