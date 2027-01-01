Option Explicit
' Candles Clinics - desktop launcher (no console window)
Dim fso, sh, base
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
base = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = base
sh.Run """" & base & "\python\pythonw.exe"" """ & base & "\app\desktop.py""", 0, False
