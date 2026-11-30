"""Builds the real tray menu with pystray, which validates every callback's signature.
(Regression test: per-mode items used `lambda icon, item, i=i:` which pystray rejects.)"""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("MODESWITCH_HOME", tempfile.mkdtemp())
os.environ.setdefault("PYSTRAY_BACKEND", "dummy")

try:
    import pystray
except Exception:  # noqa: BLE001 - not installed / no backend
    pystray = None

from modeswitch import config  # noqa: E402


@unittest.skipIf(pystray is None, "pystray not available")
class TrayMenuTests(unittest.TestCase):
    def make_daemon(self):
        from modeswitch import daemon
        d = object.__new__(daemon.ModeSwitchDaemon)  # skip __init__ (it starts threads)
        d.cfg = config.normalize({"modes": [{"name": "Work"}, {"name": "Gaming"}, {"name": "Chill"}]})
        d.state = {"current": 1}
        d.auto_paused = False
        d.switch_to = mock.Mock()
        d.next_mode = mock.Mock()
        return d

    def test_menu_builds_and_items_work(self):
        d = self.make_daemon()
        menu = pystray.Menu(lambda: d._menu().items)
        items = [i for i in menu.items if i is not pystray.Menu.SEPARATOR]
        names = [i.text for i in items]
        self.assertEqual(names[:4], ["Next mode", "Work", "Gaming", "Chill"])
        modes = {i.text: i for i in items}
        self.assertTrue(modes["Gaming"].checked)
        self.assertFalse(modes["Work"].checked)
        modes["Chill"](None)  # clicking calls the action
        d.switch_to.assert_called_once_with(2)
        modes["Next mode"](None)
        d.next_mode.assert_called_once_with(1)


if __name__ == "__main__":
    unittest.main()
