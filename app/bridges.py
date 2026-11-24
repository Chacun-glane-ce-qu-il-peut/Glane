# Ponts Tor (bridges) : pour atteindre le réseau Tor quand il est bloqué (pays, réseau
# d'école ou d'entreprise), ou pour cacher au fournisseur d'accès qu'on utilise Tor.
#
# - un pont est un relais d'entrée Tor qui n'est pas dans la liste publique ; un
#   « transport » (lyrebird) déguise le trafic entre l'appli et le pont : obfs4 (bruit
#   aléatoire), Snowflake (appel vidéo WebRTC vers des volontaires), meek (connexion vers
#   un grand réseau de diffusion), WebTunnel (site HTTPS ordinaire) ;
# - ponts intégrés : ceux que le Tor Project livre dans pt_config.json, avec le Tor Expert
#   Bundle (repris à chaque release de Glane, voir fetch_binaries.py) ;
# - ponts personnalisés : lignes obtenues sur bridges.torproject.org, collées dans les réglages.
#
# Les ponts ne changent que l'entrée du circuit : les sites voient toujours une sortie Tor.
import json
import logging
import os
import re

from app import paths
from app.i18n import t

log = logging.getLogger(__name__)

NONE, SNOWFLAKE, OBFS4, MEEK, CUSTOM = "none", "snowflake", "obfs4", "meek", "custom"
CHOICES = (NONE, SNOWFLAKE, OBFS4, MEEK, CUSTOM)
# ponts intégrés choisis par leur type, pas par leur nom dans pt_config.json : le Tor
# Project renomme ces groupes d'une version à l'autre ("meek-azure" dans Tor 14.5, autre en 16)
BUILTIN = {SNOWFLAKE: "snowflake", OBFS4: "obfs4", MEEK: "meek_lite"}
TRANSPORTS = ("obfs4", "webtunnel", "snowflake", "meek_lite")  # ceux que lyrebird sait faire
GET_BRIDGES_URL = "https://bridges.torproject.org/options"
# adresse d'un pont : 1.2.3.4:443 ou [2001:db8::1]:443
ADDRESS = re.compile(r"^(\d{1,3}(\.\d{1,3}){3}|\[[0-9A-Fa-f:.]+\]):\d{1,5}$")


class BridgeError(Exception):
    """Erreur à afficher telle quelle à l'utilisateur."""


def pt_config():
    """Contenu de pt_config.json (ponts intégrés, lancement de lyrebird), {} s'il manque."""
    path = paths.find_pt_config()
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as e:
        log.warning("pt_config.json illisible : %s", e)
        return {}


def _transport(line):
    """Transport d'une ligne de pont (obfs4...), None pour un pont sans déguisement."""
    first = line.split()[0]
    return None if ADDRESS.match(first) else first


def parse_lines(text):
    """
    Ponts collés par l'utilisateur, copiés depuis bridges.torproject.org ou le Tor Browser :
    un par ligne, avec ou sans le mot « Bridge » devant ; lignes vides et commentaires (#)
    ignorés. Lève BridgeError pour une ligne qui n'a pas la forme d'un pont.
    """
    lines = []
    for raw in str(text or "").splitlines():
        line = re.sub(r"^bridge\s+", "", raw.strip(), flags=re.IGNORECASE)
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        transport = _transport(line)
        address = parts[0] if transport is None else (parts[1] if len(parts) > 1 else "")
        if not ADDRESS.match(address):  # d'abord la forme : « transport adresse:port ... »
            raise BridgeError(t("bridge.invalid", v=_shorten(raw.strip())))
        if transport is not None and transport not in TRANSPORTS:
            raise BridgeError(t("bridge.unknown_transport", v=transport))
        lines.append(" ".join(parts))
    return lines


def _shorten(text, length=60):
    return text if len(text) <= length else text[:length - 1] + "…"


def bridge_lines(choice, custom_text=""):
    """Lignes « Bridge » à donner à Tor pour ce choix ; [] sans pont. Lève BridgeError."""
    if choice == CUSTOM:
        lines = parse_lines(custom_text)
        if not lines:
            raise BridgeError(t("bridge.custom_empty"))
        return lines
    if choice not in BUILTIN:
        return []
    groups = pt_config().get("bridges", {})
    lines = [str(line) for group in groups.values() if isinstance(group, list) for line in group
             if str(line).split() and _transport(str(line)) == BUILTIN[choice]]
    if not lines:
        raise BridgeError(t("bridge.builtin_missing"))
    return lines


def transport_plugins(lines):
    """
    (options ClientTransportPlugin, dossier depuis lequel lancer tor) pour ces ponts.
    lyrebird est donné par un chemin relatif à son dossier : Tor coupe cette option aux
    espaces, et le dossier d'installation peut en contenir (C:\\Users\\Jean Dupont\\...).
    Les lignes viennent de pt_config.json quand il est là, comme dans le Tor Browser.
    """
    needed = {_transport(line) for line in lines} - {None}
    if not needed:
        return [], None  # ponts sans déguisement : tor seul suffit
    lyrebird = paths.find_lyrebird()
    if not lyrebird:
        raise BridgeError(t("bridge.lyrebird_missing"))
    folder, exe = os.path.split(lyrebird)
    relative = os.path.join(os.curdir, exe)
    plugins = []
    for value in pt_config().get("pluggableTransports", {}).values():
        # "ClientTransportPlugin meek_lite,obfs2,obfs3,obfs4,scramblesuit,webtunnel exec ${pt_path}lyrebird.exe"
        match = re.match(r"ClientTransportPlugin (\S+) exec \$\{pt_path\}(\S+)(.*)$", str(value))
        if match and match.group(2) == exe and needed & set(match.group(1).split(",")):
            plugins.append(f"{match.group(1)} exec {relative}{match.group(3)}")
            needed -= set(match.group(1).split(","))
    if needed:  # pas de pt_config.json (Linux, sources...) : une ligne pour le reste
        plugins.append(f"{','.join(sorted(needed))} exec {relative}")
    return plugins, folder


def tor_options(choice, custom_text=""):
    """
    Options de Tor pour ce choix de pont : {"bridges", "plugins", "cwd"}, ou None sans
    pont. Lève BridgeError si ce pont ne peut pas être utilisé (lyrebird absent...).
    """
    lines = bridge_lines(choice, custom_text)
    if not lines:
        return None
    plugins, folder = transport_plugins(lines)
    return {"bridges": lines, "plugins": plugins, "cwd": folder}
