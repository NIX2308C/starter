"""Look & feel for the editor: palettes, fonts and a few custom-drawn widgets."""
from __future__ import annotations

import sys
import tkinter as tk

import customtkinter as ctk

from . import winapi
from .palettes import PALETTES, palette, resolve  # noqa: F401 - re-exported


FAMILY = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"


def font(size: int = 13, weight: str = "normal") -> ctk.CTkFont:
    return ctk.CTkFont(family=FAMILY, size=size, weight=weight)


def round_rect(canvas: tk.Canvas, x1, y1, x2, y2, r, **kw):
    """A rounded rectangle on a plain Tk canvas."""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


def dark_titlebar(win: tk.Misc, pal: dict) -> None:
    try:
        winapi.set_dark_titlebar(int(win.wm_frame(), 16), pal["name"] == "dark")
    except (tk.TclError, ValueError):
        pass


def style_listbox(lb: tk.Listbox, pal: dict) -> None:
    lb.configure(bg=pal["input"], fg=pal["text"], selectbackground=pal["accent"],
                 selectforeground=pal["accent_text"], highlightthickness=0, relief="flat",
                 borderwidth=0, activestyle="none", font=(FAMILY, 11))


# ============================================================================ widgets
class Tooltip:
    """Small dark bubble to the right of a widget (like a server-name tooltip)."""

    def __init__(self, widget: tk.Misc, text_fn, pal: dict):
        self.widget, self.text_fn, self.pal, self.tip = widget, text_fn, pal, None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")

    def show(self, _e=None):
        self.hide()
        text = self.text_fn()
        if not text:
            return
        w = self.widget
        tip = tk.Toplevel(w)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        tip.configure(bg=self.pal["banner_bar"])
        tk.Label(tip, text=text, bg=self.pal["banner_bar"], fg="#f2f3f5", padx=10, pady=6,
                 font=(FAMILY, 11, "bold")).pack()
        tip.update_idletasks()
        x = w.winfo_rootx() + w.winfo_width() + 6
        y = w.winfo_rooty() + (w.winfo_height() - tip.winfo_reqheight()) // 2
        tip.geometry(f"+{x}+{y}")
        self.tip = tip

    def hide(self, _e=None):
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None


class RailIcon(tk.Canvas):
    """Round mode icon for the left rail: circle that morphs into a rounded square when
    selected or hovered, with a white pill on the left edge."""

    SIZE = 48

    def __init__(self, master, pal: dict, scale: float, text: str, color: str, command,
                 tooltip: str = "", kind: str = "mode"):
        self.s = scale
        w, h = int(72 * scale), int(56 * scale)
        super().__init__(master, width=w, height=h, bg=pal["rail"], highlightthickness=0, bd=0)
        self.pal, self.text, self.color, self.command, self.kind = pal, text, color, command, kind
        self.selected = False
        self.hovering = False
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))
        self.bind("<Button-1>", lambda e: command())
        if tooltip:
            self.tooltip = Tooltip(self, lambda: tooltip, pal)
        self.draw()

    def _hover(self, on: bool):
        self.hovering = on
        self.draw()

    def set_selected(self, on: bool):
        self.selected = on
        self.draw()

    def draw(self):
        s, p = self.s, self.pal
        self.delete("all")
        size = self.SIZE * s
        cx, cy = 36 * s, 28 * s
        x1, y1, x2, y2 = cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2
        active = self.selected or self.hovering
        if self.kind == "mode":
            fill, fg = self.color, "#ffffff"
        elif self.kind == "add":
            fill = p["green"] if active else p["card"]
            fg = "#ffffff" if active else p["green"]
        else:  # settings
            fill = p["accent"] if active else p["card"]
            fg = "#ffffff" if active else p["muted"]
        if active:  # rounded square
            round_rect(self, x1, y1, x2, y2, 15 * s, fill=fill, outline="")
        else:  # circle
            self.create_oval(x1, y1, x2, y2, fill=fill, outline="")
        fsize = int(16 if len(self.text) <= 2 else 12)
        self.create_text(cx, cy, text=self.text, fill=fg, font=(FAMILY, fsize, "bold"))
        # left pill: tall when selected, short on hover
        if self.kind == "mode" and (self.selected or self.hovering):
            ph = (40 if self.selected else 20) * s
            round_rect(self, -4 * s, cy - ph / 2, 4 * s, cy + ph / 2, 4 * s, fill=p["text"], outline="")


class NavItem(ctk.CTkFrame):
    """A sidebar row ("channel"): icon + label, highlighted when selected."""

    def __init__(self, master, pal: dict, icon: str, text: str, command):
        super().__init__(master, fg_color="transparent", corner_radius=6, height=34)
        self.pal, self.command, self.selected = pal, command, False
        self.icon = ctk.CTkLabel(self, text=icon, width=22, text_color=pal["faint"], font=font(15))
        self.icon.pack(side="left", padx=(8, 4))
        self.label = ctk.CTkLabel(self, text=text, anchor="w", text_color=pal["muted"], font=font(14))
        self.label.pack(side="left", fill="x", expand=True)
        for w in (self, self.icon, self.label):
            w.bind("<Button-1>", lambda e: command())
            w.bind("<Enter>", lambda e: self._paint(True))
            w.bind("<Leave>", lambda e: self._paint(False))

    def _paint(self, hover: bool):
        p = self.pal
        if self.selected:
            self.configure(fg_color=p["select"])
            self.label.configure(text_color=p["text"])
        else:
            self.configure(fg_color=p["hover"] if hover else "transparent")
            self.label.configure(text_color=p["text"] if hover else p["muted"])

    def set_selected(self, on: bool):
        self.selected = on
        self._paint(False)


