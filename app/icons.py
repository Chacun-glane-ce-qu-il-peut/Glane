# Icônes dessinées avec Pillow : pas de fichiers image à livrer, rendu identique
# sur Windows / macOS / Linux, et une variante par thème (clair / sombre).
from customtkinter import CTkImage
from PIL import Image, ImageDraw

GRID = 24   # les icônes sont décrites sur une grille de 24 x 24
SCALE = 8   # dessinées 8 fois plus grand puis réduites (anti-crénelage)

_cache = {}


class _Pen:
    def __init__(self, color):
        self.image = Image.new("RGBA", (GRID * SCALE, GRID * SCALE), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)
        self.color = color

    def _xy(self, points):
        return [(x * SCALE, y * SCALE) for x, y in points]

    def line(self, *points, width=2.2):
        """Ligne brisée à bouts ronds."""
        xy = self._xy(points)
        w = round(width * SCALE)
        self.draw.line(xy, fill=self.color, width=w, joint="curve")
        r = w / 2
        for x, y in (xy[0], xy[-1]):
            self.draw.ellipse((x - r, y - r, x + r, y + r), fill=self.color)

    def polygon(self, *points):
        self.draw.polygon(self._xy(points), fill=self.color)

    def rect(self, x0, y0, x1, y1, radius=1.0, outline=None):
        box = (x0 * SCALE, y0 * SCALE, x1 * SCALE, y1 * SCALE)
        if outline:
            self.draw.rounded_rectangle(box, radius * SCALE, outline=self.color, width=round(outline * SCALE))
        else:
            self.draw.rounded_rectangle(box, radius * SCALE, fill=self.color)

    def circle(self, cx, cy, r, outline=None):
        box = ((cx - r) * SCALE, (cy - r) * SCALE, (cx + r) * SCALE, (cy + r) * SCALE)
        if outline:
            self.draw.ellipse(box, outline=self.color, width=round(outline * SCALE))
        else:
            self.draw.ellipse(box, fill=self.color)

    def arc(self, cx, cy, r, start, end, width=2.2):
        box = ((cx - r) * SCALE, (cy - r) * SCALE, (cx + r) * SCALE, (cy + r) * SCALE)
        self.draw.arc(box, start, end, fill=self.color, width=round(width * SCALE))


def _play(p):
    p.polygon((8, 5), (19.5, 12), (8, 19))


def _pause(p):
    p.rect(6.5, 5, 10.5, 19)
    p.rect(13.5, 5, 17.5, 19)


def _stop(p):
    p.rect(6, 6, 18, 18, radius=1.5)


def _close(p):
    p.line((6.5, 6.5), (17.5, 17.5))
    p.line((17.5, 6.5), (6.5, 17.5))


def _folder(p):
    p.polygon((3, 6), (9.5, 6), (11.5, 8.5), (3, 8.5))
    p.rect(3, 7.5, 21, 19.5, radius=1.8)


def _retry(p):
    p.arc(12, 12, 7.5, 50, 330)
    p.polygon((14.5, 3.5), (20.5, 6.2), (15.2, 10.2))


def _trash(p):
    p.line((5, 7.5), (19, 7.5))
    p.line((9.5, 7), (9.5, 4.8), (14.5, 4.8), (14.5, 7), width=1.8)
    p.line((7, 10.5), (7.8, 19.5), (16.2, 19.5), (17, 10.5), width=2)
    p.line((10.3, 11.5), (10.6, 16.5), width=1.6)
    p.line((13.7, 11.5), (13.4, 16.5), width=1.6)


def _settings(p):
    for y, knob in ((6.5, 15.5), (12, 8.5), (17.5, 13.5)):
        p.line((4, y), (20, y), width=1.8)
        p.circle(knob, y, 2.6)


def _download(p):
    p.line((12, 4), (12, 15))
    p.line((7, 10.5), (12, 15.5), (17, 10.5))
    p.line((5, 20), (19, 20))


def _list(p):
    for y in (6.5, 12, 17.5):
        p.circle(5, y, 1.5)
        p.line((9.5, y), (20, y), width=2)


def _check(p):
    p.line((5, 12.5), (10, 17.5), (19, 7))


def _warning(p):
    p.line((12, 4), (21, 19.5), (3, 19.5), (12, 4), width=2)
    p.line((12, 9.5), (12, 14), width=2)
    p.circle(12, 17, 1.2)


def _search(p):
    p.circle(10.5, 10.5, 6.3, outline=2.2)
    p.line((15.3, 15.3), (20, 20))


def _clock(p):
    p.circle(12, 12, 8.5, outline=2)
    p.line((12, 7.5), (12, 12), (15, 14), width=2)


_SHAPES = {
    "play": _play, "pause": _pause, "stop": _stop, "close": _close, "folder": _folder, "retry": _retry,
    "trash": _trash, "settings": _settings, "download": _download, "list": _list,
    "check": _check, "warning": _warning, "search": _search, "clock": _clock,
}


def _render(name, color):
    pen = _Pen(color)
    _SHAPES[name](pen)
    return pen.image


def icon(name, size=18, light="#4b5563", dark="#d1d5db"):
    """CTkImage d'une icône, avec une couleur pour le thème clair et une pour le sombre."""
    key = (name, size, light, dark)
    if key not in _cache:
        _cache[key] = CTkImage(light_image=_render(name, light), dark_image=_render(name, dark),
                               size=(size, size))
    return _cache[key]


def app_icon(size=256):
    """Icône de l'appli : carré arrondi bleu avec une flèche de téléchargement."""
    big = size * 4
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, big - 1, big - 1), radius=big * 0.23, fill="#2f7fd1")
    arrow = _render("download", "#ffffff").resize((round(big * 0.66), round(big * 0.66)), Image.LANCZOS)
    offset = (big - arrow.width) // 2
    image.alpha_composite(arrow, (offset, offset))
    return image.resize((size, size), Image.LANCZOS)


def rounded(image, radius):
    """Renvoie l'image avec des coins arrondis (transparents)."""
    image = image.convert("RGBA")
    scale = 4
    mask = Image.new("L", (image.width * scale, image.height * scale), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), radius * scale, fill=255)
    image.putalpha(mask.resize(image.size, Image.LANCZOS))
    return image


def placeholder(size, light="#d9dde3", dark="#33363b", radius=8):
    """Rectangle arrondi uni affiché en attendant une miniature."""
    key = ("placeholder", size, light, dark, radius)
    if key not in _cache:
        make = lambda color: rounded(Image.new("RGB", (size[0] * 2, size[1] * 2), color), radius * 2)
        _cache[key] = CTkImage(light_image=make(light), dark_image=make(dark), size=size)
    return _cache[key]


def thumbnail(image, size, radius=8):
    """CTkImage d'une miniature PIL (déjà rognée au bon ratio), coins arrondis."""
    scaled = image.resize((size[0] * 2, size[1] * 2), Image.LANCZOS)
    picture = rounded(scaled, radius * 2)
    return CTkImage(light_image=picture, dark_image=picture, size=size)
