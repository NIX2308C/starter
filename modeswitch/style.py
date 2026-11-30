"""Look & feel for the editor: fonts, icons and the custom widgets of the ModeSwitch design."""
from __future__ import annotations

import tkinter as tk
from functools import lru_cache

import customtkinter as ctk

from . import fonts, ui, winapi

SANS = fonts.FALLBACK_SANS
MONO = fonts.FALLBACK_MONO
FAMILY = SANS  # kept for older callers (tk.Menu fonts etc.)


def set_families(sans: str, mono: str) -> None:
    global SANS, MONO, FAMILY
    SANS, MONO, FAMILY = sans, mono, sans


def font(size: int = 13, weight: str = "normal") -> ctk.CTkFont:
    return ctk.CTkFont(family=SANS, size=size, weight=weight)


def mono(size: int = 12, weight: str = "normal") -> ctk.CTkFont:
    return ctk.CTkFont(family=MONO, size=size, weight=weight)


def px_font(family: str, size_px: float, weight: str = "normal") -> tuple:
    """Font tuple for plain-Tk canvases, sized in design pixels."""
    return (family, -max(1, round(size_px * ui.SCALE)), weight)


def dark_titlebar(win: tk.Misc, pal: dict) -> None:
    try:
        winapi.set_dark_titlebar(int(win.wm_frame(), 16), pal["name"] == "dark")
    except (tk.TclError, ValueError):
        pass


def style_listbox(lb: tk.Listbox, pal: dict) -> None:
    lb.configure(bg=pal["panel2"], fg=pal["text"], selectbackground=pal["accent"],
                 selectforeground=pal["accent_ink"], highlightthickness=0, relief="flat",
                 borderwidth=0, activestyle="none", font=px_font(SANS, 13))


def round_rect(canvas: tk.Canvas, x1, y1, x2, y2, r, **kw):
    """A rounded rectangle on a plain Tk canvas (filled polygon)."""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


def round_outline(canvas: tk.Canvas, x1, y1, x2, y2, r, **kw):
    """Outline of a rounded rectangle as a smooth line (supports dash=...)."""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1, x1 + r, y1]
    return canvas.create_line(pts, smooth=True, **kw)


# ============================================================================ icons
# Stroke icons on a 24-unit grid: lists of polylines, ("circle", cx, cy, r) or ("fill", points).
_ICONS: dict[str, list] = {
    "plus": [[(12, 5), (12, 19)], [(5, 12), (19, 12)]],
    "sliders": [[(4, 6), (14, 6)], [(18, 6), (20, 6)], [(4, 12), (8, 12)], [(12, 12), (20, 12)],
                [(4, 18), (16, 18)], ("circle", 16, 6, 2), ("circle", 10, 12, 2), ("circle", 18, 18, 2)],
    "refresh": [("arc", 12, 12, 9, 40, 320), [(21, 3), (21, 8), (16, 8)]],
    "copy": [[(9, 9), (21, 9), (21, 21), (9, 21), (9, 9)], [(5, 15), (3, 15), (3, 3), (15, 3), (15, 5)]],
    "arrange": [[(8, 3), (3, 3), (3, 8)], [(16, 3), (21, 3), (21, 8)], [(3, 16), (3, 21), (8, 21)],
                [(16, 21), (21, 21), (21, 16)]],
    "up": [[(6, 15), (12, 9), (18, 15)]],
    "down": [[(6, 9), (12, 15), (18, 9)]],
    "trash": [[(3, 6), (21, 6)], [(8, 6), (8, 4), (16, 4), (16, 6)], [(19, 6), (18, 20), (6, 20), (5, 6)]],
    "play": [("fill", [(7, 4), (20, 12), (7, 20)])],
    "check": [[(5, 12.5), (9.5, 17), (19, 7.5)]],
    "undo": [[(9, 14), (4, 9), (9, 4)], [(4, 9), (14.5, 9)], ("arc", 14.5, 14.5, 5.5, 270, 180), [(14.5, 20), (11, 20)]],
    "x": [[(6, 6), (18, 18)], [(18, 6), (6, 18)]],
    "folder": [[(3, 7), (3, 19), (21, 19), (21, 9), (11, 9), (9, 7), (3, 7)]],
}


