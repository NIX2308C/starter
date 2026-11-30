"""Bundled fonts (Space Grotesk, JetBrains Mono - both SIL Open Font License).

On Windows they're registered for this process only (nothing is installed system-wide).
If that fails, the UI falls back to Segoe UI / Consolas.
"""
from __future__ import annotations

import logging
import os
import sys

log = logging.getLogger(__name__)

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
FILES = ["SpaceGrotesk-Regular.ttf", "SpaceGrotesk-Bold.ttf",
         "JetBrainsMono-Regular.ttf", "JetBrainsMono-Bold.ttf"]

SANS = "Space Grotesk"
MONO = "JetBrains Mono"
FALLBACK_SANS = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
FALLBACK_MONO = "Consolas" if sys.platform == "win32" else "DejaVu Sans Mono"

_loaded: bool | None = None


def load() -> bool:
    """Make the bundled fonts available to Tk. Call before creating the first Tk window."""
    global _loaded
    if _loaded is not None:
        return _loaded
    _loaded = False
    if sys.platform == "win32":
        try:
            import ctypes
            gdi32 = ctypes.WinDLL("gdi32")
            add = gdi32.AddFontResourceExW
            add.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_void_p]
            FR_PRIVATE = 0x10
            count = sum(add(os.path.join(FONT_DIR, f), FR_PRIVATE, None) > 0
                        for f in FILES if os.path.isfile(os.path.join(FONT_DIR, f)))
            _loaded = count == len(FILES)
            if not _loaded:
                log.warning("loaded %d of %d bundled fonts from %s", count, len(FILES), FONT_DIR)
        except Exception:  # noqa: BLE001
            log.exception("could not load bundled fonts")
    return _loaded


def families(root) -> tuple[str, str]:
    """(sans, mono) family names that Tk can actually use."""
    try:
        import tkinter.font as tkfont
        have = {f.lower() for f in tkfont.families(root)}
    except Exception:  # noqa: BLE001
        have = set()
    sans = SANS if SANS.lower() in have else FALLBACK_SANS
    mono = MONO if MONO.lower() in have else FALLBACK_MONO
    return sans, mono
