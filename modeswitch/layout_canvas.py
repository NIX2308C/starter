"""The drag-and-drop monitor/window layout canvas used by the editor."""
from __future__ import annotations

import tkinter as tk

from .config import PALETTE
from .geometry import PRESETS, Monitor, Rect, bounding_box, monitor_for_rect, rect_to_fraction
from .switcher import target_rect

DEFAULT_COLORS = dict(main="#1e1f22", mon_fill="#2b2d31", mon_work="#383a40",
                      mon_outline="#5c5f66", mon_number="#45474e", text="#e6e6e6", muted="#9a9ca3")


def _shade(color: str, factor: float) -> str:
    c = color.lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(v * factor))) for v in (r, g, b))


def _round_rect(canvas, x1, y1, x2, y2, r, **kw):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)
EDGE = 7          # px (canvas) from an edge that counts as "grab the edge"
SNAP_PX = 10      # snapping distance in canvas pixels
MIN_SIZE = 120    # minimum window size in physical pixels

CURSORS = {"": "fleur", "l": "sb_h_double_arrow", "r": "sb_h_double_arrow",
           "t": "sb_v_double_arrow", "b": "sb_v_double_arrow",
           "lt": "top_left_corner", "rb": "bottom_right_corner",
           "rt": "top_right_corner", "lb": "bottom_left_corner"}


