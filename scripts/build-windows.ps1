<#
.SYNOPSIS
  End-to-end Windows packaging script: builds the standalone Python sidecar (PyInstaller)
  and generates `.exe` (NSIS) and `.msi` (WiX) installers via Tauri, with optional
  GPU acceleration packages (NVIDIA CUDA / DirectML / CPU).

.PARAMETER Accel
  "cpu" (default), "cuda" (NVIDIA CUDA), or "directml" (AMD/Intel/NVIDIA on Windows DirectML).

.PARAMETER InstallAI
  When set, installs optional AI wheels (faster-whisper + RapidOCR + GPU runtime) into backend\.venv before bundling.
#>
param(
    [ValidateSet("cpu", "cuda", "directml")]
    [string]$Accel = "cpu",
    [switch]$InstallAI
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "enter-msvc.ps1")
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$VenvPy = Join-Path $Backend ".venv\Scripts\python.exe"

function Enable-CudaToolkit {
    if (Get-Command nvcc.exe -ErrorAction SilentlyContinue) { return $true }
    $cudaBase = "C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA"
    if (Test-Path $cudaBase) {
        $latest = Get-ChildItem $cudaBase -Directory | Sort-Object Name -Descending | Select-Object -First 1
        if ($latest -and (Test-Path (Join-Path $latest.FullName "bin\nvcc.exe"))) {
            $env:CUDA_PATH = $latest.FullName
            $env:PATH = "$(Join-Path $latest.FullName 'bin');$env:PATH"
            return $true
        }
    }
    return $false
}

function Enable-VulkanSdk {
    if ($env:VULKAN_SDK -and (Test-Path (Join-Path $env:VULKAN_SDK "Include\vulkan\vulkan.h"))) { return $true }
    if (Test-Path "C:\VulkanSDK") {
        $latest = Get-ChildItem "C:\VulkanSDK" -Directory | Sort-Object Name -Descending | Select-Object -First 1
        if ($latest -and (Test-Path (Join-Path $latest.FullName "Include\vulkan\vulkan.h"))) {
            $env:VULKAN_SDK = $latest.FullName
            $env:PATH = "$(Join-Path $latest.FullName 'Bin');$env:PATH"
            return $true
        }
    }
    return $false
}

if (-not (Test-Path $VenvPy)) {
    Write-Host "==> Creating backend virtual environment ..." -ForegroundColor Cyan
    python -m venv (Join-Path $Backend ".venv")
}

Write-Host "==> Installing core & packaging Python requirements ..." -ForegroundColor Cyan
& $VenvPy -m pip install -q -r (Join-Path $Backend "requirements.txt") -r (Join-Path $Backend "requirements-dev.txt")
if ($LASTEXITCODE -ne 0) { throw "Core requirements installation failed." }

if ($InstallAI) {
    Write-Host "==> Installing AI packages ($Accel) ..." -ForegroundColor Cyan
    & $VenvPy -m pip install -q faster-whisper rapidocr_onnxruntime
    if ($LASTEXITCODE -ne 0) { throw "Failed installing faster-whisper / rapidocr_onnxruntime." }

    if ($Accel -eq "cuda") {
        # Replace CPU onnxruntime with GPU onnxruntime + install pip CUDA runtime DLLs (no CUDA Toolkit needed!)
        $ErrorActionPreference = "Continue"
        & $VenvPy -m pip show onnxruntime 1>$null 2>$null
        $hadCpuOrt = ($LASTEXITCODE -eq 0)
        $ErrorActionPreference = "Stop"
        if ($hadCpuOrt) {
            & $VenvPy -m pip uninstall -y -q onnxruntime
            & $VenvPy -m pip install -q --force-reinstall --no-deps onnxruntime-gpu
        }
        & $VenvPy -m pip install -q onnxruntime-gpu nvidia-cublas-cu12 nvidia-cudnn-cu12 nvidia-cuda-runtime-cu12 nvidia-cublas nvidia-cuda-runtime
        if ($LASTEXITCODE -ne 0) { throw "Failed installing CUDA runtime wheels (onnxruntime-gpu / cublas / cudnn)." }

        if (Enable-CudaToolkit) {
            Write-Host "==> CUDA Toolkit (nvcc) detected — compiling llama-cpp-python with CUDA ..." -ForegroundColor Cyan
            $env:CMAKE_ARGS = "-DGGML_CUDA=on -DCMAKE_CUDA_ARCHITECTURES=native"
            & $VenvPy -m pip install -q llama-cpp-python
            Remove-Item Env:CMAKE_ARGS -ErrorAction SilentlyContinue
            if ($LASTEXITCODE -ne 0) {
                Write-Warning "llama-cpp-python CUDA source build failed; continuing (use Local API server for GPU GGUF)."
            }
        } else {
            Write-Host "==> CUDA Toolkit (nvcc) not installed — checking prebuilt CUDA wheel for llama-cpp-python ..." -ForegroundColor Yellow
            Remove-Item Env:CMAKE_ARGS -ErrorAction SilentlyContinue
            $ErrorActionPreference = "Continue"
            & $VenvPy -m pip install -q --only-binary=llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cu124 llama-cpp-python 2>$null
            $wheelExit = $LASTEXITCODE
            if ($wheelExit -ne 0) {
                Write-Host "==> No prebuilt CUDA wheel for this Python version; trying CPU llama-cpp-python fallback ..." -ForegroundColor Yellow
                & $VenvPy -m pip install -q llama-cpp-python 2>$null
                if ($LASTEXITCODE -ne 0) {
                    Write-Warning "Skipped in-process llama-cpp-python. faster-whisper & RapidOCR ARE enabled with NVIDIA CUDA GPU! For GPU GGUF translation without installing CUDA Toolkit, use Local API mode (Ollama / LM Studio / llama-server)."
                } else {
                    Write-Host "==> Installed CPU llama-cpp-python (for RTX GPU GGUF speed without CUDA Toolkit, use Local API mode: Ollama / LM Studio / llama-server)." -ForegroundColor Yellow
                }
            }
            $ErrorActionPreference = "Stop"
        }
    } elseif ($Accel -eq "directml") {
        $ErrorActionPreference = "Continue"
        & $VenvPy -m pip show onnxruntime 1>$null 2>$null
        $hadCpuOrt = ($LASTEXITCODE -eq 0)
        $ErrorActionPreference = "Stop"
        if ($hadCpuOrt) {
            & $VenvPy -m pip uninstall -y -q onnxruntime
            & $VenvPy -m pip install -q --force-reinstall --no-deps onnxruntime-directml
        }
        & $VenvPy -m pip install -q onnxruntime-directml
        if ($LASTEXITCODE -ne 0) { throw "Failed installing onnxruntime-directml." }

        $ErrorActionPreference = "Continue"
        if (Enable-VulkanSdk) {
            $env:CMAKE_ARGS = "-DGGML_VULKAN=on"
            & $VenvPy -m pip install -q llama-cpp-python
            Remove-Item Env:CMAKE_ARGS -ErrorAction SilentlyContinue
        } else {
            Remove-Item Env:CMAKE_ARGS -ErrorAction SilentlyContinue
            & $VenvPy -m pip install -q llama-cpp-python 2>$null
            if ($LASTEXITCODE -ne 0) {
                Write-Warning "Skipped in-process llama-cpp-python (Vulkan SDK not installed). Use Local API mode for GPU GGUF models."
            }
        }
        $ErrorActionPreference = "Stop"
    } else {
        $ErrorActionPreference = "Continue"
        Remove-Item Env:CMAKE_ARGS -ErrorAction SilentlyContinue
        & $VenvPy -m pip install -q llama-cpp-python 2>$null
        $ErrorActionPreference = "Stop"
    }
}

