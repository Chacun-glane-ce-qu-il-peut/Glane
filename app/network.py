# Connexion anonyme : Tor (par défaut, intégré à l'appli) ou un proxy fourni par
# l'utilisateur (VPN, serveur perso...). Un seul interrupteur dans la fenêtre
# principale ; le choix entre les deux se fait dans les réglages.
#
# Règle de sécurité : un téléchargement demandé via Tor ou via le proxy ne repasse
# jamais en connexion directe. Si la connexion anonyme n'est plus là, il échoue.
import logging
from urllib.parse import urlsplit

from app import bridges, downloader, net
from app.downloader import DownloadFailed
from app.i18n import t

log = logging.getLogger(__name__)

TOR, PROXY = "tor", "proxy"
TOR_ATTEMPTS = 12  # circuits Tor différents essayés avant d'abandonner (pas infini : le lien peut être réellement mort)

# schéma saisi -> schéma utilisé. Les variantes "h" / "a" font résoudre les noms de
# domaine par le proxy : sinon les requêtes DNS partiraient en clair depuis la machine.
SCHEMES = {
    "socks": "socks5h", "socks5": "socks5h", "socks5h": "socks5h",
    "socks4": "socks4a", "socks4a": "socks4a",
    "http": "http", "https": "https",
}


class NetworkError(Exception):
    """Erreur à afficher telle quelle à l'utilisateur."""


def normalize_proxy(text):
    """
    Adresse de proxy saisie par l'utilisateur -> URL utilisable par yt-dlp.
    Accepte "serveur:1080" (SOCKS5 par défaut), "socks5://user:mdp@serveur:1080",
    "http://serveur:8080"... Lève NetworkError avec un message compréhensible.
    """
    text = (text or "").strip()
    if not text:
        raise NetworkError(t("proxy.missing"))
    if "://" not in text:
        text = "socks5h://" + text
    parts = urlsplit(text)
    scheme = SCHEMES.get(parts.scheme.lower())
    if scheme is None:
        raise NetworkError(t("proxy.err.scheme", v=parts.scheme))
    try:
        port = parts.port
    except ValueError:
        port = None
    if not parts.hostname or not port or parts.path not in ("", "/") or parts.query or parts.fragment:
        raise NetworkError(t("proxy.err.address"))
    return f"{scheme}://{parts.netloc}"


def describe_proxy(url):
    """'serveur:1080' : une adresse affichable, sans identifiant ni mot de passe."""
    parts = urlsplit(url)
    host = f"[{parts.hostname}]" if ":" in (parts.hostname or "") else parts.hostname
    return f"{host}:{parts.port}"


