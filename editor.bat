@echo off
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -3 "%~dp0Editor.pyw") || (start "" pythonw "%~dp0Editor.pyw")
