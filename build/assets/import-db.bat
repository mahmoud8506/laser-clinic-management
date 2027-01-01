@echo off
chcp 65001 >nul
title Import a database - Candles Clinics
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0import-db.ps1"
