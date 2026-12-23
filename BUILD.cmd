@echo off
setlocal
cd /d "%~dp0"
where cargo >nul 2>&1
if errorlevel 1 (
  echo Rust is not installed or cargo is not on PATH.
  echo Install Rust from https://rustup.rs/ and Visual Studio Build Tools with Desktop development with C++.
  pause
  exit /b 1
)
echo [1/3] Checking Rust toolchain...
rustc --version
cargo --version
echo [2/3] Running automated tests...
cargo test --release
if errorlevel 1 goto failed
echo [3/3] Building Windows application...
cargo build --release
if errorlevel 1 goto failed
if not exist dist mkdir dist
copy /y "target\release\yaqeen-copy.exe" "dist\YaqeenCopy.exe" >nul
if errorlevel 1 goto failed
echo Built: %~dp0dist\YaqeenCopy.exe
pause
exit /b 0
:failed
echo Build or tests failed. Review the errors above. No executable is claimed.
pause
exit /b 1
