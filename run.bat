@echo off
setlocal EnableDelayedExpansion
title CDSCO Regulatory Intelligence Engine — Local Server

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found. Running setup.bat first...
    call setup.bat
    if !errorlevel! neq 0 exit /b 1
)

set "PYTHONPATH=%~dp0"
echo ================================================================
echo   CDSCO Regulatory Intelligence Engine
echo   Dashboard URL : http://localhost:8000
echo   Background sync and CDSCO update check start automatically.
echo   Press Ctrl+C in this window to stop the local server.
echo ================================================================
echo.

REM Open the local dashboard in default browser after a brief delay so server binds first
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://localhost:8000"

".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
exit /b %errorlevel%
