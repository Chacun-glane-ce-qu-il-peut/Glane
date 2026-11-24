# Gestion de la connexion via Tor
import logging
import re
import secrets
import socket
import subprocess
import sys
import threading
import time

from app import net, paths
from app.i18n import t

log = logging.getLogger(__name__)

DEFAULT_PORT = 9050
BOOTSTRAP_TIMEOUT = 120         # secondes
BOOTSTRAP_TIMEOUT_BRIDGES = 300  # par un pont (Snowflake surtout), la connexion est plus lente
# Sans pont, Tor qui reste coincé tout au début (≤ 10 % : il n'atteint aucun relais) pendant
# une minute est très probablement bloqué sur ce réseau : on le dit tôt, en conseillant un pont.
STALLED_PERCENT = 10
STALLED_SECONDS = 60


class TorError(Exception):
    """Erreur à afficher telle quelle à l'utilisateur."""


class TorProxy:
    def __init__(self):
        self.tor_process = None
        self.port = None
        self.http_tunnel_port = None  # proxy HTTP (CONNECT) de Tor, pour ffmpeg
        self.exit_ip = None
        self._starting = None  # processus Tor en train de se connecter (stop() peut l'interrompre)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ état
    @property
    def running(self):
        return self.tor_process is not None and self.tor_process.poll() is None and self.port is not None

    @property
    def proxy_url(self):
        """
        URL du proxy SOCKS de Tor, None si Tor n'est pas lancé.
        socks5h (et non socks5) : les noms de domaine sont résolus par Tor,
        pas par le DNS de la machine.
        """
        return f"socks5h://127.0.0.1:{self.port}" if self.running else None

    @property
    def http_tunnel_url(self):
        """
        Proxy HTTP de Tor (son HTTPTunnelPort), None si Tor n'est pas lancé. Pour ffmpeg :
        quand yt-dlp lui confie un téléchargement (directs, certains flux HLS), ffmpeg ignore
        les proxys SOCKS et se connecterait en direct, mais il sait utiliser un proxy HTTP.
        """
        return f"http://127.0.0.1:{self.http_tunnel_port}" if self.running and self.http_tunnel_port else None

    def new_circuit_url(self):
        """
        Comme proxy_url, mais avec un identifiant SOCKS aléatoire : Tor fait passer
        chaque identifiant par un circuit différent, donc par une autre adresse IP
        de sortie. Utile quand un site (YouTube...) bloque la sortie en cours.
        """
        if not self.running:
            return None
        return f"socks5h://wv{secrets.token_hex(6)}:x@127.0.0.1:{self.port}"

    def available(self):
        return paths.find_tor() is not None

    # ------------------------------------------------------------- démarrage
    def start(self, on_progress=None, bridges=None):
        """
        Lance Tor en tant que processus externe et attend qu'il soit connecté
        au réseau. `on_progress(pourcentage)` suit l'avancement. `bridges` : options
        des ponts (voir bridges.tor_options), None pour une connexion directe à Tor.
        Lève TorError.
        """
        with self._lock:
            if self.running:
                return self.proxy_url
            if self._starting is not None:
                raise TorError(t("tor.failed", v="already starting"))
            tor_path = paths.find_tor()
            if not tor_path:
                raise TorError(t("tor.missing"))

            port = self._free_port()
            tunnel_port = self._free_port(preferred=(), avoid=port)
            data_dir = paths.user_data_dir() / "tor"
            data_dir.mkdir(parents=True, exist_ok=True)
            cmd = [tor_path, "--SocksPort", f"127.0.0.1:{port}", "--HTTPTunnelPort", f"127.0.0.1:{tunnel_port}",
                   "--DataDirectory", str(data_dir), "--Log", "notice stdout"]
            if bridges:
                cmd += ["--UseBridges", "1"]
                for plugin in bridges["plugins"]:
                    cmd += ["--ClientTransportPlugin", plugin]
                for line in bridges["bridges"]:
                    cmd += ["--Bridge", line]
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0  # pas de console
            try:
                # avec des ponts, tor lance lyrebird par un chemin relatif à son dossier
                process = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                           errors="replace", creationflags=flags,
                                           cwd=(bridges or {}).get("cwd") or None)
            except OSError as e:
                raise TorError(t("tor.failed", v=e)) from e
            self._starting = process

        # La connexion (jusqu'à 5 minutes par un pont) se fait sans garder le verrou :
        # stop() peut l'interrompre à tout moment (fermeture de Glane, réglages modifiés)
        # au lieu d'attendre qu'elle se termine, ce qui figeait la fermeture.
        try:
            self._wait_bootstrap(process, on_progress, bridges)
        except BaseException:
            with self._lock:
                if self._starting is process:
                    self._starting = None
            self._terminate(process)
            raise
        with self._lock:
            if self._starting is not process:  # stop() appelé juste à la fin de la connexion
                self._terminate(process)
                raise TorError(t("tor.cancelled"))
            self._starting = None
            self.tor_process = process
            self.port = port
            self.http_tunnel_port = tunnel_port
            self.exit_ip = None
        log.info("Tor démarré (PID %s, port %s)", process.pid, port)
        return self.proxy_url

    def _wait_bootstrap(self, process, on_progress, bridges):
        """Attend que Tor soit connecté au réseau ; lève TorError (échec, délai, annulation)."""
        bootstrapped = threading.Event()
        last_lines = []
        progress = {"percent": 0}
        # Tor écrit en continu : on lit sa sortie dans un thread pendant toute sa
        # vie, sinon le tube se remplit et Tor se bloque.
        threading.Thread(target=self._read_output, daemon=True, name="tor-output",
                         args=(process, bootstrapped, last_lines, on_progress, progress)).start()

        started = time.time()
        deadline = started + (BOOTSTRAP_TIMEOUT_BRIDGES if bridges else BOOTSTRAP_TIMEOUT)
        while not bootstrapped.wait(0.2):
            if self._starting is not process:
                raise TorError(t("tor.cancelled"))  # stop() pendant la connexion
            if process.poll() is not None:
                detail = last_lines[-1] if last_lines else f"exit code {process.returncode}"
                raise TorError(t("tor.failed", v=detail))
            stalled = (not bridges and progress["percent"] <= STALLED_PERCENT
                       and time.time() - started > STALLED_SECONDS)
            if stalled or time.time() > deadline:
                log.info("Tor ne se connecte pas (%s %%) : %s", progress["percent"], last_lines[-1:])
                # Tor bloqué sur ce réseau ? Un pont peut aider (ou un autre pont)
                raise TorError(t("tor.timeout_bridge" if bridges else "tor.timeout"))

    def _read_output(self, process, bootstrapped, last_lines, on_progress, progress):
        for line in process.stdout:
            line = line.strip()
            if not line:
                continue
            last_lines.append(re.sub(r"^.*?\[(notice|warn|err)\]\s*", "", line))
            del last_lines[:-5]
            match = re.search(r"Bootstrapped (\d+)%", line)
            if match:
                progress["percent"] = int(match.group(1))
                if on_progress:
                    on_progress(int(match.group(1)))
                if match.group(1) == "100":
                    bootstrapped.set()

    def _free_port(self, preferred=(DEFAULT_PORT,), avoid=None):
        """9050 comme d'habitude s'il est libre, sinon un port libre quelconque (autre que `avoid`)."""
        for port in (*preferred, 0, 0):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                try:
                    sock.bind(("127.0.0.1", port))
                    found = sock.getsockname()[1]
                except OSError:
                    continue
            if found != avoid:
                return found
        raise TorError(t("tor.failed", v="no free port"))

    # ----------------------------------------------------------------- arrêt
    def stop(self):
        """Arrête Tor, y compris s'il est encore en train de se connecter (sans attendre)."""
        with self._lock:
            process, self.tor_process = self.tor_process, None
            starting, self._starting = self._starting, None
            self.port = None
            self.http_tunnel_port = None
            self.exit_ip = None
        for running in (process, starting):
            if running is not None:
                self._terminate(running)

    def _terminate(self, process):
        try:
            process.terminate()
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
        except OSError:
            pass

    # ------------------------------------------------------------------ test
    def test_tor_connexion(self, proxy=None):
        """
        Renvoie l'adresse IP de sortie vue depuis Internet (None si la vérification échoue).
        `proxy` : URL d'un circuit précis (new_circuit_url), sinon le circuit par défaut.
        """
        proxy = proxy or self.proxy_url
        if not proxy:
            return None
        try:
            self.exit_ip = net.exit_ip(proxy)
            return self.exit_ip
        except net.NetError as e:
            log.info("Error retrieving IP address via Tor: %s", e)
            return None
