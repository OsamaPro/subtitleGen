# 06 — التثبيت والتحقق ومصفوفة المطابقة (Verification & Checklist)

## حالة المرحلة: ✅ مكتمل

## 1. نتائج الاختبارات المنفذة فعلياً

| الاختبار / التحقق | الأمر | النتيجة |
|-------------------|-------|---------|
| اختبارات الوحدة والتكامل للمحرك (`pytest`) | `.\backend\.venv\Scripts\python.exe -m pytest backend\tests\test_engine.py -v` | **9/9 ناجحة** — تشمل تنسيق SRT باللغة العربية UTF-8، ماسح المجلدات وتسمية الملفات، حارس الشبكة `netguard`، رفض عناوين API غير المحلية، بوابة "فيديو واحد أولاً"، مقارنة الإطارات في `OCR`، مسارات FastAPI وبوابة الموافقة `consent` وسجل `audit`، **وتحديد مجلد نموذج الصوت يدوياً والتحقق منه (`/api/asr/validate`)** |
| فحص الأنواع وبناء الواجهة الأمامية | `cd frontend; npm run build` (`tsc --noEmit && vite build`) | **ناجح (450ms)** بدون أي أخطاء TypeScript أو Tailwind v4 |
| توليد أيقونات المنصات (`.ico` / `.icns` / `.png`) | `python scripts/make_icon.py` ثم `npx tauri icon app-icon.png` | **ناجح** في `frontend/src-tauri/icons/` |
| تجميع المحرك المستقل عبر PyInstaller (مع CUDA) | `powershell -File scripts\build-sidecar.ps1` | **ناجح (28 ثانية)** بنمط `onedir` في `frontend/src-tauri/engine-dist/subtitlegen-engine.exe` مع تضمين `faster-whisper` و`rapidocr` و`onnxruntime-gpu` ومكتبات `cuBLAS` (12 & 13) و`cuDNN` |
| اختبار إقلاع الملف التنفيذي المستقل وقدرات الكرت (Smoke Test) | تشغيل `engine-dist\subtitlegen-engine.exe --port 8798` وطلب `GET /api/capabilities` | **ناجح (خلال ثانيتين)** — تعرّف على كرت **RTX 5090** وأعاد `"cuda": true`, `"ocr_engines": ["rapidocr"]`, `"asr_backends": ["faster_whisper"]`, `"CUDAExecutionProvider"` بدون الحاجة إلى تثبيت CUDA Toolkit |
| جلب حزم Rust وتهيئة MSVC | `cargo fetch --manifest-path frontend/src-tauri/Cargo.toml` + `scripts/enter-msvc.ps1` | **تم تحميل وتثبيت قفل جميع التبعيات (430 حزمة)** في `Cargo.lock` |

> [!NOTE]
> **ملاحظة خاصة ببرنامج الحماية على Windows أثناء ترجمة Rust (`cargo`):**
> عند تشغيل `cargo build` لأول مرة، قد يعترض الفحص الفوري لـ Windows Defender ملف البناء المؤقت لبعض الحزم القياسية مثل `icu_properties_data` (`build_script_build.exe` — خطأ `Access is denied / os error 5`). في حال حدوث ذلك على جهازك عند تشغيل `scripts\dev.ps1` أو `scripts\build-windows.ps1`، يكفي إضافة مجلد `frontend\src-tauri\target` إلى استثناءات الفحص الفوري للمطورين في Windows Security، أو استخدام `.\scripts\dev-web.ps1` للتشغيل الفوري بدون انتظار ترجمة Rust.

---

## 2. مصفوفة التحقق من جميع الشروط (Checklist)

| الشرط المطلوب | التنفيذ الفعلي والملفات المسؤولة | الحالة |
|---------------|----------------------------------|--------|
| **العمل على Windows و macOS** | Tauri v2 + Python FastAPI Sidecar + سكربتات بناء `.exe`/`.msi` ([build-windows.ps1](../scripts/build-windows.ps1)) و`.dmg` ([build-macos.sh](../scripts/build-macos.sh)) مع دعم CUDA وDirectML وApple Metal | ✅ |
| **خيار OCR للترجمة المطبوعة** | قص منطقة الترجمة السفلية `ROI` + مقارنة الإطارات المصغرة `Frame Diffing` بمعدل 2-4 إطار/ثانية + دعم `PaddleOCR` / `EasyOCR` / `RapidOCR` ([ocr.py](../backend/engine/ocr.py)) | ✅ |
| **خيار التفريغ الصوتي ASR** | فصل الصوت `WAV 16kHz` عبر FFmpeg ([ffmpeg.py](../backend/engine/ffmpeg.py)) + `Faster-Whisper` و `whisper.cpp` ([asr.py](../backend/engine/asr.py)) | ✅ |
| **التسمية ومكان الحفظ** | `Path(video_path).with_suffix(".srt")` بترميز `UTF-8` ذرياً في نفس مجلد الفيديو وبنفس اسمه تماماً ([scanner.py](../backend/engine/scanner.py), [srt.py](../backend/engine/srt.py)) | ✅ |
| **اختبار فيديو 1 أولاً ثم الاستئناف** | حالة توقف إلزامية `awaiting_approval` بعد الفيديو الأول + نافذة معاينة مقارنة مع زري **اعتماد واستكمال البقية** أو **إيقاف وتعديل الإعدادات** ([pipeline.py](../backend/engine/pipeline.py), [PreviewModal.tsx](../frontend/src/components/PreviewModal.tsx)) | ✅ |
| **النماذج المحلية (GGUF / hf-cache)** | دعم Local OpenAI-compatible API + `llama-cpp-python` لملفات `GGUF` + `Transformers` من `hf-cache` أوفلاين ([translator.py](../backend/engine/translator.py), [models.py](../backend/engine/models.py)) | ✅ |
| **عدم التنزيل بدون إذن صريح** | حظر برمجي على مستوى `socket` (`netguard.py`) + نافذة موافقة تعرض الاسم والحجم والمسار والمضيفين قبل أي تنزيل ([consent.py](../backend/engine/consent.py), [ConsentModal.tsx](../frontend/src/components/ConsentModal.tsx)) | ✅ |
| **لوحة متابعة وسجل مستخدم** | بطاقات إحصائية + جداول الانتظار وقيد المعالجة (مع التقدم والوقت المتبقي) والمكتملة + سجل `audit.jsonl` باسم مستخدم النظام والطابع الزمني والنموذج ([Dashboard.tsx](../frontend/src/components/Dashboard.tsx), [AuditLog.tsx](../frontend/src/components/AuditLog.tsx)) | ✅ |
