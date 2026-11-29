import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("MODESWITCH_HOME", tempfile.mkdtemp())

from modeswitch import config, switcher  # noqa: E402
from modeswitch.geometry import Monitor, Rect  # noqa: E402
from modeswitch.switcher import OpenedWindow, Switcher, summarize_names  # noqa: E402
from modeswitch.winapi import WindowInfo  # noqa: E402

CFG = {"settle_seconds": 0, "quit_tray_apps": False}
# Fixed monitors, so the tests don't depend on the machine they run on.
MONITORS = [Monitor(0, r"\\.\DISPLAY2", Rect(-1920, 180, 0, 1260), Rect(-1920, 180, 0, 1212)),
            Monitor(1, r"\\.\DISPLAY1", Rect(0, 0, 2560, 1440), Rect(0, 0, 2560, 1392), True)]
CHROME = WindowInfo(101, "Inbox - Chrome", "chrome.exe", r"C:\c\chrome.exe", 1, Rect(0, 0, 1280, 1392), False, False)
DISCORD = WindowInfo(103, "Discord", "Discord.exe", r"C:\d\Discord.exe", 3, Rect(-1920, 180, 0, 1212), False, False)


def mode(name, apps=(), **kw):
    return config.normalize_mode(dict(name=name, apps=list(apps), **kw))


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.placed = {}
        self.hooks = []
        self.cmds = []
        patches = [
            mock.patch.object(switcher.winapi, "get_monitors", return_value=MONITORS),
            mock.patch.object(switcher.winapi, "list_windows", return_value=[CHROME, DISCORD]),
            mock.patch.object(switcher.winapi, "place_window",
                              side_effect=lambda h, r, st="normal": self.placed.__setitem__(h, (r, st))),
            mock.patch.object(switcher.winapi, "close_window"),
            mock.patch.object(switcher, "send_webhooks", side_effect=self.hooks.extend),
            mock.patch.object(switcher, "run_commands", side_effect=self.cmds.extend),
            mock.patch.object(switcher.winapi, "set_do_not_disturb", return_value=True),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_leave_and_enter_actions_and_summary(self):
        work = mode("Work", [{"name": "Chrome", "path": r"C:\c\chrome.exe"}], dnd="priority",
                    webhooks=["https://enter"], commands=["echo in"])
        chill = mode("Chill", [{"name": "Discord", "path": r"C:\d\Discord.exe"}],
                     leave_webhooks=["https://leave"], leave_commands=["echo out"])
        r = Switcher(CFG).apply(work, chill, [OpenedWindow(103, "Discord.exe", "Discord")])
        self.assertEqual(self.hooks, ["https://leave", "https://enter"])
        self.assertEqual(self.cmds, ["echo out", "echo in"])
        self.assertEqual(r.summary, ["arranged 1 window", "closed Discord", "DND on"])
        self.assertIn("Discord", r.closed_layout)
        self.assertEqual(r.closed_layout["Discord"]["monitor_index"], 0)

    def test_undo_restores_positions_and_skips_actions(self):
        work = mode("Work", [{"name": "Chrome", "path": r"C:\c\chrome.exe", "x": 0, "w": 0.5}],
                    webhooks=["https://enter"])
        other = mode("Other", leave_webhooks=["https://leave"])
        layout = {"Chrome": {"monitor": r"\\.\DISPLAY1", "monitor_index": 1, "state": "normal",
                             "x": 0.25, "y": 0.0, "w": 0.5, "h": 1.0}}
        Switcher(CFG).apply(work, other, [], undo_layout=layout)
        self.assertEqual(self.hooks, [])
        rect, _ = self.placed[101]
        self.assertEqual(rect.left, 640)  # 0.25 of the 2560px work area, not the saved 0

    def test_game_gets_long_wait(self):
        s = Switcher({"launch_timeout": 20, "game_wait": 120})
        self.assertEqual(s.timeout_for({"path": "steam://rungameid/730"}), 120)
        self.assertEqual(s.timeout_for({"path": r"C:\x\notepad.exe"}), 20)
        self.assertEqual(s.timeout_for({"path": "steam://x", "max_wait": 45}), 45)


class SmallTests(unittest.TestCase):
    def test_summarize(self):
        self.assertEqual(summarize_names("closed", ["Discord"]), "closed Discord")
        self.assertEqual(summarize_names("closed", ["A", "B"]), "closed A & B")
        self.assertEqual(summarize_names("closed", ["A", "B", "C"]), "closed 3 apps")
        self.assertEqual(summarize_names("closed", []), "")

    def test_number_hotkeys(self):
        cfg = config.normalize({"modes": [{"name": "A"}, {"name": "B", "hotkey": "f13"}]})
        self.assertEqual(config.effective_mode_hotkey(cfg, 0), "ctrl+alt+shift+1")
        self.assertEqual(config.effective_mode_hotkey(cfg, 1), "f13")
        cfg["number_hotkeys"] = False
        self.assertEqual(config.effective_mode_hotkey(cfg, 0), "")
        self.assertEqual(config.number_hotkey(9), "")


if __name__ == "__main__":
    unittest.main()
