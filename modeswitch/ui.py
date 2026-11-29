"""Shared bits for the Tk windows: display scaling and small widgets."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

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


def fix_treeview_rows(root: tk.Misc) -> None:
    ttk.Style(root).configure("Treeview", rowheight=px(22))


class ScrollText(ttk.Frame):
    def __init__(self, master, height=5):
        super().__init__(master)
        self.text = tk.Text(self, height=height, wrap="none", undo=True, font=("Consolas", 10))
        sb = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        self.text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def get_lines(self) -> list[str]:
        return [ln.strip() for ln in self.text.get("1.0", "end").splitlines() if ln.strip()]

    def set_lines(self, lines: list[str]) -> None:
        self.text.delete("1.0", "end")
        self.text.insert("1.0", "\n".join(lines))


class Dialog(tk.Toplevel):
    """Toplevel with themed background/title bar and a standard button row."""

    def __init__(self, master, title: str, size: tuple[int, int]):
        super().__init__(master)
        self.title(title)
        self.geometry(f"{px(size[0])}x{px(size[1])}")
        self.transient(master.winfo_toplevel())

    def finish_build(self) -> None:
        from .theme import style_window
        self.update_idletasks()
        style_window(self)

    def buttons(self, ok_text: str, ok) -> ttk.Frame:
        row = ttk.Frame(self, padding=10)
        row.pack(fill="x", side="bottom")
        ttk.Button(row, text=ok_text, command=ok).pack(side="right")
        ttk.Button(row, text="Cancel", command=self.destroy).pack(side="right", padx=6)
        return row