& (Join-Path $PSScriptRoot "build-sidecar.ps1")

Write-Host "==> Building Tauri Windows release executable ..." -ForegroundColor Cyan
Push-Location $Frontend
try {
    if (-not (Test-Path "node_modules")) { npm install --no-fund --no-audit }
    npx tauri build --no-bundle
    if ($LASTEXITCODE -ne 0) { throw "tauri build --no-bundle failed ($LASTEXITCODE)" }
} finally {
    Pop-Location
}

# Assemble a complete, ready-to-run portable folder (always works, even for >2GB CUDA bundles).
$PortableDir = Join-Path $Root "dist\SubtitleGen-Windows"
$ReleaseDir = Join-Path $Frontend "src-tauri\target\release"
$EngineSrc = Join-Path $Frontend "src-tauri\engine-dist"
New-Item -ItemType Directory -Force -Path $PortableDir | Out-Null
Copy-Item -Force (Join-Path $ReleaseDir "subtitlegen.exe") (Join-Path $PortableDir "SubtitleGen.exe")
Write-Host "==> Copying engine-dist into $PortableDir\engine-dist ..." -ForegroundColor Cyan
& robocopy $EngineSrc (Join-Path $PortableDir "engine-dist") /MIR /NFL /NDL /NJH /NJS /NC /NS | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed copying engine-dist ($LASTEXITCODE)" }
$global:LASTEXITCODE = 0

# NSIS (.exe) and WiX (.msi) both have a hard 2 GB archive limit on Windows.
$EngineBytes = (Get-ChildItem $EngineSrc -Recurse -File | Measure-Object -Property Length -Sum).Sum
$EngineMB = [math]::Round($EngineBytes / 1MB, 1)
if ($EngineMB -lt 1800) {
    Write-Host "==> engine-dist is $EngineMB MB (< 1800 MB) - building NSIS (.exe) and MSI installers ..." -ForegroundColor Cyan
    Push-Location $Frontend
    try {
        npx tauri build --config src-tauri/tauri.bundle.conf.json
        if ($LASTEXITCODE -ne 0) { throw "tauri installer bundle failed ($LASTEXITCODE)" }
    } finally {
        Pop-Location
    }
    Write-Host "==> Installers ready in frontend\src-tauri\target\release\bundle\" -ForegroundColor Green
} else {
    # Remove any stale small installers so they are never mistaken for the current GPU build.
    $BundleDir = Join-Path $ReleaseDir "bundle"
    if (Test-Path $BundleDir) { Remove-Item -Recurse -Force $BundleDir }
    Write-Host "==> engine-dist is $EngineMB MB (exceeds NSIS/MSI 2 GB limit); skipped .exe/.msi installer." -ForegroundColor Yellow
}

Write-Host "==> Build complete! Run the app directly from:" -ForegroundColor Green
Write-Host "    $PortableDir\SubtitleGen.exe" -ForegroundColor Green
