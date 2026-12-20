@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "ROOT=%LOCALAPPDATA%\IFSee\Sync"
if not exist "%ROOT%\runtime\python.exe" goto :missing
if not exist "%ROOT%\app\ifsee\__main__.py" goto :missing
pushd "%ROOT%\app" || exit /b 1
set "MODE="
if /I "%~1"=="--demo" set "MODE=--demo"
if /I "%~1"=="--bridge" set "MODE=--bridge"
if not "%MODE%"=="--bridge" echo IFSee Sync - Ctrl+C per chiudere il server locale.
"%ROOT%\runtime\python.exe" -X utf8 -B -m ifsee %MODE%
set "RESULT=%errorlevel%"
popd
if not "%RESULT%"=="0" if not "%MODE%"=="--bridge" pause
exit /b %RESULT%

:missing
echo Esegui Install.cmd dalla cartella estratta di IFSee.
if /I not "%~1"=="--bridge" pause
exit /b 1
