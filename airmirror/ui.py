"""Colours, the Windows theme, and the title bar and icon for the AirMirror window."""

from __future__ import annotations

import ctypes
import tkinter as tk
import winreg

DARK = {
    "bg": "#1c1c1f",
    "card": "#2a2a2e",
    "card_hover": "#34343a",
    "line": "#3a3a40",
    "text": "#f2f2f2",
    "muted": "#9a9aa2",
    "accent": "#a0d6b5",
    "accent_hover": "#b9e4c9",
    "green": "#3ddc84",
    "red": "#ff6b6b",
    "on_accent": "#101014",
}
LIGHT = {
    "bg": "#f5f5f3",
    "card": "#ffffff",
    "card_hover": "#f9f9f9",
    "line": "#e0e0e0",
    "text": "#1a1a1a",
    "muted": "#6b6b6b",
    "accent": "#226044",
    "accent_hover": "#2d7455",
    "green": "#0f7b0f",
    "red": "#c42b1c",
    "on_accent": "#ffffff",
}

_PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
_DWMWA_USE_IMMERSIVE_DARK_MODE = 20


def windows_uses_dark() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


_WM_SETICON, _ICON_SMALL, _ICON_BIG = 0x80, 0, 1
_IMAGE_ICON, _LR_LOADFROMFILE = 1, 0x10


def match_title_bar(win: tk.Misc, dark: bool) -> None:
    win.update_idletasks()
    value = ctypes.c_int(int(dark))
    ctypes.windll.dwmapi.DwmSetWindowAttribute(
        int(win.wm_frame(), 16),
        _DWMWA_USE_IMMERSIVE_DARK_MODE,
        ctypes.byref(value),
        ctypes.sizeof(value),
    )


def set_window_icon(win: tk.Misc, path: str) -> None:
    """Give the window icons at the exact sizes Windows draws them.

    Tk only sets 32 px and 16 px icons (scaled by DPI), and the taskbar draws at 24 px, so it
    shrinks the big one and blurs it.
    """
    win.update_idletasks()
    hwnd = int(win.wm_frame(), 16)
    dpi = ctypes.windll.user32.GetDpiForWindow(hwnd)
    load = ctypes.windll.user32.LoadImageW
    load.restype = ctypes.c_void_p
    send = ctypes.windll.user32.SendMessageW
    send.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p]
    for kind, size in ((_ICON_SMALL, 16), (_ICON_BIG, 24)):
        side = round(size * dpi / 96)
        icon = load(None, path, _IMAGE_ICON, side, side, _LR_LOADFROMFILE)
        if icon:
            send(hwnd, _WM_SETICON, kind, icon)
