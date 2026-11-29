"""Thin Windows API layer built on ctypes (no pywin32 needed).

On non-Windows systems a small fake implementation is provided so the editor
and tests can run during development.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass

from .geometry import Monitor, Rect

log = logging.getLogger(__name__)
IS_WINDOWS = sys.platform == "win32"


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    exe: str          # e.g. chrome.exe
    path: str         # full path to the executable
    pid: int
    rect: Rect        # visible rect (without invisible resize borders)
    maximized: bool
    minimized: bool


if IS_WINDOWS:
    import ctypes
    import winreg
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi")

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    MonitorEnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                         ctypes.POINTER(RECT), wintypes.LPARAM)
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _proto(dll, name, restype, *argtypes):
        fn = getattr(dll, name)
        fn.restype = restype
        fn.argtypes = list(argtypes)
        return fn

    HWND = wintypes.HWND
    _EnumDisplayMonitors = _proto(user32, "EnumDisplayMonitors", wintypes.BOOL,
                                  wintypes.HDC, ctypes.c_void_p, MonitorEnumProc, wintypes.LPARAM)
    _GetMonitorInfoW = _proto(user32, "GetMonitorInfoW", wintypes.BOOL,
                              wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW))
    _EnumWindows = _proto(user32, "EnumWindows", wintypes.BOOL, EnumWindowsProc, wintypes.LPARAM)
    _IsWindowVisible = _proto(user32, "IsWindowVisible", wintypes.BOOL, HWND)
    _IsWindow = _proto(user32, "IsWindow", wintypes.BOOL, HWND)
    _IsIconic = _proto(user32, "IsIconic", wintypes.BOOL, HWND)
    _IsZoomed = _proto(user32, "IsZoomed", wintypes.BOOL, HWND)
    _GetWindow = _proto(user32, "GetWindow", HWND, HWND, wintypes.UINT)
    _GetWindowLongW = _proto(user32, "GetWindowLongW", wintypes.LONG, HWND, ctypes.c_int)
    _GetWindowTextLengthW = _proto(user32, "GetWindowTextLengthW", ctypes.c_int, HWND)
    _GetWindowTextW = _proto(user32, "GetWindowTextW", ctypes.c_int, HWND, wintypes.LPWSTR, ctypes.c_int)
    _GetClassNameW = _proto(user32, "GetClassNameW", ctypes.c_int, HWND, wintypes.LPWSTR, ctypes.c_int)
    _GetWindowThreadProcessId = _proto(user32, "GetWindowThreadProcessId", wintypes.DWORD,
                                       HWND, ctypes.POINTER(wintypes.DWORD))
    _GetWindowRect = _proto(user32, "GetWindowRect", wintypes.BOOL, HWND, ctypes.POINTER(RECT))
    _SetWindowPos = _proto(user32, "SetWindowPos", wintypes.BOOL, HWND, HWND,
                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)
    _ShowWindow = _proto(user32, "ShowWindow", wintypes.BOOL, HWND, ctypes.c_int)
    _SetForegroundWindow = _proto(user32, "SetForegroundWindow", wintypes.BOOL, HWND)
    _PostMessageW = _proto(user32, "PostMessageW", wintypes.BOOL, HWND, wintypes.UINT,
                           wintypes.WPARAM, wintypes.LPARAM)
    _keybd_event = _proto(user32, "keybd_event", None, wintypes.BYTE, wintypes.BYTE,
                          wintypes.DWORD, ctypes.c_void_p)
    _OpenProcess = _proto(kernel32, "OpenProcess", wintypes.HANDLE, wintypes.DWORD,
                          wintypes.BOOL, wintypes.DWORD)
    _CloseHandle = _proto(kernel32, "CloseHandle", wintypes.BOOL, wintypes.HANDLE)
    _QueryFullProcessImageNameW = _proto(kernel32, "QueryFullProcessImageNameW", wintypes.BOOL,
                                         wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                         ctypes.POINTER(wintypes.DWORD))
    _DwmGetWindowAttribute = _proto(dwmapi, "DwmGetWindowAttribute", ctypes.c_long, HWND,
                                    wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)

    GW_OWNER = 4
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    SWP_NOZORDER = 0x0004
    SWP_NOACTIVATE = 0x0010
    SWP_NOMOVE = 0x0002
    SWP_NOSIZE = 0x0001
    SW_RESTORE = 9
    SW_MAXIMIZE = 3
    SW_MINIMIZE = 6
    SW_SHOW = 5
    WM_CLOSE = 0x0010
    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    DWMWA_CLOAKED = 14
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    HWND_TOP = 0
    IGNORED_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
    CREATE_NO_WINDOW = 0x08000000

    def set_dpi_aware() -> None:
        """Make coordinates physical pixels so layouts are exact on scaled displays."""
        try:
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2
            return
        except Exception:
            pass
        try:
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
            return
        except Exception:
            pass
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass

    def _rect(r: RECT) -> Rect:
        return Rect(r.left, r.top, r.right, r.bottom)

    def get_monitors() -> list[Monitor]:
        found = []

        def cb(hmon, _hdc, _lprect, _lparam):
            info = MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(MONITORINFOEXW)
            if _GetMonitorInfoW(hmon, ctypes.byref(info)):
                found.append((info.szDevice, _rect(info.rcMonitor), _rect(info.rcWork),
                              bool(info.dwFlags & 1)))
            return True

        _EnumDisplayMonitors(None, None, MonitorEnumProc(cb), 0)
        found.sort(key=lambda t: (t[1].left, t[1].top))
        return [Monitor(i, d, r, w, p) for i, (d, r, w, p) in enumerate(found)]

    def _title(hwnd) -> str:
        n = _GetWindowTextLengthW(hwnd)
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        _GetWindowTextW(hwnd, buf, n + 1)
        return buf.value

    def _class_name(hwnd) -> str:
        buf = ctypes.create_unicode_buffer(256)
        _GetClassNameW(hwnd, buf, 256)
        return buf.value

    def _is_cloaked(hwnd) -> bool:
        val = ctypes.c_int(0)
        res = _DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
        return res == 0 and val.value != 0

    _path_cache: dict[int, str] = {}

    def _process_path(pid: int) -> str:
        if pid in _path_cache:
            return _path_cache[pid]
        h = _OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        path = ""
        if h:
            try:
                buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(1024)
                if _QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    path = buf.value
            finally:
                _CloseHandle(h)
        if len(_path_cache) > 512:
            _path_cache.clear()
        _path_cache[pid] = path
        return path

    def outer_rect(hwnd) -> Rect | None:
        r = RECT()
        if _GetWindowRect(hwnd, ctypes.byref(r)):
            return _rect(r)
        return None

    def visible_rect(hwnd) -> Rect | None:
        """Window rect as the user sees it (Windows 10/11 add invisible resize borders)."""
        r = RECT()
        if _DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r),
                                  ctypes.sizeof(r)) == 0:
            return _rect(r)
        return outer_rect(hwnd)

    def list_windows() -> list[WindowInfo]:
        """Top-level, user-visible application windows."""
        own_pid = os.getpid()
        out: list[WindowInfo] = []

        def cb(hwnd, _lparam):
            try:
                if not hwnd or not _IsWindowVisible(hwnd) or _GetWindow(hwnd, GW_OWNER):
                    return True
                if _GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
                    return True
                if _is_cloaked(hwnd) or _class_name(hwnd) in IGNORED_CLASSES:
                    return True
                title = _title(hwnd)
                if not title:
                    return True
                pid = wintypes.DWORD()
                _GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == own_pid:
                    return True
                path = _process_path(pid.value)
                rect = visible_rect(hwnd) or Rect(0, 0, 0, 0)
                out.append(WindowInfo(int(hwnd), title, os.path.basename(path), path, pid.value,
                                      rect, bool(_IsZoomed(hwnd)), bool(_IsIconic(hwnd))))
            except Exception:  # never let one odd window break enumeration
                log.debug("window enumeration error", exc_info=True)
            return True

        _EnumWindows(EnumWindowsProc(cb), 0)
        return out

    def window_exists(hwnd: int) -> bool:
        return bool(_IsWindow(hwnd))

    def is_maximized(hwnd: int) -> bool:
        return bool(_IsZoomed(hwnd))

    def is_minimized(hwnd: int) -> bool:
        return bool(_IsIconic(hwnd))

    def place_window(hwnd: int, target: Rect, state: str = "normal") -> None:
        """Move/resize so the *visible* window exactly covers `target`, then apply state."""
        if _IsIconic(hwnd) or _IsZoomed(hwnd):
            _ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.05)
        flags = SWP_NOZORDER | SWP_NOACTIVATE
        x, y, w, h = target.left, target.top, target.width, target.height
        # Several passes: moving between monitors with different DPI makes windows rescale
        # themselves, and the invisible border size is only known after the move.
        for _ in range(3):
            _SetWindowPos(hwnd, None, x, y, w, h, flags)
            outer, vis = outer_rect(hwnd), visible_rect(hwnd)
            if not outer or not vis:
                break
            if vis.close_to(target, 1):
                break
            dl, dt = vis.left - outer.left, vis.top - outer.top
            dr, db = outer.right - vis.right, outer.bottom - vis.bottom
            x, y = target.left - dl, target.top - dt
            w, h = target.width + dl + dr, target.height + dt + db
        if state == "maximized":
            _ShowWindow(hwnd, SW_MAXIMIZE)
        elif state == "minimized":
            _ShowWindow(hwnd, SW_MINIMIZE)

    def raise_window(hwnd: int) -> None:
        _SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def focus_window(hwnd: int) -> None:
        if _IsIconic(hwnd):
            _ShowWindow(hwnd, SW_RESTORE)
        # Windows only lets the foreground process steal focus; a synthetic Alt tap
        # is the well-known workaround.
        VK_MENU, KEYEVENTF_KEYUP = 0x12, 0x0002
        _keybd_event(VK_MENU, 0, 0, None)
        _keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, None)
        _SetForegroundWindow(hwnd)

    def close_window(hwnd: int) -> None:
        _PostMessageW(hwnd, WM_CLOSE, 0, 0)

    # ---------------------------------------------------------------- do not disturb
    _WNF_SHEL_QUIETHOURS_ACTIVE_PROFILE_CHANGED = 0x0D83063EA3BF1C75
    _DND_PROFILES = {"off": 0, "priority": 1, "alarms": 2}

    def set_do_not_disturb(level: str) -> bool:
        """Set Focus Assist / Do Not Disturb. level: off | priority | alarms.

        Uses the same (undocumented) WNF state the Quick Settings toggle uses; falls back to
        the global "show notifications" registry switch if that fails.
        """
        if level not in _DND_PROFILES:
            return True
        ok = False
        try:
            ntdll = ctypes.WinDLL("ntdll")
            fn = ntdll.NtUpdateWnfStateData
            fn.restype = ctypes.c_long
            fn.argtypes = [ctypes.POINTER(ctypes.c_uint64), ctypes.c_void_p, ctypes.c_ulong,
                           ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
            state = ctypes.c_uint64(_WNF_SHEL_QUIETHOURS_ACTIVE_PROFILE_CHANGED)
            data = ctypes.c_uint32(_DND_PROFILES[level])
            status = fn(ctypes.byref(state), ctypes.byref(data), ctypes.sizeof(data), None, None, 0, 0)
            ok = status == 0
            if not ok:
                log.warning("NtUpdateWnfStateData returned 0x%08X", status & 0xFFFFFFFF)
        except Exception:
            log.warning("Focus Assist toggle failed", exc_info=True)
        try:
            key = winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                                   r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings")
            winreg.SetValueEx(key, "NOC_GLOBAL_SETTING_TOASTS_ENABLED", 0, winreg.REG_DWORD,
                              0 if level == "alarms" else 1)
            winreg.CloseKey(key)
        except OSError:
            log.debug("toast registry switch failed", exc_info=True)
        return ok

    # ---------------------------------------------------------------- autostart
    _RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

    def set_autostart(enabled: bool, command: str) -> None:
        key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY)
        try:
            if enabled:
                winreg.SetValueEx(key, "ModeSwitch", 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, "ModeSwitch")
                except FileNotFoundError:
                    pass
        finally:
            winreg.CloseKey(key)

    def get_autostart() -> bool:
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY)
            try:
                winreg.QueryValueEx(key, "ModeSwitch")
                return True
            finally:
                winreg.CloseKey(key)
        except OSError:
            return False

    def resolve_shortcut(lnk_path: str) -> tuple[str, str]:
        """Return (target, arguments) of a .lnk file using PowerShell's WScript.Shell."""
        ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($args[0]);"
              "Write-Output $s.TargetPath; Write-Output $s.Arguments")
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", ps, lnk_path],
                                 capture_output=True, text=True, timeout=10,
                                 creationflags=CREATE_NO_WINDOW).stdout.splitlines()
            return (out[0].strip() if out else "", out[1].strip() if len(out) > 1 else "")
        except Exception:
            return ("", "")

    class SingleInstance:
        def __init__(self, name: str = "Local\\ModeSwitchSingleInstance"):
            self.handle = kernel32.CreateMutexW(None, False, name)
            self.already_running = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS

