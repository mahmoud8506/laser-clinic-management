@echo off
chcp 65001 >nul
title عيادات كاندلز — النظام
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] تجهيز بيئة التشغيل لأول مرة...
  where python >nul 2>&1 && (python -m venv .venv) || (py -3 -m venv .venv)
  if not exist ".venv\Scripts\python.exe" goto nopython
  echo [2/3] تثبيت المكونات من مجلد wheels (من غير نت)...
  ".venv\Scripts\python.exe" -m pip install --quiet --no-index --find-links=wheels -r requirements.txt
  if errorlevel 1 (
    echo    مفيش نت أو ملفات wheels ناقصة، بجرب التثبيت من الإنترنت...
    ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt
  )
)

echo [3/3] تشغيل النظام...
start "" http://127.0.0.1:5055
".venv\Scripts\python.exe" app.py
goto :eof

:nopython
echo.
echo   مش لاقي Python على الجهاز.
echo   نزّل Python 3.10 أو أحدث من python.org وعلّم على "Add Python to PATH" وقت التثبيت، وبعدها شغّل الملف ده تاني.
echo.
pause
