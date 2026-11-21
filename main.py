# Point d'entrée principal (lancé par PyInstaller)
import logging
import logging.handlers
import os
import sys


def setup_logging():
    """Journal dans le dossier utilisateur (webviddl.log), utile pour comprendre une erreur."""
    from app import paths

    handlers = [logging.handlers.RotatingFileHandler(
        paths.user_data_dir() / "webviddl.log", maxBytes=500_000, backupCount=1, encoding="utf-8")]
    if not paths.is_frozen():
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main():
    # Exécutable sans console (PyInstaller --windowed) : stdout / stderr n'existent pas
    for stream in ("stdout", "stderr"):
        if getattr(sys, stream) is None:
            setattr(sys, stream, open(os.devnull, "w", encoding="utf-8"))
    setup_logging()

    # À faire avant le premier import de yt-dlp : utilise la version de yt-dlp
    # téléchargée par l'updater si elle est plus récente que celle embarquée.
    from app import updater
    updater.load_ytdlp()

    from app import i18n, paths
    from app.controller import Controller
    from app.downloader import Downloader
    from app.formatter import Formatter
    from app.gui import GUI
    from app.network import TOR_ATTEMPTS, Network
    from app.queue_manager import DownloadQueue
    from app.settings import Settings
    from app.tor_proxy import TorProxy

    settings = Settings()
    i18n.set_language(settings.get("language"))

    formatter = Formatter()
    downloader = Downloader(settings)
    network = Network(settings, TorProxy())
    gui = GUI(settings, formatter)
    controller = Controller(gui, downloader, formatter, network, None, settings, updater.Updater(settings))
    controller.queue = DownloadQueue(downloader, controller.proxy_for,
                                     max_concurrent=lambda: settings.max_concurrent,
                                     store_path=str(paths.user_data_dir() / "queue.json"),
                                     tor_attempts=TOR_ATTEMPTS)
    gui.controller = controller  # Set the controller in the GUI
    controller.start()

    gui.run()  # Start the GUI event loop (after controller is set)


if __name__ == "__main__":
    main()
