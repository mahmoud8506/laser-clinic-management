@echo off
chcp 65001 >nul
title Candles Clinics
cd /d "%~dp0"
if not exist "python\python.exe" (
  echo.
  echo   The program files are incomplete: the python folder is missing.
  echo   ملفات البرنامج ناقصة: مجلد python مش موجود.
  echo   Unzip the whole folder again. / فك ضغط الفولدر كله تاني.
  echo.
  pause
  exit /b 1
)
echo Starting Candles Clinics ... / جاري تشغيل البرنامج ...
python\python.exe app\desktop.py
echo.
echo The program stopped. / البرنامج وقف.
pause
