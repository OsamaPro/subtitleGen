@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   SubtitleGen — Building Windows Release Package
echo ==================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\build-windows.ps1" %*
if errorlevel 1 (
  echo.
  echo [ERROR] Build failed. Review the messages above.
  pause
  exit /b 1
)

echo.
echo [OK] Build finished successfully!
echo Executable: "%~dp0dist\SubtitleGen-Windows\SubtitleGen.exe"
pause
exit /b 0
