@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0control\Start-Control.ps1"
if errorlevel 1 pause
