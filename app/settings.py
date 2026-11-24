# Réglages : config/settings.json (infos de l'appli + valeurs par défaut,
# livré avec l'appli) et settings.json du dossier utilisateur (choix de l'utilisateur).
import json
import logging
import os

from app import paths

log = logging.getLogger(__name__)

FALLBACK_INFO = {
    "app_name": "Glane",
    "version": "0.0.0",
    "github_repo": "",
    "defaults": {},
}

DEFAULTS = {
    "language": "auto",        # auto | fr | en
    "appearance": "system",    # system | light | dark
    "download_dir": "",        # vide = dossier Téléchargements de l'utilisateur
    "max_concurrent": 1,       # téléchargements simultanés (1 à 3)
    "embed_thumbnail": True,   # miniature en pochette
    "embed_metadata": True,    # titre, auteur, chapitres...
    "auto_update": True,       # vérifie les mises à jour au démarrage
    "anon_mode": "tor",        # connexion anonyme : tor (intégré) | proxy (celui de l'utilisateur)
    "custom_proxy": "",        # adresse du proxy de l'utilisateur (ex : socks5://serveur:1080)
    "tor_bridges": "none",     # pont Tor : none | snowflake | obfs4 | meek | custom (voir app/bridges.py)
    "tor_custom_bridges": "",  # ponts personnalisés : lignes de bridges.torproject.org
    "strict_anon": False,      # mode strict : rien ne se connecte sans Tor ou le proxy (mises à jour comprises)
    "show_queue": False,       # panneau des téléchargements ouvert
    "last_kind": "video",      # dernier choix dans les listes déroulantes
    "last_preset": {},         # {kind: preset}
    "last_quality": {},        # {preset: hauteur ou débit}
}


def load_app_info():
    """Lit config/settings.json (version, dépôt GitHub, valeurs par défaut)."""
    info = dict(FALLBACK_INFO)
    try:
        with open(paths.resource_dir() / "config" / "settings.json", encoding="utf-8") as f:
            info.update(json.load(f))
    except (OSError, ValueError) as e:
        log.warning("config/settings.json illisible : %s", e)
    return info


class Settings:
    """Réglages utilisateur, enregistrés dès qu'ils changent."""

    def __init__(self, app_info=None, path=None):
        self.app_info = app_info or load_app_info()
        self.path = str(path or paths.user_data_dir() / "settings.json")
        self._values = dict(DEFAULTS)
        self._values.update({k: v for k, v in self.app_info.get("defaults", {}).items() if k in DEFAULTS})
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                stored = json.load(f)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            log.warning("Réglages illisibles (%s), valeurs par défaut utilisées", e)
            return
        if isinstance(stored, dict):
            for key, value in stored.items():
                if key in DEFAULTS and isinstance(value, type(DEFAULTS[key])):
                    self._values[key] = value

    def save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._values, f, indent=2, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("Impossible d'enregistrer les réglages : %s", e)

    def get(self, key):
        return self._values[key]

    def set(self, key, value):
        if key not in DEFAULTS:
            raise KeyError(key)
        if self._values.get(key) != value:
            self._values[key] = value
            self.save()

    # --- valeurs calculées ---
    @property
    def version(self):
        return str(self.app_info.get("version", "0.0.0"))

    @property
    def app_name(self):
        return str(self.app_info.get("app_name", "Glane"))

    @property
    def download_dir(self):
        folder = self._values.get("download_dir") or ""
        if folder and os.path.isdir(folder):
            return folder
        return paths.default_download_dir()

    @property
    def max_concurrent(self):
        try:
            return min(3, max(1, int(self._values.get("max_concurrent", 1))))
        except (TypeError, ValueError):
            return 1