@lru_cache(maxsize=256)
def _icon_pil(name: str, color: str, px: int, stroke: float):
    from PIL import Image, ImageDraw
    ss = 4
    size = px * ss
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    k = size / 24
    w = max(1, round(stroke * k))
    for part in _ICONS[name]:
        if isinstance(part, tuple) and part[0] == "circle":
            _, cx, cy, r = part
            d.ellipse((cx * k - r * k, cy * k - r * k, cx * k + r * k, cy * k + r * k), outline=color, width=w)
        elif isinstance(part, tuple) and part[0] == "arc":
            _, cx, cy, r, start, extent = part
            d.arc((cx * k - r * k, cy * k - r * k, cx * k + r * k, cy * k + r * k), start, start + extent,
                  fill=color, width=w)
        elif isinstance(part, tuple) and part[0] == "fill":
            d.polygon([(x * k, y * k) for x, y in part[1]], fill=color)
        else:
            pts = [(x * k, y * k) for x, y in part]
            d.line(pts, fill=color, width=w, joint="curve")
            for x, y in (pts[0], pts[-1]):  # round caps
                d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=color)
    return img.resize((px * 2, px * 2), Image.LANCZOS)


def icon(name: str, color: str, size: int = 16, stroke: float = 1.9) -> ctk.CTkImage:
    img = _icon_pil(name, color, size, stroke)
    return ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))


# ============================================================================ basic widgets
def label(master, pal: dict, text: str = "", kind: str = "text", **kw) -> ctk.CTkLabel:
    color, f = {"text": (pal["text"], font(13)), "muted": (pal["muted"], font(12)),
                "title": (pal["text"], font(22, "bold")), "head": (pal["text"], font(15, "bold")),
                "faint": (pal["muted"], font(12)), "mono": (pal["muted"], mono(11)),
                "caps": (pal["muted"], font(11, "bold"))}[kind]
    kw.setdefault("anchor", "w")
    if kind == "caps":
        text = text.upper()
    return ctk.CTkLabel(master, text=text, text_color=kw.pop("text_color", color), font=kw.pop("font", f), **kw)


def button(master, pal: dict, text: str, command, kind: str = "outline", icon_name: str = "",
           **kw) -> ctk.CTkButton:
    """kind: primary (lime), outline (bordered), ghost (no border), danger (red text)."""
    fg, hover, txt, border = {
        "primary": (pal["accent"], pal["accent_hover"], pal["accent_ink"], 0),
        "outline": ("transparent", pal["panel2"], pal["text"], 1),
        "secondary": ("transparent", pal["panel2"], pal["text"], 1),
        "ghost": ("transparent", pal["panel2"], pal["muted"], 0),
        "danger": ("transparent", pal["panel2"], pal["danger"], 0),
        "success": (pal["accent"], pal["accent_hover"], pal["accent_ink"], 0),
    }[kind]
    fg = kw.pop("fg_color", fg)
    kw.setdefault("height", 34)
    kw.setdefault("corner_radius", 8)
    img = icon(icon_name, txt, kw.pop("icon_size", 14)) if icon_name else None
    if img is not None and not text:
        kw.setdefault("width", kw["height"])
    return ctk.CTkButton(master, text=text, command=command, fg_color=fg, hover_color=hover, text_color=txt,
                         border_width=border, border_color=pal["line"], image=img,
                         compound="left", font=kw.pop("font", font(13, "bold" if kind == "primary" else "normal")),
                         **kw)


def entry(master, pal: dict, textvariable=None, monospace: bool = False, **kw) -> ctk.CTkEntry:
    kw.setdefault("height", 34)
    return ctk.CTkEntry(master, textvariable=textvariable, fg_color=pal["panel2"], border_width=1,
                        border_color=pal["line"], text_color=pal["text"], corner_radius=8,
                        font=mono(12) if monospace else font(13), placeholder_text_color=pal["muted"], **kw)


def field(master, pal: dict, title: str, textvariable=None, monospace: bool = False, **kw):
    """Uppercase label above an input. Returns (frame, entry)."""
    box = ctk.CTkFrame(master, fg_color="transparent")
    label(box, pal, title, "caps").pack(anchor="w", pady=(0, 5))
    e = entry(box, pal, textvariable, monospace=monospace, **kw)
    e.pack(fill="x")
    return box, e


def textbox(master, pal: dict, height: int = 90) -> ctk.CTkTextbox:
    return ctk.CTkTextbox(master, height=height, fg_color=pal["panel2"], text_color=pal["text"],
                          corner_radius=8, border_width=1, border_color=pal["line"], font=mono(12), wrap="none")


