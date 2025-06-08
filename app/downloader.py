# Module qui encapsule l'utilisation de yt-dlp
from yt_dlp import *
from requests import get

class Downloader:
    def __init__(self):
        self.progression = 0
        self.download_folder = "C:\\Users\\Pierre\\Downloads" # obtenu avec filedialog.askdirectory(title="Sélectionnez un dossier") (il faudrait que ce soit modifiable avec des options)

    def download(self, url, format, progress_hook, pp_hook, tor_on):
        # si le type est video & que l'abr est à 0, telecharge un autre fichier: le audio de meilleure qualité et fusionne les 2
        if format['type'] == 'video' and format['abr'] == 0:
            format['id'] = f"{format['id']}+bestaudio"
        proxy = 'socks5://127.0.0.1:9050' if tor_on else None # tor proxy if activated
        ydl_opts = {
            'addmetadata': True,
            'embed_metadata': True,
            'format': format['id'],
            'mergeoutputformat': format['ext'],
            #'mtime': False,
            'no_mtime': True,  # current date for the timestamp of the file: doesnt work, ffmpeg applies upload date anyways
            'noplaylist': True,
            'outtmpl': '%(title)s.%(ext)s',
            'progress_hooks': [progress_hook],
            'postprocessor_hooks': [pp_hook],
            'proxy': proxy,
            'paths': { 'home': self.download_folder },
            'restrictfilenames': True, # restrict unsafe special characteres
            #'ignoreerrors': True, #errors appear during search
            'xattr_set_file_time': False, # pour désactiver la MAJ de la date via les xattrs
            'use_server_date': False,
        }
        print(url, format, tor_on)
        with YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
        

    def get_infos(self, url, tor_on):
        proxy = 'socks5://127.0.0.1:9050' if tor_on else None # tor proxy if activated
        ydl_opts = {
            'proxy': proxy,  
            'noplaylist': True,
            'quiet': True,
            'skip_download': True,
            'force_generic_extractor': True
        }
        
        with YoutubeDL(ydl_opts) as ydl:
            try:
                info = ydl.extract_info(url, download=False)
                return info
            except Exception as e:
                print(f"Error extracting info: {e}")
                return None
            
    def get_image(self, url): #get thumbnail image from video URL
        # On utilise requests pour télécharger l'image
        try:
            response = get(url)
            if response.status_code == 200: # Vérification du code de statut HTTP
                return response.content # on va peut etre conserver l'image dans downloader pour la mettre dans les metadonnées du fichier telechargé
            else:
                print(f"Error downloading image: {response.status_code}")
                return None
        except Exception as e:
            print(f"Error downloading image: {e}")
            return None
        
