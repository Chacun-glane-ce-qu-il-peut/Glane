# Les machines de GitHub ne lancent jamais Tor (voir l'en-tête de .github/workflows/build.yml) :
# en novembre 2026, GitHub a bloqué l'organisation, très probablement à cause de tests qui le
# lançaient sur ses machines. Les tests avec le vrai Tor tournent sur ton PC.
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
