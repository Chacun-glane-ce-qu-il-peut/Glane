# Interface : construit la vraie fenêtre et les réglages, et les manipule, pour attraper les
# erreurs de widgets qu'aucun autre test ne voit. Tourne là où Tk a un écran (Windows dans le
# workflow) ; sauté dans un conteneur sans écran.
import io
import time

import pytest

from app import i18n
from app.network import PROXY, TOR
from tests.test_connection import SlowTor
from tests.test_formatter import fmt

tkinter = pytest.importorskip("tkinter")


@pytest.fixture(scope="module")
def gui(tmp_path_factory):
    """La vraie fenêtre, une seule pour tout le fichier : en ouvrir plusieurs dans un même processus est fragile."""
    try:
        tkinter.Tk().destroy()
    except tkinter.TclError as e:
        pytest.skip(f"pas d'écran pour Tk ({e})")
    from app.controller import Controller
    from app.downloader import Downloader
    from app.formatter import Formatter
    from app.gui import GUI
    from app.network import Network
    from app.queue_manager import DownloadQueue
    from app.settings import Settings

    folder = tmp_path_factory.mktemp("gui")
    i18n.set_language("fr")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GLANE_DATA_DIR", str(folder / "data"))
        settings = Settings()
    settings.set("download_dir", str(folder))
    formatter = Formatter()
    downloader = Downloader(settings)
    window = GUI(settings, formatter)
    controller = Controller(window, downloader, formatter, Network(settings, SlowTor()), None, settings, None)
    controller.queue = DownloadQueue(downloader, controller.proxy_for, store_path=str(folder / "queue.json"))
    window.controller = controller
    window.root.update()
    yield window
    window._closing = True
    window.root.destroy()


def wait_for(gui, condition, timeout=10):
    """Fait vivre la fenêtre (clics, minuteries, appels des autres threads) jusqu'à ce que `condition()` soit vraie."""
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, f"rien après {timeout} s"
        gui.root.update()
        time.sleep(0.01)
    gui.root.update()


def show_result(gui):
    """Affiche le résultat d'une recherche faite en direct, comme le contrôleur."""
    raw = {"id": "abc", "title": "Test", "extractor": "x", "extractor_key": "X", "webpage_url": "http://127.0.0.1/x",
           "duration": 200, "formats": [fmt("18", "mp4", 640, 360, "avc1.42001E", "mp4a.40.2", 500, size=9_000_000)]}
    infos = dict(gui.formatter.filter_infos(raw), via=None, proxy=None)
    tree = gui.formatter.formate_formats(infos, lambda spec: gui.controller.downloader.simulate(raw, spec))
    gui.search_token += 1
    gui.search_done(gui.search_token, infos, tree)
    gui.root.update()


def test_download_waits_for_the_connection(gui):
    """Pendant que Tor se connecte, « Télécharger » attend : demandé à ce moment-là, ça partirait en direct."""
    tor = gui.controller.network.tor = SlowTor()
    states = lambda: (gui.search_button.cget("state"), gui.download_button.cget("state"))
    show_result(gui)
    assert states() == ("normal", "normal")
    gui.anon_switch.toggle()                               # clic sur l'interrupteur
    assert tor.started.wait(5) and states() == ("disabled", "disabled")
    show_result(gui)                                       # une recherche se termine pendant ce temps
    assert states() == ("disabled", "disabled")
    gui.on_click_download()
    assert gui.controller.queue.snapshot() == []
    tor.ready.set()
    wait_for(gui, lambda: not gui.tor_busy)
    assert states() == ("normal", "normal") and gui.anon_switch.get()
    gui.anon_switch.toggle()
    wait_for(gui, lambda: not gui.tor_busy)
    assert gui.controller.network.active is None and not gui.anon_switch.get()


def test_connection_can_be_cancelled(gui):
    """Une connexion à Tor peut durer des minutes (pont bloqué) : recliquer sur l'interrupteur l'annule."""
    tor = gui.controller.network.tor = SlowTor()
    gui.anon_switch.toggle()
    assert tor.started.wait(5) and gui.anon_switch.cget("state") == "normal"
    gui.anon_switch.toggle()
    wait_for(gui, lambda: not gui.tor_busy)
    assert not gui.anon_switch.get() and gui.anon_info.cget("text").startswith("Tor désactivé")
    tor.ready.set()
    gui.anon_switch.toggle()                               # puis on se reconnecte : tout repart
    wait_for(gui, lambda: not gui.tor_busy)
    assert gui.anon_switch.get() and gui.controller.network.active == TOR
    gui.anon_switch.toggle()
    wait_for(gui, lambda: not gui.tor_busy)


