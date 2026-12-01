@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Start Studio.ps1" -Team %*
set "STUDIO_EXIT=%ERRORLEVEL%"
pause
exit /b %STUDIO_EXIT%
