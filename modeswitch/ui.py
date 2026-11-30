"""Shared bits for the Tk windows: display scaling and small widgets."""
from __future__ import annotations

import tkinter as tk

# Display scale (1.75 at 175%). Tk already scales fonts; pixel sizes go through px().
SCALE = 1.0


def px(n: float) -> int:
    return int(round(n * SCALE))


def init_scaling(root: tk.Misc) -> None:
    global SCALE
    try:
        SCALE = max(1.0, root.winfo_fpixels("1i") / 96.0)
    except tk.TclError:
        SCALE = 1.0
