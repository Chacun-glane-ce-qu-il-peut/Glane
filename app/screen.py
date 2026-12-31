# Place des fenêtres : tout doit rester visible, même sur un petit écran ou agrandi à 150 % (réglage
# par défaut de beaucoup de portables), où le bas de Glane passait sous la barre des tâches.
#
# Deux unités : les pixels réels, et ceux de l'interface, que customtkinter multiplie par
# l'agrandissement choisi dans Windows.
import sys

from customtkinter import set_widget_scaling, set_window_scaling
from customtkinter.windows.widgets.scaling import ScalingTracker

TITLE_BAR = 40  # hauteur de la barre de titre et des bords de la fenêtre, à 100 %
TASKBAR = 48    # barre des tâches, quand le système ne donne pas la place qu'elle laisse
SPI_GETWORKAREA = 0x30


def work_area(window):
    """
    Partie de l'écran principal que la barre des tâches laisse libre : gauche, haut, droite, bas, en
    pixels réels. Sous Windows, winfo_screenheight() ne convient pas : Tk la lit avant que
    customtkinter annonce qu'il gère l'agrandissement, et elle peut être déjà divisée par lui.
    """
    if sys.platform == "win32":
        from ctypes import byref, windll, wintypes

        area = wintypes.RECT()
        if windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, byref(area), 0):
            return area.left, area.top, area.right, area.bottom
    return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight() - TASKBAR


def _content_height(window):
    """Hauteur disponible pour le contenu d'une fenêtre, sous sa barre de titre. En pixels réels."""
    _, top, _, bottom = work_area(window)
    return int(bottom - top - TITLE_BAR * ScalingTracker.get_window_dpi_scaling(window))


def fit_height(root, wanted, minimum):
    """
    Hauteur à donner à la fenêtre : `wanted`, ou moins si l'écran est petit. S'il n'y a même pas la
    place pour `minimum`, toute l'interface est réduite. En pixels de l'interface.
    """
    room = _content_height(root) / ScalingTracker.get_window_scaling(root)
    if room >= minimum:
        return int(min(wanted, room))
    set_widget_scaling(ScalingTracker.widget_scaling * room / minimum)
    set_window_scaling(ScalingTracker.window_scaling * room / minimum)
    root.maxsize(10_000, 10_000)  # sinon customtkinter bloque la taille pendant une seconde
    return minimum


def centered(window, width, height):
    """Position (x, y) au milieu de l'écran principal. En pixels réels."""
    left, top, right, _ = work_area(window)
    return left + max(0, right - left - width) // 2, top + max(0, _content_height(window) - height) // 2


def inside(window, x, y, width, height):
    """
    Position (x, y) corrigée pour que la fenêtre ne dépasse ni à droite ni en bas. En pixels réels.
    Sur un autre écran que le principal, dont on ne connaît pas la taille, rien ne change.
    """
    left, top, right, bottom = work_area(window)
    if not (left <= x < right and top <= y < bottom):
        return x, y
    return max(left, min(x, right - width)), max(top, min(y, top + _content_height(window) - height))
