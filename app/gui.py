# Graphic User Interface (avec customTkinter)
from customtkinter import *
import threading


#reecrire en classes le plus tot possible: passer en parametres les formats dispos
#pour créer l'interface du choix des options etc
#récupérer les métadonnées comme la miniature, le titre, la date d'upload, l'uploader
#que l'on affichera une fois le premier bouton cliqué (et faire en sorte que ca affiche
#le deuxieme bouton, celui de telechargement)

class GUI:
    def __init__(self):

        ### INITIALIZE GUI ###
        self.image = None  # Will hold the video thumbnail image #peut etre pas le laisser en global, utiliser la valeur de retour de get_infos dans le controller
        self.root = CTk()
        self.root.geometry("700x600") # dimensions fixed
        self.root.title("WebVidDL")
        self.root.resizable(False, False) #resizable(x, y)
        self.controller = None  # Will be set later
        # Associer WM_DELETE_WINDOW à une méthode de nettoyage
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        self.video_info = None #peut etre pas le laisser en global, utiliser la valeur de retour de get_infos dans le controller
        self.selected_format = None # format_id is the id of the format selected corresponding to the options
        self.create_widgets()  # Create the GUI widgets
        self.place_url_search_tor()  # Place the URL entry, search button and tor switch
        #self.bind_events()  # Bind mouse hover events to the widgets
        
        set_appearance_mode("system")


    def create_widgets(self):
        self.video_thumbnail = CTkLabel(master = self.root, width=345, height=200, fg_color="grey", image = None, text="") # corner_radius=20
        self.video_title = CTkLabel(master = self.root, text="Title:", text_color="black", wraplength=280)
        self.video_uploader = CTkLabel(master = self.root, text="Uploader:", text_color="black", wraplength=280)
        self.video_duration = CTkLabel(master = self.root, text="Duration:", text_color="black", wraplength=280)
        self.video_date = CTkLabel(master = self.root, text="Date:", text_color="black", wraplength=280)
        self.file_size = CTkLabel(master = self.root, text="File size:", text_color="black", wraplength=280)

        #need to see the file size depending on the format and quality selected

        self.tor_switch = CTkSwitch(master = self.root, text="Tor", command=self.on_tor_switch)
        self.tor_info = CTkLabel(master = self.root, text = "Tor disconnected.", width=600, height=15)

        self.tor_toast = CTkLabel(
            master=self.root,
            text="Info sur le mode Tor",
            corner_radius=10,
            fg_color="gray75",
            text_color="black",
            padx=10,
            pady=5,
            width=30 #doesnt change anything idk why
        )

        self.url_entry = CTkEntry(master = self.root, 
                                placeholder_text = "https://www.youtube.com/watch?v=dQw4w9WgXcQ", 
                                width = 450, 
                                height = 50, 
                                corner_radius=30, 
                                border_width=1.5)

        #search button : init research of the URL video & if url is not a video return an error message else return the metadata & DL options
        self.search_button = CTkButton(master = self.root,
                                        text = "Search",
                                        width = 70,
                                        height = 48,
                                        corner_radius=30,
                                        command = self.on_click_search)

        self.select_dl_options = CTkLabel(master = self.root, text="Select download options:", text_color="black")

        #Select audio/video
        self.choose_audio_video = CTkComboBox(master = self.root, 
                                            values = ["Video", "Audio"],
                                            state = "readonly",
                                            width = 130,
                                            command=self.update_format_options) # need to update quality too
                                            
        self.choose_audio_video.set("Video/Audio") #placeholder

        #Select format
        self.choose_format = CTkComboBox(master = self.root,
                                    values = ["mp4", "mkv"],
                                    state = "readonly",
                                    width = 130,
                                    command=self.update_quality_options) # file's format : depends on the choice audio/video
        self.choose_format.set("Format") #placeholder

        #Select quality
        self.choose_quality = CTkComboBox(master = self.root,
                                        values = [],
                                        state = "readonly",
                                        width=130,
                                        command=self.update_selected_file) # file's quality : depends on the choice audio/video & format

        self.download_button = CTkButton(master = self.root,
                                        text = "Download",
                                        width = 70,
                                        height = 48,
                                        corner_radius=30,
                                        command = self.on_click_download)

        self.progress_bar = CTkProgressBar(master = self.root, width=650, height=20)

        #while searching video
        self.progress_search = CTkProgressBar(master = self.root, width=600, height=15, determinate_speed=1)
        self.text_search = CTkLabel(master = self.root, text = "Searching video infos..", width=600, height=15)

        #label to show the percentage of download and the quantity of data downloaded over the total
        self.progress_text = CTkLabel(master = self.root, text="", text_color="black", fg_color="transparent")

    
    # At initialization url, search button and tor switch are visible
    def place_url_search_tor(self):
        # Place the URL entry and search button in the GUI
        self.url_entry.place(relx = 0.5, rely = 0.51, anchor = "center")
        self.search_button.place(relx = 0.90, rely = 0.51, anchor = "center")

        # Place the TOR switch
        self.tor_switch.place(relx = 0.044, rely = 0.51, anchor="w")
        #Place tor info 
        self.tor_info.place(relx=0.5, rely = 0.58, anchor="center")
        


    # After search button is clicked, video infos, thumbnail and download options are visible
    def place_infos_formats(self):
        # Place the video information labels in the GUI
        self.video_title.place(relx=0.58, rely=0.10, anchor="w")
        self.video_uploader.place(relx=0.58, rely=0.16, anchor="w")
        self.video_duration.place(relx=0.58, rely=0.22, anchor="w")
        self.video_date.place(relx=0.58, rely=0.28, anchor="w")
        self.file_size.place(relx=0.58, rely=0.34, anchor="w")

        # Place the video thumbnail
        self.video_thumbnail.place(relx=0.29, rely=0.22, anchor="center")

        #Place the formats and quality options
        self.select_dl_options.place(relx=0.044, rely=0.67, anchor="w")
        self.choose_audio_video.place(relx=0.044, rely=0.76, anchor="w")
        self.choose_format.place(relx=0.3, rely=0.76, anchor="w")
        self.choose_quality.place(relx=0.556, rely=0.76, anchor="w")

        # Place the download button
        self.download_button.place(relx=0.815, rely=0.76, anchor="w")

    def hide_infos_formats(self):
        # Hide the video information labels in the GUI
        self.video_title.place_forget()
        self.video_uploader.place_forget()
        self.video_duration.place_forget()
        self.video_date.place_forget()
        self.file_size.place_forget()

        # Hide the video thumbnail
        self.video_thumbnail.place_forget()

        #Hide the formats and quality options
        self.select_dl_options.place_forget()
        self.choose_audio_video.place_forget()
        self.choose_format.place_forget()
        self.choose_quality.place_forget()

        # Hide the download button
        self.download_button.place_forget()

    #voir si ya d'autres choses à cacher pendant le download
    def hide_download_button(self):
        self.download_button.place_forget()


    def draw_video_thumbnail(self, image):
        """ Draw the video thumbnail in the video_thumbnail frame. """
        ctk_image = CTkImage(light_image=image, dark_image=image, size=(345, 200))
        self.video_thumbnail.configure(image=ctk_image)

    def end_download(self):
        pass


    def init_download(self):
        # init & display the progress bar and the text
        # Update the progress bar and text during the download process
        self.progress_bar.set(0) #begin at 0% : should be modified in another function during the download process
        self.progress_text.configure(text = "Download starting..")
        self.progress_bar.place(relx = 0.5, rely = 0.89, anchor = "center")
        self.progress_text.place(relx = 0.5, rely = 0.93, anchor = "center")
        # Call the download function from the downloader module via the controller with format_id as arg
        # Pass the selected options to the downloader function (format_id)
        self.controller.event_on_download()
        self.root.after(0, self.end_download)
        

    def mouseover_tor_switch(self, event):
        self.tor_toast.place(relx = 0.03, rely = 0.65, anchor="w") #place the infos about tor

    def mouseleave_tor_switch(self, event):
        self.tor_toast.place_forget() # Remove the widget from the window

    def search(self):
        tor_on = self.tor_switch.get()
        video_info = self.controller.event_on_click_search(tor_on)
        if video_info is None:
            self.search_button.after(0, self.place_url_search_tor)
            self.root.after(0, self.stop_searching_anim) # hide and stop anim
            return
        self.update_video_info(video_info)  # Update video info in the GUI
        self.update_audio_video_options()  # Update audio/video options in the GUI
        self.update_format_options()
        self.update_quality_options()  # Update quality options in the GUI
        self.draw_video_thumbnail(video_info['thumbnail'])  # draw thumbnail in GUI
        self.place_infos_formats()  # Place the video info and download options in the GUI
        self.search_button.after(0, self.place_url_search_tor) # redisplay search button (after search is done): after is a tkinter method that acts on a widget and calls the associated method when the main thread becomes free again
        self.root.after(0, self.stop_searching_anim) # hide and stop anim

    def start_searching_anim(self):
        self.progress_search.set(0)
        self.progress_search.place(relx = 0.5, rely = 0.25, anchor = "center")
        self.progress_search.start() # bar auto progressing loop
        self.text_search.place(relx = 0.5, rely = 0.3, anchor = "center")

    def stop_searching_anim(self):
        self.progress_search.stop() # stop bar auto progressing loop
        self.progress_search.place_forget()
        self.text_search.place_forget()

    def on_click_download(self):
        self.hide_download_button() # hide download button to block multiple downloads at the same time
        thread2 = threading.Thread(target = self.init_download)
        thread2.start()



    def on_click_search(self):
        self.search_button.place_forget() #hide search button to block multiple requests and threads
        self.hide_infos_formats() #hide infos before we get the new one
        thread2 = threading.Thread(target = self.search)
        thread2.start()
        self.start_searching_anim() # launch the waiting animation

    #il faudrait mettre cette fonction dans le controlleur
    def on_closing(self):
        print("Nettoyage... fermeture des processus, gestion de l'interruption de la recherche, du download et ferme tor") 
        self.controller.event_on_closing()
        # Fermer la fenêtre
        self.root.destroy()

    def on_tor_switch(self):
        self.search_button.place_forget()
        thread2 = threading.Thread(target = self.switch_tor)
        thread2.start()
        
        
    def switch_tor(self):
        tor_on = self.tor_switch.get()
        self.controller.event_on_tor_switch(tor_on)
        self.root.after(0, self.place_url_search_tor) #place search button again so it re appears

    def get_node(self, name, parent):
        """ Get a node by its name from the parent node. """
        for child in parent.children:
            if child.name == name:
                return child
        return None
    

    def run(self):
        self.root.mainloop()

    def show_error(self, message):
        # Display an error message in a popup window
        error_popup = CTkToplevel(self.root)
        error_popup.title("Error")
        error_popup.geometry("300x100")
        error_label = CTkLabel(error_popup, text=message, text_color="red")
        error_label.pack(pady=20)
        close_button = CTkButton(error_popup, text="Close", command=error_popup.destroy)
        close_button.pack(pady=10)

    # Les 3 méthodes qui suivent sont presque identiques: à modifier
    def update_audio_video_options(self): # ex: ["video", "audio"] or ["audio"]
        new_options = [child.name for child in self.video_info['formats'].children]  # Get the children names from the root node
        self.choose_audio_video.configure(values = new_options[::-1]) #inverse for video first
        self.choose_audio_video.set(new_options[-1])

    def update_format_options(self, event = None): # ex: ["mp4", "mkv"] or ["mp3"]
        #node_type = self.get_node(self.choose_audio_video.get(), self.video_info['formats'])
        self.type_node = self.get_node(self.choose_audio_video.get(), self.video_info['formats'])  # pass the node corresponding to the selected type
        new_options = [child.name for child in self.type_node.children]  # Get the children names from the type node
        self.choose_format.configure(values = new_options[::-1]) # inverse 
        self.choose_format.set(new_options[-1])  # Set the default value to the first (highest) option
        self.update_quality_options(self) # Changing format_options implies changing quality_options
    
    def update_quality_options(self, event = None): # ex: ["1080p", "720p"] or ["128kbps"]
        #node_format = self.get_node(self.choose_format.get(), self.get_node(self.choose_audio_video.get(), self.video_info['formats']))
        self.format_node = self.get_node(self.choose_format.get(), self.type_node) # pass the node corresponding to the selected format (=ext)
        new_options = [child.name for child in self.format_node.children]
        self.choose_quality.configure(values = new_options[::-1]) # inverse pour avoir les grandes valeurs en haut
        self.choose_quality.set(new_options[-1])
        self.update_selected_file()
        

    # Update the video title, uploader, and date with the provided information
    def update_video_info(self, infos):
        self.video_title.configure(text=f"Title: {infos['title']}")
        self.video_uploader.configure(text=f"Uploader: {infos['uploader']}")
        self.video_duration.configure(text=f"Duration: {infos['duration']}")
        self.video_date.configure(text=f"Date: {infos['upload_date']}")


    # update file_size (visible) & file_id (invisible)
    def update_selected_file(self, event = None):
        self.quality_node = self.get_node(self.choose_quality.get(), self.format_node)
        #quality_node = self.get_node(self.choose_quality.get(), self.get_node(self.choose_format.get(), self.get_node(self.choose_audio_video.get(), self.video_info['formats']))) #bien degueulasse (penser à le refaire avec un dico qui associe node et name par ex)
        self.selected_format = self.quality_node.format
        file_size = self.quality_node.format['size']
        if file_size is None:
            self.file_size.configure(text=f"File size: Unknown")
            return
        # Update the file size label with the new size
        self.file_size.configure(text=f"File size: {file_size}") 

