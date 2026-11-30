"""Colour palettes shared by the editor and the banner (no UI-toolkit imports here)."""
from __future__ import annotations

from . import winapi

PALETTES = {
    "dark": dict(
        rail="#1b1c20", side="#232428", main="#2c2d32", card="#25262b", card_hover="#303137",
        input="#1b1c20", border="#3a3b41", text="#e3e5ea", muted="#9a9ca5", faint="#6d6f78",
        select="#3a3c43", hover="#33353b", divider="#1b1c20", accent="#6d6af5",
        accent_hover="#5b58e0", accent_text="#ffffff", green="#35b37e", red="#e5484d",
        red_hover="#c93b40", yellow="#f0b232", banner_bar="#111214",
        mon_fill="#202126", mon_work="#33353b", mon_outline="#4a4c53", mon_number="#3d3f46",
        name="dark"),
    "light": dict(
        rail="#e3e5e8", side="#f2f3f5", main="#ffffff", card="#f2f3f5", card_hover="#e8e9ec",
        input="#e3e5e8", border="#d4d6da", text="#1f2023", muted="#5c5f66", faint="#80838a",
        select="#d7d9dd", hover="#e6e7ea", divider="#dfe1e5", accent="#5b58e0",
        accent_hover="#4a47c9", accent_text="#ffffff", green="#2e9d6c", red="#d93f44",
        red_hover="#b93337", yellow="#c98a0b", banner_bar="#1f2023",
        mon_fill="#c4c7cd", mon_work="#dfe1e5", mon_outline="#a3a7ae", mon_number="#c4c7cd",
        name="light"),
}


def resolve(theme: str) -> str:
    if theme in ("dark", "light"):
        return theme
    return "dark" if winapi.system_dark_mode() else "light"


def palette(theme: str) -> dict:
    return PALETTES[resolve(theme)]
