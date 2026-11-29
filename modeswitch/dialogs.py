"""Pickers and small dialogs used by the editor."""
from __future__ import annotations

import ntpath
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from . import catalog, config, winapi
from .ui import Dialog, ScrollText, px


class InstalledAppPicker(Dialog):
    """Everything in the Start menu plus Microsoft Store apps, searchable."""

    def __init__(self, master, on_pick):
        super().__init__(master, "Add installed apps", (620, 520))
        self.on_pick = on_pick
        self.apps: list[catalog.InstalledApp] = []
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="Search:").pack(side="left")
        self.query = tk.StringVar()
        self.query.trace_add("write", lambda *_: self.fill())
        e = ttk.Entry(top, textvariable=self.query)
        e.pack(side="left", fill="x", expand=True, padx=6)
        e.focus_set()
        self.buttons("Add selected", self.ok)
        body = ttk.Frame(self, padding=(10, 0))
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, columns=("name", "source"), show="headings", selectmode="extended")
        self.tree.heading("name", text="App")
        self.tree.heading("source", text="From")
        self.tree.column("name", width=px(420))
        self.tree.column("source", width=px(110), stretch=False)
        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.ok())
        self.tree.insert("", "end", iid="loading", values=("Looking for installed apps...", ""))
        self.finish_build()
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        apps = catalog.list_installed_apps()
        try:
            self.after(0, lambda: self._loaded(apps))
        except tk.TclError:
            pass  # dialog closed meanwhile

    def _loaded(self, apps):
        self.apps = apps
        self.fill()

    def fill(self):
        if not self.apps:
            return
        q = self.query.get().lower()
        self.tree.delete(*self.tree.get_children())
        for i, a in enumerate(self.apps):
            if q in a.name.lower():
                self.tree.insert("", "end", iid=str(i), values=(a.name, a.source))

    def ok(self):
        picked = [self.apps[int(i)] for i in self.tree.selection() if i != "loading"]
        if picked:
            self.on_pick(picked)
        self.destroy()


class WebsitesDialog(Dialog):
    """Pick a browser and the websites it should open (as tabs in one window)."""

    def __init__(self, master, on_done, app: dict | None = None):
        super().__init__(master, "Websites", (560, 460))
        self.on_done = on_done
        self.app = app or {}
        self.browsers = catalog.list_browsers()
        f = ttk.Frame(self, padding=10)
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="Name").grid(row=0, column=0, sticky="w", pady=3)
        self.name = tk.StringVar(value=self.app.get("name") or "Websites")
        ttk.Entry(f, textvariable=self.name).grid(row=0, column=1, sticky="ew", pady=3)
        ttk.Label(f, text="Browser").grid(row=1, column=0, sticky="w", pady=3, padx=(0, 8))
        values = [n for n, _ in self.browsers] + ["Other..."]
        self.browser = ttk.Combobox(f, values=values, state="readonly")
        self.browser.grid(row=1, column=1, sticky="ew", pady=3)
        current = self.app.get("path") or ""
        idx = next((i for i, (_, p) in enumerate(self.browsers) if p.lower() == current.lower()), -1)
        if current and idx < 0:  # a browser chosen earlier via "Other..."
            self.browsers.append((ntpath.basename(current), current))
            idx = len(self.browsers) - 1
        self.browser.configure(values=[n for n, _ in self.browsers] + ["Other..."])
        if self.browsers:
            self.browser.current(max(idx, 0))
        self.browser.bind("<<ComboboxSelected>>", lambda e: self._maybe_other())
        ttk.Label(f, text="Websites, one per line (they open as tabs in one new window):"
                  ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 3))
        self.urls = ScrollText(f, height=10)
        self.urls.grid(row=3, column=0, columnspan=2, sticky="nsew")
        f.rowconfigure(3, weight=1)
        self.urls.set_lines(self.app.get("urls") or ["https://"])
        self.buttons("OK", self.ok)
        self.finish_build()

    def _maybe_other(self):
        if self.browser.get() != "Other...":
            return
        from tkinter import filedialog
        path = filedialog.askopenfilename(parent=self, title="Choose the browser's .exe",
                                          filetypes=[("Programs", "*.exe")])
        if path:
            self.browsers.append((ntpath.basename(path), path.replace("/", "\\")))
            self.browser.configure(values=[n for n, _ in self.browsers] + ["Other..."])
            self.browser.current(len(self.browsers) - 1)
        elif self.browsers:
            self.browser.current(0)

    def ok(self):
        urls = [u for u in self.urls.get_lines() if u not in ("https://", "http://")]
        i = self.browser.current()
        if not urls:
            messagebox.showinfo("Websites", "Add at least one website.", parent=self)
            return
        if not (0 <= i < len(self.browsers)):
            messagebox.showinfo("Websites", "Choose a browser.", parent=self)
            return
        path = self.browsers[i][1]
        self.on_done({"name": self.name.get().strip() or "Websites", "path": path, "urls": urls,
                      "match_exe": ntpath.basename(path), "match_title": "", "always_launch": True})
        self.destroy()


