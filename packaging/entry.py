# Entry point for the single-file ModeSwitch.exe (built with PyInstaller).
#   ModeSwitch.exe          -> tray + hotkeys
#   ModeSwitch.exe editor   -> the editor
import sys

from modeswitch.__main__ import main

sys.exit(main())
