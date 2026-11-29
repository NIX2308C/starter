@echo off
cd /d "%~dp0"
echo Installing ModeSwitch dependencies...
where py >nul 2>nul && (py -3 -m pip install --user -r requirements.txt) || (python -m pip install --user -r requirements.txt)
echo.
echo Done. Run "editor.bat" to set up your modes, then "start.bat".
pause
