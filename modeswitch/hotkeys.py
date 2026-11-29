"""Global hotkeys.

On Windows this uses the RegisterHotKey API: the OS owns the shortcut, so the keypress is
not passed on to the focused app, it keeps working while admin apps or games are focused,
and no keyboard hook is needed. Elsewhere it falls back to the `keyboard` package.
"""
from __future__ import annotations

import logging
import sys
import threading
from typing import Callable

log = logging.getLogger(__name__)

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000

_MODIFIERS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "ctl": MOD_CONTROL, "cnt": MOD_CONTROL,
              "alt": MOD_ALT, "shift": MOD_SHIFT,
              "win": MOD_WIN, "windows": MOD_WIN, "super": MOD_WIN, "cmd": MOD_WIN}

_NAMED_KEYS = {
    "space": 0x20, "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "ins": 0x2D,
    "home": 0x24, "end": 0x23, "page up": 0x21, "pageup": 0x21, "pgup": 0x21,
    "page down": 0x22, "pagedown": 0x22, "pgdn": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "pause": 0x13, "break": 0x13, "scroll lock": 0x91, "scrolllock": 0x91,
    "caps lock": 0x14, "capslock": 0x14, "num lock": 0x90, "numlock": 0x90,
    "print screen": 0x2C, "printscreen": 0x2C, "prtsc": 0x2C, "menu": 0x5D, "apps": 0x5D,
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
    "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
    "volume mute": 0xAD, "volume down": 0xAE, "volume up": 0xAF,
    "next track": 0xB0, "previous track": 0xB1, "play/pause media": 0xB3,
}
for _n in range(10):
    _NAMED_KEYS[f"num {_n}"] = 0x60 + _n
    _NAMED_KEYS[f"numpad {_n}"] = 0x60 + _n
for _n in range(1, 25):
    _NAMED_KEYS[f"f{_n}"] = 0x70 + _n - 1


def parse_hotkey(combo: str) -> tuple[int, int]:
    """'ctrl+alt+shift+d' -> (modifier flags, virtual-key code). Raises ValueError."""
    if not combo or not combo.strip():
        raise ValueError("empty hotkey")
    mods, key = 0, None
    for raw in combo.lower().split("+"):
        token = " ".join(raw.split())
        for prefix in ("left ", "right "):
            if token.startswith(prefix) and token[len(prefix):] in _MODIFIERS:
                token = token[len(prefix):]
        if not token:
            raise ValueError(f"bad hotkey {combo!r}")
        if token in _MODIFIERS:
            mods |= _MODIFIERS[token]
            continue
        if key is not None:
            raise ValueError(f"{combo!r} has more than one non-modifier key")
        if len(token) == 1 and (token.isalpha() or token.isdigit()):
            key = ord(token.upper())
        elif token in _NAMED_KEYS:
            key = _NAMED_KEYS[token]
        else:
            raise ValueError(f"unknown key {token!r} in {combo!r}")
    if key is None:
        raise ValueError(f"{combo!r} has no key besides modifiers")
    return mods, key


def normalize_hotkey(combo: str) -> str:
    """Canonical text form, so 'Shift+Ctrl+D' and 'ctrl+shift+d' compare equal."""
    mods, key = parse_hotkey(combo)
    parts = [name for flag, name in ((MOD_CONTROL, "ctrl"), (MOD_ALT, "alt"), (MOD_SHIFT, "shift"),
                                     (MOD_WIN, "windows")) if mods & flag]
    key_name = next((k for k, v in _NAMED_KEYS.items() if v == key), None)
    if 0x30 <= key <= 0x39 or 0x41 <= key <= 0x5A:
        key_name = chr(key).lower()
    return "+".join(parts + [key_name or hex(key)])


Binding = tuple[str, Callable[[], None]]


class HotkeyListener:
    """Owns a background thread that registers hotkeys and calls back when they fire."""

    def __init__(self, on_failed: Callable[[list[str]], None] | None = None):
        self.on_failed = on_failed
        self._bindings: list[Binding] = []
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._tid = None
        self._backend = "win32" if sys.platform == "win32" else "keyboard"

    def start(self) -> None:
        if self._backend == "win32":
            threading.Thread(target=self._win_loop, name="hotkeys", daemon=True).start()
            self._ready.wait(3)

    def set_bindings(self, bindings: list[Binding]) -> None:
        with self._lock:
            self._bindings = [(c, f) for c, f in bindings if c and c.strip()]
        if self._backend == "win32":
            if self._tid is not None:
                _user32().PostThreadMessageW(self._tid, _WM_APP_UPDATE, 0, 0)
        else:
            self._keyboard_apply()

    # ------------------------------------------------------------------ keyboard fallback
    def _keyboard_apply(self) -> None:
        try:
            import keyboard
        except Exception:  # noqa: BLE001
            log.error("no hotkey backend available (install the 'keyboard' package)")
            return
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:  # noqa: BLE001
            pass
        failed = []
        for combo, fn in self._bindings:
            try:
                keyboard.add_hotkey(combo, fn)
            except Exception:  # noqa: BLE001
                failed.append(combo)
        if failed and self.on_failed:
            self.on_failed(failed)

    # ------------------------------------------------------------------ Windows
    def _win_loop(self) -> None:
        import ctypes
        from ctypes import wintypes
        user32 = _user32()
        kernel32 = ctypes.WinDLL("kernel32")
        msg = wintypes.MSG()
        # Make sure this thread has a message queue before anyone posts to it.
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._tid = kernel32.GetCurrentThreadId()
        self._ready.set()
        registered: dict[int, Callable[[], None]] = {}

        def apply():
            for hid in list(registered):
                user32.UnregisterHotKey(None, hid)
            registered.clear()
            with self._lock:
                bindings = list(self._bindings)
            failed = []
            for n, (combo, fn) in enumerate(bindings, start=1):
                try:
                    mods, vk = parse_hotkey(combo)
                except ValueError as e:
                    log.error("%s", e)
                    failed.append(combo)
                    continue
                if user32.RegisterHotKey(None, n, mods | MOD_NOREPEAT, vk):
                    registered[n] = fn
                    log.info("hotkey registered: %s", combo)
                else:
                    log.error("could not register %s (another app is probably using it)", combo)
                    failed.append(combo)
            if failed and self.on_failed:
                self.on_failed(failed)

        apply()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == _WM_HOTKEY:
                fn = registered.get(int(msg.wParam))
                if fn:
                    try:
                        fn()
                    except Exception:  # noqa: BLE001
                        log.exception("hotkey handler failed")
            elif msg.message == _WM_APP_UPDATE:
                apply()


_WM_HOTKEY = 0x0312
_WM_APP_UPDATE = 0x8000 + 1
_U32 = None


def _user32():
    global _U32
    if _U32 is None:
        import ctypes
        from ctypes import wintypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        u.RegisterHotKey.restype = wintypes.BOOL
        u.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        u.GetMessageW.restype = wintypes.BOOL
        u.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT,
                                   wintypes.UINT, wintypes.UINT]
        u.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        _U32 = u
    return _U32
