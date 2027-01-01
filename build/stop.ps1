# Candles Clinics - stop the program (closes the server in the background)
$ErrorActionPreference = "SilentlyContinue"
$found = $false
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | ForEach-Object {
    if ($_.CommandLine -like "*desktop.py*") {
        Stop-Process -Id $_.ProcessId -Force
        $found = $true
    }
}
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | ForEach-Object {
    if ($_.CommandLine -like "*desktop.py*") {
        Stop-Process -Id $_.ProcessId -Force
        $found = $true
    }
}
Add-Type -AssemblyName System.Windows.Forms
if ($found) {
    [System.Windows.Forms.MessageBox]::Show("تم إغلاق البرنامج.", "Candles Clinics") | Out-Null
} else {
    [System.Windows.Forms.MessageBox]::Show("البرنامج مش شغال.", "Candles Clinics") | Out-Null
}
