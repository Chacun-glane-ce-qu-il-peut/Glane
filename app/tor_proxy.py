# Gestion de la connexion via Tor
import logging
import os
import re
import secrets
import subprocess
import sys
import threading
import time

from app import net, paths
from app.i18n import t

log = logging.getLogger(__name__)

# Un Tor resté ouvert (session précédente de Glane) occupe parfois encore le dossier de
# données : on réessaie le temps qu'il s'arrête (__OwningControllerProcess : ~15 s au plus)
LEFTOVER_ATTEMPTS = 4
LEFTOVER_PAUSE = 2  # secondes entre deux essais (Tor attend déjà 5 s de lui-même)
# Messages de Tor qui ne disent rien de la vraie cause (« voir plus haut »...)
GENERIC_TOR_ERRORS = re.compile(r"see warnings above|Bug:|Dying|Exiting|Acting on config options", re.I)
BOOTSTRAP_TIMEOUT = 120         # secondes
BOOTSTRAP_TIMEOUT_BRIDGES = 300  # par un pont (Snowflake surtout), la connexion est plus lente
# Sans pont, Tor qui reste coincé tout au début (≤ 10 % : il n'atteint aucun relais) pendant
# une minute est très probablement bloqué sur ce réseau : on le dit tôt, en conseillant un pont.
STALLED_PERCENT = 10
STALLED_SECONDS = 60


class TorError(Exception):
    """Erreur à afficher telle quelle à l'utilisateur."""


class _DataDirectoryBusy(Exception):
    """Un autre Tor utilise déjà notre dossier de données (voir LEFTOVER_ATTEMPTS)."""


