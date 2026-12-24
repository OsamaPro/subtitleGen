# SubtitleGen — مترجم الفيديوهات المحلي (Windows & macOS)

تطبيق سطح مكتب هجين مبني بـ **Tauri v2 (React + TypeScript + Tailwind CSS)** في الواجهة الأمامية ومحرك **Python (FastAPI)** كـ Sidecar محلي في الخلفية لترجمة الفيديوهات محلياً بالكامل بدون إنترنت.

> 📚 **فهرس التوثيق الكامل ومتتبع الإنجاز:** [docs/00-INDEX.md](docs/00-INDEX.md)

## أبرز المميزات
1. **مساران لاستخراج النص:**
   - **قراءة الترجمة المطبوعة (OCR):** قص منطقة الترجمة (ROI) + خوارزمية مقارنة الإطارات (Frame Diffing) + دعم `PaddleOCR` / `EasyOCR` / `RapidOCR`.
   - **التفريغ الصوتي (ASR):** استخراج الصوت `WAV 16kHz` عبر `FFmpeg` ثم التفريغ عبر `Faster-Whisper` (CUDA/CPU) أو `whisper.cpp` (Apple Metal/CPU).
2. **ترجمة محلية بالكامل:** عبر خادم محلي متوافق مع OpenAI (`llama.cpp` / `Ollama` / `LM Studio` / منفذ `8000`)، أو ملفات `GGUF` مباشرة عبر `llama-cpp-python`، أو نماذج `hf-cache` عبر `Transformers` بدون إنترنت.
3. **بوابة الاختبار التجريبي الإلزامية (فيديو واحد أولاً):** يعالج أول فيديو فقط ثم يتوقف ويعرض عينة مقارنة مع إمكانية فتح ملف `.srt` قبل اعتماد استكمال بقية المجلد.
4. **حارس الشبكة وبوابة الموافقة الصريحة (`netguard` + `ConsentModal`):** يمنع أي اتصال شبكي غير محلي برمجياً ولا يفتح التنزيل إلا بعد موافقة المستخدم الصريحة مع عرض الحجم والمسار والمضيفين.
5. **لوحة متابعة وسجل مستخدم (`Audit Log`):** تعرض قوائم الانتظار، قيد المعالجة (مع التقدم والوقت المتبقي)، المكتملة، وسجل العمليات المنسوب لمستخدم النظام الحالي.

## التشغيل السريع للتطوير
```powershell
# على Windows:
.\scripts\dev.ps1

# على macOS:
./scripts/dev.sh
```

## البناء والتغليف للإنتاج
انظر التفاصيل في [docs/05-packaging.md](docs/05-packaging.md):
- **Windows (`.exe` / `.msi`):** `.\scripts\build-windows.ps1`
- **macOS (`.dmg`):** `./scripts/build-macos.sh`
"# subtitleGen" 


/graphify .                              # build the graph for this folder
/graphify ./docs --update                # re-extract only changed files
/graphify query "what connects auth to the database?"
/graphify path "UserService" "DatabasePool"
/graphify explain "RateLimiter"
/graphify add https://arxiv.org/abs/1706.03762   # fetch a paper into the graph