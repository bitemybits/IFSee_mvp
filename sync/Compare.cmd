@echo off
setlocal
set "PY=%LOCALAPPDATA%\IFSee\Sync\runtime\python.exe"
if not exist "%PY%" (
    echo IFSee Sync for Windows is required. No changes were made.
    pause
    exit /b 1
)
set "OPTIONS="
set "RESULT=results.json"
if /i "%~1"=="--latest" (
    set "OPTIONS=--latest"
    set "RESULT=results-latest.json"
)
"%PY%" -I -B -X utf8 "%~dp0compare_cuda.py" %OPTIONS% --report "%~dp0%RESULT%"
set "STATUS=%ERRORLEVEL%"
pause
exit /b %STATUS%
