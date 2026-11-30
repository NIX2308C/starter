@echo off
rem Builds dist\ModeSwitch.exe (one file, no Python needed to run it).
cd /d "%~dp0"
py -3 -m pip install -r requirements.txt pyinstaller || goto :error
py -3 packaging\make_icon.py || goto :error
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed --name ModeSwitch ^
  --icon packaging\ModeSwitch.ico --paths . --hidden-import pystray._win32 --hidden-import PIL._tkinter_finder --hidden-import PIL.ImageTk --collect-data customtkinter --collect-data modeswitch ^
  --collect-submodules modeswitch packaging\entry.py || goto :error
echo.
echo Built dist\ModeSwitch.exe
pause
exit /b 0
:error
echo Build failed.
pause
exit /b 1
