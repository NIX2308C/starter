"""Loading, normalising and saving the ModeSwitch configuration."""
from __future__ import annotations

import copy
import json
import ntpath
import os
import sys
import tempfile

APP_NAME = "ModeSwitch"

DND_CHOICES = {
    "unchanged": "Don't change",
    "off": "Off - all notifications",
    "priority": "On - only apps in my priority list (e.g. Discord)",
    "alarms": "On - silence everything (alarms only)",
}

THEMES = {"system": "System default", "dark": "Dark", "light": "Light"}

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

APP_STATES = ("normal", "maximized", "minimized")

# Colours used for apps in the layout editor, and the default colour of each mode
PALETTE = ["#4f8cff", "#ff7a59", "#2ec27e", "#c061cb", "#f5c211", "#33c7de", "#e01b24", "#9a9996"]
MODE_COLORS = ["#6d6af5", "#ff7a59", "#35b37e", "#c061cb", "#f0b232", "#33c7de", "#e5484d",
               "#9a9996", "#ff5fa2", "#4aa3ff"]


def mode_color(mode: dict, index: int) -> str:
    return mode.get("color") or MODE_COLORS[index % len(MODE_COLORS)]

DEFAULT_APP = {
    "name": "",
    "path": "",            # .exe, .lnk, URL, or shell:AppsFolder\... id
    "args": "",
    "working_dir": "",
    "match_exe": "",       # process name used to find the window, e.g. chrome.exe
    "match_title": "",     # optional: window title must contain this text
    "monitor": "",         # device name, e.g. \\.\DISPLAY2
    "monitor_index": 0,    # fallback if the device name is not found
    "x": 0.0, "y": 0.0, "w": 0.5, "h": 1.0,   # fractions of the monitor's work area
    "state": "normal",     # normal | maximized | minimized
    "always_launch": False,  # launch a new instance even if a window is already open
    "focus": False,        # give this window keyboard focus at the end
    "wait_seconds": 0.0,   # extra pause after this app's window appears
    "urls": [],            # websites to open (makes this a browser window)
    "max_wait": 0,         # seconds to wait for the window; 0 = auto (longer for games)
}

DEFAULT_WALLPAPER = {
    "type": "wallpaper",   # wallpaper | playlist
    "value": "",           # path to project.json / .mp4 / etc, or playlist name
    "monitor": -1,         # Wallpaper Engine monitor index, -1 = let Wallpaper Engine decide
}

DEFAULT_MODE = {
    "name": "New mode",
    "color": "",                  # icon colour ("" = automatic)
    "hotkey": "",                 # optional hotkey that jumps straight to this mode
    "dnd": "unchanged",           # see DND_CHOICES
    "wallpapers": [],
    "apps": [],
    "close_apps_on_exit": True,   # close the windows this mode opened when switching away
    "close_on_enter": [],         # exe names to close when entering this mode
    "commands": [],               # shell commands run when entering this mode
    "webhooks": [],               # URLs requested when entering (Alexa via Voice Monkey, IFTTT...)
    "leave_commands": [],         # shell commands run when leaving this mode
    "leave_webhooks": [],         # URLs requested when leaving this mode
    "auto": {                     # automatic switching
        "times": [],              # [{"time": "09:00", "days": [0..6]}], 0 = Monday
        "apps": [],               # switch here when one of these exe names starts
        "return_on_close": True,  # ...and go back to the previous mode when it closes
    },
}

DEFAULT_AUTO = DEFAULT_MODE["auto"]

DEFAULT_CONFIG = {
    "version": 1,
    "hotkey": "ctrl+alt+shift+d",          # next mode
    "previous_hotkey": "ctrl+alt+shift+a", # previous mode
    "wallpaper_engine_path": "",  # auto-detected if empty
    "launch_timeout": 20,         # seconds to wait for each app's window
    "settle_seconds": 1.5,        # re-check positions after this long
    "number_hotkeys": True,       # ctrl+alt+shift+1..9 jump to modes 1..9
    "undo_seconds": 10,           # going back within this long restores what was closed
    "game_wait": 120,             # max seconds to wait for a game's window
    "show_banner": True,          # slide-in bar showing the new mode's name
    "banner_seconds": 2.0,
    "theme": "system",            # system | dark | light
    "quit_tray_apps": True,       # fully quit apps that hide in the tray when closed
    "grid": 12,                   # snapping grid used by the layout editor
    "modes": [],
}


def _starter_modes() -> list[dict]:
    work = copy.deepcopy(DEFAULT_MODE)
    work.update(name="Focus", dnd="priority")
    chill = copy.deepcopy(DEFAULT_MODE)
    chill.update(name="Chill", dnd="off")
    return [work, chill]


