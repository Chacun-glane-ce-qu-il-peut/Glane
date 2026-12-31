# Petites requêtes HTTP (miniatures, IP de sortie Tor, mises à jour).
# On passe par la couche réseau de yt-dlp : elle gère nativement les proxys
# SOCKS (Tor) sans dépendance supplémentaire, et respecte le proxy système.
import hashlib
import json
import logging
import os
import re

log = logging.getLogger(__name__)

USER_AGENT_HEADERS = {"Accept": "*/*"}
# Seules adresses que yt-dlp sait faire passer par un proxy. Les autres (ftp://, rtmp://...) partaient
# en direct, avec la vraie adresse IP, même quand Tor ou le proxy était connecté.
PROXY_SCHEMES = ("http", "https", "ws", "wss")


class NetError(Exception):
    pass


class _Quiet:
    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass


def tls_opts():
    """
    yt-dlp utilise par défaut les certificats du paquet certifi. Si l'utilisateur
    a défini SSL_CERT_FILE (proxy d'entreprise qui inspecte le HTTPS...), on
    utilise à la place les certificats du système, qui tiennent compte de cette variable.
    """
    if os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR"):
        return {"compat_opts": ["no-certifi"]}
    return {}


def bypasses_proxy(url):
    """True si yt-dlp irait à cette adresse en direct, sans passer par le proxy."""
    from yt_dlp.utils import sanitize_url  # corrige aussi les fautes courantes (httpss://)

    match = re.match(r"\s*([a-z][a-z0-9+.-]*)://", sanitize_url(str(url or "")), re.IGNORECASE)
    return bool(match) and match.group(1).lower() not in PROXY_SCHEMES


def _check_url(url, proxy):
    if proxy and bypasses_proxy(url):
        raise NetError(f"{url.split(':')[0]}:// cannot go through the proxy")


def _ydl_opts(proxy, timeout):
    opts = {"quiet": True, "no_warnings": True, "logger": _Quiet(), "socket_timeout": timeout, **tls_opts()}
    if proxy:
        opts["proxy"] = proxy
    return opts


def http_get(url, proxy=None, timeout=20, max_bytes=64 * 1024 * 1024, headers=None):
    """Télécharge `url` et renvoie son contenu (bytes). Lève NetError en cas d'échec."""
    from yt_dlp import YoutubeDL  # import tardif : voir updater.activate_runtime()
    from yt_dlp.networking import Request

    _check_url(url, proxy)
    try:
        with YoutubeDL(_ydl_opts(proxy, timeout)) as ydl:
            response = ydl.urlopen(Request(url, headers=dict(headers or USER_AGENT_HEADERS)))
            data = response.read(max_bytes + 1)
    except Exception as e:  # erreurs réseau, HTTP, proxy...
        raise NetError(str(e) or type(e).__name__) from e
    if len(data) > max_bytes:
        raise NetError("response too large")
    return data


def http_download(url, path, proxy=None, timeout=60, max_bytes=1024 ** 3, headers=None, on_progress=None):
    """
    Télécharge `url` dans le fichier `path` morceau par morceau (gros fichiers, comme
    l'installeur de l'appli) et renvoie l'empreinte SHA-256 du contenu reçu.
    `on_progress(reçu, total)` suit l'avancement (total : None si inconnu).
    Lève NetError en cas d'échec ; le fichier peut alors être incomplet.
    """
    from yt_dlp import YoutubeDL
    from yt_dlp.networking import Request

    _check_url(url, proxy)
    digest = hashlib.sha256()
    received = 0
    try:
        with YoutubeDL(_ydl_opts(proxy, timeout)) as ydl, open(path, "wb") as f:
            response = ydl.urlopen(Request(url, headers=dict(headers or USER_AGENT_HEADERS)))
            try:
                total = int(response.headers.get("Content-Length") or 0) or None
            except ValueError:
                total = None
            if response.headers.get("Content-Encoding", "identity") != "identity":
                total = None  # taille compressée : ne correspond pas aux octets reçus
            while True:
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                received += len(chunk)
                if received > max_bytes:
                    raise NetError("response too large")
                f.write(chunk)
                digest.update(chunk)
                if on_progress:
                    on_progress(received, total)
    except NetError:
        raise
    except Exception as e:  # erreurs réseau, HTTP, proxy, disque plein...
        raise NetError(str(e) or type(e).__name__) from e
    if total is not None and received != total:
        raise NetError(f"incomplete download ({received} / {total} bytes)")
    return digest.hexdigest()


def http_get_json(url, proxy=None, timeout=20, headers=None):
    try:
        return json.loads(http_get(url, proxy=proxy, timeout=timeout, headers=headers).decode("utf-8"))
    except ValueError as e:
        raise NetError(f"invalid JSON: {e}") from e


def exit_ip(proxy=None, timeout=20):
    """
    Adresse IP publique vue depuis Internet à travers `proxy`. On essaie le service
    de Tor (qui marche aussi hors Tor) puis ipify. Lève NetError si les deux échouent.
    """
    try:
        data = http_get_json("https://check.torproject.org/api/ip", proxy=proxy, timeout=timeout)
        if data.get("IP"):
            return str(data["IP"])
    except NetError as e:
        log.info("check.torproject.org injoignable : %s", e)
    try:
        return http_get("https://api.ipify.org", proxy=proxy, timeout=timeout).decode("ascii").strip()
    except UnicodeDecodeError as e:
        raise NetError("invalid response") from e
