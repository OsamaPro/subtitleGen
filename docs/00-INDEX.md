# SubtitleGen — فهرس التوثيق ومتتبع الإنجاز

> **اقرأ هذا الملف أولاً.** هو المرجع الوحيد لحالة المشروع؛ لا حاجة لإعادة مسح المجلدات والملفات.
> كل خطوة لها ملف توثيق خاص بها أدناه يصف ما بُني، أين يوجد، وكيف يُختبر.

## حالة المراحل

| # | المرحلة | الحالة | ملف التوثيق |
|---|---------|--------|-------------|
| 01 | البنية المعمارية وهيكل المشروع | ✅ مكتمل | [01-architecture.md](01-architecture.md) |
| 02 | محرك المعالجة (Python / FastAPI) | ✅ مكتمل ومُختبَر | [02-backend-engine.md](02-backend-engine.md) |
| 03 | الواجهة وغلاف سطح المكتب (Tauri + React + TS + Tailwind) | ✅ مكتمل ومبني | [03-frontend.md](03-frontend.md) |
| 04 | بوابة الاختبار التجريبي (فيديو واحد أولاً) | ✅ مكتمل ومُختبَر | [04-test-run-gate.md](04-test-run-gate.md) |
| 05 | التغليف والتوزيع (PyInstaller + Tauri Windows/macOS) | ✅ مكتمل (Sidecar مبني ومُختبَر) | [05-packaging.md](05-packaging.md) |
| 06 | التثبيت والتحقق ومصفوفة المطابقة | ✅ مكتمل (9/9 pytest + Vite build + Sidecar smoke test) | [06-verification.md](06-verification.md) |

## خريطة الملفات السريعة

```
subtitleGen/
├── README.md                ← نظرة عامة وأوامر التشغيل السريع
├── docs/                    ← التوثيق المرحلي المعتمد (00 إلى 06)
├── backend/                 ← محرك Python (FastAPI sidecar)
│   ├── run.py               ← نقطة التشغيل (uvicorn) — منفذ 8765 + مراقبة الأب (--parent-pid)
│   ├── engine/              ← الوحدات (netguard, consent, scanner, ffmpeg, ocr, asr, translator, srt, pipeline, audit, settings, models, paths, api)
│   ├── tests/test_engine.py ← 8 اختبارات شاملة (pytest)
│   ├── requirements.txt     ← الأساسيات (مثبتة في backend/.venv)
│   ├── requirements-ai.txt  ← حزم OCR / Whisper / LLM الاختيارية
│   ├── requirements-dev.txt ← pytest + pyinstaller (مثبتة في backend/.venv)
│   └── subtitlegen-engine.spec ← إعداد PyInstaller للملف التنفيذي المستقل
├── frontend/                ← تطبيق Tauri v2 (React 18 + TypeScript + Tailwind CSS v4)
│   ├── src/                 ← api.ts, hooks.ts, App.tsx, components/(Dashboard, SettingsPage, PreviewModal, ConsentModal, AuditLog, ui)
│   └── src-tauri/           ← Rust shell (lib.rs, main.rs), tauri.conf.json, tauri.bundle.conf.json, icons/, engine-dist/
└── scripts/                 ← enter-msvc.ps1, make_icon.py, build-sidecar.(ps1|sh), build-windows.ps1, build-macos.sh, dev.(ps1|sh), dev-web.(ps1|sh)
```

