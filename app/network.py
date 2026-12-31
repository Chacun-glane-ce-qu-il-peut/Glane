# Connexion anonyme : Tor (par défaut, intégré à l'appli) ou un proxy fourni par
# l'utilisateur (VPN, serveur perso...). Un seul interrupteur dans la fenêtre
# principale ; le choix entre les deux se fait dans les réglages.
#
# Règle de sécurité : ce qui a commencé via Tor ou via le proxy (recherche, téléchargement,
# vérification des mises à jour) ne repasse jamais en connexion directe. Si la connexion
# anonyme n'est plus là, une erreur est levée : pour yt-dlp, « pas de proxy » (None) veut
# dire « en direct », donc None n'est renvoyé que quand la connexion directe est voulue.
import logging
import re
import threading
from urllib.parse import quote, urlsplit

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


class Superseded(NetworkError):
    """Connexion abandonnée : l'utilisateur est passé à autre chose entre-temps (rien à afficher)."""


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
    kind, rest = text.split("://", 1)
    scheme = SCHEMES.get(kind.lower())
    if scheme is None:
        raise NetworkError(t("proxy.err.scheme", v=kind))
    # Dans l'identifiant et le mot de passe, les caractères comme # / ? [ + (courants dans un mot
    # de passe) sont codés, sinon ils couperaient l'adresse ; ceux déjà codés (%40) le restent.
    credentials, at, address = rest.rpartition("@")
    user, colon, password = credentials.partition(":")
    credentials = quote(user, safe="%") + colon + quote(password, safe="%")
    try:
        parts = urlsplit(f"{scheme}://{address}")
        complete = bool(parts.hostname and parts.port)
    except ValueError:  # crochets d'une adresse IPv6 mal placés, port qui n'est pas un nombre...
        complete = False
    if not complete or re.search(r"\s", address) or parts.path not in ("", "/") or parts.query or parts.fragment:
        raise NetworkError(t("proxy.err.address"))
    return f"{scheme}://{credentials}{at}{parts.netloc}"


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
        self._lock = threading.Lock()          # une seule connexion ou déconnexion à la fois
        self._request = 0                       # numéro de la dernière demande (voir new_request)
        self._request_lock = threading.Lock()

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
    def new_request(self):
        """
        Numéro d'une nouvelle demande : interrupteur, réglage de la connexion modifié, fermeture.
        À prendre au moment de l'action (dans le thread du GUI), puis à donner à connect() ou
        disconnect() : seule la dernière demande compte. Une connexion commencée avant elle
        s'arrête d'elle-même, au lieu de s'activer plus tard avec d'anciens réglages.
        """
        with self._request_lock:
            self._request += 1
            return self._request

    def is_current(self, request):
        return request == self._request

    def _check(self, request):
        if not self.is_current(request):
            raise Superseded()

    def connect(self, on_progress=None, request=None):
        """
        Active la connexion anonyme du mode choisi et renvoie l'IP de sortie
        (None si elle n'a pas pu être vérifiée, possible avec Tor). Lève NetworkError,
        ou Superseded si une demande plus récente est arrivée (voir new_request).
        """
        request = request or self.new_request()
        with self._lock:  # une tentative dépassée rend la main en une fraction de seconde
            self._check(request)  # avant de toucher à quoi que ce soit : l'autre est peut-être connectée
            self._reset()
            try:
                if self.mode == TOR:
                    self._connect_tor(on_progress, request)
                else:
                    self._connect_proxy(request)
            except BaseException:
                self._reset()
                raise
            return self.exit_ip

    def _connect_tor(self, on_progress, request):
        from app.tor_proxy import TorError

        choice = self.settings.get("tor_bridges")
        try:
            options = bridges.tor_options(choice, self.settings.get("tor_custom_bridges"))
            self.tor.start(on_progress=on_progress, bridges=options,
                           cancelled=lambda: not self.is_current(request))
        except (TorError, bridges.BridgeError) as e:
            self._check(request)  # abandonnée : ce n'est pas une erreur à montrer
            raise NetworkError(str(e)) from e
        if on_progress:
            on_progress(None)  # étape suivante : vérification
        self.exit_ip = self._wait_for(self.tor.test_tor_connexion, request)
        self.bridge = choice if options else None
        self.active = TOR

    def _connect_proxy(self, request):
        url = normalize_proxy(self.settings.get("custom_proxy"))
        # Un proxy injoignable ne doit pas être activé : on vérifie qu'il répond
        self.exit_ip = self._wait_for(lambda: self.check_proxy(url), request)
        self.proxy_url = url
        self.active = PROXY

    def _wait_for(self, action, request):
        """
        Résultat de action(), exécutée dans un thread à part : à travers un proxy muet, une
        requête peut durer 40 s, et on n'attend pas sa fin si une demande plus récente arrive.
        """
        result = {}
        done = threading.Event()

        def work():
            try:
                result["value"] = action()
            except Exception as e:
                result["error"] = e
            finally:
                done.set()

        threading.Thread(target=work, daemon=True, name="network-check").start()
        while not done.wait(0.1):
            self._check(request)
        self._check(request)
        if "error" in result:
            raise result["error"]
        return result["value"]

    @staticmethod
    def check_proxy(url):
        """IP de sortie vue à travers ce proxy, ou NetworkError s'il ne répond pas."""
        try:
            return net.exit_ip(url)
        except net.NetError as e:
            log.info("Proxy %s injoignable : %s", describe_proxy(url), e)
            raise NetworkError(t("proxy.failed", v=e)) from e

    def disconnect(self, request=None):
        request = request or self.new_request()
        with self._lock:
            if self.is_current(request):  # sinon, la demande plus récente s'en charge
                self._reset()

    def _reset(self):
        self.active = None
        self.proxy_url = None
        self.exit_ip = None
        self.bridge = None
        self.tor.stop()

    # ------------------------------------------------------------- les proxys
    def current(self):
        """Proxy en service, None s'il n'y en a pas (ou plus : Tor vient de s'arrêter)."""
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

    def tor_circuit(self):
        """Proxy d'un nouveau circuit Tor. Lève DownloadFailed si Tor n'est plus là."""
        url = self.tor.new_circuit_url()
        if not url:
            raise DownloadFailed(t("err.tor_off"))
        return url

    def user_proxy(self):
        """Proxy de l'utilisateur. Lève DownloadFailed s'il n'est plus connecté."""
        url = self.proxy_url
        if self.active != PROXY or not url:
            raise DownloadFailed(t("err.proxy_off"))
        return url

    def search_routes(self):
        """(via, liste des proxys à essayer) pour une recherche (voir routes)."""
        return self.routes(TOR_ATTEMPTS, "strict.search")

    def routes(self, attempts, refusal):
        """
        (via, liste de fonctions qui donnent chacune un proxy à essayer) pour une recherche ou
        une mise à jour. Via Tor, chaque essai passe par un nouveau circuit, donc une autre
        adresse de sortie. Ces fonctions lèvent DownloadFailed si la connexion a été coupée
        entre-temps ; routes() aussi, en mode strict, si rien n'est connecté (`refusal`).
        """
        via = self.active
        if via == TOR:
            return TOR, [self.tor_circuit] * attempts
        if via == PROXY:
            return PROXY, [self.user_proxy]

        def direct():
            if self.strict:
                raise DownloadFailed(t(refusal))
            return None

        direct()  # mode strict : refusé tout de suite
        return None, [direct]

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
        if item.via is None:
            if not self.strict:
                return None
            # mode strict : un téléchargement prévu en direct passe par la connexion active, et
            # y reste (avec autant de tentatives que s'il avait été demandé ainsi)
            active = self.active
            if active is None:
                raise DownloadFailed(t("strict.download"))
            item.via = active
        if item.via == TOR:
            # 1re tentative : le circuit par lequel la recherche vient de réussir (sortie
            # acceptée par le site). Ensuite : un nouveau circuit à chaque tentative.
            proxy, item.search_proxy = item.search_proxy, None
            if proxy and self.tor.running and proxy.endswith(f":{self.tor.port}"):
                return proxy
            return self.tor_circuit()
        return self.user_proxy()

    def proxy_for_thumbnail(self, via):
        """Proxy d'une miniature ; False s'il ne faut pas la charger (connexion absente)."""
        if via is None:
            return (self.current() or False) if self.strict else None
        if via == TOR:
            return self.tor.proxy_url or False
        return (self.proxy_url if self.active == PROXY else None) or False
