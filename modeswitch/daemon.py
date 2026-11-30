"""Background process: global hotkeys + system-tray icon."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from datetime import datetime

from . import config, winapi
from .autoswitch import AutoSwitcher
from .banner import Banner
from .hotkeys import HotkeyListener
from .switcher import OpenedWindow, Switcher

log = logging.getLogger(__name__)

PALETTE = config.PALETTE

try:
    import pystray
    from PIL import Image, ImageDraw, ImageFont
except Exception:  # noqa: BLE001 - missing, or no tray backend on this system
    pystray = None


class ModeSwitchDaemon:
    def __init__(self):
        self.cfg = config.load()
        self.state = config.load_state()
        self.busy = threading.Lock()
        self.icon = None
        self._mtime = self._config_mtime()
        self._stop = threading.Event()
        self.hotkeys = HotkeyListener(on_failed=self._hotkeys_failed)
        self.auto = AutoSwitcher()
        self.auto_paused = False
        self.banner = Banner(lambda: self.cfg.get("theme", "system"))
        self.undo: dict | None = None

    # ------------------------------------------------------------ mode switching
    @property
    def modes(self) -> list[dict]:
        return self.cfg.get("modes", [])

    @property
    def current(self) -> int:
        return int(self.state.get("current", -1))

    def next_mode(self, step: int = 1) -> None:
        if not self.modes:
            return
        start = self.current if self.current >= 0 else -1 if step > 0 else 0
        self.switch_to((start + step) % len(self.modes))

    def switch_to(self, index: int, reason: str = "") -> None:
        threading.Thread(target=self._switch, args=(index, reason), daemon=True).start()

    def _switch(self, index: int, reason: str = "") -> None:
        if not self.busy.acquire(blocking=False):
            log.info("already switching; ignoring")
            return
        try:
            self._reload_if_changed()
            self.state = config.load_state()  # the editor / command line may have changed it
            if not 0 <= index < len(self.modes):
                return
            cur = self.current
            prev = self.modes[cur] if 0 <= cur < len(self.modes) else None
            prev_windows = [OpenedWindow.from_json(d) for d in self.state.get("opened", [])]
            mode = self.modes[index]

            # Going straight back within a few seconds undoes the last switch: the windows it
            # closed come back exactly where they were.
            u = self.undo
            undo_layout = None
            if (u and u["from"] == index and u["to"] == cur
                    and time.time() - u["time"] <= float(self.cfg.get("undo_seconds", 10))):
                undo_layout = u["layout"]
            self.undo = None

            self.state["current"] = index
            config.save_state(self.state)
            self._refresh_icon()
            banner = self.cfg.get("show_banner", True)
            if banner:
                first = "Switching back..." if undo_layout is not None else reason or "Switching..."
                self.banner.show(mode["name"], first, hold=True, number=index + 1)
            if reason:
                log.info("auto-switch: %s", reason)
            result = Switcher(self.cfg).apply(mode, prev, prev_windows, undo_layout=undo_layout,
                                              progress=self.banner.progress if banner else None)
            self.state["opened"] = [w.to_json() for w in result.opened]
            config.save_state(self.state)
            if prev is not None and undo_layout is None:
                self.undo = {"from": cur, "to": index, "time": time.time(),
                             "layout": result.closed_layout}
            if banner:
                seconds = float(self.cfg.get("banner_seconds", 2.0))
                if undo_layout is not None:
                    n = sum(1 for w in result.opened if w.app in undo_layout) or len(undo_layout)
                    self.banner.finish(f"Restored {n} window{'s' if n != 1 else ''} where they were",
                                       seconds, kind="undo")
                else:
                    parts = ([reason] if reason else []) + result.summary
                    text = " \u00b7 ".join(parts) or f"Mode {index + 1} of {len(self.modes)}"
                    self.banner.finish(text[:1].upper() + text[1:], seconds, kind="done")
        except Exception:
            log.exception("mode switch failed")
            if self.cfg.get("show_banner", True):
                self.banner.finish("Something went wrong - see the log", 4, kind="")
        finally:
            self.auto.resync(winapi.running_exes(), datetime.now())
            self.busy.release()

    # ------------------------------------------------------------ auto-switching
    def _auto_loop(self) -> None:
        while not self._stop.wait(3.0):
            if self.auto_paused or self.busy.locked():
                continue
            try:
                if not any(m["auto"]["times"] or m["auto"]["apps"] for m in self.modes):
                    continue
                hit = self.auto.check(self.modes, self.current, winapi.running_exes(), datetime.now())
                if hit:
                    self.switch_to(*hit)
            except Exception:
                log.exception("auto-switch check failed")

    # ------------------------------------------------------------ config reload
    def _config_mtime(self) -> float:
        try:
            return os.path.getmtime(config.config_path())
        except OSError:
            return 0.0

    def _reload_if_changed(self) -> bool:
        m = self._config_mtime()
        if m == self._mtime:
            return False
        self._mtime = m
        try:
            self.cfg = config.load()
        except Exception:
            log.exception("config reload failed; keeping the previous one")
            return False
        log.info("config reloaded")
        self.register_hotkeys()
        self._refresh_icon()
        return True

    def _watch_config(self) -> None:
        while not self._stop.wait(2.0):
            self._reload_if_changed()

    # ------------------------------------------------------------ hotkeys
    def register_hotkeys(self) -> None:
        bindings = [(self.cfg.get("hotkey"), lambda: self.next_mode(1)),
                    (self.cfg.get("previous_hotkey"), lambda: self.next_mode(-1))]
        for i in range(len(self.modes)):
            bindings.append((config.effective_mode_hotkey(self.cfg, i), lambda i=i: self.switch_to(i)))
        self.hotkeys.set_bindings(bindings)

    def _hotkeys_failed(self, combos: list[str]) -> None:
        msg = "Couldn't use hotkey: " + ", ".join(combos) + ". Another app may already use it."
        log.error(msg)
        if self.icon is not None:
            try:
                self.icon.notify(msg, "ModeSwitch")
            except Exception:
                pass

    # ------------------------------------------------------------ tray icon
    def _icon_image(self):
        idx = self.current
        color = config.mode_color(self.modes[idx], idx) if 0 <= idx < len(self.modes) else "#777777"
        letter = (self.modes[idx]["name"][:1].upper() if 0 <= idx < len(self.modes) else "M") or "M"
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((2, 2, 62, 62), fill=color)
        try:
            font = ImageFont.truetype("segoeuib.ttf", 38)
        except OSError:
            font = ImageFont.load_default()
        d.text((32, 33), letter, fill="white", font=font, anchor="mm")
        return img

    def _title(self) -> str:
        name = self.modes[self.current]["name"] if 0 <= self.current < len(self.modes) else "none"
        return f"ModeSwitch - {name} ({self.cfg.get('hotkey') or 'no hotkey'})"

    def _refresh_icon(self) -> None:
        if self.icon is None:
            return
        try:
            self.icon.icon = self._icon_image()
            self.icon.title = self._title()
            self.icon.update_menu()
        except Exception:
            log.debug("icon refresh failed", exc_info=True)

    def _menu(self):
        # pystray inspects each action's argument count and only accepts 0-2 parameters,
        # so per-mode callbacks are built by factories instead of `lambda ..., i=i:` defaults.
        def switch_action(i):
            return lambda: self.switch_to(i)

        def is_current(i):
            return lambda _item: self.current == i

        def mode_items():
            for i, mode in enumerate(self.modes):
                yield pystray.MenuItem(mode["name"], switch_action(i), checked=is_current(i), radio=True)
        return pystray.Menu(
            pystray.MenuItem("Next mode", lambda *_: self.next_mode(1), default=True),
            pystray.Menu.SEPARATOR,
            *list(mode_items()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Pause auto-switching", lambda *_: self._toggle_auto(),
                             checked=lambda _item: self.auto_paused),
            pystray.MenuItem("Open editor...", lambda *_: open_editor()),
            pystray.MenuItem("Open log", lambda *_: _open_path(config.log_path())),
            pystray.MenuItem("Quit", lambda icon, _item: self.quit()),
        )

    def _toggle_auto(self) -> None:
        self.auto_paused = not self.auto_paused
        self._refresh_icon()

    def quit(self) -> None:
        self._stop.set()
        if self.icon is not None:
            self.icon.stop()

    # ------------------------------------------------------------ main loop
    def run(self) -> None:
        self.hotkeys.start()
        self.register_hotkeys()
        threading.Thread(target=self._watch_config, daemon=True).start()
        threading.Thread(target=self._auto_loop, daemon=True).start()
        log.info("ModeSwitch running; config at %s", config.config_path())
        if pystray is None:
            log.warning("pystray/Pillow missing - running without a tray icon (Ctrl+C to quit)")
            try:
                while not self._stop.wait(1.0):
                    pass
            except KeyboardInterrupt:
                pass
            return
        # Menu is rebuilt on reload so it always lists the current modes.
        self.icon = pystray.Icon("ModeSwitch", self._icon_image(), self._title(),
                                 menu=pystray.Menu(lambda: self._menu().items))
        self.icon.run()


def _python_gui_exe() -> str:
    exe = sys.executable
    if sys.platform == "win32" and exe.lower().endswith("python.exe"):
        cand = exe[:-10] + "pythonw.exe"
        if os.path.isfile(cand):
            return cand
    return exe


def _project_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


FROZEN = getattr(sys, "frozen", False)  # running as the single ModeSwitch.exe


def spawn_self(*args: str) -> None:
    """Start another copy of ModeSwitch.exe as an independent process.

    A one-file PyInstaller exe unpacks itself to a temporary _MEI folder. A child started
    with sys.executable would normally reuse the parent's folder, which is deleted when the
    parent exits, so the child then fails to find its files (e.g. CustomTkinter's themes).
    PYINSTALLER_RESET_ENVIRONMENT makes the child unpack its own copy.
    """
    env = os.environ.copy()
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for key in list(env):
        if key.startswith("_PYI_") or key == "_MEIPASS2":
            del env[key]
    flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0  # DETACHED | NEW_GROUP
    subprocess.Popen([sys.executable, *args], env=env, close_fds=True, creationflags=flags)


def open_editor() -> None:
    if FROZEN:
        spawn_self("editor")
    else:
        subprocess.Popen([_python_gui_exe(), "-m", "modeswitch", "editor"], cwd=_project_root())


def start_background_app() -> None:
    if FROZEN:
        spawn_self()
    else:
        subprocess.Popen([_python_gui_exe(), os.path.join(_project_root(), "ModeSwitch.pyw")],
                         cwd=_project_root())


def autostart_command() -> str:
    if FROZEN:
        return f'"{sys.executable}"'
    return f'"{_python_gui_exe()}" "{os.path.join(_project_root(), "ModeSwitch.pyw")}"'


def _open_path(path: str) -> None:
    if sys.platform == "win32":
        os.startfile(path)
    else:
        subprocess.Popen(["xdg-open", path])