def switch(master, pal: dict, text: str, variable, command=None) -> ctk.CTkSwitch:
    """Lime track when on; the knob turns dark on, grey off (as in the design)."""
    sw = ctk.CTkSwitch(master, text=text, variable=variable, onvalue=True, offvalue=False,
                       progress_color=pal["accent"], fg_color=pal["line"], text_color=pal["text"],
                       font=font(13), switch_width=40, switch_height=22, border_width=0)

    def paint():
        on = bool(variable.get())
        sw.configure(button_color=pal["accent_ink"] if on else pal["muted"],
                     button_hover_color=pal["accent_ink"] if on else pal["text"])

    def clicked():
        paint()
        if command:
            command()
    sw.configure(command=clicked)
    paint()
    return sw


def option_menu(master, pal: dict, values: list[str], command=None, **kw) -> ctk.CTkOptionMenu:
    kw.setdefault("height", 34)
    return ctk.CTkOptionMenu(master, values=values, command=command, fg_color=pal["panel2"],
                             button_color=pal["panel2"], button_hover_color=pal["line"],
                             text_color=pal["text"], dropdown_fg_color=pal["panel"],
                             dropdown_hover_color=pal["panel2"], dropdown_text_color=pal["text"],
                             font=font(13), dropdown_font=font(13), corner_radius=8,
                             dynamic_resizing=False, **kw)


def segmented(master, pal: dict, values: list[str], command=None, **kw) -> ctk.CTkSegmentedButton:
    return ctk.CTkSegmentedButton(master, values=values, command=command, fg_color=pal["panel2"],
                                  selected_color=pal["line"], selected_hover_color=pal["line"],
                                  unselected_color=pal["panel2"], unselected_hover_color=pal["panel"],
                                  text_color=pal["text"], font=font(13), corner_radius=8, height=32, **kw)


def card(master, pal: dict, title: str = "", subtitle: str = "", actions=None, **pack) -> ctk.CTkFrame:
    """Panel with a 15px title (and optional right-hand actions); returns the body frame."""
    outer = ctk.CTkFrame(master, fg_color=pal["panel"], corner_radius=16, border_width=1,
                         border_color=pal["line"])
    outer.pack(fill=pack.pop("fill", "x"), expand=pack.pop("expand", False),
               pady=pack.pop("pady", (0, 16)), **pack)
    if title:
        head = ctk.CTkFrame(outer, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(14, 0))
        label(head, pal, title, "head").pack(side="left")
        if actions:
            actions(head)
    if subtitle:
        label(outer, pal, subtitle, "muted", justify="left", wraplength=720).pack(fill="x", padx=18, pady=(2, 0))
    body = ctk.CTkFrame(outer, fg_color="transparent")
    body.pack(fill="both", expand=True, padx=18, pady=(12, 16))
    return body


class Tooltip:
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
        tip.configure(bg=self.pal["pill"])
        tk.Label(tip, text=text, bg=self.pal["pill"], fg=self.pal["pill_ink"], padx=10, pady=5,
                 font=px_font(SANS, 12, "bold")).pack()
        tip.update_idletasks()
        x = w.winfo_rootx() + (w.winfo_width() - tip.winfo_reqwidth()) // 2
        y = w.winfo_rooty() + w.winfo_height() + 6
        tip.geometry(f"+{x}+{y}")
        self.tip = tip

    def hide(self, _e=None):
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None


