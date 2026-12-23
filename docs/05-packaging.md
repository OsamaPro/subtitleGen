# 05 — التغليف والتوزيع لنظامي Windows و macOS

## حالة المرحلة: ✅ مكتمل

## ملفات التغليف والبناء

| الملف | الوظيفة |
|------|---------|
| [backend/subtitlegen-engine.spec](../backend/subtitlegen-engine.spec) | ملف تعريف **PyInstaller** بنمط `onedir` (`COLLECT`) يجمع المحرك `run.py` و `engine/*` ومكتبات الذكاء الاصطناعي ومكتبات NVIDIA CUDA (`cuBLAS`/`cuDNN`) في مجلد `engine-dist/` لإقلاع فوري بدون فك ضغط متكرر في `%TEMP%` أو حدود حجم ملف `.exe` الفردي |
| [scripts/build-sidecar.ps1](../scripts/build-sidecar.ps1) | يغلق أي نسخة محرك سابقة ويبني المحرك عبر PyInstaller في `frontend/src-tauri/engine-dist/` |
| [scripts/build-sidecar.sh](../scripts/build-sidecar.sh) | مقابل ماك/لينكس، مع توقيع المكتبات والملف التنفيذي `codesign --force -s -` على macOS |
| [scripts/build-windows.ps1](../scripts/build-windows.ps1) | سكربت بناء شامل لنظام Windows ينتج مثبتي **`.exe` (NSIS)** و **`.msi` (WiX)** مع خيارات تسريع `-Accel cpu|cuda|directml` |
| [scripts/build-macos.sh](../scripts/build-macos.sh) | سكربت بناء شامل لنظام macOS ينتج حزمة **`.app`** وصورة التثبيت **`.dmg`** مع تفعيل تسريع **Metal** لمعالجات Apple Silicon (M1/M2/M3/M4) |
| [frontend/src-tauri/tauri.bundle.conf.json](../frontend/src-tauri/tauri.bundle.conf.json) | تكوين إضافي يُمرَّر إلى `tauri build` لتضمين `engine-dist/**/*` ضمن `bundle.resources` |

## أوامر البناء النهائية

### 1. نظام Windows (`.exe` و `.msi`)
```powershell
# بناء قياسي (CPU أو خادم نماذج محلي خارجي):
.\scripts\build-windows.ps1

# بناء مع تضمين حزم الذكاء الاصطناعي وتسريع NVIDIA CUDA:
.\scripts\build-windows.ps1 -InstallAI -Accel cuda

# بناء مع تسريع DirectML (كروت AMD / Intel / NVIDIA على ويندوز):
.\scripts\build-windows.ps1 -InstallAI -Accel directml
```
المخرجات:
- `frontend/src-tauri/target/release/bundle/nsis/SubtitleGen_0.1.0_x64-setup.exe`
- `frontend/src-tauri/target/release/bundle/msi/SubtitleGen_0.1.0_x64_en-US.msi`

### 2. نظام macOS (`.dmg` و `.app` مع Apple Silicon Metal)
```bash
chmod +x scripts/*.sh

# بناء قياسي على Apple Silicon (M1/M2/M3/M4):
./scripts/build-macos.sh

# بناء مع تجميع whisper.cpp و llama-cpp-python بتسريع Metal:
./scripts/build-macos.sh --install-ai --target aarch64-apple-darwin
```
المخرجات:
- `frontend/src-tauri/target/aarch64-apple-darwin/release/bundle/dmg/SubtitleGen_0.1.0_aarch64.dmg`

## دعم تسريع كروت الشاشة (Hardware Acceleration)
- **NVIDIA CUDA (Windows):**
  - يعمل تسريع `faster-whisper` (`ctranslate2` float16) و`RapidOCR` (`onnxruntime-gpu`) مباشرة على كروت NVIDIA (مثل RTX 40/50) **بدون الحاجة لتثبيت CUDA Toolkit**، عبر عجلات `nvidia-cublas-cu12` و`nvidia-cudnn-cu12` التي يسجّلها المحرك تلقائياً عبر `register_nvidia_dlls()` في [paths.py](../backend/engine/paths.py).
  - بالنسبة لـ `llama-cpp-python` المدمجة داخل العملية: يتحقق [build-windows.ps1](../scripts/build-windows.ps1) تلقائياً من وجود مترجم `nvcc.exe` (CUDA Toolkit)؛ فإن لم يكن مثبتاً يحاول جلب عجلة CUDA جاهزة، وإلا يستمر البناء تلقائياً دون توقف مع تفعيل CUDA للصوت والـ OCR، بينما تعمل نماذج `GGUF` بكامل سرعة كرت الشاشة عبر خادم محلي متوافق (`Ollama` / `LM Studio` / `llama-server`).
- **DirectML (Windows):** مدعوم عبر `onnxruntime-directml` (`DmlExecutionProvider` يُفعّل تلقائياً في `engine/ocr.py`) و Vulkan للنماذج المحلية عند توفر `VULKAN_SDK`.
- **Apple Metal (macOS M1–M4):** مدعوم عبر `pywhispercpp` و `llama-cpp-python` (`GGML_METAL=1`) ويعرضه المحرك في `/api/capabilities` تحت حقل `accelerators.metal`.
