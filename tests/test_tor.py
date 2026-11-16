# Tests de TorProxy avec un faux programme tor (script qui imite ses messages)
import os
import stat
import sys

import pytest

from app import paths
from app.tor_proxy import TorError, TorProxy

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="le faux tor est un script shell")

FAKE_TOR = """#!/bin/sh
echo "Nov 16 12:00:00.000 [notice] Tor 0.4.8 running on Linux"
echo "Nov 16 12:00:01.000 [notice] Bootstrapped 10% (conn_done): Connected to a relay"
echo "Nov 16 12:00:02.000 [notice] Bootstrapped 75% (enough_dirinfo): Loaded enough directory info"
{last}
"""


def install_fake_tor(tmp_path, monkeypatch, last):
    script = tmp_path / "tor"
    script.write_text(FAKE_TOR.format(last=last))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(paths, "find_tor", lambda: str(script))


def test_start_reports_progress_and_stop(tmp_path, monkeypatch):
    install_fake_tor(tmp_path, monkeypatch,
                     'echo "Nov 16 12:00:03.000 [notice] Bootstrapped 100% (done): Done"\nexec sleep 60')
    tor = TorProxy()
    progress = []
    proxy = tor.start(on_progress=progress.append)
    assert progress == [10, 75, 100]
    assert tor.running and proxy == f"socks5h://127.0.0.1:{tor.port}"
    assert tor.start() == proxy  # déjà lancé : ne relance pas

    process = tor.tor_process
    tor.stop()
    assert not tor.running and tor.proxy_url is None
    assert process.poll() is not None  # le processus est bien terminé


def test_start_failure_gives_tor_message(tmp_path, monkeypatch):
    install_fake_tor(tmp_path, monkeypatch,
                     'echo "Nov 16 12:00:03.000 [err] Reading config failed--see warnings above."\nexit 1')
    tor = TorProxy()
    with pytest.raises(TorError) as error:
        tor.start()
    assert "Reading config failed" in str(error.value)
    assert not tor.running


def test_missing_tor(monkeypatch):
    monkeypatch.setattr(paths, "find_tor", lambda: None)
    with pytest.raises(TorError):
        TorProxy().start()


def test_bundled_tor_path_exists():
    bundle = paths.resource_dir() / paths.TOR_BUNDLE / "tor.exe"
    assert os.path.isfile(bundle)
