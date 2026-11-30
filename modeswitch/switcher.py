"""Applies a mode: wallpaper, do-not-disturb, closing/launching apps and placing windows."""
from __future__ import annotations

import logging
import os
import shlex
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass, field

from . import catalog, wallpaper, winapi
from .geometry import Monitor, Rect, fraction_to_rect, resolve_monitor

log = logging.getLogger(__name__)
CREATE_NO_WINDOW = 0x08000000
# Never force-quit these, whatever a mode says.
PROTECTED_EXES = {"explorer.exe", "dwm.exe", "csrss.exe", "winlogon.exe", "svchost.exe",
                  "applicationframehost.exe", "pythonw.exe", "python.exe", "modeswitch.exe",
                  "wallpaper32.exe", "wallpaper64.exe", "steamwebhelper.exe"}


@dataclass
class OpenedWindow:
    """A window a mode put on screen; remembered so it can be closed when leaving."""
    hwnd: int
    exe: str
    app: str

    def to_json(self) -> dict:
        return {"hwnd": self.hwnd, "exe": self.exe, "app": self.app}

    @staticmethod
    def from_json(d: dict) -> "OpenedWindow":
        return OpenedWindow(int(d.get("hwnd", 0)), str(d.get("exe", "")), str(d.get("app", "")))


@dataclass
class SwitchResult:
    opened: list[OpenedWindow] = field(default_factory=list)   # windows this mode now owns
    closed_layout: dict = field(default_factory=dict)          # app name -> where it was (for undo)
    summary: list[str] = field(default_factory=list)           # short notes for the banner


def run_commands(lines: list[str]) -> None:
    for cmd in lines:
        try:
            kwargs = {"creationflags": CREATE_NO_WINDOW} if sys.platform == "win32" else {}
            subprocess.Popen(cmd, shell=True, **kwargs)
        except OSError:
            log.exception("command failed: %s", cmd)


def send_webhooks(lines: list[str]) -> None:
    for hook in lines:
        threading.Thread(target=call_webhook, args=(hook,), daemon=True).start()


def looks_like_game(app: dict) -> bool:
    path = (app.get("path") or "").lower()
    return ("://" in path or path.endswith(".url") or "steamapps" in path
            or "epic games" in path or "riot games" in path or not has_match_rule(app))


def layout_of(win: winapi.WindowInfo, monitors: list[Monitor]) -> dict:
    """Where a window is right now, in the same form an app's layout is stored."""
    from .geometry import monitor_for_rect, rect_to_fraction
    m = monitor_for_rect(monitors, win.rect)
    state = "maximized" if win.maximized else "minimized" if win.minimized else "normal"
    out = {"monitor": m.device, "monitor_index": m.index, "state": state}
    if state == "normal":
        out.update(zip(("x", "y", "w", "h"), rect_to_fraction(m.work, win.rect)))
    return out


def summarize_names(verb: str, names: list[str]) -> str:
    names = list(dict.fromkeys(n for n in names if n))
    if not names:
        return ""
    if len(names) <= 2:
        return f"{verb} {' & '.join(names)}"
    return f"{verb} {len(names)} apps"


def match_exe(app: dict) -> str:
    exe = (app.get("match_exe") or "").strip()
    if not exe:
        path = os.path.expandvars(app.get("path", ""))
        exe = catalog.exe_for_launcher(path, app.get("args", "")) if path.lower().endswith(".exe") else ""
    return exe.lower()


def has_match_rule(app: dict) -> bool:
    return bool(match_exe(app) or (app.get("match_title") or "").strip())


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
    if app.get("urls"):
        extra = subprocess.list2cmdline(catalog.browser_args(path, app["urls"]))
        args = f"{args} {extra}".strip()
    if not path:
        raise ValueError(f"{app.get('name')}: no program set")
    log.info("launching %s %s", path, args)
    if sys.platform != "win32":
        if os.path.isfile(path):
            subprocess.Popen([path, *shlex.split(args)])
        return
    if path.lower().endswith(".exe") and os.path.isfile(path):
        cwd = app.get("working_dir") or os.path.dirname(path)
        subprocess.Popen(f'"{path}" {args}'.strip(), cwd=cwd, close_fds=True,
                         creationflags=0x00000008 | 0x00000200)  # DETACHED | NEW_GROUP
    elif path.lower().startswith("shell:"):
        subprocess.Popen(["explorer.exe", path])  # Microsoft Store apps
    elif args:
        os.startfile(path, arguments=args, cwd=app.get("working_dir") or None)
    else:
        os.startfile(path)  # .lnk, .url, steam://..., https://...


