"""Tkinter editor: modes, apps, wallpapers and the drag-and-drop window layout."""
from __future__ import annotations

import copy
import logging
import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import config, theme, wallpaper, winapi
from .dialogs import InstalledAppPicker, ProgramPicker, TimeDialog, WebsitesDialog
from .geometry import monitor_for_rect, rect_to_fraction
from .hotkeys import normalize_hotkey
from .layout_canvas import LayoutCanvas
from .switcher import OpenedWindow, Switcher, window_matches
from .ui import ScrollText, fix_treeview_rows, init_scaling, px
from . import ui

log = logging.getLogger(__name__)

try:
    import keyboard
except Exception:  # noqa: BLE001 - keyboard needs root on Linux, etc.
    keyboard = None

try:
    from PIL import Image, ImageTk
except ImportError:
    Image = ImageTk = None

DND_LABELS = list(config.DND_CHOICES.values())
DND_KEYS = list(config.DND_CHOICES.keys())
STATE_LABELS = ["normal", "maximized", "minimized"]


# ===================================================================== small helpers
_TK_KEYS = {"prior": "page up", "next": "page down", "return": "enter", "escape": "esc",
            "caps_lock": "caps lock", "scroll_lock": "scroll lock", "num_lock": "num lock",
            "back_space": "backspace", "backspace": "backspace", "minus": "-", "equal": "=",
            "comma": ",", "period": ".", "slash": "/", "backslash": "\\", "semicolon": ";",
            "apostrophe": "'", "grave": "`", "bracketleft": "[", "bracketright": "]"}


def record_hotkey(root: tk.Misc, callback) -> None:
    """Popup that captures a key combination and passes it (keyboard-library syntax) on."""
    top = tk.Toplevel(root)
    top.title("Record hotkey")
    top.transient(root)
    top.resizable(False, False)
    ttk.Label(top, text="Press the key combination now...\n(Esc to cancel)", padding=20,
              justify="center").pack()
    theme.style_window(top)
    top.grab_set()
    top.focus_force()

    def done(combo):
        try:
            combo = normalize_hotkey(combo) if combo else combo
        except ValueError:
            pass
        try:
            top.grab_release()
            top.destroy()
        except tk.TclError:
            pass
        if combo:
            callback(combo)

    if keyboard is not None and sys.platform == "win32":
        def worker():
            try:
                combo = keyboard.read_hotkey(suppress=False)
            except Exception:
                combo = ""
            root.after(0, lambda: done("" if combo == "esc" else combo))
        threading.Thread(target=worker, daemon=True).start()
        return

    def on_key(e):
        ks = e.keysym.lower()
        if ks in ("shift_l", "shift_r", "control_l", "control_r", "alt_l", "alt_r",
                  "super_l", "super_r", "win_l", "win_r", "meta_l", "meta_r"):
            return
        if ks == "escape":
            done("")
            return
        mods = []
        if e.state & 0x4:
            mods.append("ctrl")
        if e.state & (0x20000 if sys.platform == "win32" else 0x8):
            mods.append("alt")
        if e.state & 0x1:
            mods.append("shift")
        if e.state & 0x40:
            mods.append("windows")
        done("+".join(mods + [_TK_KEYS.get(ks, ks)]))
    top.bind("<KeyPress>", on_key)


def labeled(parent, text, row, widget, col=0, **grid):
    ttk.Label(parent, text=text).grid(row=row, column=col, sticky="w", padx=(0, 6), pady=2)
    grid.setdefault("sticky", "ew")
    widget.grid(row=row, column=col + 1, pady=2, **grid)
    return widget


# ===================================================================== dialogs
class WindowPicker(tk.Toplevel):
    """Lists the currently open windows so an app can be added from one."""

    def __init__(self, master, on_pick):
        super().__init__(master)
        self.title("Add from an open window")
        self.geometry(f"{px(720)}x{px(420)}")
        self.transient(master)
        self.on_pick = on_pick
        ttk.Label(self, text="Pick a window that is open right now. Its program, and its current "
                             "position, are copied into the mode.", padding=(10, 8)).pack(anchor="w")
        frame = ttk.Frame(self, padding=(10, 0))
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=("title", "exe"), show="headings", selectmode="extended")
        self.tree.heading("title", text="Window title")
        self.tree.heading("exe", text="Program")
        self.tree.column("title", width=px(480))
        self.tree.column("exe", width=px(180))
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.windows = sorted(winapi.list_windows(), key=lambda w: (w.exe.lower(), w.title.lower()))
        for i, w in enumerate(self.windows):
            self.tree.insert("", "end", iid=str(i), values=(w.title, w.exe))
        self.tree.bind("<Double-1>", lambda e: self.ok())
        btns = ttk.Frame(self, padding=10)
        btns.pack(fill="x")
        ttk.Button(btns, text="Add selected", command=self.ok).pack(side="right")
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right", padx=6)
        theme.style_window(self)

    def ok(self):
        picked = [self.windows[int(i)] for i in self.tree.selection()]
        if picked:
            self.on_pick(picked)
        self.destroy()


