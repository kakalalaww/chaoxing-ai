@echo off
chcp 65001 >nul
title chaoxing - AI answer mode
cd /d "%~dp0"

rem Prefer the bundled executable; fall back to Python source.
if exist "%~dp0run_ai.exe" (
    run_ai.exe
    goto :finished
)

where python >nul 2>nul
if errorlevel 1 (
    py -3 run_ai.py
) else (
    python run_ai.py
)

:finished
echo.
echo Exit code: %errorlevel%
pause
