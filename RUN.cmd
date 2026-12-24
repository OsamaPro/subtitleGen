@echo off
setlocal
cd /d "%~dp0"

if exist "%~dp0dist\SubtitleGen-Windows\SubtitleGen.exe" (
  start "" /D "%~dp0dist\SubtitleGen-Windows" "%~dp0dist\SubtitleGen-Windows\SubtitleGen.exe"
  exit /b 0
)

echo [INFO] Built release not found at "dist\SubtitleGen-Windows\SubtitleGen.exe".
echo [INFO] Launching SubtitleGen in development mode (scripts\dev.ps1)...
echo        (Run BUILD.cmd anytime to build the standalone release.)
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\dev.ps1"
if errorlevel 1 (
  pause
  exit /b 1
)
exit /b 0
