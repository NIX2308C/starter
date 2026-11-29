"""The bar that slides in from the right edge of the screen when the mode changes."""
from __future__ import annotations

import logging
import queue
import threading

from . import winapi

log = logging.getLogger(__name__)


def _ease_out(t: float) -> float:
    return 1 - (1 - t) ** 3


def _ease_in(t: float) -> float:
    return t ** 3


class Banner:
    """Runs its own Tk thread; call show() from anywhere."""

    def __init__(self, theme_getter):
        self.theme_getter = theme_getter
        self.q: queue.Queue = queue.Queue()
        self.win = None
        self.anim_id = 0
        threading.Thread(target=self._run, name="banner", daemon=True).start()

    def show(self, title: str, subtitle: str, color: str, seconds: float = 2.0) -> None:
        self.q.put((title, subtitle, color, seconds))

    # ------------------------------------------------------------------ Tk thread
    def _run(self) -> None:
        try:
            import tkinter as tk
            self.tk = tk
            self.root = tk.Tk()
            self.root.withdraw()
            self.scale = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        except Exception:  # noqa: BLE001
            log.exception("banner unavailable")
            return
        self.root.after(50, self._poll)
        self.root.mainloop()

    def _poll(self) -> None:
        try:
            while True:
                self._show(*self.q.get_nowait())
        except queue.Empty:
            pass
        except Exception:  # noqa: BLE001
            log.exception("banner failed")
        self.root.after(50, self._poll)

    def _show(self, title: str, subtitle: str, color: str, seconds: float) -> None:
        from .theme import PALETTES, resolve
        tk, s = self.tk, self.scale
        p = PALETTES[resolve(self.theme_getter())]
        if self.win is not None:
            self.win.destroy()
        self.anim_id += 1
        my_id = self.anim_id

        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", 0.97)
        except tk.TclError:
            pass
        win.configure(bg=p["panel"])
        content = tk.Frame(win, bg=p["panel"])
        tk.Frame(content, bg=color, width=int(8 * s)).pack(side="left", fill="y")
        text = tk.Frame(content, bg=p["panel"], padx=int(22 * s), pady=int(14 * s))
        text.pack(side="left", fill="both")
        tk.Label(text, text=title, bg=p["panel"], fg=p["fg"], font=("Segoe UI Semibold", 20),
                 anchor="w").pack(anchor="w")
        if subtitle:
            tk.Label(text, text=subtitle, bg=p["panel"], fg=p["muted"], font=("Segoe UI", 10),
                     anchor="w").pack(anchor="w")
        content.update_idletasks()
        full_w = max(int(300 * s), content.winfo_reqwidth() + int(40 * s))
        h = content.winfo_reqheight()

        mons = winapi.get_monitors()
        mon = next((m for m in mons if m.primary), mons[0] if mons else None)
        right = mon.work.right if mon else win.winfo_screenwidth()
        top = (mon.work.top + int(mon.work.height * 0.08)) if mon else 80
        # The window stays glued to the screen's right edge and grows; the content is pinned
        # to the window's left, so it looks like the bar slides in (and never spills onto a
        # monitor further right).
        content.place(x=0, y=0, width=full_w, height=h)
        win.geometry(f"1x{h}+{right - 1}+{top}")
        win.update_idletasks()
        try:
            winapi.make_overlay(int(win.wm_frame(), 16))
        except (tk.TclError, ValueError):
            pass
        self.win = win

        def frame(step: int, total: int, ease, out: bool, then):
            if my_id != self.anim_id:
                return
            t = ease(step / total)
            vis = max(1, int(full_w * ((1 - t) if out else t)))
            win.geometry(f"{vis}x{h}+{right - vis}+{top}")
            if step < total:
                win.after(15, frame, step + 1, total, ease, out, then)
            else:
                then()

        def hide():
            frame(0, 15, _ease_in, True, finish)

        def finish():
            if my_id == self.anim_id:
                win.destroy()
                self.win = None

        frame(0, 18, _ease_out, False, lambda: win.after(int(seconds * 1000), hide))
