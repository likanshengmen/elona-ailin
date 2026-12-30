@echo off
setlocal
set "LAUNCHER=%~dp0hud_launcher\start_hud.ps1"
if not exist "%LAUNCHER%" exit /b 1
powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%LAUNCHER%"
exit /b %errorlevel%
