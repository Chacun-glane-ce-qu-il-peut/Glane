# Gestion de la connexion via Tor
import os
import subprocess
from requests import get

class TorProxy:
    def __init__(self):
        self.BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) # root of appli yt-dlp
        self.TOR_PATH = os.path.join(self.BASE_DIR, "tor bundle", "tor-expert-bundle-windows-x86_64-14.5.3", "tor", "tor.exe")
        self.tor_process = None


    def start(self):
        """
        Lance Tor en tant que processus externe.
        S'il n'y a pas de fichier torrc explicite, Tor utilisera ses paramètres par défaut (proxy SOCKS sur 9050).
        """
        # On lance Tor sans fichier de configuration particulier
        tor_process = subprocess.Popen([self.TOR_PATH],
                                       stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT,
                                       universal_newlines=True)
        self.tor_process = tor_process
        return self.tor_process
        
    
    def stop(self):
        self.tor_process.terminate()

    def test_tor_connexion(self):
        proxies = {
                'http': 'socks5://127.0.0.1:9050',
                'https': 'socks5://127.0.0.1:9050'
        }
        try:
            response = get("https://api.ipify.org", proxies=proxies, timeout=10)
            tor_ip = response.text.strip()
            return tor_ip
            #print("IP address via Tor:", tor_ip)
        except Exception as e:
            #print("Error retrieving IP address via Tor:", e)
            return f"Error retrieving IP address via Tor: {e}"
