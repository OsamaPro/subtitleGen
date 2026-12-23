# 02 — محرك المعالجة الخلفي (Python / FastAPI Engine)

## حالة المرحلة: ✅ مكتمل ومُختبَر (`pytest`: 6/6 ناجحة)

## الوحدات البرمجية في `backend/engine/`

| الملف | الوظيفة الرئيسية | أهم الدوال / الأصناف |
|------|------------------|---------------------|
| `netguard.py` | حظر أي اتصال خارجي برمجياً (`socket.getaddrinfo`, `socket.connect`) + تفعيل `HF_HUB_OFFLINE=1` و `TRANSFORMERS_OFFLINE=1` | `install()`, `allow(host_suffixes)`, `NetworkBlockedError` |
| `consent.py` | بوابة الموافقة الصريحة للتنزيلات الاختيارية (Whisper, FFmpeg, OCR) مع فتح الشبكة مؤقتاً للمضيفين المعتمدين فقط | `catalog()`, `request(item_id)`, `approve(rid)`, `deny(rid)` |
| `paths.py` | مسارات النظام (`%APPDATA%/SubtitleGen` على ويندوز، `~/Library/Application Support/SubtitleGen` على ماك)، مجلد `hf-cache` ومجلدات `GGUF` | `data_dir()`, `bin_dir()`, `models_dir()`, `default_hf_cache()`, `default_gguf_dirs()` |
| `settings.py` | حفظ واسترجاع إعدادات المستخدم في `settings.json` | `Settings`, `load()`, `save(dict)` |
| `audit.py` | سجل النظام والمستخدم بصيغة `audit.jsonl` (اسم المستخدم، الجهاز، الوقت، العملية، النموذج) | `log(...)`, `tail(limit)`, `current_user()` |
| `scanner.py` | مسح المجلدات واكتشاف الفيديوهات (`mp4, mkv, avi, mov, ...`) وفحص وجود ملف `.srt` مطابق بالاسم | `scan(folder, recursive)`, `srt_path_for(video_path)` |
| `ffmpeg.py` | تحديد موقع FFmpeg، فحص أبعاد الفيديو ومدته، استخراج صوت `WAV 16kHz` أحادي، وتدفق إطارات مقصوصة لمنطقة الترجمة (ROI) | `require_ffmpeg()`, `probe()`, `extract_audio()`, `iter_frames()` |
| `ocr.py` | قراءة الترجمة المطبوعة: مقارنة الإطارات المصغرة (Frame Diffing) + تكييف محركات `PaddleOCR`, `EasyOCR`, `RapidOCR` + دمج الوميض الزمني | `OCREngine`, `extract_segments()`, `available_engines()` |
| `asr.py` | التفريغ الصوتي عبر `faster-whisper` (دعم CUDA / CPU) أو `pywhispercpp` (دعم Apple Metal / CPU) مع دعم تحديد مجلد نموذج مخصص يدوياً وفحص اكتمال ملفاته واختبار تحميله فعلياً | `transcribe()`, `validate_asr_path()`, `verify_asr_model()`, `resolve_faster_whisper()` |
| `translator.py` | الترجمة عبر 3 واجهات محلية: `OpenAICompatBackend` (يتحقق أن المضيف محلي)، `LlamaCppBackend` (ملف GGUF مباشر)، `TransformersBackend` (`hf-cache` أوفلاين) مع دفعات وسياق سابق | `get_backend()`, `translate_segments()` |
| `srt.py` | تنسيق المقاطع الزمنية وحفظ ملف `VideoName.srt` بترميز `UTF-8` (مع خيار BOM) بشكل ذري (`.part` ثم استبدال) | `Segment`, `render()`, `write_srt()`, `parse_srt()` |
| `pipeline.py` | مدير المهام الخلفي وتطبيق شرط "فيديو واحد أولاً" وحساب التقدم والوقت المتبقي `ETA` | `JobManager`, `manager` |
| `api.py` | خادم FastAPI المحلي على `127.0.0.1:8765` | مسارات `/api/*` |

## نقاط النهاية (REST API)
- **النظام والقدرات:** `GET /api/health`, `GET /api/system`, `GET /api/capabilities`, `POST /api/preflight`
- **الإعدادات والنماذج:** `GET|PUT /api/settings`, `GET /api/models/status`, `GET /api/models/local`, `POST /api/models/validate-gguf`, `POST /api/models/test-api`, `POST /api/asr/validate`
- **المسح والمهام:** `GET /api/scan`, `GET /api/job`, `POST /api/job/start`, `POST /api/job/approve`, `POST /api/job/reject`, `POST /api/job/stop`
- **بوابة الموافقة والتنزيل:** `GET /api/downloads/catalog`, `GET /api/downloads`, `POST /api/downloads/request`, `POST /api/downloads/{id}/approve`, `POST /api/downloads/{id}/deny`
- **السجل والملفات:** `GET /api/audit`, `POST /api/open`, `GET /api/srt`

## التشغيل والاختبار
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe run.py --port 8765
```