## سجل التغييرات
- 2026-12-06: إنجاز المراحل 01–06 بالكامل، تثبيت التبعيات، بناء الـ Sidecar المستقل عبر PyInstaller، التحقق من الاختبارات (`8 passed`)، وتوثيق كل مرحلة في `docs/`.
- 2026-12-06: تحديث [scripts/build-windows.ps1](../scripts/build-windows.ps1) و[paths.py](../backend/engine/paths.py) و[subtitlegen-engine.spec](../backend/subtitlegen-engine.spec) لدعم تسريع NVIDIA CUDA بدون اشتراط تثبيت `CUDA Toolkit (nvcc)` عبر تضمين عجلات `nvidia-cublas-cu12` و`nvidia-cudnn-cu12` والتعامل الذكي مع `llama-cpp-python`.
- 2026-12-06: إضافة ميزة تحديد مجلد نموذج اكتشاف الصوت يدوياً مع التحقق الفوري واختبار التحميل الفعلي في [asr.py](../backend/engine/asr.py) و[api.py](../backend/engine/api.py) و[SettingsPage.tsx](../frontend/src/components/SettingsPage.tsx) واجتياز 9/9 اختبارات.
- 2026-12-07: تصحيح صيغة `bundle.resources` في [tauri.bundle.conf.json](../frontend/src-tauri/tauri.bundle.conf.json) إلى `["engine-dist/**/*"]` للحفاظ على شجرة `_internal/` عند النسخ، وتشغيل التطبيق المكتبي النهائي مع المحرك المدمج بنجاح.
- 2026-12-07: إصلاح خطأ `KeyError: 'model_path'` في [ocr.py](../backend/engine/ocr.py) (`RapidOCR` مع CUDA)، وإضافة فحص سلامة ملف `GGUF` (`POST /api/models/validate-gguf`) وفحص اتصال خادم الـ `API` (`POST /api/models/test-api`) وأزرار التحقق في [SettingsPage.tsx](../frontend/src/components/SettingsPage.tsx) (10/10 اختبارات ناجحة).
- 2026-12-07: إصلاح خطأ `PyAV 19 metadata_errors` في [asr.py](../backend/engine/asr.py) بقراءة `WAV 16kHz` عبر `wave`+`numpy`، وإضافة اكتشاف الترجمة المدمجة/الخارجية في وضع `OCR` ([subtitles.py](../backend/engine/subtitles.py)، [pipeline.py](../backend/engine/pipeline.py)، [SubtitleChoiceModal.tsx](../frontend/src/components/SubtitleChoiceModal.tsx)) مع الخيارات الثلاثة والتطبيق على كل الفيديوهات القادمة (11/11 اختبار).
- 2026-12-08: إضافة خاصية الفحص المسبق للترجمات (مدمجة/خارجية وصيغها ولغتها تلقائياً من الاسم/البيانات أو من محتوى الملف) لجميع فيديوهات المجلد المختار قبل البدء عبر `GET /api/scan?check_subs=true` وعرضها في [Dashboard.tsx](../frontend/src/components/Dashboard.tsx) و[SubtitleChoiceModal.tsx](../frontend/src/components/SubtitleChoiceModal.tsx).
- 2026-12-08: تحديث نافذة إنجاز الفيديو التجريبي في [PreviewModal.tsx](../frontend/src/components/PreviewModal.tsx) لتضم الخيارات الثلاثة: حفظ ومتابعة البقية، حفظ فقط بدون متابعة، وإلغاء بدون حفظ وبدون استكمال.
- 2026-12-08: دمج قائمة الانتظار والمكتملة في جدول حي موحّد في [Dashboard.tsx](../frontend/src/components/Dashboard.tsx) بالأعمدة (`اسم الفيديو | الصيغة | الحجم | طول الفيديو | الحالة | مسار SRT`) مع إحصائية المقاطع والوقت، ونسخ المسار بالنقر، وزر فتح مجلد الحفظ.
- 2026-12-08: إضافة طابور المجلدات المتعددة، وقاعدة البيانات المصغّرة داخل كل مجلد (`.subtitlegen.db.json`) مع استرجاع ملفات الـ SRT المحذوفة ([folderdb.py](../backend/engine/folderdb.py))، وخيار الحالة الرابع **فشل** مع سبب الخطأ، وبطاقات ملخص إنجاز كل مجلد، وخيار الإطفاء الإجباري عند الانتهاء الكامل (12/12 اختبار).
- 2026-12-08: إضافة نافذة خيارات إيقاف المهمة (إيقاف مؤقت مع استئناف، إيقاف بعد الفيديو الحالي، إيقاف فوري إجباري) في [pipeline.py](../backend/engine/pipeline.py)، [api.py](../backend/engine/api.py)، و[Dashboard.tsx](../frontend/src/components/Dashboard.tsx).
- 2026-12-08: إضافة نقاط الحفظ المرحلية (Checkpoints) لكل فيديو داخل `.subtitlegen.db.json` للاستئناف من نفس السطر دون إعادة العمل، وزر **🔍 استعادة الحالة** (إحصائيات + تقدم + إعدادات سابقة)، وزر **⏸️ إيقاف مؤقت / ▶ استئناف** المباشر بجانب زر الإيقاف.
- 2026-12-08: إدارة `llama-server` (Qwen4 · Engram `--ple` · MTP · `--mmproj`) في [llama_server.py](../backend/engine/llama_server.py) و[LlamaServerCard.tsx](../frontend/src/components/LlamaServerCard.tsx) مع GPU Auto-Tune؛ توجيه الترجمة بالفصحى مع دقة المذكر/المؤنث؛ إصلاح تشغيل النسخة المبنية (نسخة محمولة في `dist/SubtitleGen-Windows` لتجاوز حد 2GB لـ NSIS).
- 2026-12-17: إعادة تصميم الواجهة بتبويبات جانبية في [App.tsx](../frontend/src/App.tsx): إعداد المسارات (Dashboard) · الترجمة (`SettingsPage view="translation"`) · تهيئة النموذج (`view="model"`) · السجل · عن البرنامج.
- 2026-12-17: فحص الـ API يعرض **النموذج المحمّل في الذاكرة فقط** (llama-server router / LM Studio `/api/v0/models` / Ollama `/api/ps`) في [models.py](../backend/engine/models.py).
- 2026-12-17: محرر الترجمة [SubtitleEditorModal.tsx](../frontend/src/components/SubtitleEditorModal.tsx) (زر «عرض وتعديل» في جدول الفيديوهات): تعديل يدوي، كشف الأسطر غير المترجمة، ترجمة سطر واحد أو كل الناقص عبر `GET/PUT /api/srt` و`POST /api/srt/translate-line`.
- 2026-12-17: كل ملف يُترجم في **مهمة مستقلة جديدة** (`translator.begin_task` يصفّر ذاكرة/KV النموذج ويسجّل `translation_task_started` بمعرّف المهمة).
