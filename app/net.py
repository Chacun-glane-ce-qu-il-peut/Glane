# Petites requêtes HTTP (miniatures, IP de sortie Tor, mises à jour).
# On passe par la couche réseau de yt-dlp : elle gère nativement les proxys
# SOCKS (Tor) sans dépendance supplémentaire, et respecte le proxy système.
import json
import logging
import os

log = logging.getLogger(__name__)

USER_AGENT_HEADERS = {"Accept": "*/*"}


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


def http_get(url, proxy=None, timeout=20, max_bytes=64 * 1024 * 1024, headers=None):
    """Télécharge `url` et renvoie son contenu (bytes). Lève NetError en cas d'échec."""
    from yt_dlp import YoutubeDL  # import tardif : voir updater.activate_runtime()
    from yt_dlp.networking import Request

    opts = {"quiet": True, "no_warnings": True, "logger": _Quiet(), "socket_timeout": timeout, **tls_opts()}
    if proxy:
        opts["proxy"] = proxy
    try:
        with YoutubeDL(opts) as ydl:
            response = ydl.urlopen(Request(url, headers=dict(headers or USER_AGENT_HEADERS)))
            data = response.read(max_bytes + 1)
    except Exception as e:  # erreurs réseau, HTTP, proxy...
        raise NetError(str(e) or type(e).__name__) from e
    if len(data) > max_bytes:
        raise NetError("response too large")
    return data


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
