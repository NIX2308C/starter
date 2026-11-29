"""Platform-independent geometry helpers (rectangles, monitors, layout math)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def center(self) -> tuple[float, float]:
        return ((self.left + self.right) / 2, (self.top + self.bottom) / 2)

    @staticmethod
    def from_xywh(x: float, y: float, w: float, h: float) -> "Rect":
        return Rect(round(x), round(y), round(x + w), round(y + h))

    def contains(self, x: float, y: float) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom

    def intersection_area(self, other: "Rect") -> int:
        w = min(self.right, other.right) - max(self.left, other.left)
        h = min(self.bottom, other.bottom) - max(self.top, other.top)
        return max(0, w) * max(0, h)

    def close_to(self, other: "Rect", tolerance: int = 4) -> bool:
        return (abs(self.left - other.left) <= tolerance and abs(self.top - other.top) <= tolerance
                and abs(self.right - other.right) <= tolerance
                and abs(self.bottom - other.bottom) <= tolerance)


@dataclass(frozen=True)
class Monitor:
    index: int          # position in left-to-right order (0-based)
    device: str         # e.g. \\.\DISPLAY1 - stable-ish identifier
    rect: Rect          # full monitor area (physical pixels)
    work: Rect          # area excluding the taskbar
    primary: bool = False

    @property
    def label(self) -> str:
        tag = " (primary)" if self.primary else ""
        return f"Monitor {self.index + 1}: {self.rect.width}x{self.rect.height}{tag}"


def resolve_monitor(monitors: list[Monitor], device: str = "", index: int | None = None) -> Monitor:
    """Find the monitor an app is assigned to: by device name, then index, then primary."""
    if not monitors:
        raise ValueError("no monitors")
    if device:
        for m in monitors:
            if m.device.lower() == device.lower():
                return m
    if index is not None and 0 <= index < len(monitors):
        return monitors[index]
    for m in monitors:
        if m.primary:
            return m
    return monitors[0]


def fraction_to_rect(work: Rect, x: float, y: float, w: float, h: float) -> Rect:
    """Convert a layout expressed as fractions of a monitor's work area into pixels."""
    left = work.left + x * work.width
    top = work.top + y * work.height
    return Rect(round(left), round(top), round(left + w * work.width), round(top + h * work.height))


def rect_to_fraction(work: Rect, rect: Rect) -> tuple[float, float, float, float]:
    """Inverse of fraction_to_rect, rounded to 4 decimals and clamped to sane values."""
    ww = max(1, work.width)
    wh = max(1, work.height)
    x = (rect.left - work.left) / ww
    y = (rect.top - work.top) / wh
    w = rect.width / ww
    h = rect.height / wh
    w = min(max(w, 0.02), 1.0)
    h = min(max(h, 0.02), 1.0)
    x = min(max(x, 0.0), 1.0 - w)
    y = min(max(y, 0.0), 1.0 - h)
    return (round(x, 4), round(y, 4), round(w, 4), round(h, 4))


def monitor_for_rect(monitors: list[Monitor], rect: Rect) -> Monitor:
    """Monitor containing the rect's centre, else the one with the largest overlap."""
    cx, cy = rect.center
    for m in monitors:
        if m.rect.contains(cx, cy):
            return m
    return max(monitors, key=lambda m: m.rect.intersection_area(rect))


def bounding_box(rects: list[Rect]) -> Rect:
    return Rect(min(r.left for r in rects), min(r.top for r in rects),
                max(r.right for r in rects), max(r.bottom for r in rects))


# Handy presets for the right-click menu in the editor: name -> (x, y, w, h)
PRESETS: dict[str, tuple[float, float, float, float]] = {
    "Full work area": (0, 0, 1, 1),
    "Left half": (0, 0, 0.5, 1),
    "Right half": (0.5, 0, 0.5, 1),
    "Top half": (0, 0, 1, 0.5),
    "Bottom half": (0, 0.5, 1, 0.5),
    "Left third": (0, 0, 1 / 3, 1),
    "Middle third": (1 / 3, 0, 1 / 3, 1),
    "Right third": (2 / 3, 0, 1 / 3, 1),
    "Left two-thirds": (0, 0, 2 / 3, 1),
    "Right two-thirds": (1 / 3, 0, 2 / 3, 1),
    "Top-left quarter": (0, 0, 0.5, 0.5),
    "Top-right quarter": (0.5, 0, 0.5, 0.5),
    "Bottom-left quarter": (0, 0.5, 0.5, 0.5),
    "Bottom-right quarter": (0.5, 0.5, 0.5, 0.5),
    "Centered (60%)": (0.2, 0.2, 0.6, 0.6),
}
