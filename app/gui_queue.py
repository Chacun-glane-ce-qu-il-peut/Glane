# Panneau de la liste des téléchargements (affiché / caché par le bouton "Téléchargements")
import time

from customtkinter import CTkButton, CTkFrame, CTkLabel, CTkProgressBar, CTkScrollableFrame
from customtkinter.windows.widgets.scaling import ScalingTracker

from app import icons, theme
from app.i18n import t
from app.queue_manager import ACTIVE, DONE, ERROR, PAUSED, QUEUED

THUMB_SIZE = (88, 50)
# Une grosse playlist demande plusieurs secondes de travail (une ligne : 20 ms) : il est fait par
# tranches, entre lesquelles l'interface répond.
SLICE_SECONDS = 0.04
SLICE_PAUSE = 10  # ms


class QueuePanel(CTkFrame):
    def __init__(self, master, gui):
        super().__init__(master, fg_color=theme.PANEL, corner_radius=0)
        self.gui = gui
        self.rows = {}            # id de l'élément -> QueueRow
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        head = CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(20, 6))
        head.grid_columnconfigure(1, weight=1)
        CTkLabel(head, text=t("queue.title"), font=theme.font(18, bold=True), text_color=theme.TEXT,
                 anchor="w").grid(row=0, column=0, sticky="w")
        self.summary = CTkLabel(head, text="", font=theme.font(12), text_color=theme.MUTED, anchor="e")
        self.summary.grid(row=0, column=1, sticky="e")

        actions = CTkFrame(self, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", padx=18, pady=(4, 8))
        self.pause_all = self.action_button(actions, "queue.pause_all", "pause", self.on_pause_all)
        self.resume_all = self.action_button(actions, "queue.resume_all", "play", self.on_resume_all)
        self.clear = self.action_button(actions, "queue.clear", "trash", self.on_clear)

        self.list = CTkScrollableFrame(self, fg_color="transparent", corner_radius=0)
        self.list.grid(row=2, column=0, sticky="nsew", padx=(8, 2), pady=(0, 8))
        self.empty = CTkLabel(self.list, text=t("queue.empty"), font=theme.font(13), text_color=theme.MUTED,
                              justify="center")
        self.bind("<Configure>", self.on_resize)
        self._resize_job = None
        self._refresh_job = None  # suite d'un rafraîchissement trop long pour être fait d'un coup

    def action_button(self, master, text_key, icon_name, command):
        button = CTkButton(master, text=t(text_key), image=icons.icon(icon_name, 14), compound="left",
                           height=30, corner_radius=15, fg_color="transparent", hover_color=theme.HOVER,
                           border_width=1, border_color=theme.CARD_BORDER, text_color=theme.TEXT,
                           font=theme.font(12), width=40, command=command)
        button.pack(side="left", padx=(0, 6))
        return button

    # --------------------------------------------------------------- actions
    @property
    def queue(self):
        return self.gui.controller.queue

    def on_pause_all(self):
        self.queue.pause_all()

    def on_resume_all(self):
        self.queue.resume_all()

    def on_clear(self):
        self.queue.clear_done()

    # ---------------------------------------------------------- rafraîchissement
    def refresh(self):
        """Synchronise les lignes affichées avec la file (appelé ~4 fois par seconde)."""
        if self._refresh_job:
            self.after_cancel(self._refresh_job)
            self._refresh_job = None
        items = self.queue.snapshot()
        self.update_summary(items)
        deadline = time.perf_counter() + SLICE_SECONDS
        for _ in self.pending_work(items):
            if time.perf_counter() > deadline:
                self._refresh_job = self.after(SLICE_PAUSE, self.continue_refresh)
                break

    def continue_refresh(self):
        self._refresh_job = None
        if self.gui.queue_visible:
            self.refresh()

    def pending_work(self, items):
        """Remet les lignes à jour, une à la fois (générateur : on peut s'arrêter entre deux)."""
        shown = bool(self.empty.winfo_manager())
        if items and shown:
            self.empty.pack_forget()
        elif not items and not shown:
            self.empty.pack(pady=80)
        ids = {item.id for item in items}
        for item_id in [item_id for item_id in self.rows if item_id not in ids]:
            self.rows.pop(item_id).destroy()
            yield
        stale = [row for row in self.rows.values() if row.rev != row.item.rev]
        for row in sorted(stale, key=lambda row: not self.is_on_screen(row)):  # d'abord ce que l'on voit
            row.refresh()
            yield
        for item in items:  # la file ne fait que s'allonger par la fin : les lignes sont créées dans l'ordre
            if item.id not in self.rows:
                row = self.rows[item.id] = QueueRow(self.list, item, self)
                row.pack(fill="x", padx=(6, 8), pady=4)
                yield

    def is_on_screen(self, row):
        top = row.winfo_rooty() - self.winfo_rooty()
        return -row.winfo_height() < top < self.winfo_height()

    def update_summary(self, items):
        counts = {}
        for item in items:
            counts[item.state] = counts.get(item.state, 0) + 1
        parts = [t(f"queue.summary.{key}", n=counts[state])
                 for key, state in (("active", ACTIVE), ("queued", QUEUED), ("paused", PAUSED),
                                    ("error", ERROR), ("done", DONE)) if counts.get(state)]
        theme.update(self.summary, text="  ·  ".join(parts[:3]))
        running = counts.get(ACTIVE, 0) + counts.get(QUEUED, 0)
        theme.update(self.pause_all, state="normal" if running else "disabled")
        theme.update(self.resume_all, state="normal" if counts.get(PAUSED) or counts.get(ERROR) else "disabled")
        theme.update(self.clear, state="normal" if counts.get(DONE) else "disabled")

    def request_missing_thumbnails(self):
        """
        Tor ou le proxy vient d'être connecté : redemande les miniatures des éléments prévus par
        lui, refusées tant qu'il ne l'était pas (au démarrage, par exemple).
        """
        for row in self.rows.values():
            if row.thumbnail_url and not row.has_thumbnail:
                row.request_thumbnail()

    def on_resize(self, _event):
        """Le panneau a changé de largeur : les textes tronqués sont recalculés."""
        if self._resize_job:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(150, self.refit_rows)

    def refit_rows(self):
        self._resize_job = None
        for row in self.rows.values():
            row.rev = -1  # à refaire au prochain rafraîchissement

    def text_width(self):
        """Largeur disponible (en pixels non mis à l'échelle) pour le texte d'une ligne."""
        scaling = ScalingTracker.get_widget_scaling(self)
        width = self.winfo_width() / scaling
        return max(120, width - THUMB_SIZE[0] - 152)

    # ------------------------------------------------------------ description
    def describe(self, item, detailed=False):
        """
        Texte d'état d'un élément. Version courte pour les lignes de la liste
        ('45 % · 2,1 Mo/s · reste 0:15'), version détaillée pour le bas de la fenêtre
        ('Téléchargement 45 % · 12 / 45 Mo · 2,1 Mo/s · reste 0:15').
        """
        formatter = self.gui.formatter
        percent = f"{round((item.progress or 0) * 100)} %"
        if item.state == QUEUED:
            return t("state.queued")
        if item.state == PAUSED:
            if item.interrupted:
                return t("state.interrupted", v=percent)
            return t("state.paused_at", v=percent) if item.progress else t("state.paused")
        if item.state == DONE:
            return t("state.done_size", v=formatter.formate_size(item.total)) if item.total else t("state.done")
        if item.state == ERROR:
            return t("state.error", v=item.error)
        # --- en cours ---
        if item.request == "pause":
            return t("state.pausing")
        if item.request == "remove":
            return t("state.removing")
        if item.live and item.phase == "download":
            if item.request == "finish":
                return t("state.finishing")
            return f"{t('phase.recording')}  ·  {formatter.formate_size(item.downloaded or 0)}"
        if item.phase == "download":
            if detailed:
                parts = [f"{t('phase.download')} {percent}" if item.progress is not None else t("phase.download")]
                if item.total:
                    parts.append(f"{formatter.formate_size(item.downloaded)} / {formatter.formate_size(item.total)}")
            else:
                parts = [percent] if item.progress is not None else []
            if item.downloaded and (item.progress is None or not item.total):
                parts.append(formatter.formate_size(item.downloaded))
            if item.file_count > 1 and item.progress is None:
                parts.append(t("phase.part", i=item.file_index, n=item.file_count))
            if item.speed:
                parts.append(formatter.formate_speed(item.speed))
            if item.eta is not None:
                parts.append(t("phase.eta", v=formatter.formate_duration(item.eta)))
            return "  ·  ".join(parts)
        if item.phase == "process":
            text = t(f"step.{item.step}") if item.step else t("step.finish")
            if item.progress is not None:
                text = f"{text.rstrip('…')} {percent}"
                if item.eta is not None:
                    text += "  ·  " + t("phase.eta", v=formatter.formate_duration(item.eta))
            return text
        if item.phase == "wait":
            return t("phase.wait", v=formatter.formate_duration(item.eta or 0))
        return t("phase.extract")


class QueueRow(CTkFrame):
    """Une ligne de la liste : miniature, titre, état, barre de progression et boutons."""

    def __init__(self, master, item, panel):
        super().__init__(master, fg_color=theme.CARD, corner_radius=12, border_width=1,
                         border_color=theme.CARD_BORDER)
        self.item = item
        self.panel = panel
        self.rev = -1
        self.thumbnail_url = None  # dernière miniature demandée
        self.has_thumbnail = False
        self.action_kind = None
        self.fitted_title = None   # (titre, largeur) déjà affichés : couper un texte est ce qui coûte le plus
        self.grid_columnconfigure(1, weight=1)

        self.thumb = CTkLabel(self, text="", image=icons.placeholder(THUMB_SIZE), width=THUMB_SIZE[0],
                              height=THUMB_SIZE[1])
        self.thumb.grid(row=0, column=0, rowspan=3, padx=(10, 12), pady=10, sticky="n")

        self.title = CTkLabel(self, text="", font=theme.font(13, bold=True), text_color=theme.TEXT,
                              anchor="w", height=20)
        self.title.grid(row=0, column=1, sticky="ew", pady=(10, 0))
        self.status = CTkLabel(self, text="", font=theme.font(12), text_color=theme.MUTED, anchor="w",
                               justify="left", height=18)
        self.status.grid(row=1, column=1, sticky="ew")
        self.bar = CTkProgressBar(self, height=6, fg_color=theme.TRACK)
        self.bar.set(0)
        self.bar.grid(row=2, column=1, sticky="ew", pady=(6, 12))

        buttons = CTkFrame(self, fg_color="transparent")
        buttons.grid(row=0, column=2, rowspan=3, padx=(6, 6))
        self.action = self.icon_button(buttons, self.on_action)
        self.action.pack(side="left")
        self.remove = self.icon_button(buttons, self.on_remove)
        self.remove.configure(image=icons.icon("close", 16))
        self.remove.pack(side="left")
        self.refresh()

    def icon_button(self, master, command):
        return CTkButton(master, text="", width=32, height=32, corner_radius=8, fg_color="transparent",
                         hover_color=theme.HOVER, command=command)

    # --------------------------------------------------------------- actions
    def on_action(self):
        queue = self.panel.queue
        if self.item.state in (ACTIVE, QUEUED):
            queue.pause(self.item.id)
        elif self.item.state in (PAUSED, ERROR):
            queue.resume(self.item.id)
        elif self.item.state == DONE:
            self.panel.gui.controller.open_folder(self.item)
        self.refresh()

    def on_remove(self):
        self.panel.queue.remove(self.item.id)
        self.refresh()

    # ---------------------------------------------------------- rafraîchissement
    def refresh(self):
        item = self.item
        self.rev = item.rev
        width = self.panel.text_width()
        if (item.title, width) != self.fitted_title:
            self.fitted_title = (item.title, width)
            self.title.configure(text=theme.fit_text(item.title, theme.font(13, bold=True), width))

        label = item.spec.get("label", "")
        if item.spec.get("instead_of") and item.state != ACTIVE:  # en cours : la progression d'abord
            label = t("q.instead", v=label, w=item.spec["instead_of"])
        status = f"{label}  ·  {self.panel.describe(item)}"
        if item.state == ERROR:
            # une erreur s'affiche en entier, sur plusieurs lignes si besoin
            theme.update(self.status, text=theme.fit_text(status, theme.font(12), width * 4), wraplength=width,
                         text_color=theme.ERROR)
        else:
            theme.update(self.status, text=theme.fit_text(status, theme.font(12), width), wraplength=0,
                         text_color=theme.SUCCESS if item.state == DONE else theme.MUTED)

        color = {ACTIVE: theme.ACCENT, DONE: theme.SUCCESS, ERROR: theme.ERROR}.get(item.state, theme.DISABLED)
        progress = item.progress if item.state == ACTIVE else (item.progress or 0.0)
        self.panel.gui.set_bar(self.bar, 1.0 if item.state == DONE else progress, color)

        kind = {ACTIVE: "pause", QUEUED: "pause", PAUSED: "play", ERROR: "retry", DONE: "folder"}[item.state]
        busy = bool(item.request)
        if item.state == ACTIVE and item.live:
            # un direct ne se reprend pas : on arrête l'enregistrement, et le fichier est gardé
            kind = "stop"
            busy = busy or item.phase == "process"
        if kind != self.action_kind:
            self.action_kind = kind
            self.action.configure(image=icons.icon(kind, 16))
        theme.update(self.action, state="disabled" if busy else "normal")
        theme.update(self.remove, state="disabled" if item.request in ("pause", "remove") else "normal")

        if item.thumbnail and item.thumbnail != self.thumbnail_url:
            self.request_thumbnail()

    def request_thumbnail(self):
        self.thumbnail_url = self.item.thumbnail
        self.panel.gui.controller.request_thumbnail(self.thumbnail_url, self.item.via, THUMB_SIZE,
                                                    self.set_thumbnail)

    def set_thumbnail(self, image):
        if image is not None and self.winfo_exists():
            self._thumbnail = icons.thumbnail(image, THUMB_SIZE)
            self.thumb.configure(image=self._thumbnail)
            self.has_thumbnail = True
