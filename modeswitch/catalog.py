"""Finding things to launch: installed apps (Start menu + Store apps) and web browsers."""
from __future__ import annotations

import json
import logging
import ntpath
import os
import re
import subprocess
import sys
from dataclasses import dataclass

log = logging.getLogger(__name__)
CREATE_NO_WINDOW = 0x08000000


@dataclass
class InstalledApp:
    name: str
    path: str        # what to launch
    args: str
    match_exe: str   # process to look for ("" = detect the new window automatically)
    match_title: str = ""
    source: str = ""  # "Start menu" | "Store"


def exe_for_launcher(target: str, args: str) -> str:
    """Work out which process really owns the window.

    Squirrel-installed apps (Discord, Slack, ...) start via Update.exe --processStart X.exe.
    """
    base = ntpath.basename(target)
    m = re.search(r"--processStart\s+\"?([^\"\s]+\.exe)", args or "", re.I)
    if base.lower() == "update.exe" and m:
        return m.group(1)
    return base if base.lower().endswith(".exe") else ""


_PS_LIST_APPS = r"""
$ErrorActionPreference = 'SilentlyContinue'
$sh = New-Object -ComObject WScript.Shell
$dirs = @("$env:APPDATA\Microsoft\Windows\Start Menu\Programs",
          "$env:ProgramData\Microsoft\Windows\Start Menu\Programs")
$out = @()
foreach ($d in $dirs) {
  Get-ChildItem -Path $d -Recurse -Include *.lnk,*.url | ForEach-Object {
    $t = ''; $a = ''
    if ($_.Extension -eq '.lnk') { $s = $sh.CreateShortcut($_.FullName); $t = $s.TargetPath; $a = $s.Arguments }
    else { $t = (Get-Content $_.FullName | Where-Object { $_ -like 'URL=*' } | Select-Object -First 1) -replace '^URL=','' }
    $out += [pscustomobject]@{ kind='lnk'; name=$_.BaseName; file=$_.FullName; target=$t; args=$a }
  }
}
Get-StartApps | ForEach-Object { $out += [pscustomobject]@{ kind='store'; name=$_.Name; file=''; target=$_.AppID; args='' } }
$out | ConvertTo-Json -Compress
"""

_SKIP = re.compile(r"uninstall|readme|help|documentation|release notes|website|license|"
                   r"what's new|manual|support", re.I)


def list_installed_apps() -> list[InstalledApp]:
    if sys.platform != "win32":
        return [InstalledApp("Discord", r"C:\Users\me\AppData\Local\Discord\Update.exe",
                             "--processStart Discord.exe", "Discord.exe", source="Start menu"),
                InstalledApp("Spotify", r"C:\Users\me\AppData\Roaming\Spotify\Spotify.exe", "",
                             "Spotify.exe", source="Start menu"),
                InstalledApp("Calculator", r"shell:AppsFolder\Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
                             "", "", "Calculator", source="Store")]
    try:
        raw = subprocess.run(["powershell", "-NoProfile", "-Command", _PS_LIST_APPS],
                             capture_output=True, text=True, timeout=60,
                             creationflags=CREATE_NO_WINDOW).stdout
        rows = json.loads(raw or "[]")
    except Exception:  # noqa: BLE001
        log.exception("could not list installed apps")
        return []
    if isinstance(rows, dict):
        rows = [rows]
    apps: dict[str, InstalledApp] = {}
    for r in rows:
        name = (r.get("name") or "").strip()
        target = (r.get("target") or "").strip()
        if not name or _SKIP.search(name):
            continue
        key = name.lower()
        if r.get("kind") == "lnk":
            if not target:
                continue
            if target.lower().endswith(".exe"):
                apps[key] = InstalledApp(name, target, r.get("args") or "",
                                         exe_for_launcher(target, r.get("args") or ""), source="Start menu")
            elif "://" in target:  # e.g. steam://rungameid/123
                apps[key] = InstalledApp(name, target, "", "", source="Start menu")
            else:
                apps[key] = InstalledApp(name, r.get("file") or target, "", "", source="Start menu")
        elif key not in apps:  # Store / packaged apps only if not already found via a shortcut
            aumid = target
            if "!" in aumid:  # a real packaged app - launch through the shell
                apps[key] = InstalledApp(name, "shell:AppsFolder\\" + aumid, "", "", name, source="Store")
    return sorted(apps.values(), key=lambda a: a.name.lower())


# ---------------------------------------------------------------------------- browsers
_KNOWN_BROWSERS = [
    ("Google Chrome", [r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
                       r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
                       r"%LocalAppData%\Google\Chrome\Application\chrome.exe"]),
    ("Microsoft Edge", [r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
                        r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"]),
    ("Firefox", [r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
                 r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe"]),
    ("Brave", [r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
               r"%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe"]),
    ("Opera GX", [r"%LocalAppData%\Programs\Opera GX\opera.exe"]),
    ("Opera", [r"%LocalAppData%\Programs\Opera\opera.exe"]),
    ("Vivaldi", [r"%LocalAppData%\Vivaldi\Application\vivaldi.exe"]),
]


def default_browser() -> str:
    if sys.platform != "win32":
        return ""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\Shell\Associations"
                                                      r"\UrlAssociations\https\UserChoice") as k:
            prog_id = winreg.QueryValueEx(k, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id + r"\shell\open\command") as k:
            cmd = winreg.QueryValueEx(k, "")[0]
    except OSError:
        return ""
    m = re.match(r'\s*"([^"]+)"', cmd) or re.match(r"\s*(\S+\.exe)", cmd, re.I)
    return m.group(1) if m else ""


def list_browsers() -> list[tuple[str, str]]:
    """[(display name, exe path)], default browser first."""
    found: list[tuple[str, str]] = []
    if sys.platform != "win32":
        return [("Google Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
                ("Firefox", r"C:\Program Files\Mozilla Firefox\firefox.exe")]
    for name, candidates in _KNOWN_BROWSERS:
        for c in candidates:
            p = os.path.expandvars(c)
            if os.path.isfile(p):
                found.append((name, p))
                break
    default = default_browser()
    if default:
        rest = [b for b in found if b[1].lower() != default.lower()]
        name = next((n for n, p in found if p.lower() == default.lower()), ntpath.basename(default))
        found = [(f"{name} (default)", default)] + rest
    return found


def browser_args(browser_path: str, urls: list[str]) -> list[str]:
    """Arguments that open `urls` as tabs in one new window."""
    exe = ntpath.basename(browser_path).lower()
    urls = [u if "://" in u else "https://" + u for u in urls]
    if not urls:
        return []
    if exe == "firefox.exe":
        args = ["-new-window", urls[0]]
        for u in urls[1:]:
            args += ["-new-tab", u]
        return args
    return ["--new-window", *urls]
