# 01 — البنية المعمارية

## المكونات

```mermaid
flowchart LR
  UI["Tauri Window (React/TS/Tailwind)"] -- "HTTP JSON (127.0.0.1:8765)" --> API["FastAPI Engine (Python sidecar)"]
  Tauri["Rust shell"] -- "spawn / kill" --> API
  API --> SCAN["scanner.py"]
  API --> PIPE["pipeline.py (Job runner + Approval gate)"]
  PIPE --> OCR["ocr.py (FFmpeg frames + diff + Paddle/Easy/Rapid OCR)"]
  PIPE --> ASR["asr.py (FFmpeg WAV16k + faster-whisper)"]
  PIPE --> TR["translator.py"]
  TR --> B1["OpenAI-compatible local API (unsloth /llama.cpp server / Ollama / LM Studio )"]
  TR --> B2["llama-cpp-python (GGUF مباشر)"]
  TR --> B3["Transformers (hf-cache, offline)"]
  PIPE --> SRT["srt.py (UTF-8, VideoName.srt)"]
  API --> NG["netguard.py (حظر الشبكة الخارجية)"]
  API --> CONS["consent.py (بوابة الموافقة على التنزيل)"]
  API --> AUD["audit.py (سجل المستخدم والنظام JSONL)"]
```

## قرارات أساسية
| القرار | السبب |
|--------|-------|
| تواصل الواجهة مع المحرك عبر HTTP محلي فقط على `127.0.0.1` | بساطة، قابلية التشغيل في المتصفح أثناء التطوير |
| استطلاع الحالة (polling) كل ~1 ثانية عبر `GET /api/job` | موثوق ولا يحتاج WebSocket؛ الحالة صغيرة |
| `netguard` يرقّع `socket.connect` و`getaddrinfo` | أي اتصال غير loopback يُرفض ما لم يكن هناك إذن تنزيل نشط |
| `HF_HUB_OFFLINE=1` و`TRANSFORMERS_OFFLINE=1` افتراضياً | قراءة hf-cache بدون إنترنت |
| مكتبات الذكاء الاصطناعي تُستورد بشكل كسول (lazy) | المحرك يقلع حتى لو لم تُثبّت؛ الواجهة تعرض ما هو متاح عبر `/api/capabilities` |
| ملف SRT بجانب الفيديو وبنفس الاسم وبترميز UTF-8 (مع BOM اختياري) | توافق مع المشغلات وشرط التسمية |
| مجلد بيانات التطبيق: `%APPDATA%/SubtitleGen` أو `~/Library/Application Support/SubtitleGen` | الإعدادات `settings.json` والسجل `audit.jsonl` |

## المنافذ ومتغيرات البيئة
| المتغير | الافتراضي | الوصف |
|---------|-----------|-------|
| `SUBGEN_PORT` | `8765` | منفذ المحرك |
| `SUBGEN_DATA_DIR` | حسب النظام | مجلد الإعدادات والسجل |
| `SUBGEN_ALLOW_NETWORK` | `0` | `1` يعطّل الحارس (للتطوير فقط) |
