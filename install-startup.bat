@echo off
chcp 65001 >nul
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
powershell -NoProfile -Command "$s=(New-Object -COM WScript.Shell).CreateShortcut('%STARTUP%\Noor Clinic.lnk'); $s.TargetPath='%~dp0start-silent.bat'; $s.WorkingDirectory='%~dp0'; $s.WindowStyle=7; $s.Description='مركز نور - نظام إدارة العيادة'; $s.Save()"
if errorlevel 1 (
  echo فشل إنشاء الاختصار. اعمل الاختصار يدويًا: %STARTUP%
) else (
  echo تم: النظام هيشتغل تلقائي مع تشغيل الويندوز.
  echo لو عايز تلغيه: امسح الاختصار "Noor Clinic" من مجلد Startup.
)
pause
