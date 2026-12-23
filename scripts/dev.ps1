# Launches SubtitleGen in development mode (Tauri desktop window + auto-spawned Python engine).
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "enter-msvc.ps1")
$Root = Split-Path -Parent $PSScriptRoot
Push-Location (Join-Path $Root "frontend")
try {
    npx tauri dev
} finally {
    Pop-Location
}
