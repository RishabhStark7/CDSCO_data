@echo off
setlocal EnableDelayedExpansion
title CDSCO Regulatory Intelligence Engine — Setup

echo ================================================================
echo   CDSCO Regulatory Intelligence Engine — Windows Setup
echo ================================================================
echo.

cd /d "%~dp0"

REM 1. Locate Python 3.11+ (prefers 3.12/3.13 for fastest prebuilt wheels, falls back to python on PATH)
set "PY_CMD="
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY_CMD=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY_CMD if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PY_CMD=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY_CMD (
    where python >nul 2>&1
    if !errorlevel! equ 0 set "PY_CMD=python"
)

if not defined PY_CMD (
    echo [ERROR] Python 3.11+ was not found on this machine.
    echo Please install Python from https://www.python.org/downloads/ ^(no admin privileges needed^).
    pause
    exit /b 1
)

echo [1/5] Using Python: %PY_CMD%
"%PY_CMD%" --version

REM 2. Create local virtual environment
if not exist ".venv\Scripts\python.exe" (
    echo [2/5] Creating virtual environment in .venv ...
    "%PY_CMD%" -m venv .venv
    if !errorlevel! neq 0 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
) else (
    echo [2/5] Virtual environment .venv already exists.
)

REM 3. Install dependencies (uses Windows truststore for corporate/local SSL compatibility)
echo [3/5] Installing Python dependencies...
".venv\Scripts\python.exe" -m pip install --use-feature=truststore -r requirements.txt
if !errorlevel! neq 0 (
    echo [WARN] Retrying pip install with default SSL settings...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if !errorlevel! neq 0 (
        echo [ERROR] Failed to install dependencies from requirements.txt.
        pause
        exit /b 1
    )
)

REM 4. Initialize SQLite database, user-writable %LOCALAPPDATA% directories, and validate tools
echo [4/5] Initializing SQLite database and application directories...
set "PYTHONPATH=%~dp0"
".venv\Scripts\python.exe" -m backend.cli init
if !errorlevel! neq 0 (
    echo [ERROR] Database initialization failed.
    pause
    exit /b 1
)

echo.
echo [5/5] Setup complete!
echo Run run.bat to start the dashboard at http://localhost:8000
echo ================================================================
pause
exit /b 0
