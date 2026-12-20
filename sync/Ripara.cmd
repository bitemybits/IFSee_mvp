@echo off
setlocal EnableExtensions DisableDelayedExpansion
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0Ripara.ps1"
if errorlevel 1 (
  echo.
  echo Riparazione interrotta. Controlla il messaggio sopra.
  pause
  exit /b 1
)
call "%LOCALAPPDATA%\IFSee\Sync\start.cmd"
exit /b %errorlevel%
