"""The banner that slides in from the right edge of the screen when the mode changes.

Look (from the ModeSwitch design): a dark rounded card with the mode's number in the
accent colour, the mode name, a status line, and on the right either "2/4" with a thin
progress bar along the bottom, a check mark when done, or an undo arrow after switching back.
"""
from __future__ import annotations

import logging
import queue
import sys
import threading

from . import fonts, winapi

log = logging.getLogger(__name__)

W, H, RADIUS, MARGIN = 440, 76, 18, 16   # design px
KEY = "#010203"                         # transparent colour (Windows) for the rounded corners


def _ease_out(t: float) -> float:
    return 1 - (1 - t) ** 3


def _ease_in(t: float) -> float:
    return t ** 3


class Banner:
    """Runs its own Tk thread; call show()/progress()/finish() from anywhere."""

    def __init__(self, theme_getter):
        self.theme_getter = theme_getter
        self.q: queue.Queue = queue.Queue()
        self.win = None
        self.canvas = None
        self.state: dict = {}
        self.hide_job = None
        self.slid_in = False
        self.pending_finish = None
        self._hide = lambda: None
        self.anim_id = 0
        threading.Thread(target=self._run, name="banner", daemon=True).start()

    # ------------------------------------------------------------------ API
    def show(self, title: str, subtitle: str, color: str = "", seconds: float = 2.0,
             hold: bool = False, number: int = 0) -> None:
        """Slide in. With hold=True it stays until finish() is called (max 90 s)."""
        self.q.put(("show", title, subtitle, number, seconds, hold))

    def progress(self, subtitle: str, step: int = 0, total: int = 0) -> None:
        """Update the status line (and the 'step/total' progress) while the banner is held."""
        self.q.put(("progress", subtitle, step, total))

    def finish(self, subtitle: str, seconds: float = 2.0, kind: str = "done") -> None:
        """Final status line ('done' shows a check, 'undo' an undo arrow), then hide."""
        self.q.put(("finish", subtitle, seconds, kind))

    # ------------------------------------------------------------------ Tk thread
    def _run(self) -> None:
        try:
            import tkinter as tk
            self.tk = tk
            fonts.load()
            self.root = tk.Tk()
            self.root.withdraw()
            self.scale = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
            self.sans, self.mono = fonts.families(self.root)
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
                elif self.win is not None:
                    if kind == "progress":
                        sub, step, total = args
                        self.state.update(sub=sub, step=step, total=total, end="")
                    else:  # finish
                        sub, seconds, end = args
                        self.state.update(sub=sub, end=end, step=self.state.get("total", 0))
                        self.pending_finish = seconds
                        if self.slid_in:
                            self._schedule_hide(seconds)
                    self._draw()
        except queue.Empty:
            pass
        except Exception:  # noqa: BLE001
            log.exception("banner failed")
        self.root.after(50, self._poll)

    def _font(self, family: str, px: float, weight: str = "normal") -> tuple:
        return (family, -max(1, round(px * self.scale)), weight)

    def _rr(self, c, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
               x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return c.create_polygon(pts, smooth=True, **kw)

    def _draw(self) -> None:
        """Paint the card from self.state (called on show and on every update)."""
        from .palettes import palette
        c, s, st = self.canvas, self.scale, self.state
        if c is None:
            return
        p = palette(self.theme_getter())
        c.delete("all")
        w, h = W * s, H * s
        self._rr(c, 0, 0, w, h, RADIUS * s, fill=p["line"], outline="")             # 1px border
        self._rr(c, 1, 1, w - 1, h - 1, RADIUS * s - 1, fill=p["panel"], outline="")
        x = 20 * s
        if st.get("number"):
            t = c.create_text(x, h / 2, anchor="w", text=f"{st['number']:02d}", fill=p["accent_text"],
                              font=self._font(self.mono, 12, "bold"))
            x = c.bbox(t)[2] + 14 * s
        right_reserve = 64 * s
        c.create_text(x, h / 2 - 10 * s, anchor="w", text=st.get("title", ""), fill=p["text"],
                      font=self._font(self.sans, 16, "bold"))
        sub = st.get("sub", "")
        max_chars = int((w - x - right_reserve) / (7.2 * s))
        if len(sub) > max_chars > 3:
            sub = sub[:max_chars - 1] + "…"
        c.create_text(x, h / 2 + 11 * s, anchor="w", text=sub, fill=p["muted"], font=self._font(self.sans, 13))
        rx, cy = w - 20 * s, h / 2
        end, step, total = st.get("end", ""), st.get("step", 0), st.get("total", 0)
        lw = max(2, round(2.2 * s))
        if end == "done":
            c.create_line(rx - 17 * s, cy + 0.5 * s, rx - 12.5 * s, cy + 5 * s, rx - 3 * s, cy - 4.5 * s,
                          fill=p["accent_text"], width=lw, capstyle="round", joinstyle="round")
        elif end == "undo":
            c.create_line(rx - 10 * s, cy + 2 * s, rx - 15 * s, cy - 3 * s, rx - 10 * s, cy - 8 * s,
                          fill=p["accent_text"], width=lw, capstyle="round", joinstyle="round")
            c.create_line(rx - 15 * s, cy - 3 * s, rx - 6 * s, cy - 3 * s, fill=p["accent_text"], width=lw,
                          capstyle="round")
            c.create_arc(rx - 11 * s, cy - 3 * s, rx, cy + 8 * s, start=270, extent=180, style="arc",
                         outline=p["accent_text"], width=lw)
            c.create_line(rx - 5.5 * s, cy + 8 * s, rx - 9 * s, cy + 8 * s, fill=p["accent_text"], width=lw,
                          capstyle="round")
        elif total:
            c.create_text(rx, cy, anchor="e", text=f"{step}/{total}", fill=p["muted"],
                          font=self._font(self.mono, 12))
        if total and not end:  # progress bar only while apps are opening
            y = h - 3 * s
            inset = RADIUS * s * 0.55  # keep the bar inside the rounded bottom corners
            c.create_rectangle(inset, y, w - inset, h - 1, fill=p["line"], outline="")
            frac = min(1.0, step / total) if total else 0
            if frac > 0:
                c.create_rectangle(inset, y, inset + (w - 2 * inset) * frac, h - 1, fill=p["accent"], outline="")

    def _schedule_hide(self, seconds: float) -> None:
        if self.win is None:
            return
        if self.hide_job is not None:
            try:
                self.win.after_cancel(self.hide_job)
            except self.tk.TclError:
                pass
        self.hide_job = self.win.after(int(seconds * 1000), self._hide)

    def _show(self, title: str, subtitle: str, number: int, seconds: float, hold: bool) -> None:
        tk, s = self.tk, self.scale
        if self.win is not None:
            self.win.destroy()
        self.anim_id += 1
        my_id = self.anim_id
        self.state = {"title": title, "sub": subtitle, "number": number, "step": 0, "total": 0, "end": ""}

        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        bg = KEY
        if sys.platform == "win32":
            try:
                win.attributes("-transparentcolor", KEY)
            except tk.TclError:
                bg = "#0f1012"
        else:
            bg = "#0f1012"
        win.configure(bg=bg)
        full_w, h = int((W + MARGIN) * s), int(H * s)
        canvas = tk.Canvas(win, width=int(W * s), height=h, bg=bg, highlightthickness=0, bd=0)
        canvas.place(x=0, y=0, width=full_w, height=h)
        self.canvas = canvas
        self._draw()

        mons = winapi.get_monitors()
        mon = next((m for m in mons if m.primary), mons[0] if mons else None)
        right = mon.work.right if mon else win.winfo_screenwidth()
        top = (mon.work.top + int(mon.work.height * 0.08)) if mon else 80
        # The window is glued to the screen's right edge and grows; the card is pinned to the
        # window's left, so it slides in from the edge (and never spills onto another monitor).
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
                self.canvas = None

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
