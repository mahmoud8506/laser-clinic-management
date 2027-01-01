@echo off
title Candles Clinics - open port 5055
echo ============================================
echo   Candles Clinics - allow other devices
echo   to open the program on the local network
echo ============================================
echo.
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo Asking for administrator permission...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
echo Adding firewall rule for TCP port 5055 ...
netsh advfirewall firewall delete rule name="Candles Clinics 5055" >nul 2>&1
netsh advfirewall firewall add rule name="Candles Clinics 5055" dir=in action=allow protocol=TCP localport=5055 profile=private,domain
if %errorlevel%==0 (
  echo.
  echo DONE - port 5055 is open on the private network.
  echo Other devices can open:  http://THIS-PC-IP:5055
) else (
  echo.
  echo FAILED - please run this file as administrator.
)
echo.
pause
