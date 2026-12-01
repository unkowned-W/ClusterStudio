@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0packaging\start-studio.ps1"
if errorlevel 1 (
  echo.
  echo Cluster Studio failed to start. See the message above.
  pause
)
