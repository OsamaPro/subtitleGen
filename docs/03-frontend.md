# 03 — الواجهة الأمامية وغلاف سطح المكتب (Tauri + React + TS + Tailwind)

## حالة المرحلة: ✅ مكتمل (`tsc --noEmit && vite build` ناجح، الأيقونات مولّدة)

## هيكل الواجهة (`frontend/`)

### 1. تطبيق React (`frontend/src/`)
| الملف | الدور |
|------|------|
| `api.ts` | عميل HTTP للتواصل مع المحرك (`127.0.0.1:8765`)، تعريفات الأنواع TypeScript، منتقي المجلدات والملفات عبر `@tauri-apps/plugin-dialog` (مع بديل للمتصفح أثناء التطوير) |
| `hooks.ts` | خطاف `usePoll` للاستطلاع الدوري لحالة المهمة والاتصال والسجل |
| `App.tsx` | شريط علوي يعرض مؤشر `Local API` الحي، شارة حماية الشبكة `netguard`، اسم مستخدم النظام، والتنقل بين التبويبات الثلاثة |
| `components/Dashboard.tsx` | منتقي المجلد، مفتاح التبديل (`OCR` / `ASR`)، اختيار اللغة المستهدفة (العربية افتراضياً)، بطاقات الإحصائيات الخمس، وجداول: **قيد المعالجة** (مع شريط تقدم المراحل والوقت المتبقي)، **قائمة الانتظار**، **المكتملة** (مع زر فتح/إظهار ملف `.srt`) |
| `components/SettingsPage.tsx` | إعدادات خادم النماذج المحلي (`llama.cpp` / `Ollama` / `LM Studio` / منفذ `8000`)، اختيار نماذج `GGUF` أو `hf-cache`، إعدادات Whisper مع **تحديد مجلد نموذج الصوت يدوياً وفحصه الفوري واختبار تحميله**، محرر مرئي لمنطقة الترجمة `ROI` للـ OCR، وإدارة FFmpeg والحزم الإضافية |
| `components/ConsentModal.tsx` | **بوابة الموافقة الصريحة:** تعرض اسم الحزمة، الحجم التقريبي، مسار الحفظ، والمضيفين المسموحين قبل أي تنزيل، مع شريط تقدم حي |
| `components/PreviewModal.tsx` | نافذة معاينة الفيديو التجريبي الأول (النص الأصلي مقابل الترجمة + فتح ملف SRT) مع زري الاعتماد أو الإيقاف |
| `components/AuditLog.tsx` | جدول سجل المستخدم والنظام (`audit.jsonl`) مع الوقت، اسم المستخدم والجهاز، العملية، والنموذج المستخدم |
| `components/ui.tsx` | مكونات التصميم المشتركة (Modal, ProgressBar, StatusPill, StatCard, Field, Toggle) بدعم كامل لـ RTL |

### 2. غلاف Tauri v2 (`frontend/src-tauri/`)
| الملف | الدور |
|------|------|
| `Cargo.toml` | إعدادات Rust مع `tauri` و `tauri-plugin-dialog` وضبط حجم الأداء في الإصدار النهائي (`lto = true`) |
| `src/lib.rs` | يشغّل المحرك الخلفي تلقائياً عند الإقلاع (`python run.py` في وضع التطوير أو `engine-dist/subtitlegen-engine` من مجلد `resource_dir` في وضع الإصدار) مع تمرير `--parent-pid` وإيقافه عند إغلاق النافذة |
| `tauri.conf.json` | إعدادات النافذة، سياسة أمان المحتوى `CSP` المقيدة بـ `127.0.0.1:8765`، وإعدادات الحزم لنظامي Windows و macOS |
| `tauri.bundle.conf.json` | ملف تكوين إضافي يُمرَّر عند البناء النهائي لتضمين `engine-dist/**/*` ضمن موارد التطبيق (`bundle.resources`) |
| `capabilities/default.json` | صلاحيات Tauri v2 (`core:default`, `dialog:allow-open`) |
| `icons/` | أيقونات التطبيق المولّدة لجميع المنصات (`.ico`, `.icns`, `.png`) عبر `scripts/make_icon.py` و `tauri icon` |
