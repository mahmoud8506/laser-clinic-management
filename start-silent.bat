@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  call "%~dp0start.bat"
  exit /b
)
start "" http://127.0.0.1:5055
start "" ".venv\Scripts\pythonw.exe" app.py
