# Fenêtre des réglages (3 onglets : Général, Connexion, À propos)
from tkinter import messagebox

from customtkinter import (
    CTkButton,
    CTkEntry,
    CTkFrame,
    CTkLabel,
    CTkSegmentedButton,
    CTkSwitch,
    CTkTabview,
    CTkTextbox,
    CTkToplevel,
    filedialog,
    set_appearance_mode,
)

from app import bridges, paths, theme
from app.i18n import t
from app.network import PROXY, TOR

WIDTH = 520
TABS_HEIGHT = 560


class SettingsDialog(CTkToplevel):
    def __init__(self, gui):
        super().__init__(gui.root, fg_color=theme.BG)
        self.gui = gui
        self.settings = gui.settings
        self.title(t("set.title"))
        self.resizable(False, False)
        self.transient(gui.root)
        self.grid_columnconfigure(0, weight=1)
        self.rows = {}  # prochaine ligne libre de chaque onglet

        self.tabs = CTkTabview(self, width=WIDTH, height=TABS_HEIGHT, fg_color=theme.BG,
                               segmented_button_selected_color=theme.ACCENT)
        self.tabs.grid(row=0, column=0, padx=12, pady=(4, 0), sticky="nsew")
        self.build_general(self.new_tab("set.tab.general"))
        self.build_connection(self.new_tab("set.tab.connection"))
        self.build_about(self.new_tab("set.tab.about"))

        CTkButton(self, text=t("btn.close"), width=110, height=34, corner_radius=17,
                  command=self.close).grid(row=1, column=0, pady=(10, 16))
        self.protocol("WM_DELETE_WINDOW", self.close)

        self.update_idletasks()
        self.center()
        self.after(100, self.lift)

    # -------------------------------------------------------------------- onglets
    def new_tab(self, text_key):
        tab = self.tabs.add(t(text_key))
        tab.grid_columnconfigure(0, weight=1)
        self.rows[tab] = 0
        return tab

    def build_general(self, tab):
        # --- dossier de téléchargement ---
        self.section(tab, "set.folder", first=True)
        folder = CTkFrame(tab, fg_color="transparent")
        self.add(tab, folder)
        folder.grid_columnconfigure(0, weight=1)
        self.folder_label = CTkLabel(folder, text="", font=theme.font(12), text_color=theme.MUTED, anchor="w")
        self.folder_label.grid(row=0, column=0, sticky="w")
        CTkButton(folder, text=t("btn.browse"), width=90, height=28, corner_radius=14,
                  font=theme.font(12), command=self.choose_folder).grid(row=0, column=1)
        self.update_folder()

        # --- apparence / langue / téléchargements simultanés ---
        self.appearance_labels = {t(f"set.appearance.{key}"): key for key in ("system", "light", "dark")}
        self.segmented(tab, "set.appearance", self.appearance_labels, self.settings.get("appearance"),
                       self.on_appearance)
        self.language_labels = {t("set.language.auto"): "auto", "Français": "fr", "English": "en"}
        self.segmented(tab, "set.language", self.language_labels, self.settings.get("language"),
                       self.on_language)
        self.language_note = CTkLabel(tab, text="", font=theme.font(11), text_color=theme.MUTED, anchor="w",
                                      height=14)
        self.add(tab, self.language_note, pady=(2, 0))
        self.concurrent_labels = {"1": 1, "2": 2, "3": 3}
        self.segmented(tab, "set.concurrent", self.concurrent_labels, self.settings.max_concurrent,
                       self.on_concurrent)

        # --- options ---
        self.add(tab, CTkFrame(tab, fg_color="transparent", height=8))
        self.switch(tab, "set.thumbnail", "embed_thumbnail")
        self.switch(tab, "set.metadata", "embed_metadata")
        self.switch(tab, "set.auto_update", "auto_update")

    def build_connection(self, tab):
        """Tor par défaut ; l'utilisateur peut choisir son propre proxy (VPN, serveur...)."""
        self.anon_labels = {t("set.anon.tor"): TOR, t("set.anon.proxy"): PROXY}
        self.segmented(tab, "set.anon", self.anon_labels, self.gui.controller.network.mode, self.on_anon_mode,
                       first=True)

        # mode strict : rien ne se connecte sans Tor ou le proxy (mises à jour comprises)
        self.strict_switch = CTkSwitch(tab, text=t("set.strict"), font=theme.font(13), text_color=theme.TEXT,
                                       command=self.on_strict)
        if self.settings.get("strict_anon"):
            self.strict_switch.select()
        self.add(tab, self.strict_switch, pady=(12, 0))
        self.add(tab, CTkLabel(tab, text=t("set.strict.hint"), font=theme.font(12), text_color=theme.MUTED,
                               anchor="w", justify="left", wraplength=WIDTH - 60), pady=(4, 0))

        self.tor_hint = CTkLabel(tab, text=t("set.anon.tor_hint"), font=theme.font(12), text_color=theme.MUTED,
                                 anchor="w", justify="left", wraplength=WIDTH - 60)
        self.add(tab, self.tor_hint, pady=(10, 0))

        box = self.proxy_box = CTkFrame(tab, fg_color="transparent")
        self.add(tab, box, pady=(10, 0))
        box.grid_columnconfigure(0, weight=1)
        self.proxy_entry = CTkEntry(box, placeholder_text=t("set.proxy.placeholder"), height=34, corner_radius=10,
                                    border_width=1.5, border_color=theme.CARD_BORDER, fg_color=theme.CARD,
                                    text_color=theme.TEXT, font=theme.font(12))
        self.proxy_entry.grid(row=0, column=0, sticky="ew")
        if self.settings.get("custom_proxy"):
            self.proxy_entry.insert(0, self.settings.get("custom_proxy"))
        self.proxy_entry.bind("<Return>", lambda event: self.test_proxy())
        self.proxy_entry.bind("<FocusOut>", lambda event: self.save_proxy())
        self.test_button = CTkButton(box, text=t("set.proxy.test"), width=90, height=34, corner_radius=17,
                                     font=theme.font(12), command=self.test_proxy)
        self.test_button.grid(row=0, column=1, padx=(8, 0))
        CTkLabel(box, text=t("set.proxy.hint"), font=theme.font(12), text_color=theme.MUTED, anchor="w",
                 justify="left", wraplength=WIDTH - 60).grid(row=1, column=0, columnspan=2, sticky="ew",
                                                             pady=(8, 0))
        self.proxy_result = CTkLabel(box, text="", font=theme.font(12), text_color=theme.MUTED, anchor="w",
                                     justify="left", wraplength=WIDTH - 60)
        self.proxy_result.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.build_bridges(tab)
        self.show_anon_mode(self.gui.controller.network.mode)

    def build_bridges(self, tab):
        """Pont Tor (mode Tor seulement) : pour atteindre Tor là où il est bloqué."""
        box = self.bridge_box = CTkFrame(tab, fg_color="transparent")
        self.add(tab, box, pady=(14, 0))
        box.grid_columnconfigure(0, weight=1)
        CTkLabel(box, text=t("set.bridge"), font=theme.font(13, bold=True), text_color=theme.TEXT,
                 anchor="w").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        self.bridge_labels = {t(f"bridge.{choice}"): choice for choice in bridges.CHOICES}
        control = CTkSegmentedButton(box, values=list(self.bridge_labels), font=theme.font(12),
                                     command=lambda label: self.on_bridge(self.bridge_labels[label]))
        current = self.settings.get("tor_bridges")
        control.set(next((label for label, value in self.bridge_labels.items() if value == current),
                         list(self.bridge_labels)[0]))
        control.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.bridge_hint = CTkLabel(box, text="", font=theme.font(12), text_color=theme.MUTED, anchor="w",
                                    justify="left", wraplength=WIDTH - 60)
        self.bridge_hint.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))

        # ponts personnalisés : lignes collées depuis bridges.torproject.org
        custom = self.bridge_custom = CTkFrame(box, fg_color="transparent")
        custom.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        custom.grid_columnconfigure(0, weight=1)
        self.bridge_text = CTkTextbox(custom, height=78, corner_radius=10, border_width=1.5, wrap="none",
                                      border_color=theme.CARD_BORDER, fg_color=theme.CARD, text_color=theme.TEXT,
                                      font=theme.font(11))
        self.bridge_text.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.bridge_text.insert("1.0", self.settings.get("tor_custom_bridges") or "")
        self.bridge_text.bind("<FocusOut>", lambda event: self.save_bridges())
        self.bridge_result = CTkLabel(custom, text="", font=theme.font(12), text_color=theme.MUTED, anchor="w",
                                      justify="left", wraplength=WIDTH - 200)
        self.bridge_result.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        CTkButton(custom, text=t("set.bridge.get"), width=150, height=28, corner_radius=14, font=theme.font(12),
                  command=lambda: self.gui.controller.open_url(bridges.GET_BRIDGES_URL)).grid(
            row=1, column=1, sticky="e", pady=(6, 0))
        self.show_bridge(current)

    def build_about(self, tab):
        # --- composants externes ---
        self.section(tab, "set.components", first=True)
        components = (("ffmpeg", paths.find_ffmpeg()),
                      ("JavaScript (Deno / Node)", ", ".join(paths.find_js_runtimes()) or None),
                      ("Tor", paths.find_tor()),
                      (t("set.bridge") + " (lyrebird)", paths.find_lyrebird()))
        for name, found in components:
            line = CTkFrame(tab, fg_color="transparent")
            self.add(tab, line, pady=1)
            line.grid_columnconfigure(1, weight=1)
            CTkLabel(line, text=name, font=theme.font(12), text_color=theme.TEXT, anchor="w",
                     width=170).grid(row=0, column=0, sticky="w")
            text = theme.fit_text(found, theme.font(12), WIDTH - 230) if found else t("set.missing")
            CTkLabel(line, text=text, font=theme.font(12), anchor="w",
                     text_color=theme.SUCCESS if found else theme.WARNING).grid(row=0, column=1, sticky="w")

        # --- mises à jour ---
        self.section(tab, "set.updates")
        updates = CTkFrame(tab, fg_color="transparent")
        self.add(tab, updates)
        updates.grid_columnconfigure(0, weight=1)
        CTkLabel(updates, text=self.gui.controller.versions_text(), font=theme.font(12), text_color=theme.MUTED,
                 anchor="w").grid(row=0, column=0, sticky="w")
        self.check_button = CTkButton(updates, text=t("set.check_now"), width=150, height=28, corner_radius=14,
                                      font=theme.font(12), command=self.check_updates)
        self.check_button.grid(row=0, column=1)
        self.update_result = CTkLabel(tab, text="", font=theme.font(12), text_color=theme.MUTED, anchor="w",
                                      wraplength=WIDTH - 60, justify="left", height=18)
        self.add(tab, self.update_result, pady=(4, 0))

    # ---------------------------------------------------------------- mise en page
    def add(self, tab, widget, pady=0):
        widget.grid(row=self.rows[tab], column=0, sticky="ew", padx=12, pady=pady)
        self.rows[tab] += 1

    def section(self, tab, text_key, first=False):
        self.add(tab, CTkLabel(tab, text=t(text_key), font=theme.font(13, bold=True), text_color=theme.TEXT,
                               anchor="w"), pady=(4 if first else 16, 4))

    def segmented(self, tab, text_key, labels, current, command, first=False):
        self.section(tab, text_key, first=first)
        control = CTkSegmentedButton(tab, values=list(labels), font=theme.font(12),
                                     command=lambda label: command(labels[label]))
        control.set(next((label for label, value in labels.items() if value == current), list(labels)[0]))
        self.add(tab, control)
        return control

    def switch(self, tab, text_key, setting):
        control = CTkSwitch(tab, text=t(text_key), font=theme.font(13), text_color=theme.TEXT)
        control.configure(command=lambda: self.settings.set(setting, bool(control.get())))
        if self.settings.get(setting):
            control.select()
        self.add(tab, control, pady=4)

    def center(self):
        root = self.gui.root
        x = root.winfo_rootx() + max(0, (root.winfo_width() - self.winfo_width()) // 2)
        y = root.winfo_rooty() + max(0, (root.winfo_height() - self.winfo_height()) // 3)
        self.geometry(f"+{x}+{y}")

    # ----------------------------------------------------------- onglet Général
    def update_folder(self):
        self.folder_label.configure(
            text=theme.fit_text(self.settings.download_dir, theme.font(12), WIDTH - 170))

    def choose_folder(self):
        folder = filedialog.askdirectory(title=t("set.choose_folder"),
                                         initialdir=self.settings.download_dir, parent=self)
        if folder:
            self.settings.set("download_dir", folder)
            self.update_folder()
            self.gui.update_dest_label()

    def on_appearance(self, value):
        self.settings.set("appearance", value)
        set_appearance_mode(value)
        # Sous Windows, customtkinter cache un instant les fenêtres pour recolorer leur
        # barre de titre, et celle-ci ne réapparaît pas toujours : on la réaffiche.
        self.after(300, self.show)

    def show(self):
        if self.winfo_exists():
            self.deiconify()
            self.lift()
            self.focus()

    def on_language(self, value):
        self.settings.set("language", value)
        self.language_note.configure(text=t("set.language.note"))

    def on_concurrent(self, value):
        self.settings.set("max_concurrent", value)
        self.gui.controller.queue.reschedule()

    # --------------------------------------------------------- onglet Connexion
    def show_anon_mode(self, mode):
        if mode == PROXY:
            self.tor_hint.grid_remove()
            self.bridge_box.grid_remove()
            self.proxy_box.grid()
        else:
            self.proxy_box.grid_remove()
            self.tor_hint.grid()
            self.bridge_box.grid()

    def show_bridge(self, choice):
        self.bridge_hint.configure(text=t(f"set.bridge.hint.{choice}"))
        if choice == bridges.CUSTOM:
            self.bridge_custom.grid()
            self.check_bridges()
        else:
            self.bridge_custom.grid_remove()

    def on_bridge(self, choice):
        self.save_bridges(notify=False)
        if choice == self.settings.get("tor_bridges"):
            return
        self.settings.set("tor_bridges", choice)
        self.show_bridge(choice)
        self.bridges_changed()

    def save_bridges(self, notify=True):
        """Enregistre les ponts collés ; si Tor les utilisait, il faut le reconnecter."""
        if not self.winfo_exists():
            return
        text = self.bridge_text.get("1.0", "end").strip()
        if text == (self.settings.get("tor_custom_bridges") or ""):
            return
        self.settings.set("tor_custom_bridges", text)
        self.check_bridges()
        if notify and self.settings.get("tor_bridges") == bridges.CUSTOM:
            self.bridges_changed()

    def check_bridges(self):
        """Dit combien de ponts collés sont reconnus, ou quelle ligne pose problème."""
        try:
            count = len(bridges.parse_lines(self.settings.get("tor_custom_bridges")))
            self.bridge_result.configure(text=t("set.bridge.count", n=count) if count else "",
                                         text_color=theme.SUCCESS)
        except bridges.BridgeError as e:
            self.bridge_result.configure(text=str(e), text_color=theme.ERROR)

    def bridges_changed(self):
        # un Tor déjà connecté garde ses anciens ponts : on le coupe pour qu'il reparte avec les nouveaux
        if self.gui.controller.network.active == TOR:
            self.gui.controller.anon_settings_changed()

    def on_strict(self):
        on = bool(self.strict_switch.get())
        # à l'activation, on fait confirmer : sans Tor ni proxy, plus de mises à jour
        if on and not messagebox.askyesno(t("set.strict"), t("set.strict.confirm"), parent=self):
            self.strict_switch.deselect()
            return
        self.settings.set("strict_anon", on)
        self.gui.controller.strict_changed()

    def on_anon_mode(self, mode):
        if mode == self.settings.get("anon_mode"):
            return
        self.save_proxy(notify=False)
        self.settings.set("anon_mode", mode)
        self.show_anon_mode(mode)
        self.gui.controller.anon_settings_changed()

    def save_proxy(self, notify=True):
        """Enregistre l'adresse saisie ; si ce proxy était connecté, la connexion est coupée."""
        if not self.winfo_exists():
            return
        text = self.proxy_entry.get().strip()
        if text == self.settings.get("custom_proxy"):
            return
        self.settings.set("custom_proxy", text)
        if notify and self.settings.get("anon_mode") == PROXY and self.gui.controller.network.active == PROXY:
            self.gui.controller.anon_settings_changed()

    def test_proxy(self):
        self.save_proxy()
        self.test_button.configure(state="disabled")
        self.proxy_result.configure(text=t("set.proxy.testing"), text_color=theme.MUTED)
        self.gui.controller.test_proxy(self.proxy_entry.get(), self.show_proxy_result)

    def show_proxy_result(self, message, ok):
        if self.winfo_exists():
            self.test_button.configure(state="normal")
            self.proxy_result.configure(text=message, text_color=theme.SUCCESS if ok else theme.ERROR)

    def close(self):
        self.save_proxy()    # adresse tapée sans avoir quitté le champ
        self.save_bridges()  # idem pour les ponts collés
        self.destroy()

    # ---------------------------------------------------------- onglet À propos
    def check_updates(self):
        self.check_button.configure(state="disabled")
        self.update_result.configure(text=t("upd.checking"), text_color=theme.MUTED)
        self.gui.controller.check_updates(manual=True, report=self.show_update_result)

    def show_update_result(self, message, ok=True):
        if self.winfo_exists():
            self.check_button.configure(state="normal")
            self.update_result.configure(text=message, text_color=theme.MUTED if ok else theme.ERROR)
