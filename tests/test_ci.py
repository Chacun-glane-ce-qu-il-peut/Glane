# Les machines de GitHub ne lancent jamais Tor (voir l'en-tête de .github/workflows/build.yml) :
# en novembre 2026, GitHub a bloqué l'organisation, très probablement à cause de tests qui le
# lançaient sur ses machines. Les tests avec le vrai Tor tournent sur ton PC.
# Et aucun test n'utilise Internet (garde-fou no_internet de tests/conftest.py).
import re
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
INSTALL = re.compile(r"\b(?:apt-get|apt|choco|winget|brew|pip|snap)\s+install\b")
RUN = re.compile(
    r"\b(?:tor|lyrebird)\.exe['\"]?\s+-"                         # ./bin/tor.exe --version, Start-Process ...
    r"|^\s*(?:sudo\s+|&\s*)?['\"]?(?:tor|lyrebird)['\"]?(?:\s|$)"  # tor --version, & "tor"
    r"|\b(?:systemctl|service)\s+\S+\s+tor\b|\bservice\s+tor\b")  # le service Tor du système


def workflow_lines(text=None):
    sources = [("test", text)] if text is not None else [
        (path.name, path.read_text(encoding="utf-8")) for path in sorted(WORKFLOWS.glob("*.y*ml"))]
    for name, content in sources:
        for number, line in enumerate(content.splitlines(), 1):
            yield f"{name}:{number}: {line.strip()}", line


def tor_in_ci(text=None):
    return [where for where, line in workflow_lines(text)
            if (INSTALL.search(line) and re.search(r"\btor\b", line)) or RUN.search(line)]


def test_ci_never_installs_or_runs_tor():
    assert list(WORKFLOWS.glob("*.y*ml"))
    assert tor_in_ci() == []


@pytest.mark.parametrize("line", [
    "        run: sudo apt-get update && sudo apt-get install -y --no-install-recommends ffmpeg tor",
    "          ./bin/tor.exe --version",
    "          ./bin/lyrebird.exe -version",
    '          $p = Start-Process "$app\\bin\\tor.exe" -ArgumentList "--DisableNetwork", "1"',
    "          tor --SocksPort auto",
    "          sudo systemctl start tor",
    "          choco install tor -y",
])
def test_the_check_sees_tor(line):
    assert tor_in_ci(line)


def test_tests_never_reach_the_internet(no_internet):
    """Garde-fou de tests/conftest.py : rien ne sort de la machine pendant les tests."""
    import socket

    with socket.socket() as sock, pytest.raises(ConnectionRefusedError, match="test sans Internet"):
        sock.connect(("192.0.2.1", 443))                 # adresse réservée à la documentation
    with pytest.raises(socket.gaierror, match="test sans Internet"):
        socket.getaddrinfo("www.youtube.com", 443)
    with pytest.raises(OSError, match="test sans Internet"):
        socket.create_connection(("pypi.org", 443), timeout=1)
    assert no_internet == ["192.0.2.1", "www.youtube.com", "pypi.org"]
    no_internet.clear()                                  # tentatives voulues : c'est ce qu'on vérifie
    with socket.socket() as server:                       # la machine elle-même reste joignable
        server.bind(("127.0.0.1", 0))
        server.listen()
        socket.create_connection(server.getsockname(), timeout=2).close()


@pytest.mark.parametrize("line", [
    "          python fetch_binaries.py --no-tor",
    "          python fetch_binaries.py --require-signature",
    '          Check (Test-Path "$app\\bin\\tor.exe") "tor.exe absent"',
    '          Check (-not (Get-Process -Name tor -ErrorAction SilentlyContinue)) "Glane a lancé Tor tout seul"',
    "      # Tor et lyrebird ne sont pas lancés ici (voir en tête)",
    "      - name: Install ffmpeg (Ubuntu)",
])
def test_the_check_allows_downloading_and_checking_files(line):
    assert tor_in_ci(line) == []
