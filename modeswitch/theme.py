"""Light / dark / follow-Windows theming for the Tk windows."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import winapi

PALETTES = {
    "dark": dict(bg="#202124", panel="#2a2b2f", field="#17181b", fg="#e8eaed", muted="#9aa0a6",
                 border="#3c3f44", accent="#5b9bff", select="#2f4f86", button="#33353a",
                 button_active="#3f4248", disabled="#6b6f76"),
    "light": dict(bg="#f3f3f3", panel="#fafafa", field="#ffffff", fg="#1b1b1b", muted="#5f6368",
                  border="#c4c4c4", accent="#2f6fe4", select="#cfe0ff", button="#e6e6e6",
                  button_active="#d8d8d8", disabled="#9a9a9a"),
}


def resolve(theme: str) -> str:
    if theme in ("dark", "light"):
        return theme
    return "dark" if winapi.system_dark_mode() else "light"


def apply(root: tk.Misc, theme: str) -> dict:
    """Style every ttk widget and recolour existing plain-Tk widgets. Returns the palette."""
    name = resolve(theme)
    p = PALETTES[name]
    p = dict(p, name=name)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=p["bg"], foreground=p["fg"], fieldbackground=p["field"],
                    bordercolor=p["border"], lightcolor=p["bg"], darkcolor=p["bg"],
                    troughcolor=p["panel"], focuscolor=p["accent"], selectbackground=p["select"],
                    selectforeground=p["fg"], insertcolor=p["fg"], arrowcolor=p["fg"])
    style.map(".", foreground=[("disabled", p["disabled"])])
    style.configure("TButton", background=p["button"], padding=(8, 3))
    style.map("TButton", background=[("pressed", p["select"]), ("active", p["button_active"])])
    for w in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(w, fieldbackground=p["field"], foreground=p["fg"], background=p["button"])
        style.map(w, fieldbackground=[("readonly", p["field"]), ("disabled", p["bg"])],
                  foreground=[("disabled", p["disabled"])])
    style.configure("TNotebook", background=p["bg"], bordercolor=p["border"])
    style.configure("TNotebook.Tab", background=p["panel"], padding=(12, 4))
    style.map("TNotebook.Tab", background=[("selected", p["bg"])],
              foreground=[("selected", p["accent"])])
    style.configure("Treeview", background=p["field"], fieldbackground=p["field"], foreground=p["fg"])
    style.map("Treeview", background=[("selected", p["select"])])
    style.configure("Treeview.Heading", background=p["button"], foreground=p["fg"])
    style.configure("TLabelframe", background=p["bg"], bordercolor=p["border"])
    style.configure("TLabelframe.Label", background=p["bg"], foreground=p["fg"])
    style.configure("TCheckbutton", indicatorbackground=p["field"], indicatorforeground=p["fg"])
    style.map("TCheckbutton", indicatorbackground=[("selected", p["accent"])],
              background=[("active", p["bg"])])
    style.configure("Muted.TLabel", foreground=p["muted"])
    style.configure("Warn.TLabel", foreground="#e5534b")
    for sb in ("TScrollbar", "Vertical.TScrollbar", "Horizontal.TScrollbar"):
        style.configure(sb, background=p["button"], troughcolor=p["panel"], bordercolor=p["border"],
                        arrowcolor=p["fg"], lightcolor=p["button"], darkcolor=p["button"])
    style.configure("TSpinbox", arrowcolor=p["fg"])

    root.option_add("*TCombobox*Listbox.background", p["field"])
    root.option_add("*TCombobox*Listbox.foreground", p["fg"])
    root.option_add("*TCombobox*Listbox.selectBackground", p["select"])
    root.option_add("*TCombobox*Listbox.selectForeground", p["fg"])
    root.option_add("*Menu.background", p["panel"])
    root.option_add("*Menu.foreground", p["fg"])
    root.option_add("*Menu.activeBackground", p["select"])
    root.option_add("*Menu.activeForeground", p["fg"])
    root._ms_palette = p  # noqa: SLF001 - read by style_window for windows opened later
    style_window(root)
    return p


def palette(widget: tk.Misc) -> dict:
    return getattr(widget.winfo_toplevel().nametowidget("."), "_ms_palette", PALETTES["light"])


def style_window(win: tk.Misc) -> None:
    """Recolour plain-Tk widgets inside `win` and give it a matching title bar."""
    p = palette(win)
    stack = [win]
    while stack:
        w = stack.pop()
        stack.extend(w.winfo_children())
        try:
            if isinstance(w, (tk.Tk, tk.Toplevel)):
                w.configure(bg=p["bg"])
                try:
                    winapi.set_dark_titlebar(int(w.wm_frame(), 16), p["name"] == "dark")
                except (tk.TclError, ValueError):
                    pass
            elif isinstance(w, (tk.Listbox, tk.Text)):
                w.configure(bg=p["field"], fg=p["fg"], selectbackground=p["select"],
                            selectforeground=p["fg"], highlightbackground=p["border"],
                            highlightcolor=p["accent"], relief="flat", highlightthickness=1)
                if isinstance(w, tk.Text):
                    w.configure(insertbackground=p["fg"])
        except tk.TclError:
            pass
