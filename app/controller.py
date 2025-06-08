# Fait le lien entre le GUI et le Downloader
import os, time

class Controller:
    def __init__(self, gui, downloader, formatter, tor_proxy):
        self.gui = gui
        self.downloader = downloader
        self.formatter = formatter
        self.tor_proxy = tor_proxy

    
    def event_on_click_search(self, tor_on): # on pourrait recuperer tor_on direct sur la gui (idem pour les methodes qui suivent)
        # Get the URL from the GUI
        url = self.gui.url_entry.get()
        if not url:
            self.gui.show_error("Please enter a valid URL.")
            return
        
        # Call the downloader to get video info
        infos = self.downloader.get_infos(url, tor_on)
        if not infos:
            self.gui.show_error("Failed to retrieve video information.")
            return
        filtered_infos = self.formatter.filter_infos(infos) # Filter the info to keep only the needed ones
        #print(filtered_infos)
        image_bytes = self.downloader.get_image(filtered_infos['thumbnail'])  # Download the thumbnail image
        filtered_infos['thumbnail'] = image_bytes # Replace the thumbnail URL with the image bytes
        formated_infos = self.formatter.formate_infos(filtered_infos)  # Format the info for the GUI
        self.gui.video_info = formated_infos  # pass the info to the GUI (should pass the filtered info, not the raw one)

        return formated_infos
    
    def event_on_closing(self):
        # met en pause le telechargement si en cours
        # stop le tor lancé par l'appli
        if self.tor_proxy.tor_process is not None:
            self.tor_proxy.stop()

    
    def event_on_download(self):
        # get the needed parameters
        url = self.gui.url_entry.get()
        selected_format = self.gui.selected_format
        #audio_format = self.gui.video_info['formats'].children[0].children[-1].children[-1].format # backup format audio if selected_format is video without audio, DL both (best quality m4a acodec AAC if youtube)
        tor_on = self.gui.tor_switch.get()
        # call the downloader with parameters: need to verify if its downloading then add to playlist, else download
        self.downloader.download(url, selected_format, self.progress_hook, self.pp_hook, tor_on)
    
    def event_on_tor_switch(self, tor_on):
        #il faudrait deja verifié si tor est déjà lancé, si oui return
        if tor_on:
            tor_process = self.tor_proxy.start()
            for line in tor_process.stdout:
                self.gui.tor_info.configure(text = line.strip())
                if "Bootstrapped 100%" in line:
                    break
            print("Tor démarré avec PID :", tor_process.pid)
            #test la connexion tor et affiche l'IP de sortie
            tor_ip = self.tor_proxy.test_tor_connexion()
            self.gui.tor_info.configure(text = f"Connected to Tor, IP adress: {tor_ip}")
        else:
            self.tor_proxy.stop()
            self.gui.tor_info.configure(text = "Tor disconnected.")


    
    def progress_hook(self, d):
        if d['status'] == 'downloading':
            total = d.get('total_bytes') or d.get('total_bytes_estimate') # total to download
            downloaded = d.get('downloaded_bytes', 0) # 0 if downloaded_bytes doesnt exist yet
            percent = d.get('percent') or downloaded / total * 100 # percent downloaded
            
            self.gui.progress_bar.set(percent/100) # percent/100: probress_bar take a float between 0 & 1
            self.gui.progress_text.configure(text = f'Downloading: {self.formatter.formate_size(downloaded)} / {self.formatter.formate_size(total)} ({round(percent)}%)')
        elif d['status'] == 'finished':
            self.gui.progress_text.configure(text = 'Download complete')
        elif d['status'] == 'postprocessing':
            self.gui.progress_text.configure(text = 'Download complete, merging audio & video...')
        elif d['status'] == 'completed':
            self.gui.progress_text.configure(text = f'Done: {d.get('filepath')}')

    # post processor hook
    def pp_hook(self, d):
        print(d['status'], d['postprocessor'])
        if d['status'] == 'finished':
            filepath = d['info_dict']['filepath']
            now = time.time()
            os.utime(filepath, (now, now)) #put mtime = now