@echo off
chcp 65001 >nul
title chaoxing - AI answer mode
cd /d "%~dp0"

rem run_ai.py starts the local answer adapter and then chaoxing.exe -c config.ini.
where python >nul 2>nul
if errorlevel 1 (
    py -3 run_ai.py
) else (
    python run_ai.py
)

echo.
echo Exit code: %errorlevel%
pause
