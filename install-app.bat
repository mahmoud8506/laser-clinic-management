@echo off
title Candles Clinics - desktop shortcut
echo ============================================
echo   Candles Clinics - create a desktop app
echo   shortcut (opens in Chrome/Edge app mode)
echo ============================================
echo.
set "TARGET="
for %%B in ("%ProgramFiles%\Google\Chrome\Application\chrome.exe" "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" "%LocalAppData%\Google\Chrome\Application\chrome.exe") do (
  if exist %%B if not defined TARGET set "TARGET=%%~B"
)
if not defined TARGET (
  for %%B in ("%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe") do (
    if exist %%B if not defined TARGET set "TARGET=%%~B"
  )
)
if not defined TARGET (
  echo Chrome or Edge was not found on this PC.
  echo Install Google Chrome or Microsoft Edge, then run this file again.
  echo.
  pause
  exit /b
)
echo Using browser: %TARGET%
powershell -NoProfile -Command ^
  "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Candles Clinics.lnk');" ^
  "$s.TargetPath='%TARGET%';" ^
  "$s.Arguments='--app=http://127.0.0.1:5055';" ^
  "$s.IconLocation='%TARGET%';" ^
  "$s.Description='Candles Clinics';" ^
  "$s.Save()"
if %errorlevel%==0 (
  echo.
  echo DONE - a shortcut named "Candles Clinics" was added to the desktop.
  echo Start the program with start.bat first, then use the shortcut.
) else (
  echo.
  echo FAILED - could not create the shortcut.
)
echo.
pause
