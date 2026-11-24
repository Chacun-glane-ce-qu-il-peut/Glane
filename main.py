# Point d'entrée principal (lancé par PyInstaller)
import logging
import logging.handlers
import os
import sys


def setup_logging():
    """Journal dans le dossier utilisateur (glane.log), utile pour comprendre une erreur."""
    from app import paths

    handlers = [logging.handlers.RotatingFileHandler(
        paths.user_data_dir() / "glane.log", maxBytes=500_000, backupCount=1, encoding="utf-8")]
    if not paths.is_frozen():
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def self_test():
    """
    `Glane.exe --self-test` : vérifie, sans rester ouvert, que l'exécutable démarre
    (Python, yt-dlp, interface) et trouve ses programmes. Utilisé par le workflow après
    l'installation. Renvoie le code de sortie : 0 si tout va bien. Détails dans glane.log.
    """
    from app import paths
    log = logging.getLogger("self-test")
    try:
        import tkinter

        import customtkinter  # noqa: F401
        from yt_dlp.version import __version__ as ytdlp_version

        from app.gui import GUI  # noqa: F401  (tous les modules de l'interface)
        root = tkinter.Tk()  # Tcl / Tk bien embarqués
        root.destroy()
        log.info("yt-dlp %s, Tk %s", ytdlp_version, tkinter.TkVersion)
    except Exception:
        log.exception("Échec du test de démarrage")
        return 1
    found = {"ffmpeg": paths.find_ffmpeg(), "ffprobe": paths.find_ffprobe(),
             "deno": paths.find_js_runtimes().get("deno"), "tor": paths.find_tor()}
    for name, path in found.items():
        log.info("%s : %s", name, path or "introuvable")
    return 0 if all(found.values()) else 1


def main():
    # Exécutable sans console (PyInstaller --windowed) : stdout / stderr n'existent pas
    for stream in ("stdout", "stderr"):
        if getattr(sys, stream) is None:
            setattr(sys, stream, open(os.devnull, "w", encoding="utf-8"))
    setup_logging()
    self_testing = "--self-test" in sys.argv[1:]

    # Glane déjà ouvert : on ramène sa fenêtre au premier plan au lieu d'en ouvrir une
    # deuxième. Le verrou indique aussi à l'installeur que Glane tourne encore.
    from app import paths
    from app.single_instance import SingleInstance
    instance = SingleInstance(paths.user_data_dir())
    if not self_testing and not instance.acquire():
        logging.getLogger(__name__).info("Glane est déjà ouvert : affichage de la fenêtre existante")
        instance.notify()
        return

    # À faire avant le premier import de yt-dlp : utilise la version de yt-dlp
    # téléchargée par l'updater si elle est plus récente que celle embarquée.
    from app import updater
    updater.load_ytdlp()
    if self_testing:
        sys.exit(self_test())

    from app import i18n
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
    network = Network(settings, TorProxy())
    downloader = Downloader(settings, ffmpeg_proxy_for=network.ffmpeg_proxy)
    gui = GUI(settings, formatter)
    controller = Controller(gui, downloader, formatter, network, None, settings, updater.Updater(settings))
    controller.queue = DownloadQueue(downloader, controller.proxy_for,
                                     max_concurrent=lambda: settings.max_concurrent,
                                     store_path=str(paths.user_data_dir() / "queue.json"),
                                     tor_attempts=TOR_ATTEMPTS)
    gui.controller = controller  # Set the controller in the GUI
    controller.start()
    instance.listen(lambda: gui.call(gui.bring_to_front))  # Glane relancé pendant qu'il tourne

    try:
        gui.run()  # Start the GUI event loop (after controller is set)
    finally:
        instance.close()
    # Tout est enregistré (file, réglages) et l'installeur éventuel est lancé : on quitte
    # sans attendre d'éventuels threads de bibliothèques (yt-dlp...). Glane garde sinon son
    # verrou, et l'installeur d'une mise à jour attendrait jusqu'à une minute avant de le forcer.
    logging.getLogger(__name__).info("Glane fermé")
    logging.shutdown()
    os._exit(0)


if __name__ == "__main__":
    main()
