"""Decides when to switch modes automatically (schedules and programs starting/closing)."""
from __future__ import annotations

from datetime import datetime, timedelta


class AutoSwitcher:
    def __init__(self):
        self.last_check: datetime | None = None
        self.prev_running: set[str] | None = None
        # (mode switched to because an app started, apps that triggered it, mode to go back to)
        self.return_info: tuple[int, set[str], int] | None = None

    def resync(self, running: set[str], now: datetime) -> None:
        """Call after any switch, so apps the mode itself launched don't count as 'started'."""
        self.prev_running = set(running)
        self.last_check = now

    def check(self, modes: list[dict], current: int, running: set[str],
              now: datetime) -> tuple[int, str] | None:
        """Return (mode index, reason) to switch to, or None."""
        running = {r.lower() for r in running}
        last, self.last_check = self.last_check, now
        prev, self.prev_running = self.prev_running, set(running)
        if last is None or prev is None:
            return None  # first look: just record the state

        # 1. Schedules: fire when a scheduled minute falls in (last, now].
        if now - last < timedelta(hours=1):
            for i, mode in enumerate(modes):
                for t in mode.get("auto", {}).get("times", []):
                    h, m = (int(x) for x in t["time"].split(":"))
                    at = now.replace(hour=h, minute=m, second=0, microsecond=0)
                    if at > now:
                        at -= timedelta(days=1)
                    if last < at <= now and at.weekday() in t.get("days", range(7)) and i != current:
                        self.return_info = None
                        return i, f"scheduled at {t['time']}"

        # 2. A watched program started.
        started = running - prev
        for i, mode in enumerate(modes):
            auto = mode.get("auto", {})
            watched = {a.lower() for a in auto.get("apps", [])}
            hit = watched & started
            if hit and i != current:
                if auto.get("return_on_close", True) and 0 <= current < len(modes):
                    self.return_info = (i, watched, current)
                return i, f"{sorted(hit)[0]} started"

        # 3. The program that triggered a switch has closed: go back.
        if self.return_info:
            mode_i, watched, back_to = self.return_info
            if current != mode_i:
                self.return_info = None  # user moved on manually
            elif not (watched & running):
                self.return_info = None
                if back_to < len(modes):
                    return back_to, "program closed"
        return None
