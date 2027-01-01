@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || (echo Extract the entire ZIP before running. & pause & exit /b 1)
where py >nul 2>nul
if errorlevel 1 (
    python -B -X utf8 deepseek30.py
) else (
    py -3 -B -X utf8 deepseek30.py
)
pause