class TimeDialog(Dialog):
    """'Switch at 09:00 on Mon-Fri'."""

    def __init__(self, master, on_done):
        super().__init__(master, "Switch at a time", (420, 220))
        self.on_done = on_done
        f = ttk.Frame(self, padding=12)
        f.pack(fill="both", expand=True)
        row = ttk.Frame(f)
        row.pack(anchor="w")
        ttk.Label(row, text="Time (24h)").pack(side="left")
        self.hour = ttk.Spinbox(row, from_=0, to=23, width=3, format="%02.0f", wrap=True)
        self.minute = ttk.Spinbox(row, from_=0, to=59, width=3, format="%02.0f", wrap=True, increment=5)
        self.hour.set("09")
        self.minute.set("00")
        self.hour.pack(side="left", padx=(8, 2))
        ttk.Label(row, text=":").pack(side="left")
        self.minute.pack(side="left", padx=2)
        days = ttk.Frame(f)
        days.pack(anchor="w", pady=(12, 0))
        self.day_vars = []
        for i, d in enumerate(config.DAYS):
            v = tk.BooleanVar(value=i < 5)
            ttk.Checkbutton(days, text=d, variable=v).pack(side="left", padx=(0, 6))
            self.day_vars.append(v)
        self.buttons("Add", self.ok)
        self.finish_build()

    def ok(self):
        try:
            h, m = int(self.hour.get()), int(self.minute.get())
            assert 0 <= h <= 23 and 0 <= m <= 59
        except (ValueError, AssertionError):
            messagebox.showinfo("Time", "Enter a valid time.", parent=self)
            return
        days = [i for i, v in enumerate(self.day_vars) if v.get()]
        if not days:
            messagebox.showinfo("Time", "Pick at least one day.", parent=self)
            return
        self.on_done({"time": f"{h:02d}:{m:02d}", "days": days})
        self.destroy()


class ProgramPicker(Dialog):
    """Pick from programs that currently have a window open (e.g. a game)."""

    def __init__(self, master, on_pick):
        super().__init__(master, "Pick a running program", (520, 420))
        self.on_pick = on_pick
        ttk.Label(self, text="Start the program first (e.g. your game), then pick it here.",
                  padding=(10, 8)).pack(anchor="w")
        self.buttons("Add", self.ok)
        body = ttk.Frame(self, padding=(10, 0))
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, columns=("exe", "title"), show="headings")
        self.tree.heading("exe", text="Program")
        self.tree.heading("title", text="Window")
        self.tree.column("exe", width=px(160), stretch=False)
        self.tree.pack(fill="both", expand=True)
        seen = {}
        for w in winapi.list_windows():
            seen.setdefault(w.exe, w.title)
        for exe, title in sorted(seen.items(), key=lambda kv: kv[0].lower()):
            self.tree.insert("", "end", iid=exe, values=(exe, title))
        self.tree.bind("<Double-1>", lambda e: self.ok())
        self.finish_build()

    def ok(self):
        if self.tree.selection():
            self.on_pick(list(self.tree.selection()))
        self.destroy()
