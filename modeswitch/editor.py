"""The ModeSwitch editor: top bar, a deck of mode cards, section tabs and the workspace."""
from __future__ import annotations

import copy
import json
import logging
import ntpath
import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import __version__, config, fonts, layout_canvas, palettes, style, ui, wallpaper, winapi
from .config import MODE_COLORS, mode_color
from .dialogs import (InstalledAppPicker, ProgramPicker, TimeDialog, WallpaperPicker, WebsitesDialog,
                      WindowPicker, ask_text, record_hotkey)
from .geometry import monitor_for_rect, rect_to_fraction, resolve_monitor
from .hotkeys import normalize_hotkey
from .layout_canvas import LayoutCanvas
from .palettes import APP_COLORS, APP_INK
from .style import (CanvasWidget, DashedButton, ModeCard, Tooltip, button, card, entry, field, font, icon,
                    label, mono, option_menu, px_font, round_outline, round_rect, segmented, switch, textbox)
from .switcher import OpenedWindow, Switcher, target_rect, window_matches

log = logging.getLogger(__name__)

SECTIONS = [
    ("apps", "Apps & layout", "Which apps open, in what order, and where each window goes."),
    ("wallpaper", "Wallpaper", "Wallpaper Engine wallpapers or playlists for this mode."),
    ("notify", "Notifications", "Do Not Disturb while this mode is on."),
    ("auto", "Auto-switch", "Switch to this mode by itself - at set times, or when a program starts."),
    ("enter", "When entering", "Extra things to do when this mode starts."),
    ("leave", "When leaving", "What happens when you switch away from this mode."),
    ("mode", "Mode settings", "Name, colour, hotkey and order of this mode."),
]
SETTINGS_PAGES = [("hotkeys", "Hotkeys"), ("appearance", "Appearance"), ("behavior", "Behavior"),
                  ("wallpaper", "Wallpaper Engine"), ("about", "About")]
DND_OPTIONS = [
    ("unchanged", "Don't change", "Leave notifications however they are."),
    ("off", "Off", "All notifications show as normal."),
    ("priority", "Priority only", "Only apps in your Windows priority list get through - e.g. Discord."),
    ("alarms", "Silence everything", "Nothing gets through except alarms."),
]
WAIT_CHOICES = [("Automatic", 0), ("10 s", 10), ("30 s", 30), ("1 min", 60), ("2 min", 120), ("5 min", 300)]
PAUSE_CHOICES = [("No pause", 0), ("1 s", 1), ("2 s", 2), ("5 s", 5), ("10 s", 10)]
KEY_NAMES = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "windows": "Win"}


def pretty_hotkey(combo: str) -> str:
    return " + ".join(KEY_NAMES.get(k, k.capitalize()) for k in combo.split("+")) if combo else ""


def keycaps(combo: str) -> list[str]:
    return [KEY_NAMES.get(k, k.upper() if len(k) == 1 else k.capitalize()) for k in combo.split("+")] if combo else []


def app_color(i: int) -> str:
    return APP_COLORS[i % len(APP_COLORS)]