class LayoutCanvas(tk.Canvas):
    def __init__(self, master, on_select, on_change, grid: int = 12, scale: float = 1.0,
                 colors: dict | None = None, app_colors: list[str] | None = None):
        self.c = dict(DEFAULT_COLORS, **(colors or {}))
        self.app_colors = app_colors or PALETTE
        self.ui = scale  # display scaling (1.75 at 175%) for handles, line widths, etc.
        super().__init__(master, bg=self.c["main"], highlightthickness=0, width=int(640 * scale),
                         height=int(400 * scale))
        self.edge = EDGE * scale
        self.snap_px = SNAP_PX * scale
        self.on_select = on_select    # callback(index)
        self.on_change = on_change    # callback(index) after the app dict was modified
        self.grid = grid
        self.monitors: list[Monitor] = []
        self.apps: list[dict] = []
        self.selected = -1
        self.scale = 1.0
        self.ox = self.oy = 0.0
        self.bbox: Rect | None = None
        self.drag: dict | None = None
        self.preview: Rect | None = None
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Motion>", self._hover)
        self.bind("<Double-Button-1>", self._double)
        self.bind("<Button-3>", self._context)
        self.bind("<Button-2>", self._context)  # macOS-style right click

    # ----------------------------------------------------------------- data
    def set_data(self, monitors: list[Monitor], apps: list[dict], selected: int) -> None:
        self.monitors, self.apps, self.selected = monitors, apps, selected
        self.redraw()

    def app_rect(self, i: int) -> Rect:
        if self.drag and self.drag["index"] == i and self.preview is not None:
            return self.preview
        return target_rect(self.apps[i], self.monitors)[1]

    # ----------------------------------------------------------------- transforms
    def to_canvas(self, x: float, y: float) -> tuple[float, float]:
        return (self.ox + (x - self.bbox.left) * self.scale, self.oy + (y - self.bbox.top) * self.scale)

    def canvas_rect(self, r: Rect) -> tuple[float, float, float, float]:
        x1, y1 = self.to_canvas(r.left, r.top)
        x2, y2 = self.to_canvas(r.right, r.bottom)
        return x1, y1, x2, y2

    # ----------------------------------------------------------------- drawing
    def redraw(self) -> None:
        self.delete("all")
        if not self.monitors:
            self.create_text(20, 20, text="No monitors detected", fill=self.c["text"], anchor="nw")
            return
        W, H = max(self.winfo_width(), 50), max(self.winfo_height(), 50)
        self.bbox = bounding_box([m.rect for m in self.monitors])
        pad = 20 * self.ui
        self.scale = min((W - 2 * pad) / self.bbox.width, (H - 2 * pad) / self.bbox.height)
        self.ox = (W - self.bbox.width * self.scale) / 2
        self.oy = (H - self.bbox.height * self.scale) / 2

        for m in self.monitors:
            x1, y1, x2, y2 = self.canvas_rect(m.rect)
            _round_rect(self, x1, y1, x2, y2, 10 * self.ui, fill=self.c["mon_fill"],
                        outline=self.c["mon_outline"], width=2 * self.ui)
            wx1, wy1, wx2, wy2 = self.canvas_rect(m.work)
            inset = 3 * self.ui
            _round_rect(self, wx1 + inset, wy1 + inset, wx2 - inset, wy2 - inset, 7 * self.ui,
                        fill=self.c["mon_work"], outline="")
            size = max(10, int(min(x2 - x1, y2 - y1) / 2.5))
            self.create_text((x1 + x2) / 2, (y1 + y2) / 2, text=str(m.index + 1),
                             fill=self.c["mon_number"], font=("Segoe UI", -size, "bold"))
            self.create_text(x1 + 10 * self.ui, y2 - 6 * self.ui, anchor="sw", fill=self.c["muted"],
                             font=("Segoe UI", 8),
                             text=f"{m.index + 1}: {m.rect.width}x{m.rect.height}"
                                  + ("  primary" if m.primary else ""))

        order = [i for i in range(len(self.apps)) if i != self.selected]
        if 0 <= self.selected < len(self.apps):
            order.append(self.selected)
        for i in order:
            if self.drag and i == self.drag["index"]:
                # grid goes above the other windows but below the one being dragged
                self._draw_grid(monitor_for_rect(self.monitors, self.app_rect(i)))
            self._draw_app(i)

    def _draw_grid(self, m: Monitor) -> None:
        for k in range(1, self.grid):
            x = m.work.left + m.work.width * k / self.grid
            y = m.work.top + m.work.height * k / self.grid
            cx, _ = self.to_canvas(x, 0)
            _, cy = self.to_canvas(0, y)
            wx1, wy1, wx2, wy2 = self.canvas_rect(m.work)
            strong = (k * 2) % self.grid == 0
            color = self.c["text"] if strong else self.c["muted"]
            self.create_line(cx, wy1, cx, wy2, fill=color, dash=(2, 3))
            self.create_line(wx1, cy, wx2, cy, fill=color, dash=(2, 3))

    def _draw_app(self, i: int) -> None:
        app = self.apps[i]
        x1, y1, x2, y2 = self.canvas_rect(self.app_rect(i))
        u = self.ui
        inset = 2 * u
        x1, y1, x2, y2 = x1 + inset, y1 + inset, x2 - inset, y2 - inset
        color = self.app_colors[i % len(self.app_colors)]
        sel = i == self.selected
        state = app.get("state", "normal")
        r = 6 * u
        if state == "minimized":
            _round_rect(self, x1, y1, x2, y2, r, fill="", outline=color, width=2 * u, dash=(6, 4))
            text_color = color
        else:
            # window body with a darker title bar, like a real window
            _round_rect(self, x1, y1, x2, y2, r, fill=color, outline="")
            bar = min(18 * u, (y2 - y1) / 3)
            _round_rect(self, x1, y1, x2, y1 + bar + r, r, fill=_shade(color, 0.72), outline="")
            self.create_rectangle(x1, y1 + bar, x2, min(y2, y1 + bar + r + 1), fill=color, outline="")
            for k in range(3):  # window buttons
                cx = x2 - (8 + k * 9) * u
                if cx - 3 * u > x1:
                    self.create_oval(cx - 2.5 * u, y1 + bar / 2 - 2.5 * u, cx + 2.5 * u, y1 + bar / 2 + 2.5 * u,
                                     fill=_shade(color, 1.35), outline="")
            text_color = "#ffffff"
        if sel:
            _round_rect(self, x1 - 2 * u, y1 - 2 * u, x2 + 2 * u, y2 + 2 * u, r + 2 * u,
                        fill="", outline=self.c["text"], width=2 * u)
        name = f"{i + 1}  {app.get('name') or 'App'}"
        self.create_text(x1 + 8 * u, y1 + 2 * u, anchor="nw", text=name, width=max(20, x2 - x1 - 40 * u),
                         fill=text_color, font=("Segoe UI", 9, "bold"))
        if state != "normal":
            self.create_text((x1 + x2) / 2, (y1 + y2) / 2 + 6 * u, text=state.capitalize(),
                             fill=text_color, font=("Segoe UI", 9))
        if sel and state == "normal":
            k = 4 * u
            for hx, hy in ((x1, y1), (x2, y1), (x1, y2), (x2, y2)):
                self.create_oval(hx - k, hy - k, hx + k, hy + k, fill="#ffffff", outline=_shade(color, 0.6))

    # ----------------------------------------------------------------- hit testing
    def _hit(self, cx: float, cy: float) -> tuple[int, str]:
        order = list(range(len(self.apps)))
        if 0 <= self.selected < len(self.apps):
            order.remove(self.selected)
            order.append(self.selected)
        for i in reversed(order):
            x1, y1, x2, y2 = self.canvas_rect(self.app_rect(i))
            if x1 - self.edge <= cx <= x2 + self.edge and y1 - self.edge <= cy <= y2 + self.edge:
                edges = ""
                if self.apps[i].get("state", "normal") == "normal":
                    if abs(cx - x1) <= self.edge:
                        edges += "l"
                    elif abs(cx - x2) <= self.edge:
                        edges += "r"
                    if abs(cy - y1) <= self.edge:
                        edges += "t"
                    elif abs(cy - y2) <= self.edge:
                        edges += "b"
                inside = x1 <= cx <= x2 and y1 <= cy <= y2
                if inside or edges:
                    return i, edges
        return -1, ""

    def _hover(self, e) -> None:
        if self.drag:
            return
        i, edges = self._hit(e.x, e.y)
        self.configure(cursor=CURSORS.get(edges, "fleur") if i >= 0 else "")

    # ----------------------------------------------------------------- dragging
    def _press(self, e) -> None:
        i, edges = self._hit(e.x, e.y)
        if i != self.selected:
            self.selected = i
            self.on_select(i)
        if i < 0:
            self.redraw()
            return
        self.drag = {"index": i, "edges": edges, "x": e.x, "y": e.y, "start": self.app_rect(i)}
        self.preview = self.drag["start"]
        self.redraw()

    def _snap_value(self, v: float, lines: list[float]) -> tuple[float, float]:
        best, dist = v, self.snap_px / self.scale + 1
        for line in lines:
            d = abs(line - v)
            if d < dist:
                best, dist = line, d
        return best, dist

    def _snap_lines(self, m: Monitor) -> tuple[list[float], list[float]]:
        xs = [m.work.left + m.work.width * k / self.grid for k in range(self.grid + 1)]
        ys = [m.work.top + m.work.height * k / self.grid for k in range(self.grid + 1)]
        # also snap to the other windows' edges
        for j in range(len(self.apps)):
            if self.drag and j == self.drag["index"]:
                continue
            r = target_rect(self.apps[j], self.monitors)[1]
            xs += [r.left, r.right]
            ys += [r.top, r.bottom]
        return xs, ys

    def _motion(self, e) -> None:
        if not self.drag:
            return
        d = self.drag
        dx, dy = (e.x - d["x"]) / self.scale, (e.y - d["y"]) / self.scale
        s: Rect = d["start"]
        l, t, r, b = float(s.left), float(s.top), float(s.right), float(s.bottom)
        snap = not (e.state & 0x0001)  # Shift disables snapping
        edges = d["edges"]
        app = self.apps[d["index"]]

        if app.get("state") == "maximized":
            # Maximized windows just pick a monitor.
            cx, cy = (l + r) / 2 + dx, (t + b) / 2 + dy
            m = monitor_for_rect(self.monitors, Rect.from_xywh(cx - 1, cy - 1, 2, 2))
            self.preview = m.work
            self.redraw()
            return

        if not edges:
            l, r, t, b = l + dx, r + dx, t + dy, b + dy
            if snap:
                m = monitor_for_rect(self.monitors, Rect(int(l), int(t), int(r), int(b)))
                xs, ys = self._snap_lines(m)
                nl, dl = self._snap_value(l, xs)
                nr, dr = self._snap_value(r, xs)
                if min(dl, dr) <= self.snap_px / self.scale:
                    shift = (nl - l) if dl <= dr else (nr - r)
                    l, r = l + shift, r + shift
                nt, dt = self._snap_value(t, ys)
                nb, db = self._snap_value(b, ys)
                if min(dt, db) <= self.snap_px / self.scale:
                    shift = (nt - t) if dt <= db else (nb - b)
                    t, b = t + shift, b + shift
        else:
            if "l" in edges:
                l = min(l + dx, r - MIN_SIZE)
            if "r" in edges:
                r = max(r + dx, l + MIN_SIZE)
            if "t" in edges:
                t = min(t + dy, b - MIN_SIZE)
            if "b" in edges:
                b = max(b + dy, t + MIN_SIZE)
            if snap:
                m = monitor_for_rect(self.monitors, Rect(int(l), int(t), int(r), int(b)))
                xs, ys = self._snap_lines(m)
                if "l" in edges:
                    l = self._snap_value(l, xs)[0]
                if "r" in edges:
                    r = self._snap_value(r, xs)[0]
                if "t" in edges:
                    t = self._snap_value(t, ys)[0]
                if "b" in edges:
                    b = self._snap_value(b, ys)[0]
        self.preview = Rect(round(l), round(t), round(r), round(b))
        self.redraw()

    def _release(self, _e) -> None:
        if not self.drag:
            return
        i = self.drag["index"]
        rect = self.preview
        moved = rect is not None and rect != self.drag["start"]
        self.drag, self.preview = None, None
        if moved:
            self._commit(i, rect)
        self.redraw()

    def _commit(self, i: int, rect: Rect) -> None:
        app = self.apps[i]
        m = monitor_for_rect(self.monitors, rect)
        app["monitor"], app["monitor_index"] = m.device, m.index
        if app.get("state") != "maximized":
            app["x"], app["y"], app["w"], app["h"] = rect_to_fraction(m.work, rect)
        self.on_change(i)

    # ----------------------------------------------------------------- shortcuts
    def _double(self, e) -> None:
        i, _ = self._hit(e.x, e.y)
        if i < 0:
            return
        app = self.apps[i]
        app["state"] = "normal" if app.get("state") == "maximized" else "maximized"
        self.on_change(i)
        self.redraw()

    def _context(self, e) -> None:
        i, _ = self._hit(e.x, e.y)
        if i < 0:
            return
        if i != self.selected:
            self.selected = i
            self.on_select(i)
            self.redraw()
        menu = tk.Menu(self, tearoff=False)
        for name, (x, y, w, h) in PRESETS.items():
            menu.add_command(label=name, command=lambda v=(x, y, w, h): self.apply_preset(i, v))
        menu.add_separator()
        mons = tk.Menu(menu, tearoff=False)
        for m in self.monitors:
            mons.add_command(label=m.label, command=lambda m=m: self.move_to_monitor(i, m))
        menu.add_cascade(label="Move to monitor", menu=mons)
        states = tk.Menu(menu, tearoff=False)
        for st in ("normal", "maximized", "minimized"):
            states.add_command(label=st.capitalize(), command=lambda st=st: self.set_state(i, st))
        menu.add_cascade(label="Window state", menu=states)
        try:
            menu.tk_popup(e.x_root, e.y_root)
        finally:
            menu.grab_release()

    def apply_preset(self, i: int, frac: tuple[float, float, float, float]) -> None:
        app = self.apps[i]
        app["x"], app["y"], app["w"], app["h"] = (round(v, 4) for v in frac)
        if app.get("state") == "maximized":
            app["state"] = "normal"
        self.on_change(i)
        self.redraw()

    def move_to_monitor(self, i: int, m: Monitor) -> None:
        self.apps[i]["monitor"], self.apps[i]["monitor_index"] = m.device, m.index
        self.on_change(i)
        self.redraw()

    def set_state(self, i: int, state: str) -> None:
        self.apps[i]["state"] = state
        self.on_change(i)
        self.redraw()
