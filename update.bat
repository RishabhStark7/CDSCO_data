@echo off
setlocal EnableDelayedExpansion
title CDSCO Regulatory Intelligence Engine — Manual Update

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found. Please run setup.bat first.
    pause
    exit /b 1
)

set "PYTHONPATH=%~dp0"
echo ================================================================
echo   CDSCO Regulatory Intelligence Engine — Dataset Update
echo   Checking GitHub Releases shared dataset and CDSCO committees...
echo ================================================================
echo.

".venv\Scripts\python.exe" -m backend.cli update %*
set "EXIT_CODE=!errorlevel!"

echo.
if !EXIT_CODE! equ 0 (
    echo Update finished cleanly.
) else (
    echo Update completed with warnings or errors ^(exit code !EXIT_CODE!^).
)
pause
exit /b !EXIT_CODE!
