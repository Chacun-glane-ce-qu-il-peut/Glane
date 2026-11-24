# Interface : construit la vraie fenêtre et les réglages, et manipule l'onglet Connexion
# (ponts Tor), pour attraper les erreurs de widgets qu'aucun autre test ne voit. Tourne
# là où Tk a un écran (Windows dans le workflow) ; sauté dans un conteneur sans écran.
import pytest

tkinter = pytest.importorskip("tkinter")


@pytest.fixture
def gui(settings, tmp_path):
    try:
        tkinter.Tk().destroy()
    except tkinter.TclError:
        pytest.skip("pas d'écran pour Tk")
    from app.controller import Controller
    from app.downloader import Downloader
    from app.formatter import Formatter
    from app.gui import GUI
    from app.network import Network
    from app.queue_manager import DownloadQueue
    from tests.test_network import FakeTor

    formatter = Formatter()
    downloader = Downloader(settings)
    window = GUI(settings, formatter)
    controller = Controller(window, downloader, formatter, Network(settings, FakeTor()), None, settings, None)
    controller.queue = DownloadQueue(downloader, controller.proxy_for, store_path=str(tmp_path / "queue.json"))
    window.controller = controller
    window.root.update()
    yield window
    window._closing = True
    window.root.destroy()


def test_settings_connection_tab_and_bridges(gui, settings):
    from app import bridges
    from app.gui_settings import SettingsDialog
    from app.network import PROXY, TOR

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
    dialog.close()


def test_strict_mode_needs_confirmation(gui, settings, monkeypatch):
    from app import gui_settings
    from app.gui_settings import SettingsDialog

    dialog = SettingsDialog(gui)
    gui.root.update()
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
    dialog.close()
