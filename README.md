# ModeSwitch

Press one hotkey to switch your Windows PC between **modes**. Each mode can:

- change your **Wallpaper Engine** wallpaper (or playlist), per monitor
- set **Do Not Disturb** (off / priority only / alarms only)
- open **apps in a set order** and put each window at an exact spot on a specific monitor
  (or maximize or minimize it)
- close apps from the previous mode, close listed programs, and run any extra commands

Window positions are set in a GUI: drag and resize the app boxes on a picture of your monitors.

![editor](docs/editor.png)

## Setup (Windows 10/11)

1. Install Python 3.10+ from python.org (tick **"Add python.exe to PATH"**).
2. Double-click **`install.bat`**. It installs `keyboard`, `pystray` and `Pillow`.
3. Double-click **`editor.bat`** and set up your modes, then press **Save**.
4. Double-click **`start.bat`**. A coloured circle shows up in the system tray.
   Press **Ctrl+Alt+Shift+D** for the next mode and **Ctrl+Alt+Shift+A** for the
   previous one (you can change both).
   Tick **"Start ModeSwitch with Windows"** in the editor to have it start at login.

## Using the editor

- **Modes** (left): make as many as you like. D goes down the list and wraps to the top;
  A goes up.
  Each mode can also have its own "jump straight here" hotkey.
- **Apps & layout**:
  - *Add open window...* is the easiest way to add an app. It copies the program, how to
    find its window, and where the window is right now.
  - *Add program...* picks an `.exe` or shortcut.
  - Drag boxes to move them. Drag edges or corners to resize. Hold **Shift** to turn
    snapping off. Double-click to maximize. Right-click for presets (halves, thirds,
    quarters, move to monitor).
  - *Copy positions from open windows*: arrange the real windows by hand, then press this
    to save where they are.
  - Apps open **in list order**. Each app's window has to appear before the next app
    starts. An app that's already open isn't opened again; it's just moved.
- **Wallpaper & Do Not Disturb**: *Add from library...* lists your installed and
  Workshop wallpapers.
- **Extras**: close this mode's apps when you leave it, close given programs
  (e.g. `steam.exe`), and run commands (e.g. `start https://music.youtube.com`).
- **Test this mode now** saves your changes and runs the mode right away.

The running tray app reloads your settings as soon as you save. No restart needed.

## Notes & limitations

- **Window exe** is how ModeSwitch finds an app's window (e.g. `Discord.exe`).
  **Title contains** narrows it down, e.g. two Chrome windows told apart by title.
  Microsoft Store apps need *Title contains*.
- Hotkeys use Windows' own hotkey system. The keypress isn't passed on to the app you're
  in, and it works in games and admin apps. If another program already uses the same
  combo, the tray shows a warning.
- Apps running **as administrator** can't be moved unless ModeSwitch also runs as
  administrator.
- High-DPI screens (e.g. 175% scaling) are supported. Positions are stored as fractions of
  each monitor, so they survive resolution and scaling changes.
- Do Not Disturb uses the same internal switch as the Quick Settings toggle. Windows has
  no official API for it, so it could stop working after a Windows update. Test it on
  its own with `python -m modeswitch dnd alarms` (and `dnd off`).
- Wallpaper Engine numbers monitors its own way. If a wallpaper lands on the wrong screen,
  change its monitor number.
- Config: `%APPDATA%\ModeSwitch\config.json`. Log: `%APPDATA%\ModeSwitch\modeswitch.log`
  (also in the tray menu).

## Command line

```
python -m modeswitch            # tray + hotkeys (what start.bat runs)
python -m modeswitch editor
python -m modeswitch next       # switch once, e.g. from a Stream Deck button
python -m modeswitch apply Focus
python -m modeswitch windows    # list monitors and open windows (for troubleshooting)
python -m modeswitch dnd alarms # test Do Not Disturb (alarms | priority | off)
```

Tests: `python -m unittest discover -s tests`