def test_thumbnails_wait_for_tor(gui, monkeypatch):
    """Miniature d'un élément demandé via Tor : jamais chargée en direct, mais dès que Tor est connecté."""
    from PIL import Image

    from app.queue_manager import DownloadItem

    picture = io.BytesIO()
    Image.new("RGB", (160, 90), "red").save(picture, "PNG")
    proxies = []
    monkeypatch.setattr(gui.controller.downloader, "get_image",
                        lambda url, proxy: proxies.append(proxy) or picture.getvalue())
    gui.controller.network.tor = SlowTor()
    gui.controller.network.tor.ready.set()
    item = DownloadItem("http://127.0.0.1/x", "vidéo", {"label": "MP4", "preset": "mp4", "kind": "video"},
                        gui.settings.download_dir, via=TOR, thumbnail="http://127.0.0.1/miniature.jpg")
    gui.set_queue_visible(True)
    gui.controller.queue.add([item])                       # Tor est coupé : refusé, sans miniature
    wait_for(gui, lambda: item.id in gui.queue_panel.rows and item.state == "error")
    row = gui.queue_panel.rows[item.id]
    assert proxies == [] and not row.has_thumbnail
    gui.anon_switch.toggle()
    wait_for(gui, lambda: row.has_thumbnail)
    assert proxies == ["socks5h://127.0.0.1:9050"]
    gui.anon_switch.toggle()
    wait_for(gui, lambda: not gui.tor_busy)
    gui.controller.queue.remove(item.id)
    wait_for(gui, lambda: not gui.queue_panel.rows)


def test_settings_connection_tab(gui, monkeypatch):
    """Onglet Connexion : ponts Tor, puis mode strict."""
    from app import bridges
    from app.gui_settings import SettingsDialog

    settings = gui.settings
    dialog = SettingsDialog(gui)
    gui.root.update()
    assert dialog.bridge_box.grid_info()            # mode Tor : la section des ponts est visible
    for choice in bridges.CHOICES:
        dialog.on_bridge(choice)
        gui.root.update()
        assert settings.get("tor_bridges") == choice
        assert bool(dialog.bridge_custom.grid_info()) == (choice == bridges.CUSTOM)

    dialog.bridge_text.insert("1.0", "obfs4 192.0.2.1:443 CDF2E852BF539B82BD10E27E9115A31734E378C2 cert=x iat-mode=0")
    dialog.save_bridges()
    assert settings.get("tor_custom_bridges").startswith("obfs4 192.0.2.1:443")
    assert dialog.bridge_result.cget("text") == "1 pont(s) reconnu(s)"
    dialog.bridge_text.delete("1.0", "end")
    dialog.bridge_text.insert("1.0", "pas un pont")
    dialog.save_bridges()
    assert "ne ressemble pas à un pont" in dialog.bridge_result.cget("text")

    dialog.on_anon_mode(PROXY)                      # mode proxy : pas de ponts
    gui.root.update()
    assert not dialog.bridge_box.grid_info() and dialog.proxy_box.grid_info()
    dialog.on_anon_mode(TOR)
    gui.root.update()
    assert dialog.bridge_box.grid_info()

    # mode strict : il faut confirmer à l'activation
    from app import gui_settings

    answers = []
    monkeypatch.setattr(gui_settings.messagebox, "askyesno", lambda *args, **kwargs: answers.pop(0))

    answers.append(False)                       # « Non » : le mode strict reste coupé
    dialog.strict_switch.select()
    dialog.on_strict()
    assert not settings.get("strict_anon") and not dialog.strict_switch.get()

    answers.append(True)                        # « Oui » : activé, et l'état le dit
    dialog.strict_switch.select()
    dialog.on_strict()
    gui.root.update()
    assert settings.get("strict_anon")
    assert gui.anon_info.cget("text").startswith("Mode strict")
    settings.set("strict_anon", False)
    dialog.close()