class WallpaperPicker(tk.Toplevel):
    """Browse installed Wallpaper Engine wallpapers (Workshop + own projects)."""

    def __init__(self, master, we_exe: str, monitors, on_pick):
        super().__init__(master)
        self.title("Choose a wallpaper")
        self.geometry(f"{px(780)}x{px(480)}")
        self.transient(master)
        self.on_pick = on_pick
        self.items = wallpaper.list_wallpapers(we_exe)
        self._photo = None

        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="Search:").pack(side="left")
        self.query = tk.StringVar()
        self.query.trace_add("write", lambda *_: self.fill())
        ttk.Entry(top, textvariable=self.query, width=30).pack(side="left", padx=6)
        ttk.Label(top, text="Monitor:").pack(side="left", padx=(16, 4))
        self.mon_values = ["Let Wallpaper Engine decide"] + [
            f"Wallpaper Engine monitor {i} ({m.label})" for i, m in enumerate(monitors)]
        self.mon = ttk.Combobox(top, values=self.mon_values, state="readonly", width=44)
        self.mon.current(0)
        self.mon.pack(side="left")

        body = ttk.Frame(self, padding=(10, 0))
        body.pack(fill="both", expand=True)
        self.lb = tk.Listbox(body, exportselection=False, activestyle="none")
        sb = ttk.Scrollbar(body, orient="vertical", command=self.lb.yview)
        self.lb.configure(yscrollcommand=sb.set)
        self.lb.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.preview = ttk.Label(body, text="", width=40, anchor="center")
        self.preview.pack(side="left", fill="both", padx=10)
        self.lb.bind("<<ListboxSelect>>", lambda e: self.show_preview())
        self.lb.bind("<Double-1>", lambda e: self.ok())

        btns = ttk.Frame(self, padding=10)
        btns.pack(fill="x")
        ttk.Button(btns, text="Use wallpaper", command=self.ok).pack(side="right")
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right", padx=6)
        if not self.items:
            ttk.Label(btns, text="No wallpapers found - check the Wallpaper Engine path, or use "
                                 "'Add file...' instead.", style="Warn.TLabel").pack(side="left")
        self.fill()
        theme.style_window(self)

    def fill(self):
        q = self.query.get().lower()
        self.shown = [it for it in self.items if q in it.title.lower()]
        self.lb.delete(0, "end")
        for it in self.shown:
            self.lb.insert("end", it.title)

    def show_preview(self):
        sel = self.lb.curselection()
        if not sel:
            return
        it = self.shown[sel[0]]
        self._photo = None
        if it.preview and os.path.isfile(it.preview):
            try:
                if Image is not None:
                    img = Image.open(it.preview)
                    img.thumbnail((px(300), px(300)))
                    self._photo = ImageTk.PhotoImage(img)
                elif it.preview.lower().endswith((".png", ".gif")):
                    self._photo = tk.PhotoImage(file=it.preview)
            except Exception:
                self._photo = None
        self.preview.configure(image=self._photo or "", text="" if self._photo else it.title)

    def ok(self):
        sel = self.lb.curselection()
        if sel:
            it = self.shown[sel[0]]
            self.on_pick({"type": "wallpaper", "value": it.file, "monitor": self.mon.current() - 1})
        self.destroy()


