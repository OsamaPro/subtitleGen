@echo off
cd /d "%~dp0"
if not exist "dist\YaqeenCopy.exe" (
  echo Run BUILD.cmd first.
  pause
  exit /b 1
)
start "" "%~dp0dist\YaqeenCopy.exe"
