# Une seule fenêtre de Glane à la fois : relancer l'appli (raccourci, menu Démarrer...)
# alors qu'elle est déjà ouverte ramène simplement la fenêtre existante au premier plan.
#
# - verrou : sous Windows, le mutex nommé APP_MUTEX (l'installeur l'attend aussi avant de
#   remplacer les fichiers) ; ailleurs, un verrou sur un fichier du dossier utilisateur.
#   Le système les libère tout seul à la fermeture, même après un plantage ;
# - signal : la première instance écoute sur un port local (127.0.0.1, port choisi par le
#   système, noté dans instance.json avec un jeton secret). Une nouvelle instance s'y
#   connecte pour lui demander de se montrer, puis se ferme.
import json
import logging
import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

APP_MUTEX = "Glane-running"   # même nom dans installer/glane.iss
ERROR_ALREADY_EXISTS = 183
ASFW_ANY = -1


class SingleInstance:
    def __init__(self, data_dir, mutex_name=APP_MUTEX):
        self.data_dir = Path(data_dir)
        self.mutex_name = mutex_name  # Windows ; les tests en prennent un à eux
        self.info_path = self.data_dir / "instance.json"
        self._lock = None      # handle du mutex (Windows) ou fichier verrouillé
        self._server = None
        self._token = None

    # ----------------------------------------------------------------- verrou
    def acquire(self):
        """True si c'est la première instance (elle garde le verrou jusqu'à sa fermeture)."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            return self._acquire_mutex()
        return self._acquire_file_lock()

    def _acquire_mutex(self):
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
        handle = kernel32.CreateMutexW(None, False, self.mutex_name)
        if not handle:
            log.warning("Mutex %s non créé (erreur %s)", self.mutex_name, ctypes.get_last_error())
            return True  # dans le doute, on démarre
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._lock = handle
        return True

    def _acquire_file_lock(self):
        import fcntl

        lock = open(self.data_dir / "instance.lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            lock.close()
            return False
        self._lock = lock
        return True

    # ------------------------------------------------- première instance : écoute
    def listen(self, on_show):
        """Attend les demandes des instances suivantes ; `on_show()` est appelé dans un thread."""
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(5)
        self._server = server
        self._token = secrets.token_hex(16)
        tmp = self.info_path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"port": server.getsockname()[1], "token": self._token, "pid": os.getpid()}, f)
        os.replace(tmp, self.info_path)
        threading.Thread(target=self._serve, args=(server, on_show), daemon=True, name="single-instance").start()

    def _serve(self, server, on_show):
        expected = f"{self._token} show".encode()
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return  # fermé : l'appli s'arrête
            with conn:
                try:
                    conn.settimeout(2)
                    if conn.recv(256).strip() != expected:
                        continue  # autre programme qui se connecte au port : ignoré
                    conn.sendall(b"ok")
                except OSError:
                    continue
            try:
                on_show()
            except Exception:
                log.exception("Impossible d'afficher la fenêtre")

    # ------------------------------------------- instances suivantes : prévenir
    def notify(self, timeout=10.0):
        """
        Demande à la première instance de se montrer. On réessaie un moment : elle peut
        être encore en train de démarrer. True si elle a répondu.
        """
        if sys.platform == "win32":
            try:  # la nouvelle instance, lancée par l'utilisateur, autorise l'autre à passer devant
                import ctypes
                ctypes.windll.user32.AllowSetForegroundWindow(ASFW_ANY)
            except (OSError, AttributeError):
                pass
        deadline = time.monotonic() + timeout
        while True:
            try:
                with open(self.info_path, encoding="utf-8") as f:
                    info = json.load(f)
                with socket.create_connection(("127.0.0.1", int(info["port"])), timeout=2) as conn:
                    conn.sendall(f"{info['token']} show\n".encode())
                    if conn.recv(16) == b"ok":
                        return True
            except (OSError, ValueError, KeyError, TypeError):
                pass
            if time.monotonic() > deadline:
                return False
            time.sleep(0.2)

    # -------------------------------------------------------------- fermeture
    def close(self):
        if self._server is not None:
            self._server.close()
            self._server = None
            try:
                with open(self.info_path, encoding="utf-8") as f:
                    mine = json.load(f).get("token") == self._token
                if mine:
                    os.remove(self.info_path)
            except (OSError, ValueError, AttributeError):
                pass
        if self._lock is not None:
            if sys.platform == "win32":
                import ctypes
                ctypes.windll.kernel32.CloseHandle(self._lock)
            else:
                self._lock.close()
            self._lock = None