def call_webhook(line: str) -> None:
    """'https://...' does a GET; 'POST https://...' does a POST."""
    method, _, url = line.strip().partition(" ") if line.upper().startswith(("GET ", "POST ")) \
        else ("GET", "", line.strip())
    try:
        req = urllib.request.Request(url.strip(), method=method.upper(),
                                     data=b"" if method.upper() == "POST" else None,
                                     headers={"User-Agent": "ModeSwitch"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            log.info("web request %s -> %s", url.split("?")[0], resp.status)
    except Exception as e:  # noqa: BLE001
        log.error("web request %s failed: %s", url.split("?")[0], e)


class Switcher:
    def __init__(self, cfg: dict):
        self.cfg = cfg

    # --------------------------------------------------------------- public
    def apply(self, mode: dict, previous: dict | None = None,
              previous_windows: list[OpenedWindow] | None = None,
              launch_apps: bool = True, undo_layout: dict | None = None,
              progress=None) -> SwitchResult:
        """Switch to `mode`.

        Order: leave actions of the previous mode -> close -> wallpaper -> apps (in order,
        each waiting for its window) -> Do Not Disturb -> web requests -> commands.
        `undo_layout` (app name -> layout) puts windows back where they were, and skips
        the enter/leave web requests and commands, because an undo shouldn't re-run them.
        """
        started = time.time()
        undo = undo_layout is not None
        log.info("=== %s mode %r ===", "undo: back to" if undo else "switching to", mode["name"])
        monitors = winapi.get_monitors()
        result = SwitchResult()
        progress = progress or (lambda text, step=0, total=0: None)

        if previous is not None and previous is not mode:
            if not undo:
                send_webhooks(previous.get("leave_webhooks", []))
                run_commands(previous.get("leave_commands", []))
            if previous.get("close_apps_on_exit") or undo:
                closed = self.close_windows(previous_windows or [], mode)
                result.closed_layout = {ow.app: layout_of(w, monitors) for ow, w in closed}
                result.summary.append(summarize_names("closed", [ow.app for ow, _ in closed]))
        closed_names = self._close_listed(mode.get("close_on_enter", []))
        result.summary.append(summarize_names("closed", closed_names))

        we = wallpaper.resolve_exe(self.cfg.get("wallpaper_engine_path", ""))
        for entry in mode.get("wallpapers", []):
            wallpaper.apply(we, entry)

        apps = mode.get("apps", [])
        if undo_layout:
            apps = [dict(a, **undo_layout[a["name"]]) if a.get("name") in undo_layout else a
                    for a in apps]
        opened, launched, arranged = self.place_apps(dict(mode, apps=apps), monitors,
                                                     launch_apps=launch_apps, progress=progress)
        result.opened = opened
        if launched:
            result.summary.insert(0, f"opened {launched} app{'s' if launched != 1 else ''}")
        if arranged:
            result.summary.insert(1 if launched else 0,
                                  f"arranged {arranged} window{'s' if arranged != 1 else ''}")

        if mode.get("dnd", "unchanged") != "unchanged":
            ok = winapi.set_do_not_disturb(mode["dnd"])
            log.info("do not disturb -> %s (%s)", mode["dnd"], "ok" if ok else "failed")
            result.summary.append("DND off" if mode["dnd"] == "off" else "DND on")

        if not undo:
            send_webhooks(mode.get("webhooks", []))
            run_commands(mode.get("commands", []))
        result.summary = [x for x in result.summary if x]
        log.info("=== mode %r done in %.1fs: %s ===", mode["name"], time.time() - started,
                 ", ".join(result.summary) or "nothing to do")
        return result

    def place_apps(self, mode: dict, monitors: list[Monitor] | None = None,
                   launch_apps: bool = True, progress=None) -> tuple[list[OpenedWindow], int, int]:
        """Returns (windows placed, how many were launched, how many were already open)."""
        monitors = monitors or winapi.get_monitors()
        progress = progress or (lambda text, step=0, total=0: None)
        launched = arranged = 0
        claimed: set[int] = set()
        placed: list[tuple[int, dict, Rect]] = []
        opened: list[OpenedWindow] = []
        focus_hwnd = None

        # Apps are handled strictly in list order: each one's window must appear (or time
        # out) before the next app is launched.
        apps = mode.get("apps", [])
        for n, app in enumerate(apps, start=1):
            progress(f"Opening {app.get('name') or 'app'}", n, len(apps))
            try:
                win, was_launched = self._get_window(app, claimed, self.timeout_for(app), launch_apps)
            except Exception:
                log.exception("could not start %s", app.get("name"))
                continue
            if not win:
                log.warning("no window found for %s", app.get("name"))
                continue
            hwnd = win.hwnd
            claimed.add(hwnd)
            launched += was_launched
            arranged += not was_launched
            _, rect = target_rect(app, monitors)
            winapi.place_window(hwnd, rect, app.get("state", "normal"))
            if app.get("state") != "minimized":
                winapi.raise_window(hwnd)
            placed.append((hwnd, app, rect))
            opened.append(OpenedWindow(hwnd, win.exe, app.get("name", "")))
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
        return opened, launched, arranged

    def timeout_for(self, app: dict) -> float:
        if float(app.get("max_wait") or 0) > 0:
            return float(app["max_wait"])
        if looks_like_game(app):
            return float(self.cfg.get("game_wait", 120))
        return float(self.cfg.get("launch_timeout", 20))

    def close_windows(self, windows: list[OpenedWindow], next_mode: dict | None
                      ) -> list[tuple[OpenedWindow, winapi.WindowInfo]]:
        """Close windows a previous mode opened, except ones the next mode also uses.
        Returns what was closed, with each window's last position."""
        closed: list[tuple[OpenedWindow, winapi.WindowInfo]] = []
        if not windows:
            return closed
        current = {w.hwnd: w for w in winapi.list_windows()}
        next_apps = (next_mode or {}).get("apps", [])
        keep_exes = {match_exe(a) for a in next_apps if not a.get("urls")} - {""}
        closed_exes: set[str] = set()
        for ow in windows:
            w = current.get(ow.hwnd)
            if w is None or w.exe.lower() != ow.exe.lower():
                continue  # already closed, or the handle now belongs to something else
            if any(window_matches(w, a) for a in next_apps if not a.get("urls")):
                continue
            log.info("closing %s (%s)", ow.app, w.title)
            winapi.close_window(w.hwnd)
            closed.append((ow, w))
            closed_exes.add(w.exe.lower())
        if self.cfg.get("quit_tray_apps", True):
            targets = closed_exes - keep_exes - PROTECTED_EXES
            if targets:
                threading.Thread(target=self._quit_tray_apps, args=(targets,), daemon=True).start()
        return closed

    @staticmethod
    def _quit_tray_apps(exes: set[str], delay: float = 4.0) -> None:
        """Apps like Discord/Spotify/Steam hide in the tray when their window is closed.
        If such an app has no visible window left after a moment, end it. Apps that are
        still showing something (e.g. a 'save changes?' prompt) are left alone."""
        time.sleep(delay)
        visible = {w.exe.lower() for w in winapi.list_windows()}
        running = winapi.running_exes()
        for exe in exes:
            if exe in running and exe not in visible:
                log.info("quitting %s (still running in the background)", exe)
                winapi.kill_exe(exe)

    # --------------------------------------------------------------- helpers
    def _find(self, app: dict, exclude: set[int]) -> list[winapi.WindowInfo]:
        wins = [w for w in winapi.list_windows() if window_matches(w, app) and w.hwnd not in exclude]
        # Prefer the biggest window (skips splash screens / mini players).
        wins.sort(key=lambda w: -(w.rect.width * w.rect.height))
        return wins

    def _get_window(self, app: dict, claimed: set[int], timeout: float,
                    launch_apps: bool) -> tuple[winapi.WindowInfo | None, bool]:
        rule = has_match_rule(app)
        new_window_wanted = app.get("always_launch") or app.get("urls")
        if rule and not new_window_wanted:
            existing = self._find(app, claimed)
            if existing:
                log.info("%s already open", app.get("name"))
                return existing[0], False
        if not launch_apps:
            return None, False
        before = {w.hwnd for w in winapi.list_windows()}
        launch(app)
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(0.25)
            if rule:
                new = self._find(app, claimed | before)
            else:
                # No exe/title known (Store apps, games, URL shortcuts): take the first
                # new window that shows up after launching.
                new = [w for w in winapi.list_windows() if w.hwnd not in before | claimed]
            if new:
                time.sleep(0.4)  # let the window finish initialising
                if rule:
                    again = self._find(app, claimed | before)
                    return (again or new)[0], True
                log.info("%s: detected window of %s", app.get("name"), new[0].exe)
                return new[0], True
        return None, True

    def _close_listed(self, names: list[str]) -> list[str]:
        targets = {n.strip().lower() for n in names if n.strip()}
        if not targets:
            return []
        closed = []
        for w in winapi.list_windows():
            if w.exe.lower() in targets:
                log.info("closing %s", w.title)
                winapi.close_window(w.hwnd)
                closed.append(w.exe.rsplit(".", 1)[0])
        if self.cfg.get("quit_tray_apps", True):
            threading.Thread(target=self._quit_tray_apps, args=(targets - PROTECTED_EXES,),
                             daemon=True).start()
        return closed