class Network:
    def __init__(self, settings, tor_proxy):
        self.settings = settings
        self.tor = tor_proxy
        self.active = None      # TOR / PROXY quand l'interrupteur est activé et la connexion vérifiée
        self.proxy_url = None   # adresse du proxy vérifiée à la connexion
        self.exit_ip = None
        self.bridge = None      # pont Tor en service (voir app/bridges.py), None : connexion directe à Tor

    # ------------------------------------------------------------------ état
    @property
    def mode(self):
        """Mode choisi dans les réglages (pas forcément connecté)."""
        return PROXY if self.settings.get("anon_mode") == PROXY else TOR

    @property
    def connected(self):
        if self.active == TOR:
            return self.tor.running
        return self.active == PROXY

    def lost(self):
        """True si Tor était connecté et s'est arrêté tout seul."""
        return self.active == TOR and not self.tor.running

    # --------------------------------------------------------- (dé)connexion
    def connect(self, on_progress=None):
        """
        Active la connexion anonyme du mode choisi et renvoie l'IP de sortie
        (None si elle n'a pas pu être vérifiée, possible avec Tor). Lève NetworkError.
        """
        from app.tor_proxy import TorError

        self.disconnect()
        if self.mode == TOR:
            choice = self.settings.get("tor_bridges")
            try:
                options = bridges.tor_options(choice, self.settings.get("tor_custom_bridges"))
                self.tor.start(on_progress=on_progress, bridges=options)
            except (TorError, bridges.BridgeError) as e:
                raise NetworkError(str(e)) from e
            self.bridge = choice if options else None
            if on_progress:
                on_progress(None)  # étape suivante : vérification
            self.exit_ip = self.tor.test_tor_connexion()
            self.active = TOR
            return self.exit_ip

        url = normalize_proxy(self.settings.get("custom_proxy"))
        # Un proxy injoignable ne doit pas être activé : on vérifie qu'il répond
        self.exit_ip = self.check_proxy(url)
        self.proxy_url = url
        self.active = PROXY
        return self.exit_ip

    @staticmethod
    def check_proxy(url):
        """IP de sortie vue à travers ce proxy, ou NetworkError s'il ne répond pas."""
        try:
            return net.exit_ip(url)
        except net.NetError as e:
            log.info("Proxy %s injoignable : %s", describe_proxy(url), e)
            raise NetworkError(t("proxy.failed", v=e)) from e

    def disconnect(self):
        self.active = None
        self.proxy_url = None
        self.exit_ip = None
        self.bridge = None
        self.tor.stop()

    # ------------------------------------------------------------- les proxys
    def current(self):
        """Proxy des requêtes annexes (mises à jour...) : celui en service, sinon None."""
        if self.active == TOR:
            return self.tor.proxy_url
        if self.active == PROXY:
            return self.proxy_url
        return None

    @property
    def strict(self):
        """
        Mode strict (option des réglages) : rien ne se connecte sans Tor ou le proxy, ni
        recherche, ni miniature, ni téléchargement, ni mise à jour (voir Controller.check_updates).
        """
        return bool(self.settings.get("strict_anon"))

    def search_routes(self):
        """
        (via, liste des proxys à essayer) pour une recherche. Via Tor, chaque essai
        passe par un nouveau circuit, donc une autre adresse de sortie.
        """
        if self.active == TOR and self.tor.running:
            return TOR, [self.tor.new_circuit_url for _ in range(TOR_ATTEMPTS)]
        if self.active == PROXY:
            return PROXY, [lambda: self.proxy_url]
        if self.strict:
            raise DownloadFailed(t("strict.search"))
        return None, [lambda: None]

    def ffmpeg_proxy(self, proxy):
        """
        Proxy HTTP à imposer à ffmpeg quand yt-dlp lui confie un téléchargement : pour un
        circuit de notre Tor, son tunnel HTTP (ffmpeg ignore les proxys SOCKS et irait en
        direct). Voir downloader.ffmpeg_proxy pour les autres cas.
        """
        own_tor = bool(proxy) and self.tor.running and (
            proxy == self.tor.proxy_url or proxy.endswith(f"@127.0.0.1:{self.tor.port}"))
        return downloader.ffmpeg_proxy(proxy, self.tor.http_tunnel_url if own_tor else None)

    def proxy_for(self, item):
        """Proxy d'un élément de la file (lève DownloadFailed si sa connexion n'est plus là)."""
        via = getattr(item, "via", None)
        if via is None:
            if not self.strict:
                return None
            # mode strict : un téléchargement prévu en direct passe par la connexion active
            # (plus protégée), jamais en direct
            if self.active == TOR and self.tor.running:
                return self.tor.new_circuit_url()
            if self.active == PROXY and self.proxy_url:
                return self.proxy_url
            raise DownloadFailed(t("strict.download"))
        if via == TOR:
            if not self.tor.running:
                raise DownloadFailed(t("err.tor_off"))
            # 1re tentative : le circuit par lequel la recherche vient de réussir (sortie
            # acceptée par le site). Ensuite : un nouveau circuit à chaque tentative.
            proxy, item.search_proxy = getattr(item, "search_proxy", None), None
            if proxy and proxy.endswith(f":{self.tor.port}"):
                return proxy
            return self.tor.new_circuit_url()
        if self.active != PROXY or not self.proxy_url:
            raise DownloadFailed(t("err.proxy_off"))
        return self.proxy_url

    def proxy_for_thumbnail(self, via):
        """Proxy d'une miniature ; False s'il ne faut pas la charger (connexion absente)."""
        if via is None:
            return (self.current() or False) if self.strict else None
        if via == TOR:
            return self.tor.proxy_url or False
        return self.proxy_url if self.active == PROXY else False
