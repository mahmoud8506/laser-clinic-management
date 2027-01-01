# Candles Clinics - import an existing database file (Windows)
# Copies a .db file the user picks into the program's data folder,
# after keeping a backup of the current database.
$ErrorActionPreference = "Stop"
$base = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $base
Add-Type -AssemblyName System.Windows.Forms

$dbPath = & "$base\python\python.exe" -c "import sys;sys.path.insert(0,r'$base\app');import db;print(db.DB_PATH)" 2>$null
if (-not $dbPath) { $dbPath = Join-Path $base "app\data\candles.db" }
$dbPath = $dbPath.Trim()
$dataDir = Split-Path -Parent $dbPath
New-Item -ItemType Directory -Force -Path $dataDir | Out-Null

$dlg = New-Object System.Windows.Forms.OpenFileDialog
$dlg.Title = "اختر ملف قاعدة البيانات (db.)"
$dlg.Filter = "قاعدة بيانات (*.db)|*.db|كل الملفات (*.*)|*.*"
if ($dlg.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit }

$source = $dlg.FileName
if ((Resolve-Path $source).Path -eq (Join-Path $dataDir (Split-Path -Leaf $dbPath))) {
    [System.Windows.Forms.MessageBox]::Show("الملف المختار هو نفس ملف البيانات الحالي.", "استيراد قاعدة بيانات") | Out-Null
    exit
}

if (Test-Path $dbPath) {
    $bakDir = Join-Path $dataDir "backups"
    New-Item -ItemType Directory -Force -Path $bakDir | Out-Null
    $stamp = Get-Date -Format "yyyy-MM-dd-HHmm"
    Copy-Item $dbPath (Join-Path $bakDir ("before-import-" + $stamp + ".db")) -Force
}

$result = & "$base\python\python.exe" -c @"
import sqlite3,sys
p=sys.argv[1]
c=sqlite3.connect(p)
names=[r[0] for r in c.execute(\"select name from sqlite_master where type='table'\")]
print(len(names))
"@ $source 2>&1
if ($LASTEXITCODE -ne 0) {
    [System.Windows.Forms.MessageBox]::Show("الملف مش قاعدة بيانات SQLite صالحة.`n`n$result", "استيراد قاعدة بيانات") | Out-Null
    exit
}

Copy-Item $source $dbPath -Force
[System.Windows.Forms.MessageBox]::Show("تم استيراد قاعدة البيانات. شغّل البرنامج دلوقتي.", "استيراد قاعدة بيانات") | Out-Null
