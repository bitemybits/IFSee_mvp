@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PY=%LOCALAPPDATA%\IFSee\Sync\runtime\python.exe"
if not exist "%PY%" goto missing
"%PY%" -I -B -X utf8 "%~dp0update.py" update
set "RESULT=%errorlevel%"
pause
exit /b %RESULT%
:missing
echo IFSee Sync 0.4.0, 0.4.1, 0.5.0 or 0.6.0 is required. Run this file from your usual Windows account.
pause
exit /b 1
