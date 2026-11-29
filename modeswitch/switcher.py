"""Applies a mode: wallpaper, do-not-disturb, closing/launching apps and placing windows."""
from __future__ import annotations

import logging
import ntpath
import os
import shlex
import subprocess
import sys
import time

from . import wallpaper, winapi
from .geometry import Monitor, Rect, fraction_to_rect, resolve_monitor

log = logging.getLogger(__name__)


def match_exe(app: dict) -> str:
    exe = (app.get("match_exe") or "").strip()
    if not exe:
        path = os.path.expandvars(app.get("path", ""))
        if path.lower().endswith(".exe"):
            exe = ntpath.basename(path)
    return exe.lower()


def window_matches(win: winapi.WindowInfo, app: dict) -> bool:
    exe = match_exe(app)
    title = (app.get("match_title") or "").strip().lower()
    if not exe and not title:
        return False
    if exe and win.exe.lower() != exe:
        return False
    if title and title not in win.title.lower():
        return False
    return True


def target_rect(app: dict, monitors: list[Monitor]) -> tuple[Monitor, Rect]:
    mon = resolve_monitor(monitors, app.get("monitor", ""), app.get("monitor_index"))
    if app.get("state") == "maximized":
        return mon, mon.work
    return mon, fraction_to_rect(mon.work, app["x"], app["y"], app["w"], app["h"])


def launch(app: dict) -> None:
    path = os.path.expandvars(app.get("path", "")).strip().strip('"')
    args = app.get("args", "").strip()
    if not path:
        raise ValueError(f"{app.get('name')}: no path set")
    cwd = app.get("working_dir") or (os.path.dirname(path) if os.path.isfile(path) else None)
    log.info("launching %s", path)
    if path.lower().endswith(".exe") and os.path.isfile(path):
        if sys.platform == "win32":
            subprocess.Popen(f'"{path}" {args}'.strip(), cwd=cwd, close_fds=True,
                             creationflags=0x00000008 | 0x00000200)  # DETACHED | NEW_GROUP
        else:
            subprocess.Popen([path, *shlex.split(args)], cwd=cwd)
    elif sys.platform == "win32":
        # .lnk shortcuts, URLs (steam://, https://), shell:AppsFolder\... store apps
        if args:
            os.startfile(path, arguments=args, cwd=cwd)
        else:
            os.startfile(path)
    else:
        subprocess.Popen(["xdg-open", path])


class Switcher:
    def __init__(self, cfg: dict):
        self.cfg = cfg

    # --------------------------------------------------------------- public
    def apply(self, mode: dict, previous: dict | None = None, launch_apps: bool = True) -> None:
        started = time.time()
        log.info("=== switching to mode %r ===", mode["name"])
        monitors = winapi.get_monitors()

        self._close_previous(mode, previous)
        self._close_listed(mode.get("close_on_enter", []))

        if mode.get("dnd", "unchanged") != "unchanged":
            ok = winapi.set_do_not_disturb(mode["dnd"])
            log.info("do not disturb -> %s (%s)", mode["dnd"], "ok" if ok else "failed")

        we = wallpaper.resolve_exe(self.cfg.get("wallpaper_engine_path", ""))
        for entry in mode.get("wallpapers", []):
            wallpaper.apply(we, entry)

        for cmd in mode.get("commands", []):
            try:
                kwargs = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
                subprocess.Popen(cmd, shell=True, **kwargs)
            except OSError:
                log.exception("command failed: %s", cmd)

        self.place_apps(mode, monitors, launch_apps=launch_apps)
        log.info("=== mode %r done in %.1fs ===", mode["name"], time.time() - started)

    def place_apps(self, mode: dict, monitors: list[Monitor] | None = None,
                   launch_apps: bool = True) -> None:
        monitors = monitors or winapi.get_monitors()
        timeout = float(self.cfg.get("launch_timeout", 20))
        claimed: set[int] = set()
        placed: list[tuple[int, dict, Rect]] = []
        focus_hwnd = None

        # Apps are handled strictly in list order: each one's window must appear (or time
        # out) before the next app is launched.
        for app in mode.get("apps", []):
            try:
                hwnd = self._get_window(app, claimed, timeout, launch_apps)
            except Exception:
                log.exception("could not start %s", app.get("name"))
                continue
            if not hwnd:
                log.warning("no window found for %s", app.get("name"))
                continue
            claimed.add(hwnd)
            _, rect = target_rect(app, monitors)
            winapi.place_window(hwnd, rect, app.get("state", "normal"))
            if app.get("state") != "minimized":
                winapi.raise_window(hwnd)
            placed.append((hwnd, app, rect))
            if app.get("focus"):
                focus_hwnd = hwnd
            if app.get("wait_seconds"):
                time.sleep(float(app["wait_seconds"]))

        # Many apps restore their own saved position shortly after starting; put them back.
        settle = float(self.cfg.get("settle_seconds", 1.5))
        if placed and settle > 0:
            time.sleep(settle)
            for hwnd, app, rect in placed:
                if not winapi.window_exists(hwnd) or app.get("state") != "normal":
                    continue
                cur = winapi.visible_rect(hwnd)
                if cur is None or not cur.close_to(rect, 4) or winapi.is_maximized(hwnd):
                    log.info("re-placing %s (moved itself to %s)", app.get("name"), cur)
                    winapi.place_window(hwnd, rect, "normal")
        if focus_hwnd:
            winapi.focus_window(focus_hwnd)

    # --------------------------------------------------------------- helpers
    def _find(self, app: dict, exclude: set[int]) -> list[winapi.WindowInfo]:
        wins = [w for w in winapi.list_windows() if window_matches(w, app) and w.hwnd not in exclude]
        # Prefer the biggest window (skips splash screens / mini players).
        wins.sort(key=lambda w: -(w.rect.width * w.rect.height))
        return wins

    def _get_window(self, app: dict, claimed: set[int], timeout: float, launch_apps: bool) -> int | None:
        if not app.get("always_launch"):
            existing = self._find(app, claimed)
            if existing:
                log.info("%s already open", app.get("name"))
                return existing[0].hwnd
        if not launch_apps:
            return None
        before = {w.hwnd for w in winapi.list_windows() if window_matches(w, app)}
        launch(app)
        if not match_exe(app) and not app.get("match_title"):
            log.warning("%s has no 'match exe' or 'match title'; can't find its window",
                        app.get("name"))
            return None
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(0.25)
            new = self._find(app, claimed | before)
            if new:
                time.sleep(0.4)  # let the window finish initialising
                again = self._find(app, claimed | before)
                return (again or new)[0].hwnd
        return None

    def _close_previous(self, mode: dict, previous: dict | None) -> None:
        if not previous or not previous.get("close_apps_on_exit") or previous is mode:
            return
        keep = {(match_exe(a), (a.get("match_title") or "").lower()) for a in mode.get("apps", [])}
        windows = winapi.list_windows()
        for app in previous.get("apps", []):
            if (match_exe(app), (app.get("match_title") or "").lower()) in keep:
                continue
            for w in windows:
                if window_matches(w, app):
                    log.info("closing %s (%s)", app.get("name"), w.title)
                    winapi.close_window(w.hwnd)

    def _close_listed(self, names: list[str]) -> None:
        targets = {n.strip().lower() for n in names if n.strip()}
        if not targets:
            return
        for w in winapi.list_windows():
            if w.exe.lower() in targets:
                log.info("closing %s", w.title)
                winapi.close_window(w.hwnd)
