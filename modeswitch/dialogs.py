"""Pop-up dialogs for the editor (installed apps, websites, wallpapers, hotkeys...)."""
from __future__ import annotations

import ntpath
import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import catalog, config, wallpaper, winapi
from .hotkeys import normalize_hotkey
from .style import (FAMILY, button, dark_titlebar, entry, font, label, option_menu, segmented,
                    style_listbox, switch, textbox)

try:
    import keyboard
except Exception:  # noqa: BLE001 - keyboard needs root on Linux, etc.
    keyboard = None

try:
    from PIL import Image
except ImportError:
    Image = None


class Dialog(ctk.CTkToplevel):
    """Base dialog: title, body frame, and a footer with Cancel / OK."""

    def __init__(self, master, pal: dict, title: str, subtitle: str = "", size=(560, 480),
                 ok_text: str = "Done", ok=None):
        super().__init__(master, fg_color=pal["main"])
        self.pal = pal
        self.title(title)
        self.geometry(f"{size[0]}x{size[1]}")
        self.transient(master.winfo_toplevel())
        self.after(10, lambda: dark_titlebar(self, pal))
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(18, 6))
        label(head, pal, title, "title").pack(anchor="w")
        if subtitle:
            label(head, pal, subtitle, "muted", wraplength=size[0] - 40, justify="left").pack(anchor="w", pady=(2, 0))
        foot = ctk.CTkFrame(self, fg_color=pal["card"], corner_radius=0, height=64)
        foot.pack(fill="x", side="bottom")
        foot.pack_propagate(False)
        if ok is not None:
            button(foot, pal, ok_text, ok, "primary").pack(side="right", padx=(6, 16), pady=14)
        button(foot, pal, "Cancel", self.destroy, "ghost", width=90).pack(side="right", pady=14)
        self.footer = foot
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=20, pady=(6, 14))
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(50, self.lift)


class SearchList(ctk.CTkFrame):
    """Search box + list (fast even with hundreds of rows)."""

    def __init__(self, master, pal: dict, placeholder: str = "Search", multi: bool = True):
        super().__init__(master, fg_color="transparent")
        self.query = tk.StringVar()
        e = entry(self, pal, self.query, placeholder_text=placeholder)
        e.pack(fill="x")
        e.focus_set()
        box = ctk.CTkFrame(self, fg_color=pal["input"], corner_radius=8)
        box.pack(fill="both", expand=True, pady=(10, 0))
        self.lb = tk.Listbox(box, selectmode="extended" if multi else "browse", exportselection=False)
        style_listbox(self.lb, pal)
        sb = ctk.CTkScrollbar(box, command=self.lb.yview, button_color=pal["select"],
                              button_hover_color=pal["faint"])
        self.lb.configure(yscrollcommand=sb.set)
        self.lb.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        sb.pack(side="right", fill="y", pady=8)
        self.items: list = []
        self.shown: list = []
        self.text_of = str
        self.query.trace_add("write", lambda *_: self.fill())

    def set_items(self, items, text_of=str):
        self.items, self.text_of = items, text_of
        self.fill()

    def fill(self):
        q = self.query.get().lower()
        self.shown = [it for it in self.items if q in self.text_of(it).lower()]
        self.lb.delete(0, "end")
        for it in self.shown:
            self.lb.insert("end", "  " + self.text_of(it))

    def selected(self) -> list:
        return [self.shown[i] for i in self.lb.curselection()]


# ============================================================================ apps
class InstalledAppPicker(Dialog):
    def __init__(self, master, pal, on_pick):
        super().__init__(master, pal, "Add installed apps",
                         "Everything in your Start menu, plus Microsoft Store apps. Ctrl+click to pick several.",
                         ok_text="Add", ok=self.ok)
        self.on_pick = on_pick
        self.list = SearchList(self.body, pal, "Search apps")
        self.list.pack(fill="both", expand=True)
        self.list.lb.insert("end", "  Looking for installed apps...")
        self.list.lb.bind("<Double-1>", lambda e: self.ok())
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        apps = catalog.list_installed_apps()
        try:
            self.after(0, lambda: self.list.set_items(
                apps, lambda a: a.name + ("   (Store)" if a.source == "Store" else "")))
        except (tk.TclError, RuntimeError):
            pass

    def ok(self):
        picked = self.list.selected()
        if picked:
            self.on_pick(picked)
        self.destroy()


