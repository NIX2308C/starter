"""Wallpaper Engine integration via its documented command-line interface.

    wallpaper64.exe -control openWallpaper -file "<project.json>" [-monitor N]
    wallpaper64.exe -control openPlaylist -playlist "<name>" [-monitor N]
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass

log = logging.getLogger(__name__)
WORKSHOP_APP_ID = "431960"


@dataclass
class WallpaperItem:
    title: str
    file: str       # what to pass to -file
    preview: str    # preview image path ("" if none)
    folder: str


def _steam_roots() -> list[str]:
    roots: list[str] = []
    if sys.platform == "win32":
        import winreg
        for hive, key, value in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                                 (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    roots.append(os.path.normpath(winreg.QueryValueEx(k, value)[0]))
            except OSError:
                pass
        for env in ("ProgramFiles(x86)", "ProgramFiles"):
            if os.environ.get(env):
                roots.append(os.path.join(os.environ[env], "Steam"))
    # Other Steam library folders
    libs: list[str] = []
    for root in roots:
        vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
        try:
            with open(vdf, "r", encoding="utf-8", errors="ignore") as f:
                for m in re.finditer(r'"path"\s+"(.+?)"', f.read()):
                    libs.append(os.path.normpath(m.group(1).replace("\\\\", "\\")))
        except OSError:
            pass
    seen, out = set(), []
    for p in roots + libs:
        key = p.lower()
        if key not in seen and os.path.isdir(p):
            seen.add(key)
            out.append(p)
    return out


def find_wallpaper_engine() -> str:
    for lib in _steam_roots():
        for exe in ("wallpaper64.exe", "wallpaper32.exe"):
            p = os.path.join(lib, "steamapps", "common", "wallpaper_engine", exe)
            if os.path.isfile(p):
                return p
    return ""


def resolve_exe(configured: str) -> str:
    return configured if configured and os.path.isfile(configured) else find_wallpaper_engine()


def wallpaper_folders(we_exe: str) -> list[str]:
    folders = []
    for lib in _steam_roots():
        folders.append(os.path.join(lib, "steamapps", "workshop", "content", WORKSHOP_APP_ID))
    if we_exe:
        base = os.path.dirname(we_exe)
        folders += [os.path.join(base, "projects", "myprojects"),
                    os.path.join(base, "projects", "defaultprojects")]
        # <library>/steamapps/common/wallpaper_engine -> <library>/steamapps/workshop/...
        steamapps = os.path.dirname(os.path.dirname(base))
        folders.append(os.path.join(steamapps, "workshop", "content", WORKSHOP_APP_ID))
    seen, out = set(), []
    for f in folders:
        if f.lower() not in seen and os.path.isdir(f):
            seen.add(f.lower())
            out.append(f)
    return out


def list_wallpapers(we_exe: str) -> list[WallpaperItem]:
    items = []
    for folder in wallpaper_folders(we_exe):
        try:
            entries = os.listdir(folder)
        except OSError:
            continue
        for name in entries:
            d = os.path.join(folder, name)
            pj = os.path.join(d, "project.json")
            if not os.path.isfile(pj):
                continue
            try:
                with open(pj, "r", encoding="utf-8", errors="ignore") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = {}
            preview = data.get("preview") or ""
            items.append(WallpaperItem(title=str(data.get("title") or name), file=pj,
                                       preview=os.path.join(d, preview) if preview else "",
                                       folder=d))
    items.sort(key=lambda i: i.title.lower())
    return items


def _run(we_exe: str, args: list[str]) -> bool:
    if not we_exe:
        log.error("Wallpaper Engine not found - set its path in the editor")
        return False
    try:
        kwargs = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
        subprocess.Popen([we_exe, *args], **kwargs)
        return True
    except OSError:
        log.exception("could not run Wallpaper Engine")
        return False


def apply(we_exe: str, entry: dict) -> bool:
    value = entry.get("value", "")
    if not value:
        return True
    monitor = int(entry.get("monitor", -1))
    mon_args = ["-monitor", str(monitor)] if monitor >= 0 else []
    if entry.get("type") == "playlist":
        return _run(we_exe, ["-control", "openPlaylist", "-playlist", value, *mon_args])
    return _run(we_exe, ["-control", "openWallpaper", "-file", value, *mon_args])
