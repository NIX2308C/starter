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
        self.sub_label = None
        self.hide_job = None
        self.slid_in = False
        self.pending_finish = None
        self._hide = lambda: None
        self.anim_id = 0
        threading.Thread(target=self._run, name="banner", daemon=True).start()

    def show(self, title: str, subtitle: str, color: str, seconds: float = 2.0,
             hold: bool = False) -> None:
        """Slide in. With hold=True it stays until finish() is called (max 90 s)."""
        self.q.put(("show", title, subtitle, color, seconds, hold))

    def progress(self, subtitle: str) -> None:
        """Change the second line while the banner is held."""
        self.q.put(("progress", subtitle))

    def finish(self, subtitle: str, seconds: float = 2.0) -> None:
        """Show the final second line, then hide after `seconds`."""
        self.q.put(("finish", subtitle, seconds))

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
                kind, *args = self.q.get_nowait()
                if kind == "show":
                    self._show(*args)
                elif self.win is not None and self.sub_label is not None:
                    self.sub_label.configure(text=args[0])
                    if kind == "finish":
                        self.pending_finish = args[1]
                        if self.slid_in:
                            self._schedule_hide(args[1])
        except queue.Empty:
            pass
        except Exception:  # noqa: BLE001
            log.exception("banner failed")
        self.root.after(50, self._poll)

    def _schedule_hide(self, seconds: float) -> None:
        if self.win is None:
            return
        if self.hide_job is not None:
            try:
                self.win.after_cancel(self.hide_job)
            except self.tk.TclError:
                pass
        self.hide_job = self.win.after(int(seconds * 1000), self._hide)

    def _show(self, title: str, subtitle: str, color: str, seconds: float, hold: bool) -> None:
        from .palettes import palette
        tk, s = self.tk, self.scale
        pal = palette(self.theme_getter())
        p = {"panel": pal["card"], "fg": pal["text"], "muted": pal["muted"]}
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
        self.sub_label = tk.Label(text, text=subtitle, bg=p["panel"], fg=p["muted"],
                                  font=("Segoe UI", 10), anchor="w", justify="left")
        self.sub_label.pack(anchor="w")
        content.update_idletasks()
        # Wide enough for a typical summary line, so updates don't need a resize.
        full_w = max(int(380 * s), content.winfo_reqwidth() + int(40 * s))
        self.sub_label.configure(wraplength=full_w - int(60 * s))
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
            if my_id == self.anim_id:
                frame(0, 15, _ease_in, True, finish)

        def finish():
            if my_id == self.anim_id:
                win.destroy()
                self.win = None
                self.sub_label = None

        self._hide = hide
        self.hide_job = None
        self.slid_in = False
        self.pending_finish = None

        def shown():
            self.slid_in = True
            if self.pending_finish is not None:
                self._schedule_hide(self.pending_finish)
            else:
                self._schedule_hide(90 if hold else seconds)  # held banners hide on finish()

        frame(0, 18, _ease_out, False, shown)