class WindowPicker(Dialog):
    def __init__(self, master, pal, on_pick):
        super().__init__(master, pal, "Add from an open window",
                         "Pick windows that are open right now. Their program and current position "
                         "are copied into the mode.", ok_text="Add", ok=self.ok)
        self.on_pick = on_pick
        self.list = SearchList(self.body, pal, "Search windows")
        self.list.pack(fill="both", expand=True)
        wins = sorted(winapi.list_windows(), key=lambda w: (w.exe.lower(), w.title.lower()))
        self.list.set_items(wins, lambda w: f"{w.title}   —   {w.exe}")
        self.list.lb.bind("<Double-1>", lambda e: self.ok())

    def ok(self):
        picked = self.list.selected()
        if picked:
            self.on_pick(picked)
        self.destroy()


class ProgramPicker(Dialog):
    def __init__(self, master, pal, on_pick):
        super().__init__(master, pal, "Pick a running program",
                         "Start the program first (e.g. your game), then pick it here.",
                         size=(520, 460), ok_text="Add", ok=self.ok)
        self.on_pick = on_pick
        self.list = SearchList(self.body, pal, "Search programs")
        self.list.pack(fill="both", expand=True)
        seen: dict[str, str] = {}
        for w in winapi.list_windows():
            seen.setdefault(w.exe, w.title)
        self.list.set_items(sorted(seen.items(), key=lambda kv: kv[0].lower()),
                            lambda kv: f"{kv[0]}   —   {kv[1]}")
        self.list.lb.bind("<Double-1>", lambda e: self.ok())

    def ok(self):
        picked = [exe for exe, _ in self.list.selected()]
        if picked:
            self.on_pick(picked)
        self.destroy()


class WebsitesDialog(Dialog):
    def __init__(self, master, pal, on_done, app: dict | None = None):
        super().__init__(master, pal, "Websites", "They open as tabs in one new browser window, "
                         "which you can place on the layout like any app.", size=(560, 520), ok=self.ok)
        self.on_done, self.app = on_done, app or {}
        self.browsers = catalog.list_browsers()
        current = self.app.get("path") or ""
        if current and not any(p.lower() == current.lower() for _, p in self.browsers):
            self.browsers.append((ntpath.basename(current), current))
        label(self.body, pal, "NAME", "caps").pack(anchor="w")
        self.name = tk.StringVar(value=self.app.get("name") or "Websites")
        entry(self.body, pal, self.name).pack(fill="x", pady=(4, 12))
        label(self.body, pal, "BROWSER", "caps").pack(anchor="w")
        names = [n for n, _ in self.browsers] + ["Other..."]
        self.browser = option_menu(self.body, pal, names, command=self._maybe_other)
        self.browser.pack(fill="x", pady=(4, 12))
        idx = next((i for i, (_, p) in enumerate(self.browsers) if p.lower() == current.lower()), 0)
        if self.browsers:
            self.browser.set(self.browsers[idx][0])
        label(self.body, pal, "WEBSITES - ONE PER LINE", "caps").pack(anchor="w")
        self.urls = textbox(self.body, pal, height=160)
        self.urls.pack(fill="both", expand=True, pady=(4, 0))
        self.urls.insert("1.0", "\n".join(self.app.get("urls") or ["https://"]))

    def _maybe_other(self, value):
        if value != "Other...":
            return
        path = filedialog.askopenfilename(parent=self, title="Choose the browser's .exe",
                                          filetypes=[("Programs", "*.exe")])
        if path:
            path = os.path.normpath(path)
            self.browsers.append((ntpath.basename(path), path))
            self.browser.configure(values=[n for n, _ in self.browsers] + ["Other..."])
            self.browser.set(self.browsers[-1][0])
        elif self.browsers:
            self.browser.set(self.browsers[0][0])

    def ok(self):
        urls = [u.strip() for u in self.urls.get("1.0", "end").splitlines()
                if u.strip() and u.strip() not in ("https://", "http://")]
        path = next((p for n, p in self.browsers if n == self.browser.get()), "")
        if not urls or not path:
            messagebox.showinfo("Websites", "Pick a browser and add at least one website.", parent=self)
            return
        self.on_done({"name": self.name.get().strip() or "Websites", "path": path, "urls": urls,
                      "match_exe": ntpath.basename(path), "match_title": "", "always_launch": True})
        self.destroy()


