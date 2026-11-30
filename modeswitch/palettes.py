"""Colour palettes shared by the editor and the banner (no UI-toolkit imports here).

Tokens follow the ModeSwitch editor design: a near-black ground with a lime accent
(dark), and a warm off-white variant (light).
"""
from __future__ import annotations

from . import winapi

_DARK = dict(
    bg="#0f1012", panel="#17181b", panel2="#1e2024", line="#2b2d33", text="#ecece8",
    muted="#9c9ea6", accent="#c8f24a", accent_hover="#b5dd3a", accent_ink="#0f1012",
    accent_text="#c8f24a", stage="#121316", dot="#2a2c32", pill="#ecece8", pill_ink="#0f1012",
    warn="#e08a00", danger="#ef6b6b", shadow="#000000",
)
_LIGHT = dict(
    bg="#eeede8", panel="#fbfaf7", panel2="#f4f3ee", line="#d9d7cf", text="#17181b",
    muted="#5d5f66", accent="#b9e32f", accent_hover="#a7d01f", accent_ink="#14170a",
    accent_text="#3d5a00", stage="#e6e5df", dot="#cfcdc4", pill="#17181b", pill_ink="#f4f3ee",
    warn="#b86f00", danger="#c94545", shadow="#9a988f",
)


def _with_aliases(p: dict, name: str) -> dict:
    """Older keys used by the layout canvas and a few helpers, mapped onto the tokens."""
    return dict(
        p, name=name,
        main=p["bg"], card=p["panel"], card_hover=p["panel2"], input=p["panel2"],
        border=p["line"], select=p["panel2"], hover=p["panel2"], divider=p["line"],
        faint=p["muted"],
        mon_fill=p["panel"], mon_work=p["panel"], mon_outline=p["muted"], mon_number=p["line"],
    )


PALETTES = {"dark": _with_aliases(_DARK, "dark"), "light": _with_aliases(_LIGHT, "light")}

# Colours for the apps of a mode (windows on the layout, numbers in the sequence).
# Light pastels so the dark number/label text on them stays readable.
APP_COLORS = ["#9db4ff", "#ffb38a", "#7fd8d0", "#f5a3c7", "#ffd479", "#b9a3ff", "#a3e3a1", "#ff9e9e"]
APP_INK = "#0f1012"


def resolve(theme: str) -> str:
    if theme in ("dark", "light"):
        return theme
    return "dark" if winapi.system_dark_mode() else "light"


def palette(theme: str) -> dict:
    return PALETTES[resolve(theme)]