# ============================================================================ canvas widgets
class CanvasWidget(tk.Canvas):
    """Base for custom-drawn widgets: sized in design px, redraws on hover."""

    def __init__(self, master, pal: dict, w: float, h: float, bg: str, command=None):
        s = ui.SCALE
        super().__init__(master, width=int(w * s), height=int(h * s), bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2" if command else "")
        self.pal, self.s, self.w, self.h, self.command = pal, s, w, h, command
        self.hovering = False
        if command:
            self.bind("<Enter>", lambda e: self._hover(True))
            self.bind("<Leave>", lambda e: self._hover(False))
            self.bind("<Button-1>", lambda e: command())

    def _hover(self, on: bool):
        self.hovering = on
        self.draw()

    def draw(self):  # pragma: no cover - overridden
        pass


class DashedButton(CanvasWidget):
    """Dashed outline button: '+ New' card, 'Add app, site or window'."""

    def __init__(self, master, pal, text: str, command, w: float, h: float, bg: str, vertical=False,
                 radius: float = 12, fill_width: bool = False):
        super().__init__(master, pal, w, h, bg, command)
        self.text, self.vertical, self.radius, self.fill_width = text, vertical, radius, fill_width
        if fill_width:
            self.bind("<Configure>", lambda e: self.draw())
        self.draw()

    def draw(self):
        p, s = self.pal, self.s
        self.delete("all")
        W = self.winfo_width() if self.fill_width and self.winfo_width() > 10 else self.w * s
        H = self.h * s
        if self.hovering:
            round_rect(self, 1, 1, W - 1, H - 1, self.radius * s, fill=p["panel2"], outline="")
        round_outline(self, 1, 1, W - 1, H - 1, self.radius * s, fill=p["line"], width=max(1, round(1.5 * s)),
                      dash=(5, 4))
        color = p["muted"] if self.vertical else p["text"]
        if self.vertical:
            self._plus(W / 2, H / 2 - 9 * s, color)
            self.create_text(W / 2, H / 2 + 12 * s, text=self.text, fill=color, font=px_font(SANS, 12, "bold"))
        else:
            tw = len(self.text) * 7 * s
            self._plus(W / 2 - tw / 2 - 6 * s, H / 2, color)
            self.create_text(W / 2 + 6 * s, H / 2, text=self.text, fill=color, font=px_font(SANS, 13, "bold"))

    def _plus(self, cx, cy, color):
        k = 6.5 * self.s
        w = max(1, round(2 * self.s))
        self.create_line(cx - k, cy, cx + k, cy, fill=color, width=w, capstyle="round")
        self.create_line(cx, cy - k, cx, cy + k, fill=color, width=w, capstyle="round")


def draw_keycaps(c: tk.Canvas, x: float, y: float, keys: list[str], pal: dict, s: float) -> None:
    """Little keyboard keys (Ctrl Alt Shift 1) with a thicker bottom edge."""
    f = px_font(MONO, 10)
    for i, k in enumerate(keys):
        tw = max(1, len(k)) * 6.2 * s + 10 * s
        h = 17 * s
        c.create_rectangle(x, y, x + tw, y + h, outline=pal["line"], width=1)
        c.create_line(x, y + h, x + tw, y + h, fill=pal["line"], width=max(2, round(2 * s)))
        c.create_text(x + tw / 2, y + h / 2, text=k, font=f,
                      fill=pal["text"] if i == len(keys) - 1 else pal["muted"])
        x += tw + 3 * s


class ModeCard(CanvasWidget):
    """A mode in the deck: number, name, hotkey keycaps and a mini layout thumbnail."""

    W, H = 236, 88

    def __init__(self, master, pal, number: int, name: str, keys: list[str], thumb: list, selected: bool,
                 command, bg: str):
        super().__init__(master, pal, self.W, self.H, bg, command)
        self.number, self.name, self.keys, self.thumb, self.selected = number, name, keys, thumb, selected
        self.draw()

    def draw(self):
        p, s = self.pal, self.s
        self.delete("all")
        W, H = self.W * s, self.H * s
        r = 14 * s
        if self.selected:
            # lime card, then the panel inset by the border - thicker at the top = the accent strip
            round_rect(self, 1, 1, W - 1, H - 1, r, fill=p["accent"], outline="")
            b = 1.5 * s
            round_rect(self, 1 + b, 1 + 3 * s, W - 1 - b, H - 1 - b, r - b, fill=p["panel"], outline="")
        else:
            round_rect(self, 1, 1, W - 1, H - 1, r, fill=p["panel2"] if self.hovering else p["bg"],
                       outline=p["line"], width=1)
        x0, y0 = 14 * s, 14 * s
        num = f"{self.number:02d}"
        self.create_text(x0, y0 + 9 * s, text=num, anchor="w", font=px_font(MONO, 11, "bold"),
                         fill=p["accent_text"] if self.selected else p["muted"])
        name = self.name if len(self.name) <= 16 else self.name[:15] + "…"
        self.create_text(x0 + 24 * s, y0 + 8 * s, text=name, anchor="w", font=px_font(SANS, 16, "bold"),
                         fill=p["text"])
        if self.keys:
            draw_keycaps(self, x0, H - 14 * s - 17 * s, self.keys, p, s)
        # thumbnail
        tw, th = 62 * s, 36 * s
        tx, ty = W - 14 * s - tw, (H - th) / 2
        round_outline(self, tx, ty, tx + tw, ty + th, 5 * s, fill=p["line"], width=max(1, round(1.5 * s)))
        ix, iy, iw, ih = tx + 3 * s, ty + 3 * s, tw - 6 * s, th - 6 * s
        for fx, fy, fw, fh, color in self.thumb:
            x1, y1 = ix + fx * iw, iy + fy * ih
            x2, y2 = ix + (fx + fw) * iw, iy + (fy + fh) * ih
            round_rect(self, x1 + 0.5 * s, y1 + 0.5 * s, x2 - 0.5 * s, y2 - 0.5 * s, 2 * s,
                       fill=color if self.selected else p["line"], outline="")
