import unittest

from modeswitch.hotkeys import MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, normalize_hotkey, parse_hotkey


class HotkeyTests(unittest.TestCase):
    def test_default_hotkeys(self):
        self.assertEqual(parse_hotkey("ctrl+alt+shift+d"), (MOD_CONTROL | MOD_ALT | MOD_SHIFT, ord("D")))
        self.assertEqual(parse_hotkey("ctrl+alt+shift+a"), (MOD_CONTROL | MOD_ALT | MOD_SHIFT, ord("A")))

    def test_aliases_and_spacing(self):
        self.assertEqual(parse_hotkey("Cnt + Alt + Shift + D"), parse_hotkey("ctrl+alt+shift+d"))
        self.assertEqual(parse_hotkey("left ctrl+right alt+f13"), (MOD_CONTROL | MOD_ALT, 0x7C))
        self.assertEqual(parse_hotkey("windows+page down"), (MOD_WIN, 0x22))
        self.assertEqual(parse_hotkey("pause"), (0, 0x13))

    def test_normalize(self):
        self.assertEqual(normalize_hotkey("Shift+Alt+Ctrl+D"), "ctrl+alt+shift+d")
        self.assertEqual(normalize_hotkey("ctrl+f5"), "ctrl+f5")

    def test_invalid(self):
        for bad in ("", "ctrl+alt", "ctrl+a+b", "ctrl+banana"):
            with self.assertRaises(ValueError):
                parse_hotkey(bad)


if __name__ == "__main__":
    unittest.main()
