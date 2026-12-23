# Builds the standalone Python engine (`onedir` layout) via PyInstaller directly into
# `frontend/src-tauri/engine-dist/`, ready for Tauri `bundle.resources`.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$TauriDir = Join-Path $Root "frontend\src-tauri"
$EngineOut = Join-Path $TauriDir "engine-dist"

# Ensure no old engine process is locking files before rebuilding
Get-Process "subtitlegen-engine*" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 300

$Py = Join-Path $Backend ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { $Py = "python" }

Write-Host "==> Building standalone Python engine (onedir) ..." -ForegroundColor Cyan
Push-Location $Backend
try {
    & $Py -m PyInstaller --noconfirm --clean --distpath $TauriDir subtitlegen-engine.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}

$Exe = Join-Path $EngineOut "subtitlegen-engine.exe"
if (-not (Test-Path $Exe)) { throw "Expected sidecar executable not found at $Exe" }
Write-Host "==> Engine ready: $Exe" -ForegroundColor Green
