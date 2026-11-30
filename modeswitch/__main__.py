"""Command line entry point.

    python -m modeswitch            run in the background (tray icon + hotkeys)
    python -m modeswitch editor     open the editor
    python -m modeswitch next       switch to the next mode once and exit
    python -m modeswitch apply NAME switch to a mode by name and exit
    python -m modeswitch windows    list open windows (for debugging matches)
    python -m modeswitch dnd alarms test Do Not Disturb (alarms | priority | off)
"""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import sys

from . import config, winapi


def _setup_logging(verbose: bool) -> None:
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(config.log_path(), maxBytes=1_000_000, backupCount=2,
                                             encoding="utf-8")]
    if sys.stderr is not None:  # pythonw has no console
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")


def _selftest() -> int:
    """Open the editor (and its settings page) for a moment and record the result."""
    import os
    import traceback
    marker = os.path.join(config.home_dir(), "selftest-result.txt")
    try:
        time_ = __import__("time")
        time_.sleep(2)  # make sure a parent that spawned us has exited and cleaned up
        import customtkinter as ctk

        from .editor import Editor
        root = ctk.CTk()
        ed = Editor(root)
        root.update()
        ed.open_settings("appearance")
        root.update()
        root.destroy()
        result = "OK"
    except Exception:  # noqa: BLE001
        result = "FAILED\n" + traceback.format_exc()
    with open(marker, "w", encoding="utf-8") as f:
        f.write(result)
    return 0 if result == "OK" else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="modeswitch")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("run")
    sub.add_parser("editor")
    sub.add_parser("next")
    ap = sub.add_parser("apply")
    ap.add_argument("name")
    sub.add_parser("windows")
    sub.add_parser("selftest", help=argparse.SUPPRESS)        # used by the Windows build
    sub.add_parser("selftest-spawn", help=argparse.SUPPRESS)
    dp = sub.add_parser("dnd", help="test Do Not Disturb on its own")
    dp.add_argument("level", choices=["off", "priority", "alarms"])
    args = p.parse_args(argv)
    _setup_logging(args.verbose)

    if args.cmd == "selftest-spawn":
        # Start an independent copy that runs the self-test, then exit straight away -
        # the same pattern as opening the editor from a second launch.
        from .daemon import spawn_self
        spawn_self("selftest")
        return 0

    if args.cmd == "selftest":
        return _selftest()

    if args.cmd == "editor":
        from .editor import run_editor
        run_editor()
        return 0

    winapi.set_dpi_aware()
    if args.cmd == "windows":
        for m in winapi.get_monitors():
            print(f"{m.label}  device={m.device}  rect={m.rect}  work={m.work}")
        for w in winapi.list_windows():
            print(f"{w.exe:28} {w.rect.width}x{w.rect.height}@{w.rect.left},{w.rect.top}  {w.title}")
        return 0

    if args.cmd == "dnd":
        ok = winapi.set_do_not_disturb(args.level)
        print(f"Do Not Disturb -> {args.level}: {'call succeeded' if ok else 'call FAILED'}"
              " - check the bell icon / Quick Settings to see if Windows actually changed it")
        return 0 if ok else 1

    if args.cmd in ("next", "apply"):
        from .switcher import OpenedWindow, Switcher
        cfg = config.load()
        modes = cfg["modes"]
        if not modes:
            print("no modes configured")
            return 1
        state = config.load_state()
        cur = int(state.get("current", -1))
        if args.cmd == "next":
            idx = (cur + 1) % len(modes)
        else:
            names = [m["name"].lower() for m in modes]
            if args.name.lower() not in names:
                print(f"unknown mode {args.name!r}; have: {', '.join(m['name'] for m in modes)}")
                return 1
            idx = names.index(args.name.lower())
        prev = modes[cur] if 0 <= cur < len(modes) else None
        prev_windows = [OpenedWindow.from_json(d) for d in state.get("opened", [])]
        config.save_state({"current": idx})
        result = Switcher(cfg).apply(modes[idx], prev, prev_windows)
        config.save_state({"current": idx, "opened": [w.to_json() for w in result.opened]})
        print(f"{modes[idx]['name']}: {', '.join(result.summary) or 'done'}")
        return 0

    from .daemon import ModeSwitchDaemon
    guard = winapi.SingleInstance()
    if guard.already_running:
        # Launching it again (Start menu, desktop shortcut) opens the settings instead.
        logging.getLogger(__name__).info("ModeSwitch is already running; opening the editor")
        from .daemon import open_editor
        open_editor()
        return 0
    ModeSwitchDaemon().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