class TorProxy:
    def __init__(self):
        self.tor_process = None
        self.port = None
        self.http_tunnel_port = None  # proxy HTTP (CONNECT) de Tor, pour ffmpeg
        self.exit_ip = None
        self._starting = None  # processus Tor en train de se connecter (stop() peut l'interrompre)
        self._generation = 0   # incrémenté par stop() : annule aussi les essais à venir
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
    def start(self, on_progress=None, bridges=None, cancelled=None):
        """
        Lance Tor en tant que processus externe et attend qu'il soit connecté
        au réseau. `on_progress(pourcentage)` suit l'avancement. `bridges` : options
        des ponts (voir bridges.tor_options), None pour une connexion directe à Tor.
        `cancelled()` : dès qu'il renvoie True, la connexion est abandonnée (stop() aussi
        l'interrompt). Lève TorError.
        """
        generation = self._generation

        def given_up():
            return self._generation != generation or (cancelled is not None and cancelled())

        for attempt in range(1, LEFTOVER_ATTEMPTS + 1):
            try:
                return self._start_once(on_progress, bridges, given_up)
            except _DataDirectoryBusy:
                # un Tor d'une session précédente utilise encore notre dossier de données
                if attempt == LEFTOVER_ATTEMPTS:
                    raise TorError(t("tor.already_running")) from None
                log.info("Dossier de données de Tor encore utilisé : nouvel essai (%s)", attempt)
                resume = time.monotonic() + LEFTOVER_PAUSE
                while time.monotonic() < resume and not given_up():
                    time.sleep(0.1)
                if given_up():
                    raise TorError(t("tor.cancelled")) from None

    def command(self, tor_path, data_dir, torrc, bridges=None):
        """Ligne de commande de Tor (séparée pour pouvoir la tester avec un vrai Tor)."""
        data_dir, torrc = paths.ascii_path(data_dir), paths.ascii_path(torrc)
        cmd = [tor_path,
               # configuration vide à nous : un torrc laissé par une autre installation de
               # Tor (ponts, pays exclus...) ne s'applique jamais à Glane
               "-f", torrc, "--defaults-torrc", torrc,
               # ports choisis par Tor lui-même parmi les libres (lus dans sa sortie) : aucun
               # conflit avec un Tor Browser (9150), un service Tor (9050) ou autre
               "--SocksPort", "auto", "--HTTPTunnelPort", "auto",
               "--DataDirectory", data_dir, "--Log", "notice stdout",
               # Tor s'arrête de lui-même si Glane disparaît (plantage, arrêt forcé, mise à
               # jour) : sinon il resterait ouvert, à occuper notre dossier de données
               "--__OwningControllerProcess", str(os.getpid())]
        if bridges:
            cmd += ["--UseBridges", "1"]
            for plugin in bridges["plugins"]:
                cmd += ["--ClientTransportPlugin", plugin]
            for line in bridges["bridges"]:
                cmd += ["--Bridge", line]
        return cmd

    def _start_once(self, on_progress, bridges, given_up):
        with self._lock:
            if self.running:
                return self.proxy_url
            if self._starting is not None:
                raise TorError(t("tor.failed", v="already starting"))
            tor_path = paths.find_tor()
            if not tor_path:
                raise TorError(t("tor.missing"))

            data_dir = paths.user_data_dir() / "tor"
            data_dir.mkdir(parents=True, exist_ok=True)
            torrc = paths.user_data_dir() / "torrc"
            if not torrc.is_file() or torrc.stat().st_size:
                torrc.write_text("", encoding="utf-8")
            cmd = self.command(tor_path, data_dir, torrc, bridges)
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
            ports = self._wait_bootstrap(process, on_progress, bridges, given_up)
        except BaseException:
            with self._lock:
                if self._starting is process:
                    self._starting = None
            self._terminate(process)
            raise
        with self._lock:
            stopped = self._starting is not process  # stop() appelé juste à la fin de la connexion
            if not stopped:
                self._starting = None
            if stopped or given_up():
                self._terminate(process)
                raise TorError(t("tor.cancelled"))
            self.tor_process = process
            self.port = ports["socks"]
            self.http_tunnel_port = ports.get("tunnel")
            self.exit_ip = None
        log.info("Tor démarré (PID %s, port %s, tunnel HTTP %s)", process.pid, self.port, self.http_tunnel_port)
        return self.proxy_url

    def _wait_bootstrap(self, process, on_progress, bridges, given_up):
        """
        Attend que Tor soit connecté au réseau et renvoie ses ports {"socks", "tunnel"}.
        Lève TorError (échec, délai, annulation) ou _DataDirectoryBusy.
        """
        bootstrapped = threading.Event()
        state = {"percent": 0, "lines": [], "busy": False}
        # Tor écrit en continu : on lit sa sortie dans un thread pendant toute sa
        # vie, sinon le tube se remplit et Tor se bloque.
        threading.Thread(target=self._read_output, daemon=True, name="tor-output",
                         args=(process, bootstrapped, state, on_progress)).start()

        # horloge monotone : l'heure du système peut changer pendant la connexion (mise à l'heure)
        started = time.monotonic()
        deadline = started + (BOOTSTRAP_TIMEOUT_BRIDGES if bridges else BOOTSTRAP_TIMEOUT)
        while not bootstrapped.wait(0.2):
            if given_up():
                raise TorError(t("tor.cancelled"))  # pendant la connexion
            if process.poll() is not None:
                time.sleep(0.2)  # dernières lignes de Tor
                if state["busy"]:
                    raise _DataDirectoryBusy()
                raise TorError(t("tor.failed", v=self._reason(state["lines"], process.returncode)))
            stalled = (not bridges and state["percent"] <= STALLED_PERCENT
                       and time.monotonic() - started > STALLED_SECONDS)
            if stalled or time.monotonic() > deadline:
                log.info("Tor ne se connecte pas (%s %%) : %s", state["percent"], state["lines"][-1:])
                # Tor bloqué sur ce réseau ? Un pont peut aider (ou un autre pont)
                raise TorError(t("tor.timeout_bridge" if bridges else "tor.timeout"))
        if not state.get("socks"):
            raise TorError(t("tor.failed", v="no SOCKS port"))
        return {"socks": state["socks"], "tunnel": state.get("tunnel")}

    @staticmethod
    def _reason(lines, returncode):
        """La ligne de Tor qui explique l'échec (pas « voir plus haut »), ou son code de sortie."""
        for level, text in lines:
            if level in ("warn", "err") and not GENERIC_TOR_ERRORS.search(text):
                return text
        return lines[-1][1] if lines else f"exit code {returncode}"

    def _read_output(self, process, bootstrapped, state, on_progress):
        for line in process.stdout:
            line = line.strip()
            if not line:
                continue
            match = re.search(r"\[(notice|warn|err)\]\s*(.*)$", line)
            level, text = match.groups() if match else ("", line)
            state["lines"].append((level, text))
            del state["lines"][:-8]
            listener = re.search(r"Opened (Socks|HTTP tunnel) listener connection \(ready\) on 127\.0\.0\.1:(\d+)", text)
            if listener:
                state["socks" if listener.group(1) == "Socks" else "tunnel"] = int(listener.group(2))
            if "same data directory" in text:
                state["busy"] = True
            match = re.search(r"Bootstrapped (\d+)%", text)
            if match:
                state["percent"] = int(match.group(1))
                if on_progress:
                    on_progress(int(match.group(1)))
                if match.group(1) == "100":
                    bootstrapped.set()

    # ----------------------------------------------------------------- arrêt
    def stop(self):
        """Arrête Tor, y compris s'il est encore en train de se connecter (sans attendre)."""
        with self._lock:
            self._generation += 1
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
