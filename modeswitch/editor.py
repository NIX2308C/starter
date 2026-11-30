"""The ModeSwitch editor: a rail of modes, a sidebar of sections and a content area."""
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

from . import __version__, config, palettes, style, ui, wallpaper, winapi
from .config import MODE_COLORS, mode_color
from .dialogs import (InstalledAppPicker, ProgramPicker, TimeDialog, WallpaperPicker, WebsitesDialog,
                      WindowPicker, ask_text, record_hotkey)
from .geometry import monitor_for_rect, rect_to_fraction, resolve_monitor
from .hotkeys import normalize_hotkey
from .layout_canvas import LayoutCanvas
from .style import (NavItem, RailIcon, Tooltip, button, card, entry, font, label, option_menu,
                    segmented, switch, textbox)
from .switcher import OpenedWindow, Switcher, window_matches

log = logging.getLogger(__name__)

SECTIONS = [
    ("apps", "▦", "Apps & layout", "Which apps open, in what order, and where each window goes."),
    ("wallpaper", "◩", "Wallpaper", "Wallpaper Engine wallpapers or playlists for this mode."),
    ("notify", "◉", "Notifications", "Do Not Disturb while this mode is on."),
    ("auto", "↻", "Auto-switch", "Switch to this mode by itself - at set times, or when a program starts."),
    ("enter", "→", "When entering", "Extra things to do when this mode starts."),
    ("leave", "←", "When leaving", "What happens when you switch away from this mode."),
    ("mode", "⚙", "Mode settings", "Name, colour, hotkey and order of this mode."),
]
SETTINGS_PAGES = [("hotkeys", "Hotkeys"), ("appearance", "Appearance"), ("behavior", "Behavior"),
                  ("wallpaper", "Wallpaper Engine"), ("about", "About")]
DND_OPTIONS = [
    ("unchanged", "Don't change", "Leave notifications however they are."),
    ("off", "Off", "All notifications show as normal."),
    ("priority", "Priority only", "Only apps in your Windows priority list get through - e.g. Discord."),
    ("alarms", "Silence everything", "Nothing gets through except alarms."),
]
STATE_NAMES = {"normal": "Normal", "maximized": "Maximized", "minimized": "Minimized"}


def initials(name: str) -> str:
    words = [w for w in name.replace("-", " ").split() if w]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].capitalize() if len(words[0]) > 1 else words[0].upper()
    return (words[0][0] + words[1][0]).upper()


