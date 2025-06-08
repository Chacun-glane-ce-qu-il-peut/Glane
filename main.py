# Point d'entrée principal (lancé par PyInstaller)
from app.gui import GUI
from app.downloader import Downloader
from app.controller import Controller
from app.formatter import Formatter 
from app.tor_proxy import TorProxy

def main():
    gui = GUI()
    downloader = Downloader()
    formatter = Formatter()
    tor_proxy = TorProxy()
    controller = Controller(gui, downloader, formatter, tor_proxy)
    gui.controller = controller  # Set the controller in the GUI

    gui.run()  # Start the GUI event loop (after controller is set)


if __name__ == "__main__":
    main()