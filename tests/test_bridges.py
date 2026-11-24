# Tests des ponts Tor : ponts intégrés (vrai pt_config.json du Tor Project 14.5.3),
# ponts collés par l'utilisateur, options passées à tor
import json
import os
import sys
from pathlib import Path

import pytest

from app import bridges, paths
from app.network import Network, NetworkError
from tests.test_network import FakeTor

PT_CONFIG = Path(__file__).parent / "data" / "pt_config.json"
EXE = "lyrebird.exe" if sys.platform == "win32" else "lyrebird"

OBFS4 = ("obfs4 192.95.36.142:443 CDF2E852BF539B82BD10E27E9115A31734E378C2 "
         "cert=qUVQ0srL1JI/vO6V6m/24anYXiJD3QP2HgzUKQtQ7GRqqUvs7P+tG43RtAqdhLOALP7DJQ iat-mode=1")
WEBTUNNEL = ("webtunnel [2001:db8:9443:367a:3276:1e74:91c3:7a5a]:443 54BF1146B161573185FBA0299B0DC3A8F7D08080 "
             "url=https://d3pyjtpvxs6z0u.cloudfront.net/Exei6xoh1aev8fiethee ver=0.0.1")


@pytest.fixture
def lyrebird(tmp_path, monkeypatch):
    """lyrebird et pt_config.json dans un dossier avec un espace, comme C:\\Users\\Jean Dupont\\..."""
    folder = tmp_path / "Jean Dupont" / "bin"
    folder.mkdir(parents=True)
    (folder / EXE).write_text("")
    (folder / "pt_config.json").write_bytes(PT_CONFIG.read_bytes())
    monkeypatch.setattr(paths, "find_lyrebird", lambda: str(folder / EXE))
    monkeypatch.setattr(paths, "find_pt_config", lambda: str(folder / "pt_config.json"))
    return folder


def test_no_bridge(lyrebird):
    assert bridges.tor_options(bridges.NONE) is None


@pytest.mark.parametrize("choice, key, count", [
    (bridges.SNOWFLAKE, "snowflake", 2), (bridges.OBFS4, "obfs4", 11), (bridges.MEEK, "meek_lite", 1)])
def test_builtin_bridges_come_from_the_tor_project(lyrebird, choice, key, count):
    options = bridges.tor_options(choice)
    assert len(options["bridges"]) == count
    assert all(line.startswith(key + " ") for line in options["bridges"])
    assert options["cwd"] == str(lyrebird)
    for plugin in options["plugins"]:
        # chemin relatif : le dossier « Jean Dupont » contient un espace, que tor couperait
        assert plugin.split(" exec ")[1].split()[0] == os.path.join(os.curdir, EXE)


def test_builtin_bridges_are_found_by_type_not_group_name(lyrebird):
    # le Tor Project renomme ses groupes ("meek-azure" dans Tor 14.5) : seul le type compte
    config = json.loads(PT_CONFIG.read_text())
    config["bridges"] = {"meek": config["bridges"]["meek-azure"], "obfs4-2026": config["bridges"]["obfs4"],
                         "snowflake": config["bridges"]["snowflake"]}
    (lyrebird / "pt_config.json").write_text(json.dumps(config))
    assert len(bridges.tor_options(bridges.MEEK)["bridges"]) == 1
    assert len(bridges.tor_options(bridges.OBFS4)["bridges"]) == 11


def test_snowflake_uses_the_tor_project_plugin_line(lyrebird):
    # pt_config.json : "ClientTransportPlugin snowflake exec ${pt_path}lyrebird.exe"
    if sys.platform != "win32":
        (lyrebird / EXE).rename(lyrebird / "lyrebird.exe")  # même nom que dans pt_config.json
        paths.find_lyrebird = lambda: str(lyrebird / "lyrebird.exe")
    assert bridges.tor_options(bridges.SNOWFLAKE)["plugins"] == [f"snowflake exec {os.path.join(os.curdir, 'lyrebird.exe')}"]
    plugins = bridges.tor_options(bridges.OBFS4)["plugins"]
    assert plugins == [f"meek_lite,obfs2,obfs3,obfs4,scramblesuit,webtunnel exec {os.path.join(os.curdir, 'lyrebird.exe')}"]


