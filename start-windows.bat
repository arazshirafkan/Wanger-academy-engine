@echo off
rem Double-click to install when needed and open Wanger Academy.
rem "start-windows.bat --check" only installs and reports what works here.
setlocal
set "PYTHONUTF8=1"
cd /d "%~dp0"
if errorlevel 1 goto nofolder
set "FOUND="
for %%P in ("py -3" "python" "python3") do if not defined FOUND (
  %%~P -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "FOUND=%%~P"
)
if not defined FOUND goto nopython
%FOUND% -I start.py %*
set "RESULT=%ERRORLEVEL%"
if "%RESULT%"=="0" exit /b 0
echo.
echo Wanger Academy stopped with an error. The reason is shown above.
goto stop
:nofolder
set "RESULT=1"
echo This folder cannot be opened. Copy the program to a folder on this computer.
goto stop
:nopython
set "RESULT=1"
echo Wanger Academy needs Python 3.11 or newer, and it was not found.
echo Install it from https://www.python.org/downloads/ and tick
echo "Add python.exe to PATH" on the first page. Then start this file again.
:stop
if not defined WANGER_NO_PAUSE pause
exit /b %RESULT%
