# ModeSwitch

Press one hotkey to switch your Windows PC between **modes** you design. Each mode can:

- open **apps in a set order** and put each window at an exact spot on a chosen monitor
- open **websites** as tabs in a browser window you choose, placed like any other app
- change your **Wallpaper Engine** wallpaper or playlist on each monitor
- set **Do Not Disturb**, e.g. silence everything except Discord
- **close** the windows the previous mode opened, and fully quit apps that hide in the tray
- send **web requests**, which can start **Alexa routines** (via Voice Monkey), IFTTT, Home Assistant...
- run any extra commands
- switch on its own **at set times** or **when a program starts**, e.g. a game

A banner slides in from the right edge of the screen with the new mode's name. It shows
progress while apps open ("Opening Discord (2/4)..."), then a summary like *Opened 3 apps ·
closed Discord · DND on*, and hides 2 seconds later.

![editor](docs/editor.png)

## Install (Windows 10/11)

1. Download the installer:
   **https://github.com/NIX2308C/starter/releases/download/modeswitch-latest/ModeSwitchSetup.exe**
   (always the newest build; also on the repository's *Releases* page).
2. Run **ModeSwitchSetup.exe**. It installs just for you (no admin needed).
   You can tick *Start ModeSwitch when I sign in* and *Create a desktop shortcut*.
   Windows may warn "Windows protected your PC" because the installer isn't signed:
   click **More info -> Run anyway**.
3. At the end, leave *Open the settings* ticked and set up your modes.

After that you'll have **ModeSwitch** and **ModeSwitch Settings** in the Start menu.
ModeSwitch runs in the tray; launching it again opens the settings. Uninstall it from
**Settings -> Apps -> Installed apps** like any other app. Your modes are kept in
`%APPDATA%\ModeSwitch` in case you reinstall.

**From source instead:** install Python 3.10+, then run `install.bat`, then `editor.bat`,
then `start.bat`. `build_exe.bat` builds the .exe yourself.

| Hotkey | Does |
|---|---|
| **Ctrl+Alt+Shift+D** | next mode |
| **Ctrl+Alt+Shift+A** | previous mode |
| **Ctrl+Alt+Shift+1 ... 9** | jump straight to mode 1 ... 9 |

All of these can be changed or turned off. A mode can also have its own jump-to hotkey.

**Undo:** switch back to the previous mode within 10 seconds (e.g. press A right after D)
and the windows that were just closed come back exactly where they were. An undo doesn't
re-send that mode's web requests or re-run its commands. Make as many modes as
you like. Tick **Start ModeSwitch with Windows** in the editor to start it at login.

## Editor

The settings window shows your **modes as cards** along the top: each card has its number,
name, jump hotkey and a thumbnail of its layout, and **New** adds one. The tabs below switch
between the selected mode's sections, the slider icon at the top right opens Settings, and
**Test mode** (bottom right) runs the mode right away. When you change something a pill appears
at the bottom: **Save changes** or **Reset**. Dark, light or follow Windows.

- **Apps & layout**: the *Launch sequence* on the left is the order apps open in; the *Layout*
  shows where each window goes, with exact X / Y / Width / Height (in pixels) and a
  *Maximized* switch below it, and the selected app's details under that.
  - *Add app, site or window* → *Installed app...* lists everything in your Start menu plus Microsoft Store apps.
  - *Websites...*: pick a browser (your default is detected) and a list of sites.
  - *From an open window...* copies a running window, including where it is now.
  - *Program file...* picks any .exe or shortcut.
  - Drag boxes on the monitor picture to move them; drag edges to resize. **Shift** turns
    snapping off, **double-click** maximizes, **right-click** gives presets.
  - Apps open **in list order**: each window must appear before the next app starts.
    Games and launchers (Steam, Epic, `steam://` links...) get up to 2 minutes; other apps
    20 seconds. *Wait up to* overrides this per app.
- **Wallpaper & Do Not Disturb**: wallpapers per monitor (monitors are auto-detected).
  For "everything except Discord", choose *On - only apps in my priority list*, press
  *Choose which apps get through...* and add Discord to Windows' priority list.
- **Auto-switch**: times and days, and/or programs that switch to this mode when they
  start. It can switch back when that program closes. Pause it from the tray menu.
- **Extras & Alexa**: **When entering** (close programs, run commands, send web requests)
  and **When leaving** (close the mode's windows, run commands, send web requests, e.g. a
  "goodnight" Alexa routine). *How to trigger Alexa* walks you through the Voice Monkey
  setup.
- **Settings**: theme (**System default / Dark / Light**), banner on/off, quitting tray apps,
  start with Windows.

The tray app reloads your settings as soon as you press **Save**.

## Order of a switch

1. the previous mode's *when leaving* commands and web requests
2. close the previous mode's windows, then any programs listed to close
3. wallpaper
4. apps, one after another, each waiting for its window (games included)
5. Do Not Disturb
6. *when entering* web requests and commands

## How closing works

When you leave a mode that has *close the windows it opened* ticked (the default), only
the windows **that mode opened or placed** are closed. Windows you opened yourself are left
alone, and so are apps the next mode also uses. Apps like Discord, Spotify and Steam keep
running in the tray after their window closes, so if they have no window left a few seconds
later, ModeSwitch quits them. Apps still showing something, like a "save changes?" prompt,
are never force-quit.

## Notes

- Hotkeys use Windows' own hotkey system. The keypress isn't passed on to the app you're
  in, and it works in games and admin apps.
- Built for high-DPI screens (e.g. 175%). Positions are stored relative to each monitor.
- Do Not Disturb uses the same internal switch as Windows' Quick Settings. There's no
  official API for it, so test it with `ModeSwitch.exe dnd priority` / `dnd off` (or
  `py -m modeswitch dnd ...`).
- Apps running as administrator can only be moved if ModeSwitch also runs as administrator.
- Config and log: `%APPDATA%\ModeSwitch\` (the log is also in the tray menu).

## Command line

```
ModeSwitch.exe                 (or: py -m modeswitch)   tray + hotkeys
ModeSwitch.exe editor
ModeSwitch.exe next            switch once, e.g. from a Stream Deck button
ModeSwitch.exe apply Gaming
ModeSwitch.exe windows         list monitors and open windows (troubleshooting)
ModeSwitch.exe dnd priority    test Do Not Disturb (alarms | priority | off)
```

Tests: `python -m unittest discover -s tests`

Fonts: Space Grotesk and JetBrains Mono are bundled under the SIL Open Font License
(see `modeswitch/fonts/*-OFL.txt`).