class SequenceList(CanvasWidget):
    """The 'Launch sequence': numbered circles joined by a line, each with its app row."""

    ROW, GAP = 56, 12

    def __init__(self, master, pal, apps: list[dict], selected: int, monitors, on_pick):
        n = len(apps)
        h = max(1, n * self.ROW + max(0, n - 1) * self.GAP) + 4
        super().__init__(master, pal, 340, h, pal["bg"])
        self.apps, self.selected, self.monitors, self.on_pick = apps, selected, monitors, on_pick
        self.hover_row = -1
        self.configure(cursor="hand2")
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._set_hover(-1))
        self.bind("<Button-1>", self._click)
        self.draw()

    def _row_at(self, y: float) -> int:
        step = (self.ROW + self.GAP) * self.s
        i = int((y - 2) // step)
        within = (y - 2) - i * step
        return i if 0 <= i < len(self.apps) and within <= self.ROW * self.s else -1

    def _motion(self, e):
        self._set_hover(self._row_at(e.y))

    def _set_hover(self, i: int):
        if i != self.hover_row:
            self.hover_row = i
            self.draw()

    def _click(self, e):
        i = self._row_at(e.y)
        if i >= 0:
            self.on_pick(i)

    def draw(self):
        p, s = self.pal, self.s
        self.delete("all")
        W = max(self.winfo_width(), int(300 * s))
        step = (self.ROW + self.GAP) * s
        for i, a in enumerate(self.apps):
            top = 2 + i * step
            cy = top + 26 * s
            if i < len(self.apps) - 1:  # connector to the next circle
                self.create_line(14 * s, cy + 14 * s, 14 * s, cy + step - 14 * s, fill=p["line"], width=max(1, round(2 * s)))
            # number circle with a ring in the page colour
            r = 14 * s
            self.create_oval(14 * s - r - 4 * s, cy - r - 4 * s, 14 * s + r + 4 * s, cy + r + 4 * s, fill=p["bg"], outline="")
            self.create_oval(14 * s - r, cy - r, 14 * s + r, cy + r, fill=app_color(i), outline="")
            self.create_text(14 * s, cy, text=str(i + 1), fill=APP_INK, font=px_font(style.MONO, 12, "bold"))
            # row
            x1, x2 = 40 * s, W - 2
            sel = i == self.selected
            fill = p["panel2"] if (i == self.hover_row and not sel) else p["panel"]
            round_rect(self, x1, top, x2, top + self.ROW * s, 12 * s, fill=fill,
                       outline=p["accent_text"] if sel else p["line"], width=max(1, round((2 if sel else 1) * s)))
            self.create_text(x1 + 12 * s, top + 19 * s, anchor="w", text=a.get("name") or "App",
                             fill=p["text"], font=px_font(style.SANS, 14, "bold"))
            sub = self._subtitle(a)
            max_chars = int((x2 - x1 - 80 * s) / (6.7 * s))
            if len(sub) > max_chars > 3:
                sub = sub[:max_chars - 1] + "…"
            self.create_text(x1 + 12 * s, top + 38 * s, anchor="w", text=sub, fill=p["muted"],
                             font=px_font(style.MONO, 11))
            chip = self._monitor_chip(a)
            cw = (len(chip) * 7 + 14) * s
            round_outline(self, x2 - 12 * s - cw, top + 17 * s, x2 - 12 * s, top + 39 * s, 6 * s, fill=p["line"])
            self.create_text(x2 - 12 * s - cw / 2, top + 28 * s, text=chip, fill=p["muted"],
                             font=px_font(style.MONO, 11, "bold"))

    @staticmethod
    def _subtitle(a: dict) -> str:
        if a.get("urls"):
            return f"{len(a['urls'])} website{'s' if len(a['urls']) != 1 else ''}"
        path = a.get("path", "")
        return a.get("match_exe") or (path if "://" in path else ntpath.basename(path)) or "no program set"

    def _monitor_chip(self, a: dict) -> str:
        if not self.monitors:
            return "M?"
        return f"M{resolve_monitor(self.monitors, a.get('monitor', ''), a.get('monitor_index')).index + 1}"


class Editor:
    def __init__(self, root: ctk.CTk):
        self.root = root
        self.cfg = config.load()
        self.monitors = winapi.get_monitors()
        self.mi = 0 if self.cfg["modes"] else -1
        self.ai = 0 if self.mode and self.mode["apps"] else -1
        self.section = "apps"
        self.settings_open = False
        self.settings_page = "hotkeys"
        self.dirty = False
        self.unsaved = None
        self.autostart = winapi.get_autostart()
        if not self.cfg.get("wallpaper_engine_path"):
            self.cfg["wallpaper_engine_path"] = wallpaper.find_wallpaper_engine()

        ui.init_scaling(root)
        sans, mono_family = fonts.families(root)
        style.set_families(sans, mono_family)
        layout_canvas.SANS, layout_canvas.MONO = sans, mono_family
        root.title("ModeSwitch")
        w = min(1320, int(root.winfo_screenwidth() / max(ui.SCALE, 1) * 0.92))
        h = min(940, int(root.winfo_screenheight() / max(ui.SCALE, 1) * 0.88))
        root.geometry(f"{w}x{h}")
        root.minsize(1080, 680)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind("<Control-s>", lambda e: self.save())
        root.bind("<Escape>", lambda e: self.close_settings() if self.settings_open else None)
        self.build()

    # ================================================================== state helpers
    @property
    def mode(self) -> dict | None:
        return self.cfg["modes"][self.mi] if 0 <= self.mi < len(self.cfg["modes"]) else None

    @property
    def app(self) -> dict | None:
        m = self.mode
        return m["apps"][self.ai] if m and 0 <= self.ai < len(m["apps"]) else None

    def changed(self, rerender: str = "") -> None:
        """Something in self.cfg changed: show the unsaved pill and optionally re-render parts."""
        if not self.dirty:
            self.dirty = True
            self.root.title("ModeSwitch • unsaved changes")
            self.show_unsaved_bar()
        if self.settings_open:
            return
        if "rail" in rerender or "deck" in rerender:
            self.render_deck()
        if "side" in rerender or "tabs" in rerender:
            self.render_tabs()
        if "main" in rerender:
            self.render_main()

    # ================================================================== skeleton
    def build(self) -> None:
        for w in self.root.winfo_children():
            w.destroy()
        self.unsaved = None
        self.pal = p = palettes.palette(self.cfg.get("theme", "system"))
        ctk.set_appearance_mode(p["name"])
        self.root.configure(fg_color=p["bg"])
        self.root.after(20, lambda: style.dark_titlebar(self.root, p))
        if self.settings_open:
            self.build_settings()
            return
        self.top = ctk.CTkFrame(self.root, fg_color=p["bg"], corner_radius=0, height=56)
        self.top.pack(fill="x")
        self.top.pack_propagate(False)
        self.deck = ctk.CTkFrame(self.root, fg_color=p["bg"], corner_radius=0)
        self.deck.pack(fill="x")
        self.tabs = ctk.CTkFrame(self.root, fg_color=p["bg"], corner_radius=0)
        self.tabs.pack(fill="x")
        self.main = ctk.CTkFrame(self.root, fg_color=p["bg"], corner_radius=0)
        self.main.pack(fill="both", expand=True)
        self.render_top()
        self.render_deck()
        self.render_tabs()
        self.render_main()
        self.test_btn = button(self.root, p, "Test mode", lambda: self.test_mode(True), "outline",
                               icon_name="play", icon_size=13, height=42, corner_radius=21,
                               fg_color=p["panel"], font=font(13, "bold"), width=130)
        self.test_btn.place(relx=1.0, rely=1.0, x=-28, y=-24, anchor="se")
        if self.dirty:
            self.show_unsaved_bar()

    # ------------------------------------------------------------------ top bar
    def render_top(self) -> None:
        p, s = self.pal, ui.SCALE
        for w in self.top.winfo_children():
            w.destroy()
        logo = tk.Canvas(self.top, width=int(22 * s), height=int(22 * s), bg=p["bg"], highlightthickness=0)
        k = 22 * s / 24
        round_rect(logo, 2 * k, 2 * k, 15 * k, 15 * k, 3 * k, fill=p["accent"], outline="")
        round_outline(logo, 9 * k, 9 * k, 22 * k, 22 * k, 3 * k, fill=p["text"], width=max(1, round(2 * k)))
        logo.pack(side="left", padx=(28, 10))
        label(self.top, p, "ModeSwitch", font=font(16, "bold")).pack(side="left")
        gear = button(self.top, p, "", self.open_settings, "outline", icon_name="sliders", icon_size=16,
                      width=34, height=34, corner_radius=10)
        gear.pack(side="right", padx=(16, 28))
        Tooltip(gear, lambda: "Settings", p)
        running = winapi.background_app_running()
        label(self.top, p, "running in tray" if running else "not running — Save starts it",
              font=mono(12), text_color=p["muted"]).pack(side="right")
        dot = tk.Canvas(self.top, width=int(8 * s), height=int(8 * s), bg=p["bg"], highlightthickness=0)
        dot.create_oval(0, 0, 8 * s, 8 * s, fill=p["accent_text"] if running else p["muted"], outline="")
        dot.pack(side="right", padx=(0, 8))

    # ------------------------------------------------------------------ mode deck
    def render_deck(self) -> None:
        p, s = self.pal, ui.SCALE
        for w in self.deck.winfo_children():
            w.destroy()
        # A canvas that scrolls sideways (mouse wheel) when there are more modes than fit.
        host = tk.Canvas(self.deck, height=int(88 * s), bg=p["bg"], highlightthickness=0, bd=0)
        host.pack(fill="x", padx=28, pady=(4, 16))
        row = tk.Frame(host, bg=p["bg"])
        host.create_window(0, 0, window=row, anchor="nw")
        row.bind("<Configure>", lambda e: host.configure(scrollregion=host.bbox("all")))
        scroll = lambda e: host.xview_scroll(-1 if (getattr(e, "delta", 0) > 0 or e.num == 4) else 1, "units")  # noqa: E731
        for i, m in enumerate(self.cfg["modes"]):
            hk = config.effective_mode_hotkey(self.cfg, i)
            c = ModeCard(row, p, i + 1, m["name"], keycaps(hk), self._thumb(m), i == self.mi,
                         lambda i=i: self.select_mode(i), p["bg"])
            c.pack(side="left", padx=(0, 12))
            for w in (c,):
                w.bind("<MouseWheel>", scroll)
                w.bind("<Shift-MouseWheel>", scroll)
        new = DashedButton(row, p, "New", self.add_mode, 88, 88, p["bg"], vertical=True, radius=14)
        new.pack(side="left")
        Tooltip(new, lambda: "Add a mode", p)
        host.bind("<MouseWheel>", scroll)

    def _thumb(self, m: dict) -> list:
        """Rects (fractions of the main monitor) of the mode's windows, for the card thumbnail."""
        if not self.monitors:
            return []
        placed = [(i, a) + target_rect(a, self.monitors) for i, a in enumerate(m["apps"])
                  if a.get("state") != "minimized"]
        if not placed:
            return []
        # show the monitor most of this mode's windows are on
        counts: dict[int, int] = {}
        for _, _, mon, _ in placed:
            counts[mon.index] = counts.get(mon.index, 0) + 1
        shown = max(counts, key=lambda k: (counts[k], k == next((x.index for x in self.monitors if x.primary), 0)))
        out = []
        for i, a, mon, rect in placed:
            if mon.index != shown:
                continue
            w = mon.work
            out.append(((rect.left - w.left) / w.width, (rect.top - w.top) / w.height,
                        rect.width / w.width, rect.height / w.height, app_color(i)))
        return out

    # ------------------------------------------------------------------ tabs
    def render_tabs(self) -> None:
        p = self.pal
        for w in self.tabs.winfo_children():
            w.destroy()
        bar = ctk.CTkFrame(self.tabs, fg_color="transparent")
        bar.pack(fill="x", padx=28)
        tk.Frame(self.tabs, bg=p["line"], height=1).pack(fill="x")
        for key, title, _ in SECTIONS:
            count = len(self.mode["apps"]) if (key == "apps" and self.mode) else None
            self._tab(bar, key, title, count).pack(side="right" if key == "mode" else "left", padx=(0, 4))

    def _tab(self, parent, key: str, title: str, count) -> ctk.CTkFrame:
        p = self.pal
        active = key == self.section
        box = ctk.CTkFrame(parent, fg_color="transparent", corner_radius=8, height=44)
        inner = ctk.CTkFrame(box, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=14)
        text = label(inner, p, title, font=font(14, "bold" if active else "normal"),
                     text_color=p["text"] if active else p["muted"])
        text.pack(side="left", pady=(10, 8))
        widgets = [box, inner, text]
        if count is not None:
            badge = ctk.CTkLabel(inner, text=str(count), font=mono(11, "bold"), corner_radius=5, height=18,
                                 width=22, fg_color=p["accent"] if active else p["line"],
                                 text_color=p["accent_ink"] if active else p["muted"])
            badge.pack(side="left", padx=(8, 0))
            widgets.append(badge)
        line = tk.Frame(box, bg=p["accent"] if active else p["bg"], height=2)
        line.pack(side="bottom", fill="x")
        for w in widgets:
            w.bind("<Button-1>", lambda e, k=key: self.select_section(k))
            if not active:
                w.bind("<Enter>", lambda e, t=text: t.configure(text_color=p["text"]))
                w.bind("<Leave>", lambda e, t=text: t.configure(text_color=p["muted"]))
            w.configure(cursor="hand2")
        return box

    def select_section(self, key: str) -> None:
        self.section = key
        self.render_tabs()
        self.render_main()

    def select_mode(self, i: int) -> None:
        self.mi = i
        self.ai = 0 if self.mode and self.mode["apps"] else -1
        self.render_deck()
        self.render_tabs()
        self.render_main()

    # ------------------------------------------------------------------ workspace
    def render_main(self) -> None:
        p = self.pal
        for w in self.main.winfo_children():
            w.destroy()
        if not self.mode:
            body = ctk.CTkFrame(self.main, fg_color="transparent")
            body.pack(fill="both", expand=True)
            label(body, p, "No modes yet", "title", anchor="center").pack(pady=(120, 6))
            label(body, p, "Click New above to make your first mode.", "muted", anchor="center").pack()
            return
        if self.section == "apps":
            self.render_apps()
        else:
            key, title, desc = next(x for x in SECTIONS if x[0] == self.section)
            body = ctk.CTkScrollableFrame(self.main, fg_color=p["bg"], scrollbar_button_color=p["line"],
                                          scrollbar_button_hover_color=p["muted"])
            body.pack(fill="both", expand=True, padx=(28, 12), pady=(20, 0))
            head = ctk.CTkFrame(body, fg_color="transparent")
            head.pack(fill="x", pady=(0, 14))
            label(head, p, title, font=font(15, "bold")).pack(anchor="w")
            label(head, p, desc, "muted").pack(anchor="w")
            getattr(self, f"render_{key}")(body)
            ctk.CTkFrame(body, fg_color="transparent", height=80).pack()  # room for the floating buttons
        self._lift_floating()

    def _lift_floating(self) -> None:
        for w in (getattr(self, "test_btn", None), self.unsaved):
            if w is not None:
                try:
                    w.lift()
                except tk.TclError:
                    pass

    # ------------------------------------------------------------------ unsaved pill
    def show_unsaved_bar(self) -> None:
        p, s = self.pal, ui.SCALE
        if self.unsaved is not None and self.unsaved.winfo_exists():
            self.unsaved.lift()
            return
        host = self.root
        bar = ctk.CTkFrame(host, fg_color=p["pill"], corner_radius=25, height=50, bg_color=p["bg"])
        dot = tk.Canvas(bar, width=int(8 * s), height=int(8 * s), bg=p["pill"], highlightthickness=0)
        dot.create_oval(0, 0, 8 * s, 8 * s, fill=p["warn"], outline="")
        dot.pack(side="left", padx=(20, 10))
        label(bar, p, "Unsaved changes", font=font(13, "bold"), text_color=p["pill_ink"],
              fg_color=p["pill"]).pack(side="left")
        ctk.CTkButton(bar, text="Save changes", command=self.save, fg_color=p["accent"], hover_color=p["accent_hover"],
                      text_color=p["accent_ink"], font=font(13, "bold"), corner_radius=17, height=34,
                      width=124, bg_color=p["pill"]).pack(side="right", padx=(4, 8), pady=8)
        ctk.CTkButton(bar, text="Reset", command=self.reset, fg_color="transparent", hover=False,
                      text_color=p["pill_ink"], font=ctk.CTkFont(family=style.SANS, size=13, underline=True),
                      width=60, bg_color=p["pill"]).pack(side="right", padx=(14, 0))
        bar.place(relx=0.5, rely=1.0, y=-24, anchor="s")
        self.unsaved = bar

    def hide_unsaved_bar(self) -> None:
        if self.unsaved is not None:
            try:
                self.unsaved.destroy()
            except tk.TclError:
                pass
        self.unsaved = None

    # ================================================================== sections
    # ------------------------------------------------------------------ apps & layout
    def render_apps(self) -> None:
        p = self.pal
        body = ctk.CTkFrame(self.main, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=(28, 12), pady=(20, 0))

        # left: launch sequence
        left = ctk.CTkScrollableFrame(body, fg_color=p["bg"], width=340, scrollbar_button_color=p["line"],
                                      scrollbar_button_hover_color=p["muted"])
        left.pack(side="left", fill="y")
        label(left, p, "Launch sequence", font=font(15, "bold")).pack(anchor="w")
        label(left, p, "Runs top to bottom. Each window must appear before the next app starts.", "muted",
              wraplength=330, justify="left").pack(anchor="w", pady=(2, 14))
        apps = self.mode["apps"]
        if apps:
            SequenceList(left, p, apps, self.ai, self.monitors, self._pick_app).pack(fill="x")
        else:
            label(left, p, "No apps yet.", "muted").pack(anchor="w")
        add = DashedButton(left, p, "Add app, site or window", None, 300, 42, p["bg"], fill_width=True)
        add.command = lambda: self._add_menu(add)
        add.bind("<Button-1>", lambda e: self._add_menu(add))
        add.bind("<Enter>", lambda e: add._hover(True))
        add.bind("<Leave>", lambda e: add._hover(False))
        add.configure(cursor="hand2")
        add.pack(fill="x", padx=(40, 2), pady=(14, 90))

        # right: layout + selected app
        right = ctk.CTkScrollableFrame(body, fg_color=p["bg"], scrollbar_button_color=p["line"],
                                       scrollbar_button_hover_color=p["muted"])
        right.pack(side="left", fill="both", expand=True, padx=(20, 0))
        self._layout_card(right)
        if self.app:
            self._app_card(right)
        ctk.CTkFrame(right, fg_color="transparent", height=80).pack()

    def _layout_card(self, parent) -> None:
        p = self.pal

        def actions(head):
            b = button(head, p, "", self.redetect, "outline", icon_name="refresh", width=30, height=30)
            b.pack(side="right")
            Tooltip(b, lambda: "Re-detect monitors", p)
            button(head, p, "Copy from open windows", self.capture, "outline", icon_name="copy", height=30,
                   font=font(12)).pack(side="right", padx=(10, 10))
            button(head, p, "Arrange open windows", lambda: self.test_mode(False), "outline", icon_name="arrange",
                   height=30, font=font(12)).pack(side="right")

        body = card(parent, p, "Layout", actions=actions)
        stage = ctk.CTkFrame(body, fg_color=p["stage"], corner_radius=12)
        stage.pack(fill="x")
        self.canvas = LayoutCanvas(stage, on_select=self._on_canvas_select, on_change=self._on_canvas_change,
                                   grid=int(self.cfg.get("grid", 12)), scale=ui.SCALE,
                                   colors={"stage": p["stage"], "dot": p["dot"], "panel": p["panel"],
                                           "line": p["line"], "bg": p["bg"], "text": p["text"],
                                           "muted": p["muted"], "accent_text": p["accent_text"], "ink": APP_INK},
                                   app_colors=APP_COLORS)
        self.canvas.configure(height=int(270 * ui.SCALE))
        self.canvas.pack(fill="x", padx=6, pady=6)
        self.canvas.set_data(self.monitors, self.mode["apps"], self.ai)
        self._render_on_release = False
        self.canvas.bind("<ButtonRelease-1>", self._canvas_released, add="+")
        label(body, p, "Drag to move · drag edges to resize · Shift: no snapping · double-click: "
                       "maximize · right-click: presets", "muted").pack(anchor="w", pady=(8, 0))

        a = self.app
        if not a:
            return
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x", pady=(10, 0))
        self.pos_vars = {}
        self._pos_updating = False
        maxed = a.get("state") == "maximized"
        px = self._pixels(a)
        for k, title in (("x", "X"), ("y", "Y"), ("w", "Width"), ("h", "Height")):
            var = tk.StringVar(value=str(px[k]))
            var.trace_add("write", lambda *_x, k=k: self._on_pos_edit(k))
            box, e = field(row, p, title, var, monospace=True, width=78, height=32)
            if maxed:
                e.configure(state="disabled", text_color=p["muted"])
            box.pack(side="left", padx=(0, 10))
            self.pos_vars[k] = var
        mx = tk.BooleanVar(value=maxed)
        sw = switch(row, p, "", mx, command=lambda: self._set_state("maximized" if mx.get() else "normal"))
        sw.configure(width=44)
        sw.pack(side="right", pady=(18, 0))
        label(row, p, "Maximized", font=font(13)).pack(side="right", padx=(0, 10), pady=(18, 0))

    def _pixels(self, a: dict) -> dict:
        """The app's rect in pixels relative to its monitor's usable area (what the fields show)."""
        if not self.monitors:
            return {"x": 0, "y": 0, "w": 0, "h": 0}
        mon, r = target_rect(a, self.monitors)
        return {"x": r.left - mon.work.left, "y": r.top - mon.work.top, "w": r.width, "h": r.height}

    def _app_card(self, parent) -> None:
        p, a, i = self.pal, self.app, self.ai
        outer = ctk.CTkFrame(parent, fg_color=p["panel"], corner_radius=16, border_width=1, border_color=p["line"])
        outer.pack(fill="x", pady=(0, 16))
        head = ctk.CTkFrame(outer, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(14, 0))
        ctk.CTkLabel(head, text=str(i + 1), width=24, height=24, corner_radius=12, fg_color=app_color(i),
                     text_color=APP_INK, font=mono(12, "bold")).pack(side="left", padx=(0, 10))
        label(head, p, a["name"] or "App", font=font(15, "bold")).pack(side="left")
        for name, cmd, tip, kind in (("trash", self.del_app, "Remove app", "danger"),
                                     ("down", lambda: self.move_app(1), "Move down", "ghost"),
                                     ("up", lambda: self.move_app(-1), "Move up", "ghost")):
            b = button(head, p, "", cmd, kind, icon_name=name, icon_size=16, width=30, height=30)
            b.pack(side="right")
            Tooltip(b, lambda t=tip: t, p)

        grid = ctk.CTkFrame(outer, fg_color="transparent")
        grid.pack(fill="x", padx=18, pady=(12, 16))
        for c in range(3):
            grid.columnconfigure(c, weight=1, uniform="f")

        def set_key(key, redraw=False):
            def f(v):
                a[key] = v
                self.changed()
                if redraw:
                    self.canvas.redraw()
            return f

        def text_field(r, c, title, key, monospace=False, span=1, placeholder=""):
            var = tk.StringVar(value=a.get(key, ""))
            var.trace_add("write", lambda *_: set_key(key, key == "name")(var.get()))
            box, _e = field(grid, p, title, var, monospace=monospace, placeholder_text=placeholder)
            box.grid(row=r, column=c, columnspan=span, sticky="ew", padx=(0 if c == 0 else 6, 0 if c + span == 3 else 6),
                     pady=(0, 12))
            return var

        text_field(0, 0, "Name", "name")
        mon_box = ctk.CTkFrame(grid, fg_color="transparent")
        label(mon_box, p, "Monitor", "caps").pack(anchor="w", pady=(0, 5))
        names = [self._monitor_name(m) for m in self.monitors] or ["(none)"]
        mon = option_menu(mon_box, p, names, command=self._on_monitor_pick)
        mon.pack(fill="x")
        if self.monitors:
            mon.set(self._monitor_name(resolve_monitor(self.monitors, a["monitor"], a["monitor_index"])))
        mon_box.grid(row=0, column=1, sticky="ew", padx=6, pady=(0, 12))
        wait_box = ctk.CTkFrame(grid, fg_color="transparent")
        label(wait_box, p, "Wait up to", "caps").pack(anchor="w", pady=(0, 5))
        auto = "Automatic (2 min)" if Switcher(self.cfg).timeout_for(dict(a, max_wait=0)) >= 60 else "Automatic (20 s)"
        wait_labels = [auto if v == 0 else t for t, v in WAIT_CHOICES]
        wait = option_menu(wait_box, p, wait_labels,
                           command=lambda v: (a.__setitem__("max_wait", float(WAIT_CHOICES[wait_labels.index(v)][1])),
                                              self.changed()))
        wait.pack(fill="x")
        cur = next((j for j, (_, v) in enumerate(WAIT_CHOICES) if v == int(a.get("max_wait") or 0)), 0)
        wait.set(wait_labels[cur])
        wait_box.grid(row=0, column=2, sticky="ew", padx=(6, 0), pady=(0, 12))

        prog = ctk.CTkFrame(grid, fg_color="transparent")
        label(prog, p, "Program", "caps").pack(anchor="w", pady=(0, 5))
        prow = ctk.CTkFrame(prog, fg_color="transparent")
        prow.pack(fill="x")
        self.path_var = tk.StringVar(value=a["path"])
        self.path_var.trace_add("write", lambda *_: set_key("path")(self.path_var.get()))
        entry(prow, p, self.path_var, monospace=True).pack(side="left", fill="x", expand=True)
        button(prow, p, "Browse", self.browse_app_path, "outline", width=84).pack(side="left", padx=(8, 0))
        if a.get("urls"):
            button(prow, p, f"Websites ({len(a['urls'])})", self.edit_websites, "outline",
                   width=120).pack(side="left", padx=(8, 0))
        prog.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(0, 12))

        text_field(2, 0, "Arguments", "args", monospace=True, placeholder="None")
        text_field(2, 1, "Window exe", "match_exe", monospace=True)
        text_field(2, 2, "Title contains", "match_title", monospace=True, placeholder="Any")

        opts = ctk.CTkFrame(grid, fg_color="transparent")
        opts.grid(row=3, column=0, columnspan=3, sticky="ew")
        for key, text in (("always_launch", "Always open a new window"), ("focus", "Focus it when done")):
            var = tk.BooleanVar(value=bool(a.get(key)))
            switch(opts, p, text, var, command=lambda k=key, v=var: set_key(k)(bool(v.get()))).pack(side="left",
                                                                                                    padx=(0, 22))
        pause_labels = [t for t, _ in PAUSE_CHOICES]
        pause = option_menu(opts, p, pause_labels, width=110,
                            command=lambda v: (a.__setitem__("wait_seconds",
                                                             float(PAUSE_CHOICES[pause_labels.index(v)][1])),
                                               self.changed()))
        pause.set(next((t for t, v in PAUSE_CHOICES if v == int(a.get("wait_seconds") or 0)), "No pause"))
        pause.pack(side="right")
        label(opts, p, "Then", "muted").pack(side="right", padx=(0, 8))

    def _monitor_name(self, m) -> str:
        return f"{m.index + 1} · {'Main' if m.primary else 'Monitor'} ({m.rect.width}×{m.rect.height})"

    def _pick_app(self, i: int) -> None:
        self.ai = i
        self.render_main()

    def _add_menu(self, anchor_widget) -> None:
        p = self.pal
        menu = tk.Menu(self.root, tearoff=False, bg=p["panel"], fg=p["text"], activebackground=p["accent"],
                       activeforeground=p["accent_ink"], bd=0, font=px_font(style.SANS, 13))
        menu.add_command(label="  Installed app...", command=self.add_app_installed)
        menu.add_command(label="  Websites...", command=self.add_websites)
        menu.add_command(label="  From an open window...", command=self.add_app_window)
        menu.add_command(label="  Program file...", command=self.add_app_file)
        try:
            menu.tk_popup(anchor_widget.winfo_rootx(), anchor_widget.winfo_rooty() + anchor_widget.winfo_height())
        finally:
            menu.grab_release()

    def _on_pos_edit(self, key: str) -> None:
        if self._pos_updating or not self.app or not self.monitors:
            return
        try:
            v = float(self.pos_vars[key].get())
        except ValueError:
            return
        mon = resolve_monitor(self.monitors, self.app["monitor"], self.app["monitor_index"])
        size = mon.work.width if key in ("x", "w") else mon.work.height
        self.app[key] = min(max(v / max(size, 1), 0.0), 1.0)
        self.changed()
        self.canvas.redraw()

    def _on_monitor_pick(self, value: str) -> None:
        m = next((m for m in self.monitors if self._monitor_name(m) == value), None)
        if m and self.app:
            self.app["monitor"], self.app["monitor_index"] = m.device, m.index
            self.changed("main deck")

    def _set_state(self, state: str) -> None:
        if self.app:
            self.app["state"] = state
            self.changed("main deck")

    def _on_canvas_select(self, i: int) -> None:
        if i >= 0 and i != self.ai:
            self.ai = i
            self._render_on_release = True

    def _on_canvas_change(self, i: int) -> None:
        # Called after a drag ends, or from double-click / the right-click menu: never mid-drag.
        self.ai = i
        self.changed()
        self._render_on_release = False
        self.root.after(1, lambda: (self.render_main(), self.render_deck()))

    def _canvas_released(self, _e=None) -> None:
        if self._render_on_release:
            self._render_on_release = False
            self.root.after(1, self.render_main)

    # ------------------------------------------------------------------ wallpaper
    def render_wallpaper(self, body) -> None:
        p = self.pal
        lst = card(body, p, "Wallpapers for this mode",
                   "Monitor numbers here are Wallpaper Engine's own (0 = its first monitor).")
        wps = self.mode["wallpapers"]
        if not wps:
            label(lst, p, "No wallpaper set - the current one stays.", "faint").pack(anchor="w")
        mon_values = ["Wallpaper Engine decides"] + [f"Monitor {i}" for i in range(max(len(self.monitors), 1))]
        for i, wp in enumerate(wps):
            row = ctk.CTkFrame(lst, fg_color=p["card_hover"], corner_radius=8)
            row.pack(fill="x", pady=3)
            icon = "♫" if wp["type"] == "playlist" else "◩"
            label(row, p, icon, font=font(18), width=34, anchor="center").pack(side="left", padx=(8, 4), pady=8)
            txt = ctk.CTkFrame(row, fg_color="transparent")
            txt.pack(side="left", fill="x", expand=True)
            title = wp["value"] if wp["type"] == "playlist" else (
                self._wallpaper_title(wp["value"]) or os.path.basename(os.path.dirname(wp["value"])) or wp["value"])
            label(txt, p, title, font=font(13, "bold")).pack(anchor="w")
            label(txt, p, "Playlist" if wp["type"] == "playlist" else wp["value"], "faint").pack(anchor="w")
            button(row, p, "✕", lambda i=i: self.del_wallpaper(i), "ghost", width=34).pack(side="right", padx=6)
            om = option_menu(row, p, mon_values, width=190,
                             command=lambda v, wp=wp: self._set_wp_monitor(wp, v, mon_values))
            om.set(mon_values[min(wp["monitor"] + 1, len(mon_values) - 1)])
            om.pack(side="right", padx=4)
        btns = ctk.CTkFrame(lst, fg_color="transparent")
        btns.pack(fill="x", pady=(10, 0))
        button(btns, p, "From my library", self.add_wallpaper_library, "primary", icon_name="plus").pack(side="left")
        button(btns, p, "File", self.add_wallpaper_file, "outline", icon_name="plus", width=90).pack(side="left", padx=6)
        button(btns, p, "Playlist", self.add_wallpaper_playlist, "outline", icon_name="plus", width=110).pack(side="left")
        if not wallpaper.resolve_exe(self.cfg.get("wallpaper_engine_path", "")):
            warn = card(body, p, "Wallpaper Engine not found")
            label(warn, p, "Set where wallpaper64.exe is in Settings → Wallpaper Engine.", "muted").pack(anchor="w")
            button(warn, p, "Open settings", lambda: self.open_settings("wallpaper"), "secondary",
                   width=130).pack(anchor="w", pady=(8, 0))

    def _set_wp_monitor(self, wp: dict, value: str, values: list[str]) -> None:
        wp["monitor"] = values.index(value) - 1
        self.changed()

    @staticmethod
    def _wallpaper_title(path: str) -> str:
        if os.path.basename(path).lower() != "project.json":
            return ""
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                return str(json.load(f).get("title", ""))
        except (OSError, ValueError):
            return ""

    def add_wallpaper_library(self):
        we = wallpaper.resolve_exe(self.cfg.get("wallpaper_engine_path", ""))
        WallpaperPicker(self.root, self.pal, we, self.monitors, self._add_wallpaper)

    def _add_wallpaper(self, entry_: dict):
        self.mode["wallpapers"].append(entry_)
        self.changed("main")

    def add_wallpaper_file(self):
        path = filedialog.askopenfilename(title="Choose a wallpaper (project.json, video, web page...)")
        if path:
            self._add_wallpaper({"type": "wallpaper", "value": os.path.normpath(path), "monitor": -1})

    def add_wallpaper_playlist(self):
        name = ask_text(self.root, self.pal, "Playlist", "Wallpaper Engine playlist name")
        if name:
            self._add_wallpaper({"type": "playlist", "value": name, "monitor": -1})

    def del_wallpaper(self, i: int):
        del self.mode["wallpapers"][i]
        self.changed("main")

    # ------------------------------------------------------------------ notifications
    def render_notify(self, body) -> None:
        p = self.pal
        c = card(body, p, "Do Not Disturb")
        var = tk.StringVar(value=self.mode["dnd"])
        for key, title, desc in DND_OPTIONS:
            sel = key == self.mode["dnd"]
            row = ctk.CTkFrame(c, fg_color=p["select"] if sel else p["card_hover"], corner_radius=8,
                               border_width=2 if sel else 0, border_color=p["accent"])
            row.pack(fill="x", pady=4)
            rb = ctk.CTkRadioButton(row, text="", variable=var, value=key, width=24,
                                    fg_color=p["accent"], hover_color=p["accent_hover"],
                                    command=lambda k=key: self._set_dnd(k))
            rb.pack(side="left", padx=(14, 4), pady=12)
            txt = ctk.CTkFrame(row, fg_color="transparent")
            txt.pack(side="left", fill="x", expand=True, padx=(0, 12), pady=6)
            t1 = label(txt, p, title, font=font(14, "bold"))
            t1.pack(anchor="w")
            t2 = label(txt, p, desc, "muted")
            t2.pack(anchor="w")
            for w in (row, txt, t1, t2):
                w.bind("<Button-1>", lambda e, k=key: self._set_dnd(k))
        tip = card(body, p, "Let Discord (or any app) through")
        label(tip, p, "Choose 'Priority only' above, then add the apps you want to hear from to Windows' "
                      "priority list.", "muted", wraplength=640, justify="left").pack(anchor="w")
        button(tip, p, "Open Windows priority list", self.open_priority_settings, "secondary",
               width=210).pack(anchor="w", pady=(10, 0))

    def _set_dnd(self, key: str) -> None:
        self.mode["dnd"] = key
        self.changed("main")

    def open_priority_settings(self):
        if sys.platform == "win32":
            winapi.open_uri("ms-settings:notifications")
        else:
            messagebox.showinfo("Priority notifications", "Opens Windows Settings > Notifications.")

    # ------------------------------------------------------------------ auto-switch
    def render_auto(self, body) -> None:
        p = self.pal
        auto = self.mode["auto"]
        t = card(body, p, "At these times")
        if not auto["times"]:
            label(t, p, "No times set.", "faint").pack(anchor="w")
        for i, item in enumerate(auto["times"]):
            row = ctk.CTkFrame(t, fg_color=p["card_hover"], corner_radius=8)
            row.pack(fill="x", pady=3)
            label(row, p, item["time"], font=font(18, "bold"), width=80).pack(side="left", padx=(14, 6), pady=8)
            label(row, p, self._days_label(item["days"]), "muted").pack(side="left")
            button(row, p, "✕", lambda i=i: self.del_time(i), "ghost", width=34).pack(side="right", padx=6)
        button(t, p, "Add a time", self.add_time, "primary", icon_name="plus", width=140).pack(anchor="w", pady=(10, 0))

        a = card(body, p, "When a program starts", "One program per line, e.g. steam.exe or "
                 "VALORANT-Win64-Shipping.exe")
        box = textbox(a, p, 110)
        box.pack(fill="x")
        box.insert("1.0", "\n".join(auto["apps"]))
        box.bind("<KeyRelease>", lambda e: self._save_lines(box, auto, "apps"))
        button(a, p, "Pick a running program", self.pick_trigger_program, "secondary",
               width=190).pack(anchor="w", pady=(10, 0))
        var = tk.BooleanVar(value=auto["return_on_close"])
        switch(a, p, "Go back to the previous mode when it closes", var,
               command=lambda: (auto.__setitem__("return_on_close", bool(var.get())), self.changed())
               ).pack(anchor="w", pady=(12, 0))
        label(body, p, "Tip: pause auto-switching any time from the tray icon's menu.", "faint").pack(anchor="w")

    @staticmethod
    def _days_label(days: list[int]) -> str:
        if days == list(range(7)):
            return "Every day"
        if days == list(range(5)):
            return "Weekdays"
        if days == [5, 6]:
            return "Weekends"
        return ", ".join(config.DAYS[d] for d in days)

    def add_time(self):
        def done(e):
            self.mode["auto"]["times"].append(e)
            self.mode["auto"]["times"].sort(key=lambda t: t["time"])
            self.changed("main")
        TimeDialog(self.root, self.pal, done)

    def del_time(self, i: int):
        del self.mode["auto"]["times"][i]
        self.changed("main")

    def pick_trigger_program(self):
        def done(exes):
            have = {x.lower() for x in self.mode["auto"]["apps"]}
            self.mode["auto"]["apps"] += [e for e in exes if e.lower() not in have]
            self.changed("main")
        ProgramPicker(self.root, self.pal, done)

    def _save_lines(self, box: ctk.CTkTextbox, target: dict, key: str) -> None:
        target[key] = [ln.strip() for ln in box.get("1.0", "end").splitlines() if ln.strip()]
        self.changed()

    # ------------------------------------------------------------------ entering / leaving
    def _lines_card(self, body, title: str, subtitle: str, key: str, height: int = 80):
        c = card(body, self.pal, title, subtitle)
        box = textbox(c, self.pal, height)
        box.pack(fill="x")
        box.insert("1.0", "\n".join(self.mode[key]))
        box.bind("<KeyRelease>", lambda e: self._save_lines(box, self.mode, key))
        return c

    def render_enter(self, body) -> None:
        self._lines_card(body, "Close these programs", "One exe name per line, e.g. steam.exe", "close_on_enter")
        self._lines_card(body, "Run commands", "One per line, e.g.  start https://music.youtube.com", "commands")
        c = self._lines_card(body, "Send web requests", "One URL per line ('POST url' for a POST). Starts Alexa "
                             "routines, IFTTT applets, Home Assistant scenes...", "webhooks")
        button(c, self.pal, "How to trigger Alexa", self.alexa_help, "secondary", width=170).pack(anchor="w", pady=(10, 0))

    def render_leave(self, body) -> None:
        p = self.pal
        c = card(body, p, "Windows")
        var = tk.BooleanVar(value=self.mode["close_apps_on_exit"])
        switch(c, p, "Close the windows this mode opened", var,
               command=lambda: (self.mode.__setitem__("close_apps_on_exit", bool(var.get())), self.changed())
               ).pack(anchor="w")
        label(c, p, "Apps the next mode also uses stay open. Apps that hide in the tray (Discord, Spotify...) "
                    "are fully quit.", "faint", wraplength=640, justify="left").pack(anchor="w", pady=(6, 0))
        self._lines_card(body, "Run commands", "One per line", "leave_commands")
        c = self._lines_card(body, "Send web requests", "e.g. a 'goodnight' Alexa routine", "leave_webhooks")
        button(c, p, "How to trigger Alexa", self.alexa_help, "secondary", width=170).pack(anchor="w", pady=(10, 0))

    def alexa_help(self):
        messagebox.showinfo("Trigger Alexa from a mode", (
            "Alexa can't be controlled directly from a PC, but a free service called Voice Monkey "
            "can start an Alexa routine from a web link:\n\n"
            "1. Enable the 'Voice Monkey' skill in the Alexa app and sign in at voicemonkey.io.\n"
            "2. Create a 'monkey' (a virtual device), e.g. 'gaming-mode'.\n"
            "3. In the Alexa app, make a routine: When -> Smart Home -> that monkey; then add "
            "what Alexa should do (lights, music, an announcement...).\n"
            "4. In Voice Monkey's dashboard, copy the trigger URL for the monkey and paste it "
            "into 'Send web requests'.\n\n"
            "Any other web link works the same way (IFTTT webhooks, Home Assistant, etc.)."))

    # ------------------------------------------------------------------ mode settings
    def render_mode(self, body) -> None:
        p, m = self.pal, self.mode
        c = card(body, p, "Name")
        var = tk.StringVar(value=m["name"])

        def set_name(*_):
            m["name"] = var.get()
            self.changed("deck")
        var.trace_add("write", set_name)
        entry(c, p, var).pack(fill="x")

        c = card(body, p, "Colour")
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(anchor="w")
        current = mode_color(m, self.mi)
        for col in MODE_COLORS:
            ctk.CTkButton(row, text="✓" if col == current else "", width=34, height=34, corner_radius=17,
                          fg_color=col, hover_color=col, text_color="#ffffff", font=font(14, "bold"),
                          border_width=3 if col == current else 0, border_color=p["text"],
                          command=lambda col=col: self._set_color(col)).pack(side="left", padx=3)

        c = card(body, p, "Jump-to hotkey", "Switches straight to this mode.")
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(fill="x")
        hk = tk.StringVar(value=m["hotkey"])

        def set_hk(*_):
            m["hotkey"] = hk.get().strip()
            self.changed("deck")
        hk.trace_add("write", set_hk)
        entry(row, p, hk, width=240).pack(side="left")
        button(row, p, "Record", lambda: record_hotkey(self.root, p, hk.set), "secondary",
               width=80).pack(side="left", padx=6)
        auto = config.number_hotkey(self.mi) if self.cfg.get("number_hotkeys", True) else ""
        if auto:
            label(c, p, f"Leave empty to use {pretty_hotkey(auto)}", "faint").pack(anchor="w", pady=(6, 0))

        c = card(body, p, "Order & copies")
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(anchor="w")
        button(row, p, "Move up", lambda: self.move_mode(-1), "secondary", width=100).pack(side="left")
        button(row, p, "Move down", lambda: self.move_mode(1), "secondary", width=100).pack(side="left", padx=6)
        button(row, p, "Duplicate", self.dup_mode, "secondary", width=100).pack(side="left")

        c = card(body, p, "Delete mode")
        label(c, p, "Gone for good once you save.", "faint").pack(anchor="w")
        button(c, p, "Delete this mode", self.del_mode, "danger", width=150).pack(anchor="w", pady=(8, 0))

    def _set_color(self, col: str):
        self.mode["color"] = col
        self.changed("deck main")

    # ================================================================== settings page
    def open_settings(self, page: str = "") -> None:
        self.settings_open = True
        if page:
            self.settings_page = page
        self.build()

    def close_settings(self) -> None:
        self.settings_open = False
        self.build()

    def build_settings(self) -> None:
        p, s = self.pal, ui.SCALE
        nav = ctk.CTkFrame(self.root, fg_color=p["panel"], corner_radius=0, width=270)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        tk.Frame(self.root, bg=p["line"], width=1).pack(side="left", fill="y")
        brand = ctk.CTkFrame(nav, fg_color="transparent")
        brand.pack(fill="x", padx=24, pady=(22, 26))
        logo = tk.Canvas(brand, width=int(22 * s), height=int(22 * s), bg=p["panel"], highlightthickness=0)
        k = 22 * s / 24
        round_rect(logo, 2 * k, 2 * k, 15 * k, 15 * k, 3 * k, fill=p["accent"], outline="")
        round_outline(logo, 9 * k, 9 * k, 22 * k, 22 * k, 3 * k, fill=p["text"], width=max(1, round(2 * k)))
        logo.pack(side="left", padx=(0, 10))
        label(brand, p, "Settings", font=font(16, "bold")).pack(side="left")
        self.settings_nav = {}
        for key, text in SETTINGS_PAGES:
            b = ctk.CTkButton(nav, text=text, anchor="w", height=38, corner_radius=8, font=font(14),
                              command=lambda k=key: self._settings_select(k))
            b.pack(fill="x", padx=14, pady=1)
            self.settings_nav[key] = b
        self._paint_settings_nav()

        content = ctk.CTkFrame(self.root, fg_color=p["bg"], corner_radius=0)
        content.pack(side="left", fill="both", expand=True)
        self.settings_content_host = content
        self.settings_body = ctk.CTkScrollableFrame(content, fg_color=p["bg"], width=720,
                                                    scrollbar_button_color=p["line"],
                                                    scrollbar_button_hover_color=p["muted"])
        self.settings_body.pack(side="left", fill="y", padx=(48, 0), pady=(28, 0))
        close = ctk.CTkFrame(content, fg_color="transparent")
        close.place(relx=1.0, x=-28, y=24, anchor="ne")
        ctk.CTkButton(close, text="", image=icon("x", p["muted"], 16), width=38, height=38, corner_radius=19,
                      fg_color="transparent", border_width=1, border_color=p["line"], hover_color=p["panel2"],
                      command=self.close_settings).pack()
        label(close, p, "ESC", font=mono(10, "bold"), text_color=p["muted"], anchor="center").pack(pady=(4, 0))
        self.render_settings_page()
        if self.dirty:
            self.show_unsaved_bar()

    def _paint_settings_nav(self) -> None:
        p = self.pal
        for key, b in self.settings_nav.items():
            on = key == self.settings_page
            b.configure(fg_color=p["panel2"] if on else "transparent", hover_color=p["panel2"],
                        text_color=p["text"] if on else p["muted"], font=font(14, "bold" if on else "normal"),
                        border_width=1 if on else 0, border_color=p["line"])

    def _settings_select(self, key: str) -> None:
        self.settings_page = key
        self._paint_settings_nav()
        self.render_settings_page()

    def render_settings_page(self) -> None:
        p, b = self.pal, self.settings_body
        for w in b.winfo_children():
            w.destroy()
        label(b, p, dict(SETTINGS_PAGES)[self.settings_page], "title").pack(anchor="w", pady=(0, 18))
        getattr(self, f"settings_{self.settings_page}")(b)
        ctk.CTkFrame(b, fg_color="transparent", height=80).pack()

    def _global_switch(self, parent, key: str, text: str, default=True):
        var = tk.BooleanVar(value=bool(self.cfg.get(key, default)))
        switch(parent, self.pal, text, var,
               command=lambda: (self.cfg.__setitem__(key, bool(var.get())), self.changed())).pack(anchor="w", pady=4)

    def _hotkey_field(self, parent, title: str, key: str):
        c = card(parent, self.pal, title)
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(fill="x")
        var = tk.StringVar(value=self.cfg.get(key, ""))
        var.trace_add("write", lambda *_: (self.cfg.__setitem__(key, var.get().strip()), self.changed()))
        entry(row, self.pal, var, width=260).pack(side="left")
        button(row, self.pal, "Record", lambda: record_hotkey(self.root, self.pal, var.set), "secondary",
               width=80).pack(side="left", padx=6)

    def settings_hotkeys(self, b):
        self._hotkey_field(b, "Next mode", "hotkey")
        self._hotkey_field(b, "Previous mode", "previous_hotkey")
        c = card(b, self.pal, "Jump to a mode")
        self._global_switch(c, "number_hotkeys", "Ctrl + Alt + Shift + 1 … 9 jump to modes 1 … 9")
        label(c, self.pal, "A mode's own jump-to hotkey (in Mode settings) replaces its number key.",
              "faint").pack(anchor="w", pady=(4, 0))

    def settings_appearance(self, b):
        p = self.pal
        c = card(b, p, "Theme")
        seg = segmented(c, p, list(config.THEMES.values()), command=self._set_theme)
        seg.pack(anchor="w")
        seg.set(config.THEMES[self.cfg.get("theme", "system")])
        c = card(b, p, "Mode banner", "The bar that slides in from the right when you switch.")
        self._global_switch(c, "show_banner", "Show the banner")
        label(c, p, "STAYS UP FOR (AFTER THE SWITCH)", "caps").pack(anchor="w", pady=(10, 3))
        values = ["1 s", "2 s", "3 s", "5 s"]
        om = option_menu(c, p, values, width=120,
                         command=lambda v: (self.cfg.__setitem__("banner_seconds", float(v[:-2])), self.changed()))
        om.set(f"{self.cfg.get('banner_seconds', 2):g} s")
        om.pack(anchor="w")

    def _set_theme(self, value: str):
        self.cfg["theme"] = next(k for k, v in config.THEMES.items() if v == value)
        self.dirty = True
        self.root.title("ModeSwitch • unsaved changes")
        self.build()

    def settings_behavior(self, b):
        p = self.pal
        c = card(b, p, "Startup")
        var = tk.BooleanVar(value=self.autostart)

        def set_auto():
            self.autostart = bool(var.get())
            self.changed()
        switch(c, p, "Start ModeSwitch when I sign in to Windows", var, command=set_auto).pack(anchor="w")
        c = card(b, p, "Closing apps")
        self._global_switch(c, "quit_tray_apps", "Fully quit apps that hide in the tray (Discord, Spotify, Steam...)")
        c = card(b, p, "Undo", "Switch straight back within this time to restore what was just closed.")
        undo_vals = {"Off": 0, "5 seconds": 5, "10 seconds": 10, "30 seconds": 30, "1 minute": 60}
        om = option_menu(c, p, list(undo_vals), width=160,
                         command=lambda v: (self.cfg.__setitem__("undo_seconds", undo_vals[v]), self.changed()))
        om.set(next((k for k, v in undo_vals.items() if v == self.cfg.get("undo_seconds", 10)), "10 seconds"))
        om.pack(anchor="w")
        c = card(b, p, "Waiting for games", "How long to wait for a game's window before giving up.")
        game_vals = {"30 seconds": 30, "1 minute": 60, "2 minutes": 120, "5 minutes": 300}
        om = option_menu(c, p, list(game_vals), width=160,
                         command=lambda v: (self.cfg.__setitem__("game_wait", game_vals[v]), self.changed()))
        om.set(next((k for k, v in game_vals.items() if v == self.cfg.get("game_wait", 120)), "2 minutes"))
        om.pack(anchor="w")

    def settings_wallpaper(self, b):
        p = self.pal
        c = card(b, p, "wallpaper64.exe", "Found automatically if it's installed through Steam.")
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(fill="x")
        var = tk.StringVar(value=self.cfg.get("wallpaper_engine_path", ""))
        var.trace_add("write", lambda *_: (self.cfg.__setitem__("wallpaper_engine_path", var.get().strip()),
                                           self.changed()))
        entry(row, p, var).pack(side="left", fill="x", expand=True)

        def browse():
            path = filedialog.askopenfilename(title="Find wallpaper64.exe", filetypes=[("Programs", "*.exe")])
            if path:
                var.set(os.path.normpath(path))

        def detect():
            found = wallpaper.find_wallpaper_engine()
            if found:
                var.set(found)
            else:
                messagebox.showinfo("Wallpaper Engine", "Couldn't find it - use Browse.")
        button(row, p, "Browse", browse, "secondary", width=80).pack(side="left", padx=6)
        button(row, p, "Detect", detect, "secondary", width=80).pack(side="left")

    def settings_about(self, b):
        p = self.pal
        c = card(b, p, f"ModeSwitch {__version__}")
        label(c, p, f"Settings file:  {config.config_path()}", "muted").pack(anchor="w")
        label(c, p, f"Log file:  {config.log_path()}", "muted").pack(anchor="w", pady=(2, 0))
        button(c, p, "Open settings folder", lambda: self._open_path(config.home_dir()), "secondary",
               width=170).pack(anchor="w", pady=(10, 0))

    @staticmethod
    def _open_path(path: str):
        if sys.platform == "win32":
            os.startfile(path)

    # ================================================================== modes
    def add_mode(self):
        name = ask_text(self.root, self.pal, "New mode", "Name of the new mode")
        if not name:
            return
        self.cfg["modes"].append(config.normalize_mode({"name": name}))
        self.mi = len(self.cfg["modes"]) - 1
        self.ai = -1
        self.section = "apps"
        self.settings_open = False
        self.dirty = True
        self.root.title("ModeSwitch • unsaved changes")
        self.build()

    def dup_mode(self):
        m = copy.deepcopy(self.mode)
        m["name"] += " copy"
        m["hotkey"] = ""
        m["color"] = ""
        self.cfg["modes"].insert(self.mi + 1, m)
        self.mi += 1
        self.changed("deck tabs main")

    def del_mode(self):
        if not messagebox.askyesno("Delete mode", f"Delete the mode '{self.mode['name']}'?"):
            return
        del self.cfg["modes"][self.mi]
        self.mi = min(self.mi, len(self.cfg["modes"]) - 1)
        self.ai = 0 if self.mode and self.mode["apps"] else -1
        self.section = "apps"
        self.changed("deck tabs main")

    def move_mode(self, step: int):
        j = self.mi + step
        modes = self.cfg["modes"]
        if 0 <= j < len(modes):
            modes[self.mi], modes[j] = modes[j], modes[self.mi]
            self.mi = j
            self.changed("deck tabs main")

    # ================================================================== apps
    def _new_app(self, **kw) -> dict:
        n = len(self.mode["apps"])
        primary = next((m for m in self.monitors if m.primary), self.monitors[0] if self.monitors else None)
        base = {"x": 0.5 if n % 2 else 0.0, "y": 0.0, "w": 0.5, "h": 1.0}
        if primary:
            base.update(monitor=primary.device, monitor_index=primary.index)
        base.update(kw)
        return config.normalize_app(base)

    def _add_apps(self, apps: list[dict]):
        self.mode["apps"].extend(apps)
        self.ai = len(self.mode["apps"]) - 1
        self.section = "apps"
        self.changed("main")

    def add_app_installed(self):
        InstalledAppPicker(self.root, self.pal, lambda picks: self._add_apps(
            [self._new_app(name=a.name, path=a.path, args=a.args, match_exe=a.match_exe,
                           match_title=a.match_title) for a in picks]))

    def add_websites(self):
        WebsitesDialog(self.root, self.pal, lambda d: self._add_apps([self._new_app(**d)]))

    def edit_websites(self):
        app = self.app

        def done(d):
            app.update(d)
            self.changed("main")
        WebsitesDialog(self.root, self.pal, done, app if app.get("urls") else None)

    def add_app_window(self):
        WindowPicker(self.root, self.pal, self._picked_windows)

    def _picked_windows(self, wins):
        apps = []
        for w in wins:
            m = monitor_for_rect(self.monitors, w.rect) if self.monitors else None
            name = w.title.split(" - ")[-1].strip() if " - " in w.title else os.path.splitext(w.exe)[0]
            app = {"name": name or w.exe, "path": w.path, "match_exe": w.exe,
                   "state": "maximized" if w.maximized else "normal"}
            if w.exe.lower() == "applicationframehost.exe":  # Microsoft Store apps
                app.update(path="", match_title=w.title)
            if m:
                x, y, ww, hh = rect_to_fraction(m.work, w.rect)
                app.update(monitor=m.device, monitor_index=m.index, x=x, y=y, w=ww, h=hh)
            apps.append(self._new_app(**app))
        self._add_apps(apps)

    def add_app_file(self):
        path = filedialog.askopenfilename(
            title="Choose a program or shortcut",
            filetypes=[("Programs and shortcuts", "*.exe *.lnk *.url *.bat *.cmd"), ("All files", "*.*")])
        if not path:
            return
        path = os.path.normpath(path)
        exe, args = "", ""
        if path.lower().endswith(".exe"):
            exe = os.path.basename(path)
        elif path.lower().endswith(".lnk"):
            target, args = winapi.resolve_shortcut(path)
            if target.lower().endswith(".exe") and os.path.isfile(target):
                path, exe = target, os.path.basename(target)
        self._add_apps([self._new_app(name=os.path.splitext(os.path.basename(path))[0], path=path,
                                      args=args, match_exe=exe)])

    def browse_app_path(self):
        path = filedialog.askopenfilename(title="Choose a program",
                                          filetypes=[("Programs", "*.exe *.lnk *.url"), ("All files", "*.*")])
        if path:
            self.path_var.set(os.path.normpath(path))
            if path.lower().endswith(".exe") and not self.app.get("match_exe"):
                self.app["match_exe"] = os.path.basename(path)
                self.changed("main")

    def del_app(self):
        del self.mode["apps"][self.ai]
        self.ai = min(self.ai, len(self.mode["apps"]) - 1)
        self.changed("main")

    def move_app(self, step: int):
        apps = self.mode["apps"]
        j = self.ai + step
        if 0 <= j < len(apps):
            apps[self.ai], apps[j] = apps[j], apps[self.ai]
            self.ai = j
            self.changed("main")

    def capture(self):
        wins = winapi.list_windows()
        claimed, got, missing = set(), 0, []
        for app in self.mode["apps"]:
            match = sorted((w for w in wins if window_matches(w, app) and w.hwnd not in claimed),
                           key=lambda w: -(w.rect.width * w.rect.height))
            if not match:
                missing.append(app["name"])
                continue
            w = match[0]
            claimed.add(w.hwnd)
            m = monitor_for_rect(self.monitors, w.rect)
            app["monitor"], app["monitor_index"] = m.device, m.index
            app["state"] = "maximized" if w.maximized else "minimized" if w.minimized else "normal"
            if app["state"] == "normal":
                app["x"], app["y"], app["w"], app["h"] = rect_to_fraction(m.work, w.rect)
            got += 1
        self.changed("main")
        msg = f"Copied the positions of {got} app(s)."
        if missing:
            msg += "\n\nNot open right now: " + ", ".join(missing)
        messagebox.showinfo("Positions copied", msg)

    def redetect(self):
        self.monitors = winapi.get_monitors()
        self.render_main()

    # ================================================================== save / test
    def hotkey_problems(self) -> list[str]:
        problems, seen = [], {}
        named = [("Next mode", self.cfg.get("hotkey", "")), ("Previous mode", self.cfg.get("previous_hotkey", ""))]
        named += [(f"Mode '{m['name']}'", config.effective_mode_hotkey(self.cfg, i))
                  for i, m in enumerate(self.cfg["modes"])]
        for who, combo in named:
            if not combo.strip():
                continue
            try:
                key = normalize_hotkey(combo)
            except ValueError as e:
                problems.append(f"{who}: {e}")
                continue
            if key in seen:
                problems.append(f"{who} and {seen[key]} both use {key}")
            seen[key] = who
        return problems

    def save(self) -> bool:
        problems = self.hotkey_problems()
        if problems:
            messagebox.showerror("Hotkey problem", "Fix these before saving:\n\n" + "\n".join(problems))
            return False
        try:
            config.save(self.cfg)
            if sys.platform == "win32":
                from .daemon import autostart_command
                winapi.set_autostart(self.autostart, autostart_command())
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Save failed", str(e))
            return False
        self.dirty = False
        self.root.title("ModeSwitch")
        self.hide_unsaved_bar()
        if sys.platform == "win32" and not winapi.background_app_running():
            from .daemon import start_background_app
            start_background_app()
            if not self.settings_open:
                self.root.after(1500, self.render_top)
        if not self.settings_open:
            self.render_main()
        return True

    def reset(self) -> None:
        self.cfg = config.load()
        self.autostart = winapi.get_autostart()
        self.dirty = False
        self.root.title("ModeSwitch")
        self.mi = min(max(self.mi, 0), len(self.cfg["modes"]) - 1)
        self.ai = 0 if self.mode and self.mode["apps"] else -1
        self.build()

    def test_mode(self, launch_apps: bool = True):
        if not self.mode or not self.save():
            return
        mode, cfg, mi = copy.deepcopy(self.mode), copy.deepcopy(self.cfg), self.mi

        def worker():
            try:
                if launch_apps:
                    state = config.load_state()
                    cur = int(state.get("current", -1))
                    prev = cfg["modes"][cur] if 0 <= cur < len(cfg["modes"]) else None
                    prev_windows = [OpenedWindow.from_json(d) for d in state.get("opened", [])]
                    result = Switcher(cfg).apply(mode, prev, prev_windows)
                    config.save_state({"current": mi, "opened": [w.to_json() for w in result.opened]})
                    summary = ", ".join(result.summary) or "done"
                else:
                    _, _, n = Switcher(cfg).place_apps(mode, launch_apps=False)
                    summary = f"arranged {n} open window(s)"
                msg = f"{mode['name']}: {summary}."
            except Exception as e:  # noqa: BLE001
                log.exception("test failed")
                msg = f"Failed: {e}"
            self.root.after(0, lambda: messagebox.showinfo("ModeSwitch", msg))
        threading.Thread(target=worker, daemon=True).start()

    def on_close(self):
        if self.dirty:
            ans = messagebox.askyesnocancel("Unsaved changes", "Save your changes before closing?")
            if ans is None:
                return
            if ans and not self.save():
                return
        self.root.destroy()


def run_editor() -> None:
    winapi.set_dpi_aware()
    fonts.load()
    root = ctk.CTk()
    Editor(root)
    root.mainloop()
