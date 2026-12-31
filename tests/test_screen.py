# Tests de app/screen.py : les fenêtres doivent tenir à l'écran, même petit ou agrandi à 150 %
import pytest

pytest.importorskip("tkinter")

from customtkinter.windows.widgets.scaling import ScalingTracker  # noqa: E402

from app import screen  # noqa: E402
from app.gui import HEIGHT, MIN_HEIGHT  # noqa: E402


class Window:
    def __init__(self, width, height):
        self.size = width, height

    def winfo_screenwidth(self):
        return self.size[0]

    def winfo_screenheight(self):
        return self.size[1]

    def maxsize(self, width, height):
        self.free = True


@pytest.fixture
def display(monkeypatch):
    """Écran simulé : taille en pixels réels et agrandissement choisi dans Windows, barre des tâches en bas."""
    def set_up(width, height, scaling):
        monkeypatch.setattr(screen, "work_area", lambda window: (0, 0, width, height - round(48 * scaling)))
        monkeypatch.setattr(ScalingTracker, "get_window_dpi_scaling", classmethod(lambda cls, window: scaling))
        monkeypatch.setattr(ScalingTracker, "get_window_scaling",
                            classmethod(lambda cls, window: scaling * cls.window_scaling))
        monkeypatch.setattr(ScalingTracker, "widget_scaling", 1)
        monkeypatch.setattr(ScalingTracker, "window_scaling", 1)
        return Window(width, height)
    return set_up


@pytest.mark.parametrize("width, height, scaling, smaller", [
    (1920, 1080, 1.0, False), (1920, 1080, 1.25, False), (1920, 1080, 1.5, False), (2560, 1440, 1.5, False),
    (3840, 2160, 3.0, False), (1366, 768, 1.0, False), (1280, 720, 1.0, False),
    (1920, 1080, 1.75, True), (1366, 768, 1.25, True), (1280, 720, 1.5, True),
])
def test_window_fits_on_the_screen(display, width, height, scaling, smaller):
    window = display(width, height, scaling)
    wanted = screen.fit_height(window, HEIGHT, MIN_HEIGHT)
    assert MIN_HEIGHT <= wanted <= HEIGHT                        # le bas de la fenêtre n'est jamais coupé
    assert (ScalingTracker.widget_scaling < 1) == smaller        # l'interface n'est réduite que s'il le faut
    assert ScalingTracker.window_scaling == ScalingTracker.widget_scaling
    size = round(720 * scaling * ScalingTracker.window_scaling), round(wanted * scaling * ScalingTracker.window_scaling)
    x, y = screen.centered(window, *size)
    assert x >= 0 and x + size[0] <= width
    assert y >= 0 and y + size[1] + 40 * scaling <= height - round(48 * scaling) + 1


def test_window_is_moved_only_if_it_sticks_out(display):
    window = display(1920, 1080, 1.0)
    assert screen.inside(window, 100, 100, 1220, 670) == (100, 100)
    assert screen.inside(window, 900, 100, 1220, 670) == (700, 100)          # dépassait à droite
    assert screen.inside(window, 100, 600, 1220, 670) == (100, 322)          # dépassait en bas
    assert screen.inside(window, 100, 100, 2500, 2000) == (0, 0)             # trop grande : au moins le haut
    assert screen.inside(window, 2500, 100, 1220, 670) == (2500, 100)        # deuxième écran : on n'y touche pas
    assert screen.inside(window, -1500, 100, 1220, 670) == (-1500, 100)


def test_taskbar_on_the_left_or_on_top(display, monkeypatch):
    window = display(1920, 1080, 1.0)
    monkeypatch.setattr(screen, "work_area", lambda window: (60, 50, 1920, 1080))
    assert screen.inside(window, 1000, 700, 1220, 670) == (700, 370)
    assert screen.inside(window, 60, 50, 1900, 1100) == (60, 50)
    x, y = screen.centered(window, 720, 670)
    assert x == 60 + (1860 - 720) // 2 and y == 50 + (990 - 670) // 2


def test_work_area_without_windows(monkeypatch):
    monkeypatch.setattr(screen.sys, "platform", "linux")
    assert screen.work_area(Window(1920, 1080)) == (0, 0, 1920, 1032)
