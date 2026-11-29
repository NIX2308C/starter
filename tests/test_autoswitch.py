import unittest
from datetime import datetime, timedelta

from modeswitch.autoswitch import AutoSwitcher

MODES = [
    {"name": "Work", "auto": {"times": [{"time": "09:00", "days": [0, 1, 2, 3, 4]}], "apps": []}},
    {"name": "Gaming", "auto": {"times": [], "apps": ["steam.exe"], "return_on_close": True}},
]
MONDAY = datetime(2026, 11, 30, 8, 59, 50)  # a Monday


class AutoSwitchTests(unittest.TestCase):
    def test_schedule_fires_once(self):
        a = AutoSwitcher()
        self.assertIsNone(a.check(MODES, 1, set(), MONDAY))
        hit = a.check(MODES, 1, set(), MONDAY + timedelta(seconds=15))
        self.assertEqual(hit[0], 0)
        self.assertIsNone(a.check(MODES, 0, set(), MONDAY + timedelta(seconds=30)))

    def test_schedule_respects_days(self):
        a = AutoSwitcher()
        sat = MONDAY + timedelta(days=5)
        a.check(MODES, 1, set(), sat)
        self.assertIsNone(a.check(MODES, 1, set(), sat + timedelta(seconds=15)))

    def test_program_start_and_return(self):
        a = AutoSwitcher()
        t = MONDAY.replace(hour=20)
        a.check(MODES, 0, {"explorer.exe"}, t)
        self.assertEqual(a.check(MODES, 0, {"explorer.exe", "steam.exe"}, t + timedelta(seconds=3))[0], 1)
        self.assertIsNone(a.check(MODES, 1, {"explorer.exe", "steam.exe"}, t + timedelta(seconds=6)))
        back = a.check(MODES, 1, {"explorer.exe"}, t + timedelta(seconds=9))
        self.assertEqual(back, (0, "program closed"))

    def test_already_running_at_start_does_not_fire(self):
        a = AutoSwitcher()
        t = MONDAY.replace(hour=20)
        a.check(MODES, 0, {"steam.exe"}, t)
        self.assertIsNone(a.check(MODES, 0, {"steam.exe"}, t + timedelta(seconds=3)))

    def test_resync_ignores_apps_launched_by_a_mode(self):
        a = AutoSwitcher()
        t = MONDAY.replace(hour=20)
        a.check(MODES, 0, set(), t)
        a.resync({"steam.exe"}, t + timedelta(seconds=2))
        self.assertIsNone(a.check(MODES, 0, {"steam.exe"}, t + timedelta(seconds=4)))


if __name__ == "__main__":
    unittest.main()
