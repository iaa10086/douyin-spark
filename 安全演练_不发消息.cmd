@echo off
chcp 65001 >nul
cd /d "%~dp0"
".venv\Scripts\python.exe" "douyin_spark.py" dry-run
pause
