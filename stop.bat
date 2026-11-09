@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PID="
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":7864" ^| findstr "LISTENING"') do set "PID=%%a"

if defined PID (
    echo Stopping AI proxy PID %PID% and its chaoxing child process...
    taskkill /PID %PID% /T /F >nul 2>nul
) else (
    echo No run_ai.py process is listening on 7864.
)

echo Done.
pause
