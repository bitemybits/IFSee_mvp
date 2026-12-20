@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PY=%LOCALAPPDATA%\IFSee\Sync\runtime\python.exe"
if not exist "%PY%" goto missing
"%PY%" -I -B -X utf8 "%~dp0update.py" rollback
set "RESULT=%errorlevel%"
pause
exit /b %RESULT%
:missing
echo The existing IFSee Sync runtime is required. Run this file from your usual Windows account.
pause
exit /b 1