# ===================================================================== main window
class Editor:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = config.load()
        self.monitors = winapi.get_monitors()
        self.mi = 0 if self.cfg["modes"] else -1
        self.ai = -1
        self._loading = False
        self.dirty = False

        root.title("ModeSwitch")
        init_scaling(root)
        self.palette = theme.apply(root, self.cfg.get("theme", "system"))
        fix_treeview_rows(root)
        # Fit the window to the screen (at 175% a fixed pixel size would be tiny or too big).
        w = min(px(1360), int(root.winfo_screenwidth() * 0.92))
        h = min(px(840), int(root.winfo_screenheight() * 0.88))
        root.geometry(f"{w}x{h}")
        root.minsize(min(px(1100), w), min(px(660), h))
        self._build()
        self.refresh_modes()
        self.select_mode(self.mi)
        theme.style_window(root)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind_all("<Control-s>", lambda e: self.save())

    # ---------------------------------------------------------------- properties
    @property
    def mode(self) -> dict | None:
        return self.cfg["modes"][self.mi] if 0 <= self.mi < len(self.cfg["modes"]) else None

    @property
    def app(self) -> dict | None:
        m = self.mode
        return m["apps"][self.ai] if m and 0 <= self.ai < len(m["apps"]) else None

    def mark_dirty(self):
        if not self._loading and not self.dirty:
            self.dirty = True
            self.root.title("ModeSwitch *")

    def status(self, text: str):
        self.status_var.set(text)

    # ---------------------------------------------------------------- layout
    def _build(self):
        bar = ttk.Frame(self.root, padding=(10, 8))
        bar.pack(fill="x")
        ttk.Button(bar, text="Save  (Ctrl+S)", command=self.save).pack(side="left")
        ttk.Button(bar, text="Test this mode now", command=self.test_mode).pack(side="left", padx=6)
        ttk.Button(bar, text="Arrange open windows only", command=lambda: self.test_mode(False)).pack(side="left")
        ttk.Button(bar, text="Re-detect monitors", command=self.redetect).pack(side="left", padx=6)
        self.status_var = tk.StringVar(value=f"Config: {config.config_path()}")
        ttk.Label(bar, textvariable=self.status_var, style="Muted.TLabel").pack(side="right")

        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        left = ttk.Frame(body, width=px(280))
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self._build_left(left)
        self._build_right(right)

    def _build_left(self, left):
        modes = ttk.LabelFrame(left, text="Modes (hotkey cycles top to bottom)", padding=8)
        modes.pack(fill="both", expand=True)
        lbf = ttk.Frame(modes)
        lbf.pack(fill="both", expand=True)
        self.modes_lb = tk.Listbox(lbf, exportselection=False, height=8, activestyle="none",
                                   font=("Segoe UI", 11))
        msb = ttk.Scrollbar(lbf, orient="vertical", command=self.modes_lb.yview)
        self.modes_lb.configure(yscrollcommand=msb.set)
        self.modes_lb.pack(side="left", fill="both", expand=True)
        msb.pack(side="right", fill="y")
        self.modes_lb.bind("<<ListboxSelect>>", lambda e: self._on_mode_pick())
        row = ttk.Frame(modes)
        row.pack(fill="x", pady=(6, 0))
        buttons = (("Add", self.add_mode), ("Duplicate", self.dup_mode), ("Delete", self.del_mode),
                   ("Move up", lambda: self.move_mode(-1)), ("Move down", lambda: self.move_mode(1)))
        for n, (text, cmd) in enumerate(buttons):
            ttk.Button(row, text=text, command=cmd).grid(row=n // 3, column=n % 3, sticky="ew", padx=1, pady=1)
        for c in range(3):
            row.columnconfigure(c, weight=1)

        g = ttk.LabelFrame(left, text="Settings", padding=8)
        g.pack(fill="x", pady=(10, 0))
        g.columnconfigure(1, weight=1)
        self.hotkey_var = self._global_var("hotkey")
        self.prev_hotkey_var = self._global_var("previous_hotkey")
        self.we_var = self._global_var("wallpaper_engine_path")
        r = 0
        for label, var in (("Next mode hotkey", self.hotkey_var), ("Previous mode hotkey", self.prev_hotkey_var)):
            ttk.Label(g, text=label).grid(row=r, column=0, columnspan=2, sticky="w")
            r += 1
            ttk.Entry(g, textvariable=var).grid(row=r, column=0, columnspan=2, sticky="ew")
            ttk.Button(g, text="Record", width=7,
                       command=lambda v=var: record_hotkey(self.root, v.set)).grid(row=r, column=2, padx=(4, 0))
            r += 1
        ttk.Label(g, text="Wallpaper Engine (wallpaper64.exe)").grid(row=r, column=0, columnspan=2, sticky="w", pady=(6, 0))
        r += 1
        ttk.Entry(g, textvariable=self.we_var).grid(row=r, column=0, columnspan=2, sticky="ew")
        ttk.Button(g, text="...", width=3, command=self.browse_we).grid(row=r, column=2, padx=(4, 0))
        r += 1
        if not self.we_var.get():
            found = wallpaper.find_wallpaper_engine()
            if found:
                self._loading = True
                self.we_var.set(found)
                self._loading = False
                self.cfg["wallpaper_engine_path"] = found
        ttk.Label(g, text="Theme").grid(row=r, column=0, sticky="w", pady=(6, 0))
        self.theme_cb = ttk.Combobox(g, state="readonly", values=list(config.THEMES.values()), width=14)
        self.theme_cb.current(list(config.THEMES).index(self.cfg.get("theme", "system")))
        self.theme_cb.bind("<<ComboboxSelected>>", lambda e: self._on_theme_pick())
        self.theme_cb.grid(row=r, column=1, columnspan=2, sticky="ew", pady=(6, 0))
        r += 1
        for key, text in (("number_hotkeys", "Ctrl+Alt+Shift+1-9 jump to modes 1-9"),
                          ("show_banner", "Show a banner when switching"),
                          ("quit_tray_apps", "Fully quit apps that hide in the tray")):
            var = tk.BooleanVar(value=bool(self.cfg.get(key, True)))
            var.trace_add("write", lambda *_a, k=key, v=var: self._set_global(k, v.get()))
            ttk.Checkbutton(g, text=text, variable=var).grid(row=r, column=0, columnspan=3, sticky="w")
            r += 1
        self.autostart_var = tk.BooleanVar(value=winapi.get_autostart())
        ttk.Checkbutton(g, text="Start ModeSwitch with Windows", variable=self.autostart_var,
                        command=self.mark_dirty).grid(row=r, column=0, columnspan=3, sticky="w")

    def _build_right(self, right):
        head = ttk.Frame(right)
        head.pack(fill="x", pady=(0, 6))
        self.name_var = self._mode_var("name", on_change=self.refresh_modes)
        self.mode_hotkey_var = self._mode_var("hotkey")
        ttk.Label(head, text="Mode name").pack(side="left")
        ttk.Entry(head, textvariable=self.name_var, width=20, font=("Segoe UI", 11)).pack(side="left", padx=6)
        ttk.Label(head, text="Jump-to hotkey").pack(side="left", padx=(16, 4))
        ttk.Entry(head, textvariable=self.mode_hotkey_var, width=16).pack(side="left")
        ttk.Button(head, text="Record", command=lambda: record_hotkey(self.root, self.mode_hotkey_var.set)).pack(side="left", padx=4)
        self.jump_hint = tk.StringVar()
        ttk.Label(head, textvariable=self.jump_hint, style="Muted.TLabel").pack(side="left", padx=6)
        self.mode_hotkey_var.trace_add("write", lambda *_: self.update_jump_hint())

        nb = ttk.Notebook(right)
        nb.pack(fill="both", expand=True)
        t1, t2, t3, t4 = (ttk.Frame(nb, padding=8) for _ in range(4))
        nb.add(t1, text="  Apps & layout  ")
        nb.add(t2, text="  Wallpaper & Do Not Disturb  ")
        nb.add(t3, text="  Auto-switch  ")
        nb.add(t4, text="  Extras & Alexa  ")
        self.notebook = nb
        self._build_apps_tab(t1)
        self._build_wallpaper_tab(t2)
        self._build_auto_tab(t3)
        self._build_extras_tab(t4)

    def _build_apps_tab(self, tab):
        side = ttk.Frame(tab, width=px(390))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        main = ttk.Frame(tab)
        main.pack(side="left", fill="both", expand=True, padx=(10, 0))

        lf = ttk.LabelFrame(side, text="Apps (opened in this order)", padding=6)
        lf.pack(fill="both", expand=True)
        alf = ttk.Frame(lf)
        alf.pack(fill="both", expand=True)
        self.apps_lb = tk.Listbox(alf, exportselection=False, height=5, activestyle="none")
        asb = ttk.Scrollbar(alf, orient="vertical", command=self.apps_lb.yview)
        self.apps_lb.configure(yscrollcommand=asb.set)
        self.apps_lb.pack(side="left", fill="both", expand=True)
        asb.pack(side="right", fill="y")
        self.apps_lb.bind("<<ListboxSelect>>", lambda e: self._on_app_pick())
        row = ttk.Frame(lf)
        row.pack(fill="x", pady=(4, 0))
        adds = (("Add installed app...", self.add_app_installed), ("Add websites...", self.add_websites),
                ("Add open window...", self.add_app_window), ("Add program file...", self.add_app_file))
        for n, (text, cmd) in enumerate(adds):
            ttk.Button(row, text=text, command=cmd).grid(row=n // 2, column=n % 2, sticky="ew", padx=1, pady=1)
        row.columnconfigure(0, weight=1)
        row.columnconfigure(1, weight=1)
        row2 = ttk.Frame(lf)
        row2.pack(fill="x", pady=(4, 0))
        ttk.Button(row2, text="Remove", command=self.del_app).pack(side="left")
        ttk.Button(row2, text="Up", width=5, command=lambda: self.move_app(-1)).pack(side="left", padx=4)
        ttk.Button(row2, text="Down", width=5, command=lambda: self.move_app(1)).pack(side="left")

        f = ttk.LabelFrame(side, text="Selected app", padding=6)
        f.pack(fill="x", pady=(8, 0))
        f.columnconfigure(1, weight=1)
        self.app_vars: dict[str, tk.Variable] = {}
        self.app_widgets: list[tk.Widget] = []

        def entry(key, label, r, browse=None):
            var = self._app_var(key)
            e = labeled(f, label, r, ttk.Entry(f, textvariable=var))
            self.app_widgets.append(e)
            if browse:
                b = ttk.Button(f, text="...", width=3, command=browse)
                b.grid(row=r, column=2, padx=(4, 0))
                self.app_widgets.append(b)
            return var

        entry("name", "Name", 0)
        entry("path", "Program", 1, browse=self.browse_app_path)
        self.sites_var = tk.StringVar()
        sites = ttk.Frame(f)
        labeled(f, "Websites", 2, sites)
        ttk.Label(sites, textvariable=self.sites_var).pack(side="left")
        b = ttk.Button(sites, text="Edit...", command=self.edit_websites)
        b.pack(side="right")
        self.app_widgets.append(b)
        entry("args", "Arguments", 3)
        entry("match_exe", "Window exe", 4)
        entry("match_title", "Title contains", 5)

        self.mon_cb = labeled(f, "Monitor", 6, ttk.Combobox(f, state="readonly"))
        self.mon_cb.bind("<<ComboboxSelected>>", lambda e: self._on_monitor_pick())
        self.state_cb = labeled(f, "Window", 7, ttk.Combobox(f, state="readonly", values=STATE_LABELS))
        self.state_cb.bind("<<ComboboxSelected>>", lambda e: self._on_state_pick())
        self.app_widgets += [self.mon_cb, self.state_cb]

        pos = ttk.Frame(f)
        pos.grid(row=8, column=0, columnspan=3, sticky="w", pady=2)
        ttk.Label(pos, text="Position %").pack(side="left", padx=(0, 6))
        self.pos_vars = {}
        for k in ("x", "y", "w", "h"):
            ttk.Label(pos, text=k.upper()).pack(side="left")
            var = tk.StringVar()
            var.trace_add("write", lambda *_a, k=k: self._on_pos_edit(k))
            sp = ttk.Spinbox(pos, from_=0, to=100, increment=1, width=5, textvariable=var)
            sp.pack(side="left", padx=(2, 4))
            self.pos_vars[k] = var
            self.app_widgets.append(sp)

        self.always_var = self._app_var("always_launch", tk.BooleanVar)
        self.focus_var = self._app_var("focus", tk.BooleanVar)
        checks = ttk.Frame(f)
        checks.grid(row=9, column=0, columnspan=3, sticky="w")
        cb1 = ttk.Checkbutton(checks, text="Always open a new window", variable=self.always_var)
        cb1.pack(side="left")
        cb2 = ttk.Checkbutton(checks, text="Focus it at the end", variable=self.focus_var)
        cb2.pack(side="left", padx=(10, 0))
        self.wait_var = self._app_var("wait_seconds")
        self.max_wait_var = self._app_var("max_wait")
        waits = ttk.Frame(f)
        waits.grid(row=10, column=0, columnspan=3, sticky="w", pady=2)
        ttk.Label(waits, text="Wait up to").pack(side="left")
        sp = ttk.Spinbox(waits, from_=0, to=600, increment=10, textvariable=self.max_wait_var, width=4)
        sp.pack(side="left", padx=4)
        ttk.Label(waits, text="s (0 = auto)   then pause").pack(side="left")
        sp2 = ttk.Spinbox(waits, from_=0, to=30, increment=0.5, textvariable=self.wait_var, width=4)
        sp2.pack(side="left", padx=4)
        ttk.Label(waits, text="s").pack(side="left")
        self.app_widgets.append(sp2)
        self.app_widgets += [cb1, cb2, sp]

        top = ttk.Frame(main)
        top.pack(fill="x")
        ttk.Label(top, text="Drag to move  ·  drag edges to resize  ·  Shift = no snapping  ·  "
                            "double-click = maximize  ·  right-click = presets", style="Muted.TLabel").pack(side="left")
        self.canvas = LayoutCanvas(main, on_select=self._on_canvas_select, on_change=self._on_canvas_change,
                                   grid=int(self.cfg.get("grid", 12)), scale=ui.SCALE)
        self.canvas.pack(fill="both", expand=True, pady=6)
        btm = ttk.Frame(main)
        btm.pack(fill="x")
        ttk.Button(btm, text="Copy positions from open windows", command=self.capture).pack(side="left")
        ttk.Label(btm, text="  (arrange the real windows by hand, then press this)", style="Muted.TLabel").pack(side="left")

    def _build_wallpaper_tab(self, tab):
        d = ttk.LabelFrame(tab, text="Do Not Disturb", padding=8)
        d.pack(fill="x")
        self.dnd_cb = ttk.Combobox(d, state="readonly", values=DND_LABELS, width=46)
        self.dnd_cb.pack(side="left")
        self.dnd_cb.bind("<<ComboboxSelected>>", lambda e: self._on_dnd_pick())
        ttk.Button(d, text="Choose which apps get through...", command=self.open_priority_settings
                   ).pack(side="left", padx=8)
        ttk.Label(tab, text="To let only Discord through: pick the 'priority list' option, press the button, and "
                            "under 'Set priority notifications' add Discord.", style="Muted.TLabel",
                  wraplength=px(900)).pack(anchor="w", pady=(4, 0))

        w = ttk.LabelFrame(tab, text="Wallpaper Engine", padding=8)
        w.pack(fill="both", expand=True, pady=(10, 0))
        self.wp_tree = ttk.Treeview(w, columns=("monitor", "type", "value"), show="headings", height=8)
        for col, text, width in (("monitor", "Monitor", 170), ("type", "Type", 90), ("value", "Wallpaper / playlist", 640)):
            self.wp_tree.heading(col, text=text)
            self.wp_tree.column(col, width=px(width), stretch=col == "value")
        self.wp_tree.pack(fill="both", expand=True)
        row = ttk.Frame(w)
        row.pack(fill="x", pady=(6, 0))
        ttk.Button(row, text="Add from library...", command=self.add_wallpaper_library).pack(side="left")
        ttk.Button(row, text="Add file...", command=self.add_wallpaper_file).pack(side="left", padx=4)
        ttk.Button(row, text="Add playlist...", command=self.add_wallpaper_playlist).pack(side="left")
        ttk.Button(row, text="Change monitor...", command=self.edit_wallpaper_monitor).pack(side="left", padx=4)
        ttk.Button(row, text="Remove", command=self.del_wallpaper).pack(side="left")
        ttk.Label(w, text="Monitor numbers here are Wallpaper Engine's own (0 = its first monitor); they can "
                          "differ from the numbers in the layout.", style="Muted.TLabel").pack(anchor="w", pady=(6, 0))

    def _build_extras_tab(self, tab):
        cols = ttk.Frame(tab)
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=1, uniform="c")
        cols.columnconfigure(1, weight=1, uniform="c")
        enter = ttk.LabelFrame(cols, text="When entering this mode", padding=8)
        leave = ttk.LabelFrame(cols, text="When leaving this mode", padding=8)
        enter.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        leave.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        def box(parent, label, height):
            ttk.Label(parent, text=label, style="Muted.TLabel").pack(anchor="w", pady=(8, 2))
            st = ScrollText(parent, height=height)
            st.pack(fill="x")
            return st

        self.close_text = box(enter, "Close these programs (one exe per line, e.g. steam.exe)", 3)
        self.cmd_text = box(enter, "Run commands (one per line, e.g. start https://music.youtube.com)", 3)
        self.hook_text = box(enter, "Send web requests (one URL per line; 'POST url' for POST)", 3)

        self.close_exit_var = self._mode_var("close_apps_on_exit", tk.BooleanVar)
        ttk.Checkbutton(leave, text="Close the windows this mode opened\n(unless the next mode uses the same app)",
                        variable=self.close_exit_var).pack(anchor="w")
        self.leave_cmd_text = box(leave, "Run commands", 3)
        self.leave_hook_text = box(leave, "Send web requests (e.g. a 'goodnight' Alexa routine)", 3)

        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(10, 0))
        ttk.Label(row, text="Web requests can start Alexa routines, IFTTT applets, Home Assistant scenes...",
                  style="Muted.TLabel").pack(side="left")
        ttk.Button(row, text="How to trigger Alexa", command=self.alexa_help).pack(side="right")
        for st, key in ((self.close_text, "close_on_enter"), (self.cmd_text, "commands"),
                        (self.hook_text, "webhooks"), (self.leave_cmd_text, "leave_commands"),
                        (self.leave_hook_text, "leave_webhooks")):
            st.text.bind("<KeyRelease>", lambda e, st=st, key=key: self._on_text(st, key))

    def _build_auto_tab(self, tab):
        ttk.Label(tab, text="Switch to this mode automatically. Turn it off any time from the tray icon "
                            "('Pause auto-switching').", style="Muted.TLabel").pack(anchor="w")
        t = ttk.LabelFrame(tab, text="At these times", padding=8)
        t.pack(fill="x", pady=(8, 0))
        self.times_tree = ttk.Treeview(t, columns=("time", "days"), show="headings", height=4)
        self.times_tree.heading("time", text="Time")
        self.times_tree.heading("days", text="Days")
        self.times_tree.column("time", width=px(90), stretch=False)
        self.times_tree.pack(side="left", fill="x", expand=True)
        tb = ttk.Frame(t)
        tb.pack(side="left", fill="y", padx=(8, 0))
        ttk.Button(tb, text="Add time...", command=self.add_time).pack(fill="x")
        ttk.Button(tb, text="Remove", command=self.del_time).pack(fill="x", pady=4)

        a = ttk.LabelFrame(tab, text="When one of these programs starts", padding=8)
        a.pack(fill="both", expand=True, pady=(10, 0))
        row = ttk.Frame(a)
        row.pack(fill="x")
        ttk.Label(row, text="One program per line, e.g. steam.exe or VALORANT-Win64-Shipping.exe").pack(side="left")
        ttk.Button(row, text="Pick a running program...", command=self.pick_trigger_program).pack(side="right")
        self.auto_apps_text = ScrollText(a, height=5)
        self.auto_apps_text.pack(fill="both", expand=True, pady=(4, 0))
        self.auto_apps_text.text.bind("<KeyRelease>", lambda e: self._on_auto_apps())
        self.return_var = tk.BooleanVar(value=True)
        self.return_var.trace_add("write", lambda *_: self._on_return_toggle())
        ttk.Checkbutton(a, text="Go back to the previous mode when that program closes",
                        variable=self.return_var).pack(anchor="w", pady=(6, 0))

    def update_jump_hint(self):
        if not self.mode:
            self.jump_hint.set("")
            return
        auto = config.number_hotkey(self.mi) if self.cfg.get("number_hotkeys", True) else ""
        pretty = "+".join(k.capitalize() for k in auto.split("+"))
        self.jump_hint.set(f"empty = {pretty}" if auto and not self.mode.get("hotkey") else "")

    # ---------------------------------------------------------------- auto-switch
    def refresh_times(self):
        self.times_tree.delete(*self.times_tree.get_children())
        for i, t in enumerate(self.mode["auto"]["times"] if self.mode else []):
            days = t["days"]
            if days == list(range(7)):
                label = "Every day"
            elif days == list(range(5)):
                label = "Weekdays"
            elif days == [5, 6]:
                label = "Weekends"
            else:
                label = ", ".join(config.DAYS[d] for d in days)
            self.times_tree.insert("", "end", iid=str(i), values=(t["time"], label))

    def add_time(self):
        if not self.mode:
            return

        def done(entry):
            self.mode["auto"]["times"].append(entry)
            self.mode["auto"]["times"].sort(key=lambda t: t["time"])
            self.mark_dirty()
            self.refresh_times()
        TimeDialog(self.root, done)

    def del_time(self):
        sel = self.times_tree.selection()
        if sel and self.mode:
            del self.mode["auto"]["times"][int(sel[0])]
            self.mark_dirty()
            self.refresh_times()

    def pick_trigger_program(self):
        if not self.mode:
            return

        def done(exes):
            lines = self.auto_apps_text.get_lines()
            lines += [e for e in exes if e.lower() not in {x.lower() for x in lines}]
            self.auto_apps_text.set_lines(lines)
            self._on_auto_apps()
        ProgramPicker(self.root, done)

    def _on_auto_apps(self):
        if self.mode is not None and not self._loading:
            self.mode["auto"]["apps"] = self.auto_apps_text.get_lines()
            self.mark_dirty()

    def _on_return_toggle(self):
        if self.mode is not None and not self._loading:
            self.mode["auto"]["return_on_close"] = bool(self.return_var.get())
            self.mark_dirty()

    # ---------------------------------------------------------------- misc actions
    def _on_theme_pick(self):
        key = list(config.THEMES)[self.theme_cb.current()]
        self._set_global("theme", key)
        self.palette = theme.apply(self.root, key)
        fix_treeview_rows(self.root)

    def open_priority_settings(self):
        if sys.platform == "win32":
            winapi.open_uri("ms-settings:notifications")
        else:
            messagebox.showinfo("Priority notifications", "Opens Windows Settings > Notifications.")

    def alexa_help(self):
        messagebox.showinfo("Trigger Alexa from a mode", (
            "Alexa can't be controlled directly from a PC, but a free service called Voice Monkey "
            "can start an Alexa routine from a web link:\n\n"
            "1. Enable the 'Voice Monkey' skill in the Alexa app and sign in at voicemonkey.io.\n"
            "2. Create a 'monkey' (a virtual device), e.g. 'gaming-mode'.\n"
            "3. In the Alexa app, make a routine: When -> Smart Home -> that monkey; then add "
            "what Alexa should do (lights, music, an announcement...).\n"
            "4. In Voice Monkey's dashboard, copy the trigger URL for the monkey and paste it "
            "into 'Web requests' here.\n\n"
            "Any other web link works the same way (IFTTT webhooks, Home Assistant, etc.)."))

    # ---------------------------------------------------------------- variable plumbing
    def _global_var(self, key):
        var = tk.StringVar(value=self.cfg.get(key, ""))
        var.trace_add("write", lambda *_: self._set_global(key, var.get().strip()))
        return var

    def _set_global(self, key, value):
        if self._loading:
            return
        self.cfg[key] = value
        self.mark_dirty()

    def _mode_var(self, key, kind=tk.StringVar, on_change=None):
        var = kind()

        def write(*_):
            if self._loading or not self.mode:
                return
            try:
                self.mode[key] = var.get()
            except tk.TclError:
                return
            self.mark_dirty()
            if on_change:
                on_change()
        var.trace_add("write", write)
        return var

    def _app_var(self, key, kind=tk.StringVar):
        var = kind()

        def write(*_):
            if self._loading or not self.app:
                return
            try:
                val = var.get()
            except tk.TclError:
                return
            if key in ("wait_seconds", "max_wait"):
                try:
                    val = float(val or 0)
                except ValueError:
                    return
            self.app[key] = val
            self.mark_dirty()
            if key == "name":
                self.refresh_apps()
                self.canvas.redraw()
        var.trace_add("write", write)
        self.app_vars[key] = var
        return var

    def _on_text(self, st: ScrollText, key: str):
        if self.mode is not None:
            self.mode[key] = st.get_lines()
            self.mark_dirty()

    # ---------------------------------------------------------------- modes
    def refresh_modes(self):
        sel = self.mi
        self.modes_lb.delete(0, "end")
        for i, m in enumerate(self.cfg["modes"]):
            self.modes_lb.insert("end", f"  {i + 1}.  {m['name']}")
            self.modes_lb.itemconfigure(i, foreground=config.PALETTE[i % len(config.PALETTE)])
        if 0 <= sel < len(self.cfg["modes"]):
            self.modes_lb.selection_set(sel)
            self.modes_lb.see(sel)

    def _on_mode_pick(self):
        sel = self.modes_lb.curselection()
        if sel:
            self.select_mode(sel[0])

    def select_mode(self, i: int):
        self.mi = i
        self.ai = 0 if self.mode and self.mode["apps"] else -1
        self._loading = True
        m = self.mode or config.normalize_mode({})
        self.name_var.set(m["name"])
        self.mode_hotkey_var.set(m["hotkey"])
        self.close_exit_var.set(bool(m["close_apps_on_exit"]))
        self.dnd_cb.current(DND_KEYS.index(m["dnd"]))
        self.close_text.set_lines(m["close_on_enter"])
        self.cmd_text.set_lines(m["commands"])
        self.hook_text.set_lines(m["webhooks"])
        self.leave_cmd_text.set_lines(m["leave_commands"])
        self.leave_hook_text.set_lines(m["leave_webhooks"])
        self.auto_apps_text.set_lines(m["auto"]["apps"])
        self.return_var.set(bool(m["auto"]["return_on_close"]))
        self._loading = False
        self.refresh_times()
        self.update_jump_hint()
        self.refresh_modes()
        self.refresh_wallpapers()
        self.refresh_apps()
        self.load_app_form()

    def add_mode(self):
        name = simpledialog.askstring("New mode", "Name of the new mode:", parent=self.root)
        if not name:
            return
        self.cfg["modes"].append(config.normalize_mode({"name": name}))
        self.mark_dirty()
        self.select_mode(len(self.cfg["modes"]) - 1)

    def dup_mode(self):
        if not self.mode:
            return
        m = copy.deepcopy(self.mode)
        m["name"] += " copy"
        m["hotkey"] = ""
        self.cfg["modes"].insert(self.mi + 1, m)
        self.mark_dirty()
        self.select_mode(self.mi + 1)

    def del_mode(self):
        if not self.mode or not messagebox.askyesno("Delete mode", f"Delete mode '{self.mode['name']}'?"):
            return
        del self.cfg["modes"][self.mi]
        self.mark_dirty()
        self.select_mode(min(self.mi, len(self.cfg["modes"]) - 1))

    def move_mode(self, step: int):
        j = self.mi + step
        modes = self.cfg["modes"]
        if self.mode and 0 <= j < len(modes):
            modes[self.mi], modes[j] = modes[j], modes[self.mi]
            self.mark_dirty()
            self.select_mode(j)

    # ---------------------------------------------------------------- apps
    def refresh_apps(self):
        self.apps_lb.delete(0, "end")
        apps = self.mode["apps"] if self.mode else []
        for i, a in enumerate(apps):
            extra = "" if a["state"] == "normal" else f"  [{a['state']}]"
            if a.get("urls"):
                extra += f"  ({len(a['urls'])} sites)"
            self.apps_lb.insert("end", f" {i + 1}. {a['name']}{extra}")
            self.apps_lb.itemconfigure(i, foreground=config.PALETTE[i % len(config.PALETTE)])
        if 0 <= self.ai < len(apps):
            self.apps_lb.selection_set(self.ai)
            self.apps_lb.see(self.ai)
        self.canvas.set_data(self.monitors, apps, self.ai)

    def load_app_form(self):
        a = self.app
        self._loading = True
        enabled = a is not None
        for w in self.app_widgets:
            try:
                w.configure(state=("readonly" if isinstance(w, ttk.Combobox) else "normal") if enabled else "disabled")
            except tk.TclError:
                pass
        a = a or config.normalize_app({"name": ""})
        for key, var in self.app_vars.items():
            var.set(a.get(key, False if isinstance(var, tk.BooleanVar) else ""))
        self.mon_cb.configure(values=[m.label for m in self.monitors])
        if self.monitors and enabled:
            from .geometry import resolve_monitor
            self.mon_cb.current(resolve_monitor(self.monitors, a["monitor"], a["monitor_index"]).index)
        else:
            self.mon_cb.set("")
        self.state_cb.set(a["state"] if enabled else "")
        n = len(a.get("urls") or [])
        self.sites_var.set(f"{n} site{'s' if n != 1 else ''}" if n else "none (not a browser window)")
        for k, var in self.pos_vars.items():
            var.set(f"{a[k] * 100:.1f}".rstrip("0").rstrip(".") if enabled else "")
        self._loading = False

    def _on_app_pick(self):
        sel = self.apps_lb.curselection()
        if sel:
            self.ai = sel[0]
            self.canvas.selected = self.ai
            self.canvas.redraw()
            self.load_app_form()

    def _on_canvas_select(self, i: int):
        self.ai = i
        self.apps_lb.selection_clear(0, "end")
        if i >= 0:
            self.apps_lb.selection_set(i)
        self.load_app_form()

    def _on_canvas_change(self, i: int):
        self.mark_dirty()
        self.ai = i
        self.refresh_apps()
        self.load_app_form()

    def _on_monitor_pick(self):
        if self.app and self.monitors:
            m = self.monitors[self.mon_cb.current()]
            self.app["monitor"], self.app["monitor_index"] = m.device, m.index
            self.mark_dirty()
            self.canvas.redraw()

    def _on_state_pick(self):
        if self.app:
            self.app["state"] = self.state_cb.get()
            self.mark_dirty()
            self.refresh_apps()

    def _on_pos_edit(self, key: str):
        if self._loading or not self.app:
            return
        try:
            v = float(self.pos_vars[key].get()) / 100
        except ValueError:
            return
        self.app[key] = min(max(v, 0.0), 1.0)
        self.mark_dirty()
        self.canvas.redraw()

    def _new_app(self, **kw) -> dict:
        n = len(self.mode["apps"])
        primary = next((m for m in self.monitors if m.primary), self.monitors[0] if self.monitors else None)
        base = {"x": 0.5 if n % 2 else 0.0, "y": 0.0, "w": 0.5, "h": 1.0}
        if primary:
            base.update(monitor=primary.device, monitor_index=primary.index)
        base.update(kw)
        return config.normalize_app(base)

    def _add_apps(self, apps: list[dict]):
        if not self.mode:
            messagebox.showinfo("No mode", "Create a mode first.")
            return
        self.mode["apps"].extend(apps)
        self.ai = len(self.mode["apps"]) - 1
        self.mark_dirty()
        self.refresh_apps()
        self.load_app_form()

    def add_app_file(self):
        if not self.mode:
            return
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
        name = os.path.splitext(os.path.basename(path))[0]
        self._add_apps([self._new_app(name=name, path=path, args=args, match_exe=exe)])
        if not exe:
            messagebox.showinfo("One more step", "I couldn't tell which program this opens. Fill in "
                                "'Window exe' (e.g. Spotify.exe) so ModeSwitch can find its window.\n\n"
                                "Easiest way: open the app, then use 'Add open window...' instead.")

    def add_app_installed(self):
        if self.mode:
            InstalledAppPicker(self.root, self._picked_installed)

    def _picked_installed(self, picks):
        self._add_apps([self._new_app(name=a.name, path=a.path, args=a.args, match_exe=a.match_exe,
                                      match_title=a.match_title) for a in picks])

    def add_websites(self):
        if self.mode:
            WebsitesDialog(self.root, lambda d: self._add_apps([self._new_app(**d)]))

    def edit_websites(self):
        app = self.app
        if not app:
            return

        def done(d):
            app.update(d)
            self.mark_dirty()
            self.refresh_apps()
            self.load_app_form()
        WebsitesDialog(self.root, done, app if app.get("urls") else None)

    def add_app_window(self):
        if self.mode:
            WindowPicker(self.root, self._picked_windows)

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

    def browse_app_path(self):
        if not self.app:
            return
        path = filedialog.askopenfilename(title="Choose a program",
                                          filetypes=[("Programs", "*.exe *.lnk *.url"), ("All files", "*.*")])
        if path:
            self.app_vars["path"].set(os.path.normpath(path))
            if path.lower().endswith(".exe") and not self.app_vars["match_exe"].get():
                self.app_vars["match_exe"].set(os.path.basename(path))

    def del_app(self):
        if self.app:
            del self.mode["apps"][self.ai]
            self.ai = min(self.ai, len(self.mode["apps"]) - 1)
            self.mark_dirty()
            self.refresh_apps()
            self.load_app_form()

    def move_app(self, step: int):
        apps = self.mode["apps"] if self.mode else []
        j = self.ai + step
        if self.app and 0 <= j < len(apps):
            apps[self.ai], apps[j] = apps[j], apps[self.ai]
            self.ai = j
            self.mark_dirty()
            self.refresh_apps()

    def capture(self):
        if not self.mode or not self.mode["apps"]:
            return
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
        self.mark_dirty()
        self.refresh_apps()
        self.load_app_form()
        msg = f"Copied positions for {got} app(s)."
        if missing:
            msg += " Not open: " + ", ".join(missing)
        self.status(msg)

    # ---------------------------------------------------------------- wallpaper / dnd
    def _on_dnd_pick(self):
        if self.mode:
            self.mode["dnd"] = DND_KEYS[self.dnd_cb.current()]
            self.mark_dirty()

    def refresh_wallpapers(self):
        self.wp_tree.delete(*self.wp_tree.get_children())
        for i, wp in enumerate(self.mode["wallpapers"] if self.mode else []):
            mon = "Wallpaper Engine decides" if wp["monitor"] < 0 else f"WE monitor {wp['monitor']}"
            value = wp["value"]
            if wp["type"] == "wallpaper":
                title = self._wallpaper_title(value)
                value = f"{title}   ({value})" if title else value
            self.wp_tree.insert("", "end", iid=str(i), values=(mon, wp["type"], value))

    @staticmethod
    def _wallpaper_title(path: str) -> str:
        if os.path.basename(path).lower() != "project.json":
            return ""
        try:
            import json
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                return str(json.load(f).get("title", ""))
        except (OSError, ValueError):
            return ""

    def _add_wallpaper(self, entry: dict):
        if not self.mode:
            return
        self.mode["wallpapers"].append(entry)
        self.mark_dirty()
        self.refresh_wallpapers()

    def add_wallpaper_library(self):
        we = wallpaper.resolve_exe(self.cfg.get("wallpaper_engine_path", ""))
        WallpaperPicker(self.root, we, self.monitors, self._add_wallpaper)

    def add_wallpaper_file(self):
        path = filedialog.askopenfilename(title="Choose a wallpaper (project.json, video, web page...)")
        if path:
            self._add_wallpaper({"type": "wallpaper", "value": os.path.normpath(path),
                                 "monitor": self._ask_we_monitor()})

    def add_wallpaper_playlist(self):
        name = simpledialog.askstring("Playlist", "Name of the Wallpaper Engine playlist:", parent=self.root)
        if name:
            self._add_wallpaper({"type": "playlist", "value": name, "monitor": self._ask_we_monitor()})

    def _ask_we_monitor(self, current: int = -1) -> int:
        v = simpledialog.askinteger(
            "Monitor", "Wallpaper Engine monitor number (0 = first).\nLeave empty or -1 to let Wallpaper "
                       "Engine decide:", parent=self.root, initialvalue=current, minvalue=-1, maxvalue=16)
        return -1 if v is None else v

    def edit_wallpaper_monitor(self):
        sel = self.wp_tree.selection()
        if sel and self.mode:
            wp = self.mode["wallpapers"][int(sel[0])]
            wp["monitor"] = self._ask_we_monitor(wp["monitor"])
            self.mark_dirty()
            self.refresh_wallpapers()

    def del_wallpaper(self):
        sel = self.wp_tree.selection()
        if sel and self.mode:
            del self.mode["wallpapers"][int(sel[0])]
            self.mark_dirty()
            self.refresh_wallpapers()

    def browse_we(self):
        path = filedialog.askopenfilename(title="Find wallpaper64.exe", filetypes=[("Programs", "*.exe")])
        if path:
            self.we_var.set(os.path.normpath(path))

    # ---------------------------------------------------------------- actions
    def redetect(self):
        self.monitors = winapi.get_monitors()
        self.refresh_apps()
        self.load_app_form()
        self.status(f"Found {len(self.monitors)} monitor(s).")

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
                winapi.set_autostart(self.autostart_var.get(), autostart_command())
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Save failed", str(e))
            return False
        self.dirty = False
        self.root.title("ModeSwitch")
        if sys.platform == "win32" and not winapi.background_app_running():
            from .daemon import start_background_app
            start_background_app()
            self.status("Saved, and started ModeSwitch in the background (see the tray).")
        else:
            self.status("Saved. The running ModeSwitch picks up changes automatically.")
        return True

    def test_mode(self, launch_apps: bool = True):
        if not self.mode or not self.save():
            return
        mode, cfg = copy.deepcopy(self.mode), copy.deepcopy(self.cfg)
        self.status(f"Applying '{mode['name']}'...")

        def worker():
            try:
                if launch_apps:
                    state = config.load_state()
                    cur = int(state.get("current", -1))
                    prev = cfg["modes"][cur] if 0 <= cur < len(cfg["modes"]) else None
                    prev_windows = [OpenedWindow.from_json(d) for d in state.get("opened", [])]
                    result = Switcher(cfg).apply(mode, prev, prev_windows)
                    config.save_state({"current": self.mi, "opened": [w.to_json() for w in result.opened]})
                    summary = ", ".join(result.summary)
                else:
                    _, _, n = Switcher(cfg).place_apps(mode, launch_apps=False)
                    summary = f"arranged {n} open window(s)"
                msg = f"Applied '{mode['name']}': {summary or 'done'}."
            except Exception as e:  # noqa: BLE001
                log.exception("test failed")
                msg = f"Failed: {e}"
            self.root.after(0, lambda: self.status(msg))
        threading.Thread(target=worker, daemon=True).start()

    def on_close(self):
        if self.dirty:
            ans = messagebox.askyesnocancel("Unsaved changes", "Save changes before closing?")
            if ans is None:
                return
            if ans and not self.save():
                return
        self.root.destroy()


def run_editor() -> None:
    winapi.set_dpi_aware()
    root = tk.Tk()
    Editor(root)
    root.mainloop()
