# Couleurs et polices de l'interface : tuples (thème clair, thème sombre)
from customtkinter import CTkFont

BG = ("#eef0f3", "#17181b")            # fond de la fenêtre
CARD = ("#ffffff", "#222428")          # cartes (aperçu, lignes de la file)
CARD_BORDER = ("#dde1e7", "#2f3237")
PANEL = ("#e6e9ed", "#1c1d20")         # panneau des téléchargements
TEXT = ("#111827", "#f3f4f6")
MUTED = ("#6b7280", "#9ca3af")
HOVER = ("#e2e5ea", "#35383d")
TRACK = ("#e1e4e9", "#35383d")         # fond des barres de progression
ACCENT = ("#3B8ED0", "#1F6AA5")        # bleu du thème "blue" de customtkinter
ACCENT_HOVER = ("#36719F", "#144870")  # survol des boutons bleus (thème "blue" de customtkinter)
CANCEL = ("#6b7280", "#4b5563")        # bouton Annuler
CANCEL_HOVER = ("#4b5563", "#374151")
ACCENT_TEXT = ("#2472b3", "#62aee6")
SUCCESS = ("#2e9e5b", "#46c07a")
ERROR = ("#d14343", "#f07575")
WARNING = ("#b7791f", "#e3b341")
DISABLED = ("#c3c8cf", "#4a4d52")

_fonts = {}


def font(size=13, bold=False):
    """Polices partagées (créées après la fenêtre, une seule fois par style)."""
    key = (size, bold)
    if key not in _fonts:
        _fonts[key] = CTkFont(size=size, weight="bold" if bold else "normal")
    return _fonts[key]


def fit_text(text, text_font, max_width):
    """Tronque `text` avec « … » pour qu'il tienne dans max_width pixels."""
    text = " ".join(str(text).split())
    if max_width <= 0 or text_font.measure(text) <= max_width:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if text_font.measure(text[:middle].rstrip() + "…") <= max_width:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + "…"


def update(widget, **options):
    """
    widget.configure(**options) seulement si quelque chose a changé : l'interface
    est rafraîchie plusieurs fois par seconde, inutile de redessiner pour rien.
    """
    previous = getattr(widget, "_last_options", None)
    if previous is None:
        previous = widget._last_options = {}
    changed = {key: value for key, value in options.items() if previous.get(key, object()) != value}
    if changed:
        previous.update(changed)
        widget.configure(**changed)