def pretty_hotkey(combo: str) -> str:
    return " + ".join(k.capitalize() for k in combo.split("+")) if combo else ""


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
        root.title("ModeSwitch")
        w = min(1360, int(root.winfo_screenwidth() / max(ui.SCALE, 1) * 0.92))
        h = min(860, int(root.winfo_screenheight() / max(ui.SCALE, 1) * 0.88))
        root.geometry(f"{w}x{h}")
        root.minsize(1080, 640)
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
        """Something in self.cfg changed: show the unsaved bar and optionally re-render parts."""
        if not self.dirty:
            self.dirty = True
            self.root.title("ModeSwitch • unsaved changes")
            self.show_unsaved_bar()
        if self.settings_open:
            return
        if "rail" in rerender:
            self.render_rail()
        if "side" in rerender:
            self.render_sidebar()
        if "main" in rerender:
            self.render_main()

    # ================================================================== skeleton
    def build(self) -> None:
        for w in self.root.winfo_children():
            w.destroy()
        self.unsaved = None
        self.pal = p = palettes.palette(self.cfg.get("theme", "system"))
        ctk.set_appearance_mode(p["name"])
        self.root.configure(fg_color=p["main"])
        self.root.after(20, lambda: style.dark_titlebar(self.root, p))
        if self.settings_open:
            self.build_settings()
            return
        self.rail = tk.Frame(self.root, bg=p["rail"], width=int(72 * ui.SCALE))
        self.rail.pack(side="left", fill="y")
        self.rail.pack_propagate(False)
        self.side = ctk.CTkFrame(self.root, fg_color=p["side"], corner_radius=0, width=250)
        self.side.pack(side="left", fill="y")
        self.side.pack_propagate(False)
        self.main = ctk.CTkFrame(self.root, fg_color=p["main"], corner_radius=0)
        self.main.pack(side="left", fill="both", expand=True)
        self.render_rail()
        self.render_sidebar()
        self.render_main()
        if self.dirty:
            self.show_unsaved_bar()

    # ------------------------------------------------------------------ rail
    def render_rail(self) -> None:
        p = self.pal
        for w in self.rail.winfo_children():
            w.destroy()
        tk.Frame(self.rail, bg=p["rail"], height=8).pack()
        self.rail_icons = []
        for i, m in enumerate(self.cfg["modes"]):
            hk = config.effective_mode_hotkey(self.cfg, i)
            tip = m["name"] + (f"   ({pretty_hotkey(hk)})" if hk else "")
            icon = RailIcon(self.rail, p, ui.SCALE, initials(m["name"]), mode_color(m, i),
                            lambda i=i: self.select_mode(i), tooltip=tip)
            icon.set_selected(i == self.mi)
            icon.pack()
            self.rail_icons.append(icon)
        tk.Frame(self.rail, bg=p["select"], height=2, width=int(32 * ui.SCALE)).pack(pady=6)
        RailIcon(self.rail, p, ui.SCALE, "+", p["green"], self.add_mode, tooltip="Add a mode",
                 kind="add").pack()
        RailIcon(self.rail, p, ui.SCALE, "⚙", p["accent"], self.open_settings, tooltip="Settings",
                 kind="settings").pack(side="bottom", pady=(0, 8))

    # ------------------------------------------------------------------ sidebar
    def render_sidebar(self) -> None:
        p = self.pal
        for w in self.side.winfo_children():
            w.destroy()
        head = ctk.CTkFrame(self.side, fg_color="transparent", height=52)
        head.pack(fill="x")
        head.pack_propagate(False)
        m = self.mode
        self.side_title = label(head, p, m["name"] if m else "No modes yet", "head")
        self.side_title.pack(side="left", padx=16)
        if m:
            hk = config.effective_mode_hotkey(self.cfg, self.mi)
            if hk:
                ctk.CTkLabel(head, text=pretty_hotkey(hk).replace(" + ", "+"), font=font(10, "bold"),
                             fg_color=p["rail"], text_color=p["muted"], corner_radius=4,
                             height=20).pack(side="right", padx=12)
        tk.Frame(self.side, bg=p["divider"], height=2).pack(fill="x")

        # bottom status panel
        panel_bg = p["rail"] if p["name"] == "dark" else p["card_hover"]
        panel = tk.Frame(self.side, bg=panel_bg, height=int(64 * ui.SCALE))
        panel.pack(fill="x", side="bottom")
        panel.pack_propagate(False)
        running = winapi.background_app_running()
        d = int(12 * ui.SCALE)
        dot = tk.Canvas(panel, width=d + 2, height=d + 2, highlightthickness=0, bg=panel_bg)
        dot.create_oval(1, 1, d, d, fill=p["green"] if running else p["faint"], outline="")
        dot.pack(side="left", padx=(14, 8))
        txt = ctk.CTkFrame(panel, fg_color=panel_bg)
        txt.pack(side="left", fill="x", expand=True)
        label(txt, p, "ModeSwitch", font=font(13, "bold"), fg_color=panel_bg).pack(anchor="w")
        label(txt, p, "Running in the tray" if running else "Not running - Save starts it", "faint",
              fg_color=panel_bg).pack(anchor="w")
        test = button(panel, p, "▶", lambda: self.test_mode(True), "secondary", width=36,
                      bg_color=panel_bg)
        test.pack(side="right", padx=(0, 12))
        Tooltip(test, lambda: "Test this mode now", p)

        nav = ctk.CTkFrame(self.side, fg_color="transparent")
        nav.pack(fill="both", expand=True, padx=8, pady=(14, 0))
        label(nav, p, "THIS MODE", "caps").pack(fill="x", padx=8, pady=(0, 4))
        self.nav_items = {}
        for key, icon, text, _ in SECTIONS:
            item = NavItem(nav, p, icon, text, lambda k=key: self.select_section(k))
            item.pack(fill="x", pady=1)
            item.set_selected(key == self.section)
            self.nav_items[key] = item

    def select_section(self, key: str) -> None:
        self.section = key
        for k, item in self.nav_items.items():
            item.set_selected(k == key)
        self.render_main()

    def select_mode(self, i: int) -> None:
        self.mi = i
        self.ai = 0 if self.mode and self.mode["apps"] else -1
        for n, icon in enumerate(self.rail_icons):
            icon.set_selected(n == i)
        self.render_sidebar()
        self.render_main()

    # ------------------------------------------------------------------ main area
    def render_main(self) -> None:
        p = self.pal
        for w in self.main.winfo_children():
            if w is not self.unsaved:
                w.destroy()
        key, _, title, desc = next(s for s in SECTIONS if s[0] == self.section)
        head = ctk.CTkFrame(self.main, fg_color="transparent", height=52)
        head.pack(fill="x")
        head.pack_propagate(False)
        label(head, p, title, "head").pack(side="left", padx=(20, 10))
        tk.Frame(head, bg=p["border"], width=1, height=24).pack(side="left", pady=14)
        label(head, p, desc, "muted").pack(side="left", padx=10)
        self.head_actions = ctk.CTkFrame(head, fg_color="transparent")
        self.head_actions.pack(side="right", padx=12)
        tk.Frame(self.main, bg=p["divider"], height=2).pack(fill="x")
        if not self.mode:
            body = ctk.CTkFrame(self.main, fg_color="transparent")
            body.pack(fill="both", expand=True)
            label(body, p, "No modes yet", "title", anchor="center").pack(pady=(120, 6))
            label(body, p, "Click the + on the left to make your first mode.", "muted", anchor="center").pack()
            return
        if key == "apps":
            self.render_apps()
        else:
            body = ctk.CTkScrollableFrame(self.main, fg_color=p["main"], scrollbar_button_color=p["select"],
                                          scrollbar_button_hover_color=p["faint"])
            body.pack(fill="both", expand=True, padx=(20, 8), pady=(16, 80 if self.dirty else 16))
            getattr(self, f"render_{key}")(body)
        if self.unsaved is not None:
            self.unsaved.lift()

    # ------------------------------------------------------------------ unsaved bar
    def show_unsaved_bar(self) -> None:
        p = self.pal
        host = self.settings_content_host if self.settings_open else self.main
        if self.unsaved is not None and self.unsaved.winfo_exists():
            self.unsaved.lift()
            return
        bar = ctk.CTkFrame(host, fg_color=p["banner_bar"], corner_radius=10, height=56)
        label(bar, p, "Careful — you have unsaved changes!", font=font(13, "bold"),
              text_color="#f2f3f5").pack(side="left", padx=16)
        button(bar, p, "Save changes", self.save, "success", width=120).pack(side="right", padx=(6, 12), pady=10)
        ctk.CTkButton(bar, text="Reset", command=self.reset, fg_color="transparent", hover=False,
                      text_color="#f2f3f5", font=font(13), width=60).pack(side="right")
        bar.place(relx=0.5, rely=1.0, y=-14, anchor="s", relwidth=0.94)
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
        button(self.head_actions, p, "Arrange open windows", lambda: self.test_mode(False), "secondary",
               width=170).pack(side="right")
        body = ctk.CTkFrame(self.main, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=20, pady=(16, 80 if self.dirty else 16))
        left = ctk.CTkScrollableFrame(body, fg_color=p["main"], width=360, scrollbar_button_color=p["select"],
                                      scrollbar_button_hover_color=p["faint"])
        left.pack(side="left", fill="y")
        right = ctk.CTkFrame(body, fg_color="transparent")
        right.pack(side="left", fill="both", expand=True, padx=(16, 0))

        lst = card(left, p, "Apps · opened in this order")
        apps = self.mode["apps"]
        if not apps:
            label(lst, p, "No apps yet. Add the apps this mode should open.", "faint").pack(anchor="w", pady=(0, 8))
        for i, a in enumerate(apps):
            self._app_row(lst, i, a)
        add = button(lst, p, "+  Add app", None, "primary")
        add.configure(command=lambda: self._add_menu(add))
        add.pack(fill="x", pady=(8, 0))
        if self.app:
            self._app_form(left)

        tools = ctk.CTkFrame(right, fg_color="transparent")
        tools.pack(fill="x")
        label(tools, p, "Drag to move · drag edges to resize · Shift: no snapping · "
                        "double-click: maximize · right-click: presets", "faint").pack(side="left")
        frame = ctk.CTkFrame(right, fg_color=p["card"], corner_radius=12)
        frame.pack(fill="both", expand=True, pady=(8, 8))
        self.canvas = LayoutCanvas(frame, on_select=self._on_canvas_select, on_change=self._on_canvas_change,
                                   grid=int(self.cfg.get("grid", 12)), scale=ui.SCALE,
                                   colors={**p, "main": p["card"]}, app_colors=config.PALETTE)
        self.canvas.pack(fill="both", expand=True, padx=10, pady=10)
        self.canvas.set_data(self.monitors, apps, self.ai)
        # Re-render the list/form only once the mouse is released, so a drag isn't interrupted.
        self._render_on_release = False
        self.canvas.bind("<ButtonRelease-1>", self._canvas_released, add="+")
        row = ctk.CTkFrame(right, fg_color="transparent")
        row.pack(fill="x")
        button(row, p, "Copy positions from open windows", self.capture, "secondary").pack(side="left")
        button(row, p, "Re-detect monitors", self.redetect, "ghost", width=150).pack(side="right")

    def _app_row(self, parent, i: int, a: dict) -> None:
        p = self.pal
        sel = i == self.ai
        row = ctk.CTkFrame(parent, fg_color=p["select"] if sel else "transparent", corner_radius=6, height=46)
        row.pack(fill="x", pady=1)
        row.pack_propagate(False)
        badge = ctk.CTkLabel(row, text=str(i + 1), width=28, height=28, corner_radius=8,
                             fg_color=config.PALETTE[i % len(config.PALETTE)], text_color="#ffffff",
                             font=font(12, "bold"))
        badge.pack(side="left", padx=(8, 10))
        txt = ctk.CTkFrame(row, fg_color="transparent")
        txt.pack(side="left", fill="x", expand=True)
        name = label(txt, p, a["name"] or "App", font=font(13, "bold"))
        name.pack(anchor="w")
        if a.get("urls"):
            sub = f"{len(a['urls'])} website{'s' if len(a['urls']) != 1 else ''}"
        else:
            path = a.get("path", "")
            sub = a.get("match_exe") or (path if "://" in path else ntpath.basename(path)) or "no program set"
        if a.get("state") != "normal":
            sub += f"  ·  {a['state']}"
        small = label(txt, p, sub, "faint")
        small.pack(anchor="w")
        for w in (row, badge, txt, name, small):
            w.bind("<Button-1>", lambda e, i=i: self._pick_app(i))
            if not sel:
                w.bind("<Enter>", lambda e, r=row: r.configure(fg_color=p["hover"]))
                w.bind("<Leave>", lambda e, r=row: r.configure(fg_color="transparent"))

    def _pick_app(self, i: int) -> None:
        self.ai = i
        self.render_main()

    def _add_menu(self, anchor_widget) -> None:
        p = self.pal
        menu = tk.Menu(self.root, tearoff=False, bg=p["card"], fg=p["text"], activebackground=p["accent"],
                       activeforeground="#ffffff", bd=0, font=(style.FAMILY, 11))
        menu.add_command(label="  Installed app...", command=self.add_app_installed)
        menu.add_command(label="  Websites...", command=self.add_websites)
        menu.add_command(label="  From an open window...", command=self.add_app_window)
        menu.add_command(label="  Program file...", command=self.add_app_file)
        try:
            menu.tk_popup(anchor_widget.winfo_rootx(), anchor_widget.winfo_rooty() + anchor_widget.winfo_height())
        finally:
            menu.grab_release()

    def _field(self, parent, title: str, value: str, on_change) -> ctk.CTkEntry:
        label(parent, self.pal, title.upper(), "caps").pack(anchor="w", pady=(8, 3))
        var = tk.StringVar(value=value)
        var.trace_add("write", lambda *_: on_change(var.get()))
        e = entry(parent, self.pal, var)
        e.pack(fill="x")
        return e

    def _app_form(self, parent) -> None:
        p, a = self.pal, self.app
        body = card(parent, p, "Selected app")
        top = ctk.CTkFrame(body, fg_color="transparent")
        top.pack(fill="x")
        for text, cmd, tip in (("✕", self.del_app, "Remove"), ("▼", lambda: self.move_app(1), "Move down"),
                               ("▲", lambda: self.move_app(-1), "Move up")):
            b = button(top, p, text, cmd, "ghost", width=34, font=font(12))
            b.pack(side="right")
            Tooltip(b, lambda t=tip: t, p)
        label(top, p, a["name"] or "App", font=font(14, "bold")).pack(side="left")

        def set_key(key, redraw=False):
            def f(v):
                a[key] = v
                self.changed()
                if redraw:
                    self.canvas.redraw()
            return f

        self._field(body, "Name", a["name"], set_key("name", True))
        label(body, p, "PROGRAM", "caps").pack(anchor="w", pady=(8, 3))
        prog = ctk.CTkFrame(body, fg_color="transparent")
        prog.pack(fill="x")
        self.path_var = tk.StringVar(value=a["path"])
        self.path_var.trace_add("write", lambda *_: set_key("path")(self.path_var.get()))
        entry(prog, p, self.path_var).pack(side="left", fill="x", expand=True)
        button(prog, p, "Browse", self.browse_app_path, "secondary", width=70).pack(side="left", padx=(6, 0))
        if a.get("urls"):
            sites = ctk.CTkFrame(body, fg_color="transparent")
            sites.pack(fill="x", pady=(8, 0))
            label(sites, p, f"{len(a['urls'])} websites open as tabs", "muted").pack(side="left")
            button(sites, p, "Edit websites", self.edit_websites, "secondary", width=110).pack(side="right")
        self._field(body, "Arguments", a["args"], set_key("args"))
        find = ctk.CTkFrame(body, fg_color="transparent")
        find.pack(fill="x")
        c1 = ctk.CTkFrame(find, fg_color="transparent")
        c2 = ctk.CTkFrame(find, fg_color="transparent")
        c1.pack(side="left", fill="x", expand=True, padx=(0, 4))
        c2.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self._field(c1, "Window exe", a["match_exe"], set_key("match_exe"))
        self._field(c2, "Title contains", a["match_title"], set_key("match_title"))

        label(body, p, "MONITOR", "caps").pack(anchor="w", pady=(10, 3))
        mon = option_menu(body, p, [m.label for m in self.monitors] or ["(none)"], command=self._on_monitor_pick)
        mon.pack(fill="x")
        if self.monitors:
            mon.set(resolve_monitor(self.monitors, a["monitor"], a["monitor_index"]).label)
        label(body, p, "WINDOW", "caps").pack(anchor="w", pady=(10, 3))
        st = segmented(body, p, list(STATE_NAMES.values()), command=self._on_state_pick)
        st.pack(fill="x")
        st.set(STATE_NAMES.get(a["state"], "Normal"))

        label(body, p, "POSITION (% OF THE SCREEN)", "caps").pack(anchor="w", pady=(10, 3))
        pos = ctk.CTkFrame(body, fg_color="transparent")
        pos.pack(fill="x")
        self.pos_vars = {}
        self._pos_updating = False
        for k, title in (("x", "Left"), ("y", "Top"), ("w", "Width"), ("h", "Height")):
            col = ctk.CTkFrame(pos, fg_color="transparent")
            col.pack(side="left", fill="x", expand=True, padx=(0, 6))
            var = tk.StringVar(value=self._pct(a[k]))
            var.trace_add("write", lambda *_x, k=k: self._on_pos_edit(k))
            entry(col, p, var, width=60).pack(fill="x")
            label(col, p, title, "faint", anchor="center").pack(fill="x")
            self.pos_vars[k] = var

        opts = ctk.CTkFrame(body, fg_color="transparent")
        opts.pack(fill="x", pady=(10, 0))
        for key, text in (("always_launch", "Always open a new window"), ("focus", "Focus it when done")):
            var = tk.BooleanVar(value=bool(a.get(key)))
            switch(opts, p, text, var, command=lambda k=key, v=var: set_key(k)(bool(v.get()))).pack(anchor="w", pady=3)
        waits = ctk.CTkFrame(body, fg_color="transparent")
        waits.pack(fill="x", pady=(6, 0))
        for key, title, hint in (("max_wait", "Wait up to (s)", "0 = auto (2 min for games)"),
                                 ("wait_seconds", "Then pause (s)", "before the next app")):
            col = ctk.CTkFrame(waits, fg_color="transparent")
            col.pack(side="left", fill="x", expand=True, padx=(0, 6))
            label(col, p, title.upper(), "caps").pack(anchor="w", pady=(0, 3))
            var = tk.StringVar(value=f"{a.get(key, 0):g}")

            def setter(*_x, key=key, var=var):
                try:
                    a[key] = max(0.0, float(var.get() or 0))
                except ValueError:
                    return
                self.changed()
            var.trace_add("write", setter)
            entry(col, p, var).pack(fill="x")
            label(col, p, hint, "faint").pack(anchor="w")

    @staticmethod
    def _pct(v: float) -> str:
        return f"{v * 100:.1f}".rstrip("0").rstrip(".")

    def _on_pos_edit(self, key: str) -> None:
        if self._pos_updating or not self.app:
            return
        try:
            v = float(self.pos_vars[key].get()) / 100
        except ValueError:
            return
        self.app[key] = min(max(v, 0.0), 1.0)
        self.changed()
        self.canvas.redraw()

    def _on_monitor_pick(self, value: str) -> None:
        m = next((m for m in self.monitors if m.label == value), None)
        if m and self.app:
            self.app["monitor"], self.app["monitor_index"] = m.device, m.index
            self.changed()
            self.canvas.redraw()

    def _on_state_pick(self, value: str) -> None:
        if self.app:
            self.app["state"] = next(k for k, v in STATE_NAMES.items() if v == value)
            self.changed("main")

    def _on_canvas_select(self, i: int) -> None:
        if i >= 0 and i != self.ai:
            self.ai = i
            self._render_on_release = True

    def _on_canvas_change(self, i: int) -> None:
        # Called after a drag ends, or from double-click / the right-click menu: never mid-drag.
        self.ai = i
        self.changed()
        self._render_on_release = False
        self.root.after(1, self.render_main)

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
        button(btns, p, "+  From my library", self.add_wallpaper_library).pack(side="left")
        button(btns, p, "+  File", self.add_wallpaper_file, "secondary", width=90).pack(side="left", padx=6)
        button(btns, p, "+  Playlist", self.add_wallpaper_playlist, "secondary", width=110).pack(side="left")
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
        button(t, p, "+  Add a time", self.add_time, width=140).pack(anchor="w", pady=(10, 0))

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
            self.side_title.configure(text=m["name"] or "Untitled")
            self.changed()
            self.render_rail()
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
            self.changed()
            self.render_rail()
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
        self.changed("rail main")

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
        p = self.pal
        nav_bg = tk.Frame(self.root, bg=p["side"])
        nav_bg.pack(side="left", fill="y")
        nav = ctk.CTkFrame(nav_bg, fg_color=p["side"], corner_radius=0, width=230)
        nav.pack(side="right", fill="y", padx=(60, 0))
        nav.pack_propagate(False)
        label(nav, p, "MODESWITCH SETTINGS", "caps").pack(fill="x", padx=14, pady=(48, 6))
        self.settings_nav = {}
        for key, text in SETTINGS_PAGES:
            item = NavItem(nav, p, "", text, lambda k=key: self._settings_select(k))
            item.pack(fill="x", padx=6, pady=1)
            item.set_selected(key == self.settings_page)
            self.settings_nav[key] = item
        content = ctk.CTkFrame(self.root, fg_color=p["main"], corner_radius=0)
        content.pack(side="left", fill="both", expand=True)
        self.settings_content_host = content
        self.settings_body = ctk.CTkScrollableFrame(content, fg_color=p["main"], width=720,
                                                    scrollbar_button_color=p["select"])
        self.settings_body.pack(side="left", fill="y", padx=(40, 0), pady=(40, 0))
        close = ctk.CTkFrame(content, fg_color="transparent")
        close.place(relx=1.0, x=-28, y=48, anchor="ne")
        ctk.CTkButton(close, text="✕", width=38, height=38, corner_radius=19, fg_color="transparent",
                      border_width=2, border_color=p["muted"], text_color=p["muted"], hover_color=p["hover"],
                      font=font(14, "bold"), command=self.close_settings).pack()
        label(close, p, "ESC", "caps", anchor="center").pack(pady=(4, 0))
        self.render_settings_page()
        if self.dirty:
            self.show_unsaved_bar()

    def _settings_select(self, key: str) -> None:
        self.settings_page = key
        for k, item in self.settings_nav.items():
            item.set_selected(k == key)
        self.render_settings_page()

    def render_settings_page(self) -> None:
        p, b = self.pal, self.settings_body
        for w in b.winfo_children():
            w.destroy()
        label(b, p, dict(SETTINGS_PAGES)[self.settings_page], "title").pack(anchor="w", pady=(0, 16))
        getattr(self, f"settings_{self.settings_page}")(b)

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
        self.changed("rail side main")

    def del_mode(self):
        if not messagebox.askyesno("Delete mode", f"Delete the mode '{self.mode['name']}'?"):
            return
        del self.cfg["modes"][self.mi]
        self.mi = min(self.mi, len(self.cfg["modes"]) - 1)
        self.ai = 0 if self.mode and self.mode["apps"] else -1
        self.section = "apps"
        self.changed("rail side main")

    def move_mode(self, step: int):
        j = self.mi + step
        modes = self.cfg["modes"]
        if 0 <= j < len(modes):
            modes[self.mi], modes[j] = modes[j], modes[self.mi]
            self.mi = j
            self.changed("rail side main")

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
                self.root.after(1500, self.render_sidebar)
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
    root = ctk.CTk()
    Editor(root)
    root.mainloop()