def card(master, pal: dict, title: str = "", subtitle: str = "", **pack) -> ctk.CTkFrame:
    """Rounded panel with an optional uppercase title; returns the body frame."""
    outer = ctk.CTkFrame(master, fg_color=pal["card"], corner_radius=10)
    outer.pack(fill=pack.pop("fill", "x"), expand=pack.pop("expand", False),
               pady=pack.pop("pady", (0, 12)), **pack)
    if title:
        ctk.CTkLabel(outer, text=title.upper(), text_color=pal["muted"], font=font(11, "bold"),
                     anchor="w").pack(fill="x", padx=16, pady=(12, 0))
    if subtitle:
        ctk.CTkLabel(outer, text=subtitle, text_color=pal["faint"], font=font(12), anchor="w",
                     justify="left", wraplength=640).pack(fill="x", padx=16, pady=(2, 0))
    body = ctk.CTkFrame(outer, fg_color="transparent")
    body.pack(fill="both", expand=True, padx=16, pady=(8, 14))
    return body


def button(master, pal: dict, text: str, command, kind: str = "primary", **kw) -> ctk.CTkButton:
    colors = {
        "primary": (pal["accent"], pal["accent_hover"], pal["accent_text"]),
        "secondary": (pal["select"], pal["hover"], pal["text"]),
        "danger": (pal["red"], pal["red_hover"], "#ffffff"),
        "success": (pal["green"], "#2c9467", "#ffffff"),
        "ghost": ("transparent", pal["hover"], pal["text"]),
    }[kind]
    kw.setdefault("height", 34)
    kw.setdefault("corner_radius", 6)
    return ctk.CTkButton(master, text=text, command=command, fg_color=colors[0], hover_color=colors[1],
                         text_color=colors[2], font=kw.pop("font", font(13, "bold")), **kw)


def entry(master, pal: dict, textvariable=None, **kw) -> ctk.CTkEntry:
    kw.setdefault("height", 34)
    return ctk.CTkEntry(master, textvariable=textvariable, fg_color=pal["input"], border_width=0,
                        text_color=pal["text"], corner_radius=6, font=font(13),
                        placeholder_text_color=pal["faint"], **kw)


def textbox(master, pal: dict, height: int = 90) -> ctk.CTkTextbox:
    return ctk.CTkTextbox(master, height=height, fg_color=pal["input"], text_color=pal["text"],
                          corner_radius=6, border_width=0, font=ctk.CTkFont(family="Consolas", size=12),
                          wrap="none")


def switch(master, pal: dict, text: str, variable, command=None) -> ctk.CTkSwitch:
    return ctk.CTkSwitch(master, text=text, variable=variable, command=command, onvalue=True,
                         offvalue=False, progress_color=pal["green"], button_color="#ffffff",
                         button_hover_color="#f0f0f0", fg_color=pal["faint"], text_color=pal["text"],
                         font=font(13), switch_width=40, switch_height=22)


def option_menu(master, pal: dict, values: list[str], command=None, **kw) -> ctk.CTkOptionMenu:
    return ctk.CTkOptionMenu(master, values=values, command=command, fg_color=pal["input"],
                             button_color=pal["input"], button_hover_color=pal["select"],
                             text_color=pal["text"], dropdown_fg_color=pal["card"],
                             dropdown_hover_color=pal["select"], dropdown_text_color=pal["text"],
                             font=font(13), dropdown_font=font(13), corner_radius=6,
                             dynamic_resizing=False, **kw)


def segmented(master, pal: dict, values: list[str], command=None, **kw) -> ctk.CTkSegmentedButton:
    return ctk.CTkSegmentedButton(master, values=values, command=command, fg_color=pal["input"],
                                  selected_color=pal["accent"], selected_hover_color=pal["accent_hover"],
                                  unselected_color=pal["input"], unselected_hover_color=pal["select"],
                                  text_color=pal["text"], font=font(13), corner_radius=6, height=32, **kw)


def label(master, pal: dict, text: str = "", kind: str = "text", **kw) -> ctk.CTkLabel:
    color, f = {"text": (pal["text"], font(13)), "muted": (pal["muted"], font(12)),
                "title": (pal["text"], font(20, "bold")), "head": (pal["text"], font(15, "bold")),
                "faint": (pal["faint"], font(12)),
                "caps": (pal["muted"], font(11, "bold"))}[kind]
    kw.setdefault("anchor", "w")
    return ctk.CTkLabel(master, text=text, text_color=kw.pop("text_color", color), font=kw.pop("font", f), **kw)