def test_without_pt_config_custom_bridges_still_work(lyrebird, monkeypatch):
    monkeypatch.setattr(paths, "find_pt_config", lambda: None)  # sources sous Linux...
    with pytest.raises(bridges.BridgeError, match="Ponts intégrés introuvables"):
        bridges.tor_options(bridges.SNOWFLAKE)
    options = bridges.tor_options(bridges.CUSTOM, OBFS4 + "\n" + WEBTUNNEL)
    assert options["plugins"] == [f"obfs4,webtunnel exec {os.path.join(os.curdir, EXE)}"]


def test_pasted_bridges(lyrebird):
    text = f"""
    # copiés depuis bridges.torproject.org
    Bridge {OBFS4}
    {WEBTUNNEL}

    bridge 203.0.113.7:9001 4C331FA9B3D1D6D8FB0D8FBBF0C259C360D97E6A
    """
    assert bridges.parse_lines(text) == [
        OBFS4, WEBTUNNEL, "203.0.113.7:9001 4C331FA9B3D1D6D8FB0D8FBBF0C259C360D97E6A"]
    options = bridges.tor_options(bridges.CUSTOM, text)
    assert len(options["bridges"]) == 3


@pytest.mark.parametrize("text, message", [
    ("", "Aucun pont saisi"),
    ("# rien que des commentaires", "Aucun pont saisi"),
    ("fte 1.2.3.4:443 ABCD", "Type de pont inconnu : fte"),
    ("obfs4 pas-une-adresse cert=x", "ne ressemble pas à un pont"),
    ("https://bridges.torproject.org/options", "ne ressemble pas à un pont"),
])
def test_wrong_pasted_bridges(lyrebird, text, message):
    with pytest.raises(bridges.BridgeError, match=message):
        bridges.tor_options(bridges.CUSTOM, text)


def test_lyrebird_is_needed_for_disguised_bridges(lyrebird, monkeypatch):
    monkeypatch.setattr(paths, "find_lyrebird", lambda: None)
    with pytest.raises(bridges.BridgeError, match="lyrebird est introuvable"):
        bridges.tor_options(bridges.OBFS4)
    # un pont sans déguisement n'a besoin que de tor
    assert bridges.tor_options(bridges.CUSTOM, "203.0.113.7:9001 4C331FA9B3D1D6D8FB0D8FBBF0C259C360D97E6A")["plugins"] == []


def test_network_starts_tor_with_the_chosen_bridges(settings, lyrebird):
    tor = FakeTor()
    network = Network(settings, tor)
    network.connect()
    assert tor.bridges is None and network.bridge is None       # par défaut : pas de pont
    settings.set("tor_bridges", bridges.SNOWFLAKE)
    network.connect()
    assert tor.bridges["bridges"][0].startswith("snowflake ") and network.bridge == bridges.SNOWFLAKE
    network.disconnect()
    assert network.bridge is None


def test_wrong_bridges_are_reported_when_connecting(settings, lyrebird):
    settings.set("tor_bridges", bridges.CUSTOM)
    settings.set("tor_custom_bridges", "n'importe quoi")
    with pytest.raises(NetworkError, match="ne ressemble pas à un pont"):
        Network(settings, FakeTor()).connect()


def test_tor_receives_the_bridge_options(tmp_path, monkeypatch, lyrebird):
    """Vrai lancement de TorProxy avec un faux tor qui note ses arguments et son dossier."""
    from app.tor_proxy import TorProxy
    from tests.test_tor import STARTED, install_fake_tor

    record = tmp_path / "tor-args.json"
    install_fake_tor(tmp_path, monkeypatch, f"import json, os\njson.dump([sys.argv[1:], os.getcwd()], "
                                            f"open({str(record)!r}, 'w'))\n" + STARTED)
    tor = TorProxy()
    tor.start(bridges=bridges.tor_options(bridges.OBFS4))
    try:
        args, cwd = json.loads(record.read_text())
    finally:
        tor.stop()
    assert args[args.index("--UseBridges") + 1] == "1"
    assert args.count("--Bridge") == 11
    plugin = args[args.index("--ClientTransportPlugin") + 1]
    assert plugin.endswith("exec " + os.path.join(os.curdir, os.path.basename(paths.find_lyrebird())))
    assert os.path.samefile(cwd, lyrebird)  # tor lancé depuis le dossier de lyrebird
