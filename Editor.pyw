# Double-click to open the ModeSwitch editor.
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from modeswitch.__main__ import main  # noqa: E402

sys.exit(main(["editor"]))