# ============================================================================ wallpapers
class WallpaperPicker(Dialog):
    def __init__(self, master, pal, we_exe: str, monitors, on_pick):
        super().__init__(master, pal, "Choose a wallpaper", "Your Workshop subscriptions and own projects.",
                         size=(820, 560), ok_text="Use wallpaper", ok=self.ok)
        self.on_pick = on_pick
        self._img = None
        row = ctk.CTkFrame(self.body, fg_color="transparent")
        row.pack(fill="both", expand=True)
        self.list = SearchList(row, pal, "Search wallpapers", multi=False)
        self.list.pack(side="left", fill="both", expand=True)
        side = ctk.CTkFrame(row, fg_color=pal["card"], corner_radius=10, width=300)
        side.pack(side="left", fill="y", padx=(12, 0))
        side.pack_propagate(False)
        self.preview = ctk.CTkLabel(side, text="Select a wallpaper", text_color=pal["muted"],
                                    width=280, height=200)
        self.preview.pack(padx=10, pady=10)
        label(side, pal, "MONITOR", "caps").pack(anchor="w", padx=12)
        self.mon_values = ["Wallpaper Engine decides"] + [f"Monitor {i}  ({m.rect.width}x{m.rect.height})"
                                                         for i, m in enumerate(monitors)]
        self.mon = option_menu(side, pal, self.mon_values)
        self.mon.pack(fill="x", padx=12, pady=(4, 0))
        items = wallpaper.list_wallpapers(we_exe)
        self.list.set_items(items, lambda it: it.title)
        if not items:
            self.list.lb.insert("end", "  No wallpapers found - check the Wallpaper Engine path in Settings,")
            self.list.lb.insert("end", "  or close this and use 'Add file'.")
        self.list.lb.bind("<<ListboxSelect>>", lambda e: self.show_preview())
        self.list.lb.bind("<Double-1>", lambda e: self.ok())

    def show_preview(self):
        sel = self.list.selected()
        if not sel:
            return
        it = sel[0]
        self._img = None
        if Image is not None and it.preview and os.path.isfile(it.preview):
            try:
                img = Image.open(it.preview)
                img.thumbnail((280, 200))
                self._img = ctk.CTkImage(light_image=img, dark_image=img, size=img.size)
            except Exception:  # noqa: BLE001
                self._img = None
        self.preview.configure(image=self._img, text="" if self._img else it.title)

    def ok(self):
        sel = self.list.selected()
        if sel:
            self.on_pick({"type": "wallpaper", "value": sel[0].file,
                          "monitor": self.mon_values.index(self.mon.get()) - 1})
        self.destroy()


