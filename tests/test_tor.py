# Tests de TorProxy avec un faux programme tor (script qui imite ses messages)
import os
import stat
import sys

import pytest

from app import paths
from app.tor_proxy import TorError, TorProxy

FAKE_TOR = """import sys, time
print("Nov 16 12:00:00.000 [notice] Tor 0.4.8 running", flush=True)
print("Nov 16 12:00:00.500 [notice] Opened Socks listener connection (ready) on 127.0.0.1:39001", flush=True)
print("Nov 16 12:00:00.500 [notice] Opened HTTP tunnel listener connection (ready) on 127.0.0.1:39002", flush=True)
print("Nov 16 12:00:01.000 [notice] Bootstrapped 10% (conn_done): Connected to a relay", flush=True)
print("Nov 16 12:00:02.000 [notice] Bootstrapped 75% (enough_dirinfo): Loaded enough directory info", flush=True)
{last}
"""
STARTED = 'print("Nov 16 12:00:03.000 [notice] Bootstrapped 100% (done): Done", flush=True)\ntime.sleep(60)'
FAILED = 'print("Nov 16 12:00:03.000 [err] Reading config failed--see warnings above.", flush=True)\nsys.exit(1)'


def install_fake_tor(tmp_path, monkeypatch, last, code=None):
    """
    Faux tor : un script Python, lancé par un petit lanceur (.cmd sous Windows, sh ailleurs).
    `code` remplace tout le script (sinon : progression 10 %, 75 %, puis `last`).
    """
    script = tmp_path / "fake_tor.py"
    script.write_text(code or FAKE_TOR.format(last=last))
    if sys.platform == "win32":
        launcher = tmp_path / "tor.cmd"
        launcher.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        launcher = tmp_path / "tor"
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        launcher.chmod(launcher.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(paths, "find_tor", lambda: str(launcher))


def test_start_reports_progress_and_stop(tmp_path, monkeypatch):
    install_fake_tor(tmp_path, monkeypatch, STARTED)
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
    install_fake_tor(tmp_path, monkeypatch, FAILED)
    tor = TorProxy()
    with pytest.raises(TorError) as error:
        tor.start()
    assert "Reading config failed" in str(error.value)
    assert not tor.running


def test_missing_tor(monkeypatch):
    monkeypatch.setattr(paths, "find_tor", lambda: None)
    with pytest.raises(TorError):
        TorProxy().start()


def test_tor_is_found_in_bin(tmp_path, monkeypatch):
    """tor.exe livré par fetch_binaries.py dans bin/, à côté de l'exécutable."""
    monkeypatch.setattr(paths, "app_dir", lambda: tmp_path)
    monkeypatch.setattr(paths, "_binary_cache", {})
    (tmp_path / "bin").mkdir()
    tor = tmp_path / "bin" / ("tor.exe" if sys.platform == "win32" else "tor")
    tor.write_text("")
    assert paths.find_tor() == str(tor)


def socks5_server(seen):
    """Mini proxy SOCKS5 avec identifiant / mot de passe, comme celui de Tor."""
    import socket
    import threading

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()

    def pipe(source, target):
        try:
            while data := source.recv(65536):
                target.sendall(data)
        except OSError:
            pass
        finally:
            target.close()

    def handle(client):
        client.recv(64)                                            # méthodes proposées
        client.sendall(b"\x05\x02")                                # on exige identifiant / mot de passe
        auth = client.recv(600)
        seen.append(auth[2:2 + auth[1]].decode())
        client.sendall(b"\x01\x00")
        request = client.recv(600)
        assert request[3] == 3                                     # nom de domaine : résolu par le proxy (socks5h)
        host = request[5:5 + request[4]].decode()
        port = int.from_bytes(request[5 + request[4]:7 + request[4]], "big")
        target = socket.create_connection((host, port))
        client.sendall(b"\x05\x00\x00\x01" + bytes(6))
        threading.Thread(target=pipe, args=(client, target), daemon=True).start()
        threading.Thread(target=pipe, args=(target, client), daemon=True).start()

    def serve():
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=handle, args=(client,), daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()
    return listener


def test_each_circuit_url_uses_its_own_socks_identity(tmp_path, monkeypatch, server, settings):
    from app.downloader import Downloader

    seen = []
    listener = socks5_server(seen)
    install_fake_tor(tmp_path, monkeypatch, STARTED)
    tor = TorProxy()
    tor.start()
    try:
        tor.port = listener.getsockname()[1]  # le faux tor n'écoute pas : on vise le mini proxy
        first, second = tor.new_circuit_url(), tor.new_circuit_url()
        assert first != second and first.startswith("socks5h://wv")
        downloader = Downloader(settings)
        url = server.url("clip.mp4").replace("127.0.0.1", "localhost")
        assert downloader.get_infos(url, first)["title"] == "clip"
        assert downloader.get_infos(url, second)["title"] == "clip"
        assert len(set(seen)) == 2  # deux identifiants = deux circuits Tor
    finally:
        tor.stop()
        listener.close()
    assert tor.new_circuit_url() is None


def test_download_first_reuses_the_circuit_of_the_search(tmp_path, monkeypatch, settings):
    from app.downloader import DownloadFailed
    from app.network import Network
    from app.queue_manager import DownloadItem

    install_fake_tor(tmp_path, monkeypatch, STARTED)
    tor = TorProxy()
    network = Network(settings, tor)
    item = DownloadItem("http://x/1", "video", {"label": "MP4"}, str(tmp_path), via="tor")
    with pytest.raises(DownloadFailed):
        network.proxy_for(item)  # Tor arrêté : jamais de connexion directe
    tor.start()
    try:
        good = tor.new_circuit_url()
        item.search_proxy = good
        assert network.proxy_for(item) == good       # 1re tentative : la sortie qui a marché
        second, third = network.proxy_for(item), network.proxy_for(item)
        assert len({good, second, third}) == 3        # puis un nouveau circuit à chaque fois
        item.search_proxy = "socks5h://old:x@127.0.0.1:1"  # circuit d'un Tor relancé depuis : ignoré
        assert network.proxy_for(item) != "socks5h://old:x@127.0.0.1:1"
    finally:
        tor.stop()


STUCK = """import time
print("Nov 16 12:00:01.000 [notice] Bootstrapped 5% (conn): Connecting to a relay", flush=True)
print("Nov 16 12:00:31.000 [warn] Problem bootstrapping. Stuck at 5% (conn): Connecting to a relay.", flush=True)
time.sleep(60)
"""


def test_tor_stuck_at_the_start_suggests_a_bridge(tmp_path, monkeypatch):
    """Réseau qui bloque Tor : coincé à 5 %. On le dit vite, en conseillant un pont."""
    import time

    from app import tor_proxy

    monkeypatch.setattr(tor_proxy, "STALLED_SECONDS", 1)
    install_fake_tor(tmp_path, monkeypatch, None, code=STUCK)
    started = time.monotonic()
    with pytest.raises(TorError, match="essaie un pont"):
        TorProxy().start()
    assert time.monotonic() - started < 10  # pas les 2 minutes du délai normal


def test_with_a_bridge_tor_gets_more_time(tmp_path, monkeypatch):
    """Par un pont, la connexion peut être lente : pas d'abandon précoce, et un autre conseil."""
    from app import tor_proxy

    monkeypatch.setattr(tor_proxy, "STALLED_SECONDS", 0.5)
    monkeypatch.setattr(tor_proxy, "BOOTSTRAP_TIMEOUT_BRIDGES", 2)
    install_fake_tor(tmp_path, monkeypatch, None, code=STUCK)
    options = {"bridges": ["obfs4 192.0.2.1:443 CDF2E852BF539B82BD10E27E9115A31734E378C2 cert=x iat-mode=0"],
               "plugins": [], "cwd": None}
    with pytest.raises(TorError, match="Essaie un autre pont"):
        TorProxy().start(bridges=options)


def test_cancelled_connection_is_abandoned(tmp_path, monkeypatch):
    """Interrupteur coupé ou pont modifié pendant la connexion (`cancelled`) : Tor est arrêté aussitôt."""
    import time

    install_fake_tor(tmp_path, monkeypatch, None, code=STUCK)
    tor = TorProxy()
    began = time.monotonic()
    with pytest.raises(TorError, match="annulée"):
        tor.start(cancelled=lambda: time.monotonic() - began > 1)
    assert time.monotonic() - began < 4
    assert not tor.running
    install_fake_tor(tmp_path, monkeypatch, STARTED)     # on peut le relancer juste après
    try:
        assert tor.start(cancelled=lambda: False) and tor.running
    finally:
        tor.stop()


def test_stop_interrupts_a_connection_in_progress(tmp_path, monkeypatch):
    """
    Fermer Glane pendant que Tor se connecte (jusqu'à 5 minutes par un pont) : stop()
    interrompt la connexion au lieu de l'attendre, ce qui figeait la fermeture.
    """
    import threading
    import time

    install_fake_tor(tmp_path, monkeypatch, None, code=STUCK)  # coincé à 5 %, ne finit jamais
    tor = TorProxy()
    errors = []
    starting = threading.Thread(target=lambda: errors.append(pytest.raises(TorError, tor.start)))
    starting.start()
    time.sleep(1)                       # Tor est lancé et « se connecte »
    began = time.monotonic()
    tor.stop()
    assert time.monotonic() - began < 3  # immédiat (le processus est arrêté, pas attendu)
    starting.join(5)
    assert not starting.is_alive()
    assert "annulée" in str(errors[0].value)
    assert not tor.running


# ------------------------------------------- ports, configuration, Tor resté ouvert
def test_ports_chosen_by_tor_and_own_configuration(tmp_path, monkeypatch):
    """Tor choisit ses ports (lus dans sa sortie), avec une configuration vide à nous."""
    import json
    import os

    record = tmp_path / "args.json"
    install_fake_tor(tmp_path, monkeypatch, f"import json\njson.dump(sys.argv[1:], open({str(record)!r}, 'w'))\n" + STARTED)
    tor = TorProxy()
    tor.start()
    try:
        assert (tor.port, tor.http_tunnel_url) == (39001, "http://127.0.0.1:39002")
        args = json.loads(record.read_text())
    finally:
        tor.stop()
    assert args[args.index("--SocksPort") + 1] == "auto" and args[args.index("--HTTPTunnelPort") + 1] == "auto"
    assert args[args.index("--__OwningControllerProcess") + 1] == str(os.getpid())  # s'arrête si Glane disparaît
    torrc = args[args.index("-f") + 1]
    assert args[args.index("--defaults-torrc") + 1] == torrc and open(torrc).read() == ""


LEFTOVER = """import sys
print("Nov 24 19:12:17.948 [notice] Opened Socks listener connection (ready) on 127.0.0.1:34205", flush=True)
print("Nov 24 19:12:17.000 [warn] It looks like another Tor process is running with the same data directory.  "
      "Waiting 5 seconds to see if it goes away.", flush=True)
print("Nov 24 19:12:22.000 [err] No, it's still there.  Exiting.", flush=True)
print("Nov 24 19:12:22.000 [err] Reading config failed--see warnings above.", flush=True)
open({count!r}, "a").write("x")
sys.exit(1)
"""


def test_tor_left_running_by_a_previous_session(tmp_path, monkeypatch):
    """Dossier de données encore utilisé : on réessaie, puis un message clair (messages réels de Tor)."""
    from app import tor_proxy

    count = tmp_path / "attempts"
    monkeypatch.setattr(tor_proxy, "LEFTOVER_ATTEMPTS", 3)
    monkeypatch.setattr(tor_proxy, "LEFTOVER_PAUSE", 0)
    install_fake_tor(tmp_path, monkeypatch, None, code=LEFTOVER.format(count=str(count)))
    with pytest.raises(TorError, match="Un Tor lancé par une session précédente de Glane tourne encore"):
        TorProxy().start()
    assert count.read_text() == "xxx"  # trois essais


def test_tor_error_gives_the_real_reason(tmp_path, monkeypatch):
    code = """import sys
print("Nov 24 19:00:00.000 [warn] Could not bind to 127.0.0.1:9050: Address already in use. Is Tor already running?", flush=True)
print("Nov 24 19:00:00.000 [err] Reading config failed--see warnings above.", flush=True)
sys.exit(1)
"""
    install_fake_tor(tmp_path, monkeypatch, None, code=code)
    with pytest.raises(TorError, match="Could not bind to 127.0.0.1:9050") as error:
        TorProxy().start()
    assert "see warnings above" not in str(error.value)


@pytest.fixture
def real_tor():
    from app import paths

    if os.environ.get("GITHUB_ACTIONS") == "true":
        pytest.skip("pas de vrai Tor sur les machines de GitHub : ces tests tournent sur ton PC")
    tor = paths.find_tor()
    if not tor:
        pytest.skip("Tor n'est pas installé")
    return tor


# Les tests avec le vrai Tor ne tournent que sur ton PC, jamais sur les machines de GitHub
# (voir .github/workflows/build.yml). Même là, ils ne contactent pas le réseau Tor.
OFFLINE = ["--DisableNetwork", "1"]


def test_real_tor_uses_our_configuration(real_tor, tmp_path):
    """Vrai Tor : lit notre torrc vide, jamais celui du système (/etc/tor/torrc, %APPDATA%\\tor\\torrc)."""
    import subprocess
    import time

    torrc = tmp_path / "torrc"
    torrc.write_text("")
    cmd = TorProxy().command(real_tor, tmp_path / "data", torrc) + OFFLINE
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    lines = []
    deadline = time.monotonic() + 30
    try:
        for line in process.stdout:
            lines.append(line)
            if "DisableNetwork is set" in line or time.monotonic() > deadline:
                break
    finally:
        process.kill()
        process.wait()
    read = [line for line in lines if "Read configuration file" in line]
    assert read and all(str(torrc) in line for line in read), "".join(lines)


def test_real_tor_stops_when_glane_disappears(real_tor, tmp_path):
    """__OwningControllerProcess : Tor s'arrête de lui-même quand le processus de Glane n'existe plus."""
    import subprocess
    import time

    glane = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])  # joue le rôle de Glane
    torrc = tmp_path / "torrc"
    torrc.write_text("")
    cmd = TorProxy().command(real_tor, tmp_path / "data", torrc) + OFFLINE
    cmd[cmd.index("--__OwningControllerProcess") + 1] = str(glane.pid)
    tor = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(3)
        assert tor.poll() is None            # Glane est là : Tor tourne
        glane.kill()                         # Glane disparaît (plantage, arrêt forcé...)
        glane.wait()
        deadline = time.monotonic() + 45     # Tor vérifie environ toutes les 15 s
        while tor.poll() is None and time.monotonic() < deadline:
            time.sleep(1)
        assert tor.poll() is not None, "Tor est resté ouvert après la disparition de Glane"
    finally:
        tor.kill()
        glane.kill()
