@echo off
rem Double-click: finds out what this PC can record with, and writes it to ffrec_check.txt. See check_pc.ps1.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0check_pc.ps1"
echo.
pause
