"""Background process: global hotkeys + system-tray icon."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading

from . import config
from .switcher import Switcher

log = logging.getLogger(__name__)

PALETTE = config.PALETTE

try:
    import keyboard  # global hotkeys
except ImportError:  # pragma: no cover
    keyboard = None

try:
    import pystray
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover
    pystray = None


class ModeSwitchDaemon:
    def __init__(self):
        self.cfg = config.load()
        self.state = config.load_state()
        self.busy = threading.Lock()
        self.icon = None
        self._mtime = self._config_mtime()
        self._stop = threading.Event()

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

    def switch_to(self, index: int) -> None:
        threading.Thread(target=self._switch, args=(index,), daemon=True).start()

    def _switch(self, index: int) -> None:
        if not self.busy.acquire(blocking=False):
            log.info("already switching; ignoring hotkey")
            return
        try:
            self._reload_if_changed()
            if not 0 <= index < len(self.modes):
                return
            prev = self.modes[self.current] if 0 <= self.current < len(self.modes) else None
            mode = self.modes[index]
            self.state["current"] = index
            config.save_state(self.state)
            self._refresh_icon()
            if self.cfg.get("notify_on_switch") and self.icon is not None and mode.get("dnd") != "alarms":
                try:
                    self.icon.notify(f"Switching to {mode['name']}", "ModeSwitch")
                except Exception:
                    pass
            Switcher(self.cfg).apply(mode, prev)
        except Exception:
            log.exception("mode switch failed")
        finally:
            self.busy.release()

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
        if keyboard is None:
            log.error("the 'keyboard' package is not installed - hotkeys disabled")
            return
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        bindings = [(self.cfg.get("hotkey"), lambda: self.next_mode(1)),
                    (self.cfg.get("previous_hotkey"), lambda: self.next_mode(-1))]
        for i, mode in enumerate(self.modes):
            bindings.append((mode.get("hotkey"), lambda i=i: self.switch_to(i)))
        for combo, fn in bindings:
            if not combo:
                continue
            try:
                keyboard.add_hotkey(combo, fn, suppress=False, trigger_on_release=False)
                log.info("hotkey registered: %s", combo)
            except Exception:
                log.exception("invalid hotkey %r", combo)

    # ------------------------------------------------------------ tray icon
    def _icon_image(self):
        idx = self.current
        color = PALETTE[idx % len(PALETTE)] if idx >= 0 else "#777777"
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
        def mode_items():
            for i, mode in enumerate(self.modes):
                yield pystray.MenuItem(mode["name"], lambda _icon, _item, i=i: self.switch_to(i),
                                       checked=lambda _item, i=i: self.current == i, radio=True)
        return pystray.Menu(
            pystray.MenuItem("Next mode", lambda *_: self.next_mode(1), default=True),
            pystray.Menu.SEPARATOR,
            *list(mode_items()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Open editor...", lambda *_: open_editor()),
            pystray.MenuItem("Open log", lambda *_: _open_path(config.log_path())),
            pystray.MenuItem("Quit", lambda icon, _item: self.quit()),
        )

    def quit(self) -> None:
        self._stop.set()
        if self.icon is not None:
            self.icon.stop()

    # ------------------------------------------------------------ main loop
    def run(self) -> None:
        self.register_hotkeys()
        threading.Thread(target=self._watch_config, daemon=True).start()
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


def open_editor() -> None:
    subprocess.Popen([_python_gui_exe(), "-m", "modeswitch", "editor"], cwd=_project_root())


def autostart_command() -> str:
    return f'"{_python_gui_exe()}" "{os.path.join(_project_root(), "ModeSwitch.pyw")}"'


def _open_path(path: str) -> None:
    if sys.platform == "win32":
        os.startfile(path)
    else:
        subprocess.Popen(["xdg-open", path])