# ============================================================================ small ones
class TimeDialog(Dialog):
    def __init__(self, master, pal, on_done):
        super().__init__(master, pal, "Switch at a time", size=(460, 330), ok_text="Add", ok=self.ok)
        self.on_done = on_done
        label(self.body, pal, "TIME (24-HOUR)", "caps").pack(anchor="w")
        row = ctk.CTkFrame(self.body, fg_color="transparent")
        row.pack(anchor="w", pady=(4, 14))
        self.hour = option_menu(row, pal, [f"{h:02d}" for h in range(24)], width=80)
        self.minute = option_menu(row, pal, [f"{m:02d}" for m in range(0, 60, 5)], width=80)
        self.hour.set("09")
        self.minute.set("00")
        self.hour.pack(side="left")
        label(row, pal, " : ", "head").pack(side="left")
        self.minute.pack(side="left")
        label(self.body, pal, "DAYS", "caps").pack(anchor="w")
        quick = segmented(self.body, pal, ["Weekdays", "Weekends", "Every day"], command=self._quick)
        quick.pack(anchor="w", pady=(4, 8))
        days = ctk.CTkFrame(self.body, fg_color="transparent")
        days.pack(anchor="w")
        self.day_vars = []
        for i, d in enumerate(config.DAYS):
            v = tk.BooleanVar(value=i < 5)
            ctk.CTkCheckBox(days, text=d, variable=v, width=56, checkbox_width=18, checkbox_height=18,
                            fg_color=pal["accent"], hover_color=pal["accent_hover"],
                            checkmark_color=pal["accent_ink"], border_color=pal["line"],
                            text_color=pal["text"], font=font(12), corner_radius=4).pack(side="left")
            self.day_vars.append(v)

    def _quick(self, which):
        on = {"Weekdays": range(5), "Weekends": range(5, 7), "Every day": range(7)}[which]
        for i, v in enumerate(self.day_vars):
            v.set(i in on)

    def ok(self):
        days = [i for i, v in enumerate(self.day_vars) if v.get()]
        if not days:
            messagebox.showinfo("Time", "Pick at least one day.", parent=self)
            return
        self.on_done({"time": f"{self.hour.get()}:{self.minute.get()}", "days": days})
        self.destroy()


def ask_text(master, pal, title: str, prompt: str, initial: str = "") -> str | None:
    """Small themed text prompt; returns None if cancelled."""
    result: dict = {}

    def ok():
        result["v"] = var.get().strip()
        dlg.destroy()

    dlg = Dialog(master, pal, title, size=(440, 230), ok_text="OK", ok=ok)
    label(dlg.body, pal, prompt.upper(), "caps").pack(anchor="w")
    var = tk.StringVar(value=initial)
    e = entry(dlg.body, pal, var)
    e.pack(fill="x", pady=(4, 0))
    e.focus_set()
    e.bind("<Return>", lambda _e: ok())
    dlg.grab_set()
    master.wait_window(dlg)
    return result.get("v") or None


_TK_KEYS = {"prior": "page up", "next": "page down", "return": "enter", "escape": "esc",
            "caps_lock": "caps lock", "scroll_lock": "scroll lock", "num_lock": "num lock",
            "back_space": "backspace", "minus": "-", "equal": "=", "comma": ",", "period": ".",
            "slash": "/", "backslash": "\\", "semicolon": ";", "apostrophe": "'", "grave": "`",
            "bracketleft": "[", "bracketright": "]"}


def record_hotkey(master, pal, callback) -> None:
    """Capture a key combination and pass it on in canonical form."""
    dlg = ctk.CTkToplevel(master, fg_color=pal["main"])
    dlg.title("Record hotkey")
    dlg.geometry("380x170")
    dlg.transient(master.winfo_toplevel())
    dlg.after(10, lambda: dark_titlebar(dlg, pal))
    label(dlg, pal, "Press the keys", "title", anchor="center").pack(pady=(26, 4))
    label(dlg, pal, "e.g. Ctrl + Alt + Shift + D   ·   Esc to cancel", "muted",
          anchor="center").pack()
    dlg.after(50, dlg.grab_set)
    dlg.focus_force()

    def done(combo):
        try:
            combo = normalize_hotkey(combo) if combo else combo
        except ValueError:
            pass
        try:
            dlg.grab_release()
            dlg.destroy()
        except tk.TclError:
            pass
        if combo:
            callback(combo)

    if keyboard is not None and sys.platform == "win32":
        def worker():
            try:
                combo = keyboard.read_hotkey(suppress=False)
            except Exception:  # noqa: BLE001
                combo = ""
            master.after(0, lambda: done("" if combo == "esc" else combo))
        threading.Thread(target=worker, daemon=True).start()
        return

    def on_key(e):
        ks = e.keysym.lower()
        if ks.split("_")[0] in ("shift", "control", "alt", "super", "win", "meta"):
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
    dlg.bind("<KeyPress>", on_key)


__all__ = ["InstalledAppPicker", "WindowPicker", "ProgramPicker", "WebsitesDialog", "WallpaperPicker",
           "TimeDialog", "ask_text", "record_hotkey", "switch", "FAMILY"]
