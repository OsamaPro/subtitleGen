# Launches the native Rust GPUI Kit desktop app for SubtitleGen
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "enter-msvc.ps1")
$Root = Split-Path -Parent $PSScriptRoot
Push-Location (Join-Path $Root "desktop-gpui")
try {
    cargo run
} finally {
    Pop-Location
}
