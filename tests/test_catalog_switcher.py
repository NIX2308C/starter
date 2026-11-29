import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("MODESWITCH_HOME", tempfile.mkdtemp())

from modeswitch import catalog, switcher  # noqa: E402
from modeswitch.geometry import Rect  # noqa: E402
from modeswitch.switcher import OpenedWindow, Switcher  # noqa: E402
from modeswitch.winapi import WindowInfo  # noqa: E402


def win(hwnd, exe, title="x"):
    return WindowInfo(hwnd, title, exe, "C:\\" + exe, hwnd, Rect(0, 0, 100, 100), False, False)


class CatalogTests(unittest.TestCase):
    def test_squirrel_launcher(self):
        self.assertEqual(catalog.exe_for_launcher(r"C:\Users\me\AppData\Local\Discord\Update.exe",
                                                  "--processStart Discord.exe"), "Discord.exe")
        self.assertEqual(catalog.exe_for_launcher(r"C:\x\Spotify.exe", ""), "Spotify.exe")
        self.assertEqual(catalog.exe_for_launcher("steam://rungameid/1", ""), "")

    def test_browser_args(self):
        self.assertEqual(catalog.browser_args(r"C:\b\chrome.exe", ["youtube.com", "https://a.b"]),
                         ["--new-window", "https://youtube.com", "https://a.b"])
        self.assertEqual(catalog.browser_args(r"C:\b\firefox.exe", ["a.com", "b.com"]),
                         ["-new-window", "https://a.com", "-new-tab", "https://b.com"])

    def test_match_exe_uses_launcher(self):
        app = {"path": r"C:\Discord\Update.exe", "args": "--processStart Discord.exe"}
        self.assertEqual(switcher.match_exe(app), "discord.exe")


class CloseTests(unittest.TestCase):
    def test_closes_only_tracked_windows_not_used_next(self):
        current = [win(1, "Discord.exe"), win(2, "chrome.exe"), win(3, "Code.exe"), win(9, "notepad.exe")]
        tracked = [OpenedWindow(1, "Discord.exe", "Discord"), OpenedWindow(2, "chrome.exe", "Sites"),
                   OpenedWindow(3, "Code.exe", "VS Code"), OpenedWindow(7, "gone.exe", "Gone")]
        next_mode = {"apps": [{"path": r"C:\x\Code.exe"}]}
        closed = []
        with mock.patch.object(switcher.winapi, "list_windows", return_value=current), \
             mock.patch.object(switcher.winapi, "close_window", side_effect=closed.append), \
             mock.patch.object(Switcher, "_quit_tray_apps") as quit_mock, \
             mock.patch.object(switcher.threading, "Thread") as thread_mock:
            Switcher({"quit_tray_apps": True}).close_windows(tracked, next_mode)
        self.assertEqual(sorted(closed), [1, 2])  # VS Code kept, notepad never tracked
        targets = thread_mock.call_args.kwargs["args"][0]
        self.assertEqual(targets, {"discord.exe", "chrome.exe"})
        quit_mock.assert_not_called()

    def test_handle_reused_by_other_app_is_ignored(self):
        with mock.patch.object(switcher.winapi, "list_windows", return_value=[win(1, "notepad.exe")]), \
             mock.patch.object(switcher.winapi, "close_window") as close:
            Switcher({"quit_tray_apps": False}).close_windows([OpenedWindow(1, "Discord.exe", "D")], None)
        close.assert_not_called()


if __name__ == "__main__":
    unittest.main()
