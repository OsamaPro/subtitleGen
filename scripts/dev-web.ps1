# Instant dev mode (starts the Python local engine + Vite UI at http://localhost:1420 without Rust compile wait).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Py = Join-Path $Backend ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { $Py = "python" }

$engine = Start-Process -FilePath $Py -ArgumentList "run.py","--port","8765","--parent-pid","$PID" -WorkingDirectory $Backend -PassThru -WindowStyle Hidden
Write-Host "==> SubtitleGen Engine started (PID $($engine.Id)) on http://127.0.0.1:8765" -ForegroundColor Cyan
Push-Location $Frontend
try {
    npm run dev
} finally {
    Pop-Location
    Stop-Process -Id $engine.Id -Force -ErrorAction SilentlyContinue
}