def home_dir() -> str:
    override = os.environ.get("MODESWITCH_HOME")
    if override:
        base = override
    elif sys.platform == "win32":
        base = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
    else:
        base = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                            APP_NAME.lower())
    os.makedirs(base, exist_ok=True)
    return base


def number_hotkey(index: int) -> str:
    """The automatic jump hotkey for the mode at `index` ('' past the 9th)."""
    return f"ctrl+alt+shift+{index + 1}" if 0 <= index < 9 else ""


def effective_mode_hotkey(cfg: dict, index: int) -> str:
    mode = cfg["modes"][index]
    if mode.get("hotkey"):
        return mode["hotkey"]
    return number_hotkey(index) if cfg.get("number_hotkeys", True) else ""


def config_path() -> str:
    return os.path.join(home_dir(), "config.json")


def state_path() -> str:
    return os.path.join(home_dir(), "state.json")


def log_path() -> str:
    return os.path.join(home_dir(), "modeswitch.log")


def _merge(defaults: dict, value: dict) -> dict:
    out = copy.deepcopy(defaults)
    if isinstance(value, dict):
        for k, v in value.items():
            out[k] = v
    return out


def normalize_app(app: dict) -> dict:
    a = _merge(DEFAULT_APP, app)
    if a["state"] not in APP_STATES:
        a["state"] = "normal"
    for k in ("x", "y", "w", "h", "wait_seconds", "max_wait"):
        try:
            a[k] = float(a[k])
        except (TypeError, ValueError):
            a[k] = DEFAULT_APP[k]
    try:
        a["monitor_index"] = int(a["monitor_index"])
    except (TypeError, ValueError):
        a["monitor_index"] = 0
    if isinstance(a["urls"], str):
        a["urls"] = a["urls"].splitlines()
    a["urls"] = [u.strip() for u in a["urls"] if str(u).strip()]
    if not a["name"]:
        a["name"] = ntpath.splitext(ntpath.basename(a["path"]))[0] or "App"
    return a


def normalize_mode(mode: dict) -> dict:
    m = _merge(DEFAULT_MODE, mode)
    if m["dnd"] not in DND_CHOICES:
        m["dnd"] = "unchanged"
    m["apps"] = [normalize_app(a) for a in m.get("apps") or []]
    m["wallpapers"] = [_merge(DEFAULT_WALLPAPER, w) for w in m.get("wallpapers") or []]
    m["auto"] = _merge(DEFAULT_AUTO, m.get("auto"))
    m["auto"]["times"] = [t for t in m["auto"].get("times") or []
                          if isinstance(t, dict) and _valid_time(t.get("time", ""))]
    for t in m["auto"]["times"]:
        t["days"] = sorted({int(d) for d in t.get("days", range(7)) if 0 <= int(d) <= 6})
    if isinstance(m["auto"]["apps"], str):
        m["auto"]["apps"] = m["auto"]["apps"].splitlines()
    m["auto"]["apps"] = [a.strip() for a in m["auto"]["apps"] if str(a).strip()]
    for key in ("close_on_enter", "commands", "webhooks", "leave_commands", "leave_webhooks"):
        if isinstance(m[key], str):
            m[key] = [line for line in m[key].splitlines()]
        m[key] = [s.strip() for s in m[key] if str(s).strip()]
    return m


def _valid_time(text: str) -> bool:
    try:
        h, mnt = str(text).split(":")
        return 0 <= int(h) <= 23 and 0 <= int(mnt) <= 59
    except ValueError:
        return False


def normalize(cfg: dict) -> dict:
    c = _merge(DEFAULT_CONFIG, cfg)
    if "notify_on_switch" in c:  # renamed in 0.2
        c["show_banner"] = c.pop("notify_on_switch")
    if c["theme"] not in THEMES:
        c["theme"] = "system"
    c["modes"] = [normalize_mode(m) for m in c.get("modes") or []]
    return c


def load() -> dict:
    path = config_path()
    if not os.path.exists(path):
        cfg = normalize({"modes": _starter_modes()})
        save(cfg)
        return cfg
    with open(path, "r", encoding="utf-8") as f:
        return normalize(json.load(f))


def save(cfg: dict) -> None:
    _atomic_write(config_path(), normalize(cfg))


def load_state() -> dict:
    try:
        with open(state_path(), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"current": -1}


def save_state(state: dict) -> None:
    _atomic_write(state_path(), state)


def _atomic_write(path: str, data: dict) -> None:
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
