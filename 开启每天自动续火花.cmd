@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_task.ps1" -Time "22:00" -JitterMinutes 5 -EarliestTime "21:55"
pause
