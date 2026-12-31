# Graphic User Interface (avec customTkinter)
import logging
import queue
import sys
from tkinter import messagebox

from customtkinter import (
    CTk,
    CTkButton,
    CTkCheckBox,
    CTkComboBox,
    CTkEntry,
    CTkFrame,
    CTkImage,
    CTkLabel,
    CTkProgressBar,
    CTkSwitch,
    filedialog,
    set_appearance_mode,
    set_default_color_theme,
)
from customtkinter.windows.widgets.scaling import ScalingTracker

from app import icons, paths, screen, theme
from app.gui_queue import QueuePanel
from app.gui_settings import SettingsDialog
from app.i18n import t
from app.queue_manager import ACTIVE, DONE, ERROR, PAUSED, QUEUED

log = logging.getLogger(__name__)

MAIN_WIDTH = 720        # largeur de la partie principale
QUEUE_WIDTH = 500       # largeur du panneau des téléchargements à l'ouverture
QUEUE_MIN_WIDTH = 400
HEIGHT = 670
MIN_HEIGHT = 630        # en dessous, le bas serait coupé
PAD = 22                # marge gauche / droite
THUMBNAIL_SIZE = (304, 171)  # 16:9


class GUI:
    def __init__(self, settings, formatter):
        self.settings = settings
        self.formatter = formatter
        self.controller = None  # Will be set later

        ### INITIALIZE GUI ###
        set_appearance_mode(settings.get("appearance"))
        set_default_color_theme("blue")
        self.root = CTk(fg_color=theme.BG)
        self.root.title(settings.app_name)
        # Associer WM_DELETE_WINDOW à une méthode de nettoyage
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        self.set_window_icon()
        self.height = screen.fit_height(self.root, HEIGHT, MIN_HEIGHT)

        self.video_info = None       # infos de la dernière recherche
        self.tree = None             # arbre type -> format -> qualité
        self.selected_leaf = None    # feuille (qualité) choisie : porte la spec du téléchargement
        self.search_token = 0        # pour ignorer le résultat d'une recherche dépassée
        self.searching = False
        self.tor_busy = False
        self.queue_visible = False
        self.app_update = None
        self.notice = None           # message temporaire de la barre d'état
        self._ui_calls = queue.Queue()
        self._flash_job = None
        self._closing = False

        self.create_widgets()  # Create the GUI widgets
        self.show_page("empty")
        self.set_options_enabled(False)
        self.set_queue_visible(bool(settings.get("show_queue")), starting=True)
        self.root.after(30, self.process_ui_calls)
        self.root.after(300, self.tick)

    # ------------------------------------------------------------------
    # Création des widgets
    # ------------------------------------------------------------------
    def create_widgets(self):
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(0, weight=0, minsize=0)
        self.root.grid_columnconfigure(1, weight=1)

        self.main = CTkFrame(self.root, fg_color="transparent", width=MAIN_WIDTH, corner_radius=0)
        self.main.grid(row=0, column=0, sticky="nsew")
        self.main.grid_propagate(False)
        self.main.grid_columnconfigure(0, weight=1)
        self.main.grid_rowconfigure(6, weight=1)  # espace libre avant le pied de page

        self.create_header()
        self.create_preview()
        self.create_url_bar()
        self.create_options()
        self.create_footer()

        self.queue_panel = QueuePanel(self.root, self)

    def create_header(self):
        header = CTkFrame(self.main, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=PAD, pady=(16, 12))
        header.grid_columnconfigure(1, weight=1)

        logo = CTkImage(light_image=icons.app_icon(128), dark_image=icons.app_icon(128), size=(32, 32))
        CTkLabel(header, text="", image=logo).grid(row=0, column=0, padx=(0, 10))
        CTkLabel(header, text=self.settings.app_name, font=theme.font(22, bold=True),
                 text_color=theme.TEXT, anchor="w").grid(row=0, column=1, sticky="w")

        self.settings_button = CTkButton(
            header, text="", image=icons.icon("settings", 20), width=38, height=38, corner_radius=19,
            fg_color="transparent", hover_color=theme.HOVER, command=self.open_settings)
        self.settings_button.grid(row=0, column=2, padx=(0, 6))

        # bouton qui affiche / cache la liste des téléchargements
        self.queue_button = CTkButton(
            header, text=t("btn.downloads"), image=icons.icon("list", 18), compound="left",
            height=38, corner_radius=19, fg_color="transparent", hover_color=theme.HOVER,
            border_width=1, border_color=theme.CARD_BORDER, text_color=theme.TEXT,
            font=theme.font(13), command=self.toggle_queue)
        self.queue_button.grid(row=0, column=3)

    def create_preview(self):
        """Carte du haut : accueil, recherche en cours, erreur ou infos de la vidéo."""
        self.card = CTkFrame(self.main, fg_color=theme.CARD, corner_radius=16, border_width=1,
                             border_color=theme.CARD_BORDER, height=THUMBNAIL_SIZE[1] + 42)
        self.card.grid(row=1, column=0, sticky="ew", padx=PAD)
        self.card.grid_propagate(False)
        self.card.grid_rowconfigure(0, weight=1)
        self.card.grid_columnconfigure(0, weight=1)
        self.pages = {}

        # --- accueil ---
        page = self.pages["empty"] = CTkFrame(self.card, fg_color="transparent")
        CTkLabel(page, text="", image=icons.icon("download", 44, *theme.ACCENT)).pack(pady=(0, 10))
        CTkLabel(page, text=t("app.tagline"), font=theme.font(16, bold=True), text_color=theme.TEXT).pack()
        CTkLabel(page, text=t("app.sites"), font=theme.font(12), text_color=theme.MUTED).pack(pady=(4, 0))

        # --- recherche en cours (while searching video) ---
        page = self.pages["search"] = CTkFrame(self.card, fg_color="transparent")
        self.progress_search = CTkProgressBar(page, width=380, height=8, mode="indeterminate",
                                              fg_color=theme.TRACK)
        self.progress_search.pack(pady=(0, 14))
        self.text_search = CTkLabel(page, text=t("search.running"), font=theme.font(13),
                                    text_color=theme.MUTED)
        self.text_search.pack()

        # --- erreur ---
        page = self.pages["error"] = CTkFrame(self.card, fg_color="transparent")
        CTkLabel(page, text="", image=icons.icon("warning", 36, *theme.ERROR)).pack(pady=(0, 10))
        self.error_label = CTkLabel(page, text="", font=theme.font(13), text_color=theme.ERROR,
                                    wraplength=MAIN_WIDTH - 2 * PAD - 80, justify="center")
        self.error_label.pack()

        # --- résultat : miniature à gauche, infos à droite ---
        page = self.pages["result"] = CTkFrame(self.card, fg_color="transparent")
        page.grid_columnconfigure(1, weight=1)
        page.grid_rowconfigure(0, weight=1)
        self.video_thumbnail = CTkLabel(page, text="", image=icons.placeholder(THUMBNAIL_SIZE, radius=10),
                                        width=THUMBNAIL_SIZE[0], height=THUMBNAIL_SIZE[1])
        self.video_thumbnail.grid(row=0, column=0, padx=(0, 18))

        infos = CTkFrame(page, fg_color="transparent")
        infos.grid(row=0, column=1, sticky="nsew")
        info_width = MAIN_WIDTH - 2 * PAD - THUMBNAIL_SIZE[0] - 18 - 44
        self.info_width = info_width
        self.video_title = CTkLabel(infos, text="", font=theme.font(15, bold=True), text_color=theme.TEXT,
                                    wraplength=info_width, justify="left", anchor="w")
        self.video_title.pack(anchor="w", pady=(2, 8))
        self.video_uploader = self.info_label(infos)
        self.video_duration = self.info_label(infos)
        self.video_date = self.info_label(infos)
        # need to see the file size depending on the format and quality selected
        self.file_size = CTkLabel(infos, text="", font=theme.font(13, bold=True),
                                  text_color=theme.ACCENT_TEXT, anchor="w")
        self.file_size.pack(anchor="w", side="bottom", pady=(0, 2))

    def info_label(self, master):
        label = CTkLabel(master, text="", font=theme.font(13), text_color=theme.MUTED, anchor="w", height=22)
        label.pack(anchor="w")
        return label

    def create_url_bar(self):
        bar = CTkFrame(self.main, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", padx=PAD, pady=(18, 0))
        bar.grid_columnconfigure(1, weight=1)

        # interrupteur de la connexion anonyme : Tor ou le proxy de l'utilisateur (voir les réglages)
        self.anon_switch = CTkSwitch(bar, text=t("tor.label"), command=self.on_anon_switch, width=70,
                                    font=theme.font(13), text_color=theme.TEXT)
        self.anon_switch.grid(row=0, column=0, padx=(0, 12))

        self.url_entry = CTkEntry(bar, placeholder_text=t("url.placeholder"), height=48, corner_radius=24,
                                  border_width=1.5, border_color=theme.CARD_BORDER, fg_color=theme.CARD,
                                  text_color=theme.TEXT, font=theme.font(14))
        self.url_entry.grid(row=0, column=1, sticky="ew")
        self.url_entry.bind("<Return>", lambda event: self.start_search())
        self.root.bind("<Escape>", lambda event: self.cancel_search())

        # search button : init research of the URL video & if url is not a video return an error message
        # else return the metadata & DL options
        self.search_button = CTkButton(bar, text=t("btn.search"), image=icons.icon("search", 18, "#ffffff", "#ffffff"),
                                       compound="left", width=128, height=48, corner_radius=24,
                                       font=theme.font(14, bold=True), command=self.on_click_search)
        self.search_button.grid(row=0, column=2, padx=(10, 0))

        under = CTkFrame(self.main, fg_color="transparent")
        under.grid(row=3, column=0, sticky="ew", padx=PAD, pady=(8, 0))
        under.grid_columnconfigure(0, weight=1)
        self.anon_info = CTkLabel(under, text=t("tor.off"), font=theme.font(12), text_color=theme.MUTED,
                                 anchor="w", height=20)
        self.anon_info.grid(row=0, column=0, sticky="w", padx=(2, 0))
        self.playlist_check = CTkCheckBox(under, text=t("chk.playlist"), font=theme.font(12),
                                          text_color=theme.MUTED, checkbox_width=18, checkbox_height=18,
                                          border_width=2, corner_radius=5, height=20, width=20)
        self.playlist_check.grid(row=0, column=1, sticky="e")

    def create_options(self):
        head = CTkFrame(self.main, fg_color="transparent")
        head.grid(row=4, column=0, sticky="ew", padx=PAD, pady=(18, 8))
        head.grid_columnconfigure(1, weight=1)
        self.select_dl_options = CTkLabel(head, text=t("opt.title"), font=theme.font(14, bold=True),
                                          text_color=theme.TEXT, anchor="w")
        self.select_dl_options.grid(row=0, column=0, sticky="w")
        # petit message temporaire ("Ajouté à la file")
        self.flash_label = CTkLabel(head, text="", font=theme.font(12, bold=True), text_color=theme.SUCCESS,
                                    anchor="e", compound="left")
        self.flash_label.grid(row=0, column=1, sticky="e")
        self.flash_label.grid_remove()

        row = CTkFrame(self.main, fg_color="transparent")
        row.grid(row=5, column=0, sticky="new", padx=PAD)
        row.grid_columnconfigure(3, weight=1)
        combo = dict(state="readonly", height=38, corner_radius=10, border_width=1.5,
                     border_color=theme.CARD_BORDER, button_color=theme.CARD_BORDER,
                     button_hover_color=theme.DISABLED, fg_color=theme.CARD, text_color=theme.TEXT,
                     dropdown_font=theme.font(13), font=theme.font(13))

        # Select audio/video
        self.choose_audio_video = CTkComboBox(row, values=[], width=106, command=self.on_kind_selected, **combo)
        self.choose_audio_video.grid(row=0, column=0, padx=(0, 8))
        # Select format : depends on the choice audio/video
        self.choose_format = CTkComboBox(row, values=[], width=184, command=self.on_format_selected, **combo)
        self.choose_format.grid(row=0, column=1, padx=(0, 8))
        # Select quality : depends on the choice audio/video & format
        self.choose_quality = CTkComboBox(row, values=[], width=164, command=self.on_quality_selected, **combo)
        self.choose_quality.grid(row=0, column=2)

        self.download_button = CTkButton(row, text=t("btn.download"),
                                         image=icons.icon("download", 18, "#ffffff", "#ffffff"), compound="left",
                                         width=150, height=44, corner_radius=22, font=theme.font(14, bold=True),
                                         command=self.on_click_download)
        self.download_button.grid(row=0, column=3, sticky="e", padx=(12, 0))

        # explication du format choisi
        self.format_hint = CTkLabel(row, text="", font=theme.font(12), text_color=theme.MUTED, anchor="nw",
                                    justify="left", wraplength=MAIN_WIDTH - 2 * PAD, height=36)
        self.format_hint.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(10, 0))

        # dossier de destination
        dest = CTkFrame(row, fg_color="transparent")
        dest.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(6, 0))
        dest.grid_columnconfigure(1, weight=1)
        CTkLabel(dest, text="", image=icons.icon("folder", 16)).grid(row=0, column=0, padx=(0, 8))
        self.dest_label = CTkLabel(dest, text="", font=theme.font(12), text_color=theme.MUTED, anchor="w")
        self.dest_label.grid(row=0, column=1, sticky="w")
        self.dest_button = CTkButton(dest, text=t("btn.change"), width=70, height=26, corner_radius=13,
                                     fg_color="transparent", hover_color=theme.HOVER, border_width=1,
                                     border_color=theme.CARD_BORDER, text_color=theme.TEXT,
                                     font=theme.font(12), command=self.choose_download_dir)
        self.dest_button.grid(row=0, column=2)
        self.update_dest_label()

    def create_footer(self):
        footer = CTkFrame(self.main, fg_color="transparent")
        footer.grid(row=7, column=0, sticky="ew", padx=PAD, pady=(0, 12))
        footer.grid_columnconfigure(0, weight=1)

        # progression du téléchargement en cours (le détail est dans la liste)
        self.progress_text = CTkLabel(footer, text="", font=theme.font(12), text_color=theme.MUTED,
                                      anchor="w", height=18)
        self.progress_text.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.progress_bar = CTkProgressBar(footer, height=8, fg_color=theme.TRACK)
        self.progress_bar.set(0)
        self.progress_bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 10))

        # barre d'état : avertissements (ffmpeg...), mises à jour, version
        self.status_label = CTkLabel(footer, text="", font=theme.font(11), text_color=theme.MUTED,
                                     anchor="w", height=16)
        self.status_label.grid(row=2, column=0, sticky="w")
        self.status_label.bind("<Button-1>", lambda event: self.on_status_click())
        self.version_label = CTkLabel(footer, text="", font=theme.font(11), text_color=theme.MUTED,
                                      anchor="e", height=16)
        self.version_label.grid(row=2, column=1, sticky="e")

    def set_window_icon(self):
        try:
            if sys.platform == "win32":
                ico = paths.resource_dir() / "assets" / "icon.ico"
                if ico.is_file():
                    # customtkinter pose sa propre icône 200 ms après l'ouverture
                    self.root.after(300, lambda: self.root.iconbitmap(str(ico)))
                return
            from PIL import ImageTk
            self._icon = ImageTk.PhotoImage(icons.app_icon(128))
            self.root.iconphoto(True, self._icon)
        except Exception as e:  # une icône manquante ne doit jamais empêcher de démarrer
            log.debug("Icône de fenêtre non appliquée : %s", e)

    # ------------------------------------------------------------------
    # Boucle principale et appels depuis les threads
    # ------------------------------------------------------------------
    def run(self):
        self.root.mainloop()

    def on_relaunch(self):
        """
        Glane a été relancé alors qu'il est déjà ouvert (appelé depuis un autre thread) : on montre la
        fenêtre existante. Renvoie False s'il est en train de se fermer : c'est alors à la nouvelle
        instance de s'ouvrir.
        """
        if self._closing:
            return self.controller.relaunch_after_update()
        self.call(self.bring_to_front)
        return True

    def bring_to_front(self):
        if self.root.state() in ("iconic", "withdrawn"):
            self.root.deiconify()
        self.root.lift()
        # passe devant les autres fenêtres un court instant, sans y rester
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()

    def call(self, function, *args):
        """
        Demande l'exécution de function(*args) dans le thread de l'interface.
        Tkinter n'est pas thread-safe : les threads de travail (recherche, Tor,
        téléchargements) ne touchent jamais directement aux widgets.
        """
        self._ui_calls.put((function, args))

    def process_ui_calls(self):
        if self._closing:
            return
        try:
            while True:
                function, args = self._ui_calls.get_nowait()
                try:
                    function(*args)
                except Exception:
                    log.exception("Erreur dans l'interface")
        except queue.Empty:
            pass
        self.root.after(30, self.process_ui_calls)

    def tick(self):
        """Rafraîchit régulièrement ce qui dépend de la file de téléchargement."""
        if self._closing:
            return
        try:
            if self.controller:
                self.refresh_queue_summary()
                if self.queue_visible:
                    self.queue_panel.refresh()
                self.controller.watch_network()
        except Exception:
            log.exception("Erreur pendant le rafraîchissement")
        self.root.after(250, self.tick)

    # ------------------------------------------------------------------
    # Carte d'aperçu
    # ------------------------------------------------------------------
    def show_page(self, name):
        for key, page in self.pages.items():
            if key == name:
                if key == "result":
                    page.grid(row=0, column=0, sticky="nsew", padx=20, pady=20)
                else:
                    page.grid(row=0, column=0, padx=20, pady=20)
            else:
                page.grid_remove()
        if name == "search":
            self.progress_search.start()  # bar auto progressing loop
        else:
            self.progress_search.stop()

    def show_error(self, message):
        """Affiche un message d'erreur dans la carte d'aperçu."""
        self.error_label.configure(text=theme.fit_text(message, theme.font(13), 1500))
        self.show_page("error")

    # Update the video title, uploader, and date with the provided information
    def update_video_info(self, infos):
        title = theme.fit_text(infos["title"], theme.font(15, bold=True), self.info_width * 2.7)
        self.video_title.configure(text=title)
        line = lambda text: theme.fit_text(text, theme.font(13), self.info_width)
        if infos["type"] == "playlist":
            self.video_uploader.configure(text=line(t("info.playlist", n=len(infos["entries"]))))
            self.video_duration.configure(
                text=line(t("info.uploader", v=infos["uploader"])) if infos["uploader"] else "")
            self.video_date.configure(
                text=t("info.duration", v=self.formatter.formate_duration(infos["duration"]))
                if infos["duration"] else "")
        else:
            self.video_uploader.configure(text=line(t("info.uploader", v=infos["uploader"] or t("info.unknown_m"))))
            self.video_duration.configure(
                text=t("info.duration", v=self.formatter.formate_duration(infos["duration"])))
            self.video_date.configure(text=t("info.date", v=self.formatter.formate_date(infos["upload_date"])))
        self.download_button.configure(text=t("btn.download_all" if infos["type"] == "playlist" else "btn.download"))

    def draw_video_thumbnail(self, image, token=None):
        """ Draw the video thumbnail (PIL image) in the preview card. """
        if token is not None and token != self.search_token:
            return  # miniature d'une recherche précédente
        if image is None:
            self.video_thumbnail.configure(image=icons.placeholder(THUMBNAIL_SIZE, radius=10))
        else:
            self._thumbnail = icons.thumbnail(image, THUMBNAIL_SIZE, radius=10)
            self.video_thumbnail.configure(image=self._thumbnail)

    # ------------------------------------------------------------------
    # Recherche
    # ------------------------------------------------------------------
    def on_click_search(self):
        """Le même bouton lance la recherche, ou l'annule si elle est en cours."""
        if self.searching:
            self.cancel_search()
        else:
            self.start_search()

    def cancel_search(self):
        if not self.searching:
            return
        self.search_token += 1  # le résultat de la recherche annulée sera ignoré
        self.searching = False
        self.controller.cancel_search()
        self.update_search_button()
        self.show_page("empty")

    def start_search(self):
        if self.searching or self.tor_busy:
            return
        url = self.url_entry.get().strip()
        if not url:
            self.show_error(t("url.empty"))
            return
        self.searching = True
        self.search_token += 1
        self.video_info = None
        self.update_search_button()  # le bouton devient "Annuler"
        self.set_options_enabled(False)
        self.text_search.configure(text=t("search.running"))
        self.show_page("search")  # launch the waiting animation
        self.controller.event_on_click_search(url, bool(self.playlist_check.get()), self.search_token)

    def set_search_text(self, message, token):
        if token == self.search_token and self.searching:
            self.text_search.configure(text=message)

    def search_done(self, token, infos=None, tree=None, error=None):
        """Appelé par le controller quand la recherche est terminée (succès ou erreur)."""
        if token != self.search_token:
            return
        self.searching = False
        self.update_search_button()
        if error:
            self.show_error(error)
            return
        self.video_info = infos
        self.tree = tree
        self.update_video_info(infos)  # Update video info in the GUI
        self.draw_video_thumbnail(None)
        self.update_audio_video_options()  # Update audio/video, format & quality options
        self.set_options_enabled(True)
        self.show_page("result")

    def update_search_button(self):
        if self.searching:
            self.search_button.configure(state="normal", text=t("btn.cancel"), fg_color=theme.CANCEL,
                                         hover_color=theme.CANCEL_HOVER,
                                         image=icons.icon("close", 18, "#ffffff", "#ffffff"))
        else:
            self.search_button.configure(state="disabled" if self.tor_busy else "normal", text=t("btn.search"),
                                         fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER,
                                         image=icons.icon("search", 18, "#ffffff", "#ffffff"))

    # ------------------------------------------------------------------
    # Options de téléchargement : 3 listes liées (type -> format -> qualité)
    # ------------------------------------------------------------------
    def set_options_enabled(self, enabled):
        state = "readonly" if enabled else "disabled"
        for combo in (self.choose_audio_video, self.choose_format, self.choose_quality):
            if not enabled:
                combo.configure(state="normal")
                combo.set("")
            combo.configure(state=state)
        if not enabled:
            self.selected_leaf = None
            self.format_hint.configure(text="")
        self.update_download_button()

    def update_download_button(self):
        """Pendant la connexion à Tor (ou au proxy), il attend : demandé maintenant, ça partirait en direct."""
        ready = self.selected_leaf is not None and not self.tor_busy
        self.download_button.configure(state="normal" if ready else "disabled")

    def fill_combo(self, combo, nodes, selected):
        """Remplit une liste avec les labels des nœuds et renvoie le dictionnaire label -> nœud."""
        by_label = {node.label: node for node in nodes}
        combo.configure(state="readonly", values=list(by_label))
        combo.set(selected.label)
        return by_label

    def update_audio_video_options(self, selected=None):  # ex: ["Vidéo", "Audio"] or ["Audio"]
        kinds = list(self.tree.children)
        if selected is None:
            remembered = self.settings.get("last_kind")
            selected = next((node for node in kinds if node.name == remembered), kinds[0])
        self.type_node = selected  # the node corresponding to the selected type
        self.kind_nodes = self.fill_combo(self.choose_audio_video, kinds, selected)
        self.update_format_options()

    def update_format_options(self, selected=None):  # ex: ["MP4 (compatible)", "MKV (qualité max)"] or ["MP3", ...]
        formats = list(self.type_node.children)
        if selected is None:
            remembered = self.settings.get("last_preset").get(self.type_node.name)
            selected = next((node for node in formats if node.name == remembered), formats[0])
        self.format_node = selected  # the node corresponding to the selected format
        self.format_nodes = self.fill_combo(self.choose_format, formats, selected)
        self.update_quality_options()  # Changing format_options implies changing quality_options

    def update_quality_options(self, selected=None):  # ex: ["1080p", "720p"] or ["320 kbps", ...]
        if selected is None:
            remembered = self.settings.get("last_quality").get(self.format_node.name)
            selected = self.formatter.default_leaf(self.format_node, remembered)
        self.quality_nodes = self.fill_combo(self.choose_quality, list(self.format_node.children), selected)
        self.update_selected_file(selected)

    # update file size & hint (visible) and the selected leaf, which carries the download spec (invisible)
    def update_selected_file(self, leaf):
        self.selected_leaf = leaf
        if leaf.filesize is None and self.video_info["type"] == "playlist":
            self.file_size.configure(text="")  # taille d'une playlist : inconnue avant de télécharger
        else:
            self.file_size.configure(text=t("info.size", v=self.formatter.formate_estimate(leaf)))
        hint = self.format_node.description
        if leaf.reencode:
            hint += "\n" + t("desc.reencode")
        self.format_hint.configure(text=hint)

    # Les 3 méthodes suivantes sont appelées quand l'utilisateur change une liste :
    # on met à jour les listes suivantes et on mémorise son choix pour la prochaine fois.
    def on_kind_selected(self, label):
        self.type_node = self.kind_nodes[label]
        self.update_format_options()
        self.settings.set("last_kind", self.type_node.name)

    def on_format_selected(self, label):
        self.format_node = self.format_nodes[label]
        self.update_quality_options()
        self.settings.set("last_preset", {**self.settings.get("last_preset"),
                                          self.type_node.name: self.format_node.name})

    def on_quality_selected(self, label):
        leaf = self.quality_nodes[label]
        self.update_selected_file(leaf)
        if leaf.value is not None:
            self.settings.set("last_quality", {**self.settings.get("last_quality"),
                                               self.format_node.name: leaf.value})

    # ------------------------------------------------------------------
    # Téléchargement
    # ------------------------------------------------------------------
    def on_click_download(self):
        if not self.video_info or not self.selected_leaf or self.tor_busy:
            return
        count = self.controller.event_on_download(self.video_info, dict(self.selected_leaf.spec))
        if count:
            self.flash(t("queue.added") if count == 1 else t("queue.added_n", n=count))
            self.set_queue_visible(True)

    def flash(self, message):
        """Message de confirmation qui disparaît tout seul."""
        if self._flash_job:
            self.root.after_cancel(self._flash_job)
        self.flash_label.configure(text=" " + message, image=icons.icon("check", 14, *theme.SUCCESS))
        self.flash_label.grid()
        self._flash_job = self.root.after(3000, self.flash_label.grid_remove)

    def choose_download_dir(self):
        folder = filedialog.askdirectory(title=t("set.choose_folder"), initialdir=self.settings.download_dir,
                                         parent=self.root)
        if folder:
            self.settings.set("download_dir", folder)
            self.update_dest_label()

    def update_dest_label(self):
        text = theme.fit_text(t("opt.dest", v=self.settings.download_dir), theme.font(12),
                              MAIN_WIDTH - 2 * PAD - 120)
        self.dest_label.configure(text=text)

    # ------------------------------------------------------------------
    # Panneau des téléchargements
    # ------------------------------------------------------------------
    def toggle_queue(self):
        self.set_queue_visible(not self.queue_visible)

    def set_queue_visible(self, visible, starting=False):
        """Affiche ou cache le panneau des téléchargements (la fenêtre s'élargit / se rétrécit)."""
        changed = visible != self.queue_visible
        self.queue_visible = visible
        if visible:
            self.queue_panel.grid(row=0, column=1, sticky="nsew")
            if self.controller:
                self.queue_panel.refresh()
        else:
            self.queue_panel.grid_remove()
        if changed or starting:
            self.set_size(center=starting)
        self.queue_button.configure(fg_color=theme.HOVER if visible else "transparent")
        if not starting:
            self.settings.set("show_queue", visible)

    def set_size(self, center=False):
        """Taille de la fenêtre avec ou sans le panneau des téléchargements, sans dépasser de l'écran."""
        if self.root.state() == "zoomed":
            self.root.state("normal")  # agrandie, la fenêtre ignorerait sa nouvelle taille
        self.root.update_idletasks()
        scaling = ScalingTracker.get_window_scaling(self.root)
        height = max(self.height, round(self.root.winfo_height() / scaling))
        width = min_width = MAIN_WIDTH
        if self.queue_visible:
            left, _, right, _ = screen.work_area(self.root)
            room = int((right - left) / scaling)
            width = min(MAIN_WIDTH + QUEUE_WIDTH, room)
            min_width = min(MAIN_WIDTH + QUEUE_MIN_WIDTH, room)
        self.root.minsize(min_width, self.height)
        self.root.resizable(self.queue_visible, True)
        size = round(width * scaling), round(height * scaling)
        old = self.root.winfo_x(), self.root.winfo_y()
        new = screen.centered(self.root, *size) if center else screen.inside(self.root, *old, *size)
        self.root.geometry(f"{width}x{height}" + ("+{}+{}".format(*new) if center or new != old else ""))

    def refresh_queue_summary(self):
        """Bouton "Téléchargements", barre de progression du bas et barre d'état."""
        items = self.controller.queue.snapshot()
        counts = {state: 0 for state in (QUEUED, ACTIVE, PAUSED, DONE, ERROR)}
        for item in items:
            counts[item.state] += 1
        pending = counts[ACTIVE] + counts[QUEUED]
        theme.update(self.queue_button,
                     text=f"{t('btn.downloads')}  ·  {pending}" if pending else t("btn.downloads"))

        active = [item for item in items if item.state == ACTIVE]
        if active:
            item = active[0]
            status = self.queue_panel.describe(item, detailed=True)
            title = theme.fit_text(item.title, theme.font(12), 260)
            more = f"  (+{pending - 1})" if pending > 1 else ""
            theme.update(self.progress_text, text=theme.fit_text(f"{title}  —  {status}{more}", theme.font(12),
                                                                 MAIN_WIDTH - 2 * PAD))
            self.set_bar(self.progress_bar, item.progress, theme.ACCENT)
        else:
            self.set_bar(self.progress_bar, 0.0, theme.ACCENT)
            if counts[PAUSED] or counts[ERROR]:
                parts = [t(f"queue.summary.{key}", n=counts[state])
                         for key, state in (("paused", PAUSED), ("error", ERROR)) if counts[state]]
                theme.update(self.progress_text, text="  ·  ".join(parts))
            elif counts[DONE]:
                theme.update(self.progress_text, text=t("queue.all_done"))
            else:
                theme.update(self.progress_text, text=t("queue.idle"))
        self.refresh_status()

    def set_bar(self, bar, progress, color):
        """Barre de progression : valeur 0..1, ou None pour une animation "en cours"."""
        indeterminate = progress is None
        if getattr(bar, "_indeterminate", False) != indeterminate:
            bar._indeterminate = indeterminate
            if indeterminate:
                bar.configure(mode="indeterminate")
                bar.start()
            else:
                bar.stop()
                bar.configure(mode="determinate")
        if not indeterminate:
            bar.set(progress)
            if progress <= 0:
                color = theme.TRACK  # à 0 la barre afficherait un point : on le fond dans la piste
        if getattr(bar, "_color", None) != color:
            bar._color = color
            bar.configure(progress_color=color)

    # ------------------------------------------------------------------
    # Barre d'état
    # ------------------------------------------------------------------
    def refresh_status(self):
        text, color = "", theme.MUTED
        if self.notice:
            text, color = self.notice, theme.ACCENT_TEXT
        elif self.app_update:
            key = "upd.app_ready" if self.app_update.get("installer_path") else "upd.app"
            text, color = t(key, v=self.app_update["version"]), theme.ACCENT_TEXT
        elif not self.controller.downloader.has_ffmpeg():
            text, color = t("status.ffmpeg_missing"), theme.WARNING
        elif not paths.find_js_runtimes():
            text = t("status.js_missing")
        theme.update(self.status_label, text=theme.fit_text(text, theme.font(11), MAIN_WIDTH - 2 * PAD - 190),
                     text_color=color, cursor="hand2" if (self.app_update and not self.notice) else "")
        theme.update(self.version_label, text=self.controller.versions_text())

    def show_notice(self, message, duration=8000):
        """Message temporaire dans la barre d'état (mises à jour...)."""
        self.notice = message
        self.refresh_status()
        if duration:
            self.root.after(duration, lambda: self.clear_notice(message))

    def clear_notice(self, message=None):
        if message is None or self.notice == message:
            self.notice = None

    def show_app_update(self, update):
        self.app_update = update
        self.refresh_status()

    def on_status_click(self):
        if not self.app_update or self.notice:
            return
        if not self.app_update.get("installer_path"):
            self.controller.open_url(self.app_update["url"])
            return
        # nouvelle version téléchargée : on redémarre pour l'installer
        counts = self.controller.queue.counts()
        if counts[ACTIVE] or counts[QUEUED]:
            if not messagebox.askyesno(self.settings.app_name, t("upd.restart_confirm"), parent=self.root):
                return
        self.on_closing(restart_for_update=True)

    # ------------------------------------------------------------------
    # Connexion anonyme (Tor ou proxy de l'utilisateur)
    # ------------------------------------------------------------------
    def refresh_anon_mode(self):
        """Libellé de l'interrupteur selon le mode choisi dans les réglages."""
        self.anon_switch.configure(text=t(f"{self.controller.network.mode}.label"))

    def on_anon_switch(self):
        # l'interrupteur reste utilisable pendant la connexion : le couper l'annule
        self.tor_busy = True
        self.update_search_button()
        self.update_download_button()
        self.controller.event_on_anon_switch(bool(self.anon_switch.get()))

    def set_anon_exit_ip(self, message):
        """Met à jour l'IP de sortie affichée, sans toucher à l'interrupteur."""
        if self.anon_switch.get() and not self.tor_busy:
            self.anon_info.configure(text=theme.fit_text(message, theme.font(12), MAIN_WIDTH - 2 * PAD - 150),
                                     text_color=theme.SUCCESS)

    def set_anon_status(self, message, state):
        """state : 'busy' (connexion en cours), 'on', 'off' ou 'error'."""
        colors = {"busy": theme.MUTED, "on": theme.SUCCESS, "off": theme.MUTED, "error": theme.ERROR}
        self.anon_info.configure(text=theme.fit_text(message, theme.font(12), MAIN_WIDTH - 2 * PAD - 150),
                                 text_color=colors[state])
        if state == "busy":
            return
        self.tor_busy = False
        if state == "on":
            self.anon_switch.select()
            self.queue_panel.request_missing_thumbnails()
        else:
            self.anon_switch.deselect()
        self.update_search_button()
        self.update_download_button()

    # ------------------------------------------------------------------
    # Réglages et fermeture
    # ------------------------------------------------------------------
    def open_settings(self):
        if getattr(self, "settings_dialog", None) is not None and self.settings_dialog.winfo_exists():
            self.settings_dialog.show()  # déjà ouverte (peut-être cachée ou derrière) : on la ramène devant
            return
        self.settings_dialog = SettingsDialog(self)

    def on_closing(self, restart_for_update=False):
        # met en pause les téléchargements en cours, enregistre la file, stoppe Tor,
        # puis lance l'installation de la nouvelle version si elle est prête
        self._closing = True
        try:
            # la fenêtre disparaît tout de suite : l'arrêt (file, Tor) peut prendre quelques
            # secondes, inutile de montrer une fenêtre figée « Ne répond pas »
            self.root.withdraw()
            self.root.update_idletasks()
            self.controller.event_on_closing(restart_for_update)
        finally:
            self.root.destroy()
