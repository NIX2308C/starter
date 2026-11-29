import os
import tempfile
import unittest

os.environ["MODESWITCH_HOME"] = tempfile.mkdtemp()

from modeswitch import config  # noqa: E402
from modeswitch.geometry import (Monitor, Rect, fraction_to_rect, monitor_for_rect,  # noqa: E402
                                 rect_to_fraction, resolve_monitor)
from modeswitch.switcher import match_exe, target_rect, window_matches  # noqa: E402
from modeswitch.winapi import WindowInfo  # noqa: E402

LEFT = Monitor(0, r"\\.\DISPLAY2", Rect(-1920, 0, 0, 1080), Rect(-1920, 0, 0, 1040))
MAIN = Monitor(1, r"\\.\DISPLAY1", Rect(0, 0, 2560, 1440), Rect(0, 0, 2560, 1392), True)
MONS = [LEFT, MAIN]


class GeometryTests(unittest.TestCase):
    def test_fraction_roundtrip(self):
        r = fraction_to_rect(MAIN.work, 0.5, 0, 0.5, 1)
        self.assertEqual(r, Rect(1280, 0, 2560, 1392))
        self.assertEqual(rect_to_fraction(MAIN.work, r), (0.5, 0.0, 0.5, 1.0))

    def test_negative_coordinates(self):
        r = fraction_to_rect(LEFT.work, 0, 0, 0.5, 1)
        self.assertEqual(r, Rect(-1920, 0, -960, 1040))
        self.assertEqual(monitor_for_rect(MONS, r), LEFT)

    def test_fraction_clamped(self):
        x, y, w, h = rect_to_fraction(MAIN.work, Rect(2400, -50, 3000, 500))
        self.assertLessEqual(x + w, 1.0)
        self.assertGreaterEqual(y, 0.0)

    def test_resolve_monitor(self):
        self.assertEqual(resolve_monitor(MONS, r"\\.\display2"), LEFT)
        self.assertEqual(resolve_monitor(MONS, "missing", 0), LEFT)
        self.assertEqual(resolve_monitor(MONS, "missing", 9), MAIN)  # falls back to primary


class SwitcherTests(unittest.TestCase):
    def win(self, exe, title):
        return WindowInfo(1, title, exe, "C:\\x\\" + exe, 1, Rect(0, 0, 10, 10), False, False)

    def test_match_exe_from_path(self):
        self.assertEqual(match_exe({"path": r"C:\Apps\Chrome.exe"}), "chrome.exe")
        self.assertEqual(match_exe({"path": r"C:\x.lnk", "match_exe": "Spotify.exe"}), "spotify.exe")

    def test_window_matches(self):
        app = {"path": r"C:\Apps\chrome.exe", "match_title": "youtube"}
        self.assertTrue(window_matches(self.win("chrome.exe", "Lofi - YouTube - Chrome"), app))
        self.assertFalse(window_matches(self.win("chrome.exe", "Gmail - Chrome"), app))
        self.assertFalse(window_matches(self.win("msedge.exe", "YouTube"), app))
        self.assertFalse(window_matches(self.win("a.exe", "b"), {"path": "steam://run/1"}))

    def test_target_rect_maximized(self):
        app = config.normalize_app({"monitor": LEFT.device, "state": "maximized"})
        self.assertEqual(target_rect(app, MONS), (LEFT, LEFT.work))


class ConfigTests(unittest.TestCase):
    def test_load_creates_defaults_and_roundtrips(self):
        cfg = config.load()
        self.assertEqual([m["name"] for m in cfg["modes"]], ["Focus", "Chill"])
        cfg["modes"][0]["apps"].append({"path": r"C:\a\b.exe"})
        cfg["modes"][0]["commands"] = "echo hi\n\n  "
        config.save(cfg)
        again = config.load()
        self.assertEqual(again["modes"][0]["apps"][0]["name"], "b")
        self.assertEqual(again["modes"][0]["commands"], ["echo hi"])

    def test_normalize_bad_values(self):
        m = config.normalize_mode({"dnd": "nope", "apps": [{"state": "huge", "x": "abc"}]})
        self.assertEqual(m["dnd"], "unchanged")
        self.assertEqual(m["apps"][0]["state"], "normal")
        self.assertEqual(m["apps"][0]["x"], 0.0)


if __name__ == "__main__":
    unittest.main()
