# Fenêtre des réglages
from customtkinter import (
    CTkButton,
    CTkFrame,
    CTkLabel,
    CTkSegmentedButton,
    CTkSwitch,
    CTkToplevel,
    filedialog,
    set_appearance_mode,
)

from app import paths, theme
from app.i18n import t

WIDTH = 520


class SettingsDialog(CTkToplevel):
    def __init__(self, gui):
        super().__init__(gui.root, fg_color=theme.BG)
        self.gui = gui
        self.settings = gui.settings
        self.title(t("set.title"))
        self.resizable(False, False)
        self.transient(gui.root)
        self.grid_columnconfigure(0, weight=1)
        self.row = 0

        # --- dossier de téléchargement ---
        self.section("set.folder")
        folder = CTkFrame(self, fg_color="transparent")
        self.add(folder)
        folder.grid_columnconfigure(0, weight=1)
        self.folder_label = CTkLabel(folder, text="", font=theme.font(12), text_color=theme.MUTED, anchor="w")
        self.folder_label.grid(row=0, column=0, sticky="w")
        CTkButton(folder, text=t("btn.browse"), width=90, height=28, corner_radius=14,
                  font=theme.font(12), command=self.choose_folder).grid(row=0, column=1)
        self.update_folder()

        # --- apparence / langue / téléchargements simultanés ---
        self.appearance_labels = {t(f"set.appearance.{key}"): key for key in ("system", "light", "dark")}
        self.segmented("set.appearance", self.appearance_labels, self.settings.get("appearance"),
                       self.on_appearance)
        self.language_labels = {t("set.language.auto"): "auto", "Français": "fr", "English": "en"}
        self.segmented("set.language", self.language_labels, self.settings.get("language"), self.on_language)
        self.language_note = CTkLabel(self, text="", font=theme.font(11), text_color=theme.MUTED, anchor="w",
                                      height=14)
        self.add(self.language_note, pady=(2, 0))
        self.concurrent_labels = {"1": 1, "2": 2, "3": 3}
        self.segmented("set.concurrent", self.concurrent_labels, self.settings.max_concurrent,
                       self.on_concurrent)

        # --- options ---
        self.spacer(8)
        self.switch("set.thumbnail", "embed_thumbnail")
        self.switch("set.metadata", "embed_metadata")
        self.switch("set.auto_update", "auto_update")

        # --- composants externes ---
        self.section("set.components")
        components = (("ffmpeg", paths.find_ffmpeg()),
                      ("JavaScript (Deno / Node)", ", ".join(paths.find_js_runtimes()) or None),
                      ("Tor", paths.find_tor()))
        for name, found in components:
            line = CTkFrame(self, fg_color="transparent")
            self.add(line, pady=1)
            line.grid_columnconfigure(1, weight=1)
            CTkLabel(line, text=name, font=theme.font(12), text_color=theme.TEXT, anchor="w",
                     width=170).grid(row=0, column=0, sticky="w")
            text = theme.fit_text(found, theme.font(12), WIDTH - 230) if found else t("set.missing")
            CTkLabel(line, text=text, font=theme.font(12), anchor="w",
                     text_color=theme.SUCCESS if found else theme.WARNING).grid(row=0, column=1, sticky="w")

        # --- mises à jour ---
        self.section("set.updates")
        updates = CTkFrame(self, fg_color="transparent")
        self.add(updates)
        updates.grid_columnconfigure(0, weight=1)
        CTkLabel(updates, text=gui.controller.versions_text(), font=theme.font(12), text_color=theme.MUTED,
                 anchor="w").grid(row=0, column=0, sticky="w")
        self.check_button = CTkButton(updates, text=t("set.check_now"), width=150, height=28, corner_radius=14,
                                      font=theme.font(12), command=self.check_updates)
        self.check_button.grid(row=0, column=1)
        self.update_result = CTkLabel(self, text="", font=theme.font(12), text_color=theme.MUTED, anchor="w",
                                      wraplength=WIDTH - 48, justify="left", height=18)
        self.add(self.update_result, pady=(4, 0))

        CTkButton(self, text=t("btn.close"), width=110, height=34, corner_radius=17,
                  command=self.destroy).grid(row=self.row, column=0, pady=(14, 18))

        self.update_idletasks()
        self.center()
        self.after(100, self.lift)

    # ---------------------------------------------------------------- mise en page
    def add(self, widget, pady=0):
        widget.grid(row=self.row, column=0, sticky="ew", padx=24, pady=pady)
        self.row += 1

    def spacer(self, height):
        self.add(CTkFrame(self, fg_color="transparent", height=height))

    def section(self, text_key):
        self.add(CTkLabel(self, text=t(text_key), font=theme.font(13, bold=True), text_color=theme.TEXT,
                          anchor="w"), pady=(16, 4))

    def segmented(self, text_key, labels, current, command):
        self.section(text_key)
        control = CTkSegmentedButton(self, values=list(labels), font=theme.font(12),
                                     command=lambda label: command(labels[label]))
        control.set(next((label for label, value in labels.items() if value == current), list(labels)[0]))
        self.add(control)
        return control

    def switch(self, text_key, setting):
        control = CTkSwitch(self, text=t(text_key), font=theme.font(13), text_color=theme.TEXT)
        control.configure(command=lambda: self.settings.set(setting, bool(control.get())))
        if self.settings.get(setting):
            control.select()
        self.add(control, pady=4)

    def center(self):
        root = self.gui.root
        x = root.winfo_rootx() + max(0, (root.winfo_width() - self.winfo_width()) // 2)
        y = root.winfo_rooty() + max(0, (root.winfo_height() - self.winfo_height()) // 3)
        self.geometry(f"+{x}+{y}")

    # --------------------------------------------------------------------- actions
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

    def check_updates(self):
        self.check_button.configure(state="disabled")
        self.update_result.configure(text=t("upd.checking"), text_color=theme.MUTED)
        self.gui.controller.check_updates(manual=True, report=self.show_update_result)

    def show_update_result(self, message, ok=True):
        if self.winfo_exists():
            self.check_button.configure(state="normal")
            self.update_result.configure(text=message, text_color=theme.MUTED if ok else theme.ERROR)
