@echo off
rem Double-click to install (first run) and open Wanger Academy.
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
if not exist ".venv\Scripts\python.exe" (
  echo Preparing Wanger Academy. This happens once and needs the internet...
  %PY% -m venv .venv || goto failed
)
if not exist ".venv\wanger-ready" (
  ".venv\Scripts\python.exe" -m pip install --quiet -e ".[web,security]" || goto failed
  echo ready> ".venv\wanger-ready"
)
echo Wanger Academy opens in your browser. Keep this window open while you work.
".venv\Scripts\wanger-academy.exe" web --open-browser
if errorlevel 1 goto failed
exit /b 0
:failed
echo.
echo Wanger Academy could not start. Install Python 3.11 or newer from python.org,
echo tick "Add Python to PATH", and try again. Details are shown above.
pause
exit /b 1
