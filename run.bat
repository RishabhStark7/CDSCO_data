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

REM Auto-start local portable Ollama daemon in background if installed and not already running
if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
    powershell -NoProfile -WindowStyle Hidden -Command "try { Invoke-WebRequest -Uri 'http://127.0.0.1:11434/api/tags' -UseBasicParsing -TimeoutSec 1 | Out-Null } catch { Start-Process -FilePath \"$env:LOCALAPPDATA\Programs\Ollama\ollama.exe\" -ArgumentList 'serve' -WindowStyle Hidden }"
)

REM Wait until FastAPI health endpoint responds before opening the browser
start "" powershell -NoProfile -WindowStyle Hidden -Command "for ($i=0; $i -lt 30; $i++) { try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health' -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { Start-Process 'http://localhost:8000'; break } } catch {}; Start-Sleep -Milliseconds 500 }"

".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
exit /b %errorlevel%