else:  # ------------------------------------------------------------- development fakes
    _FAKE_MONITORS = [
        Monitor(0, r"\\.\DISPLAY2", Rect(-1920, 180, 0, 1260), Rect(-1920, 180, 0, 1212)),
        Monitor(1, r"\\.\DISPLAY1", Rect(0, 0, 2560, 1440), Rect(0, 0, 2560, 1392), True),
    ]

    def set_dpi_aware() -> None:
        pass

    def get_monitors() -> list[Monitor]:
        return list(_FAKE_MONITORS)

    def list_windows() -> list[WindowInfo]:
        return [
            WindowInfo(101, "Inbox - Google Chrome", "chrome.exe",
                       r"C:\Program Files\Google\Chrome\Application\chrome.exe", 1,
                       Rect(0, 0, 1280, 1392), False, False),
            WindowInfo(102, "Spotify Premium", "Spotify.exe",
                       r"C:\Users\me\AppData\Roaming\Spotify\Spotify.exe", 2,
                       Rect(-1920, 180, -960, 1212), False, False),
            WindowInfo(103, "#general - Discord", "Discord.exe",
                       r"C:\Users\me\AppData\Local\Discord\app-1.0.9000\Discord.exe", 3,
                       Rect(-960, 180, 0, 1212), False, False),
        ]

    def window_exists(hwnd: int) -> bool:
        return False

    def is_maximized(hwnd: int) -> bool:
        return False

    def is_minimized(hwnd: int) -> bool:
        return False

    def visible_rect(hwnd: int) -> Rect | None:
        return None

    def place_window(hwnd: int, target: Rect, state: str = "normal") -> None:
        log.info("[fake] place %s at %s (%s)", hwnd, target, state)

    def raise_window(hwnd: int) -> None:
        pass

    def focus_window(hwnd: int) -> None:
        pass

    def close_window(hwnd: int) -> None:
        log.info("[fake] close %s", hwnd)

    def set_do_not_disturb(level: str) -> bool:
        log.info("[fake] do not disturb -> %s", level)
        return True

    def set_autostart(enabled: bool, command: str) -> None:
        log.info("[fake] autostart %s: %s", enabled, command)

    def get_autostart() -> bool:
        return False

    def resolve_shortcut(lnk_path: str) -> tuple[str, str]:
        return ("", "")

    class SingleInstance:
        def __init__(self, name: str = ""):
            self.already_running = False
