# 04 — آلية الاختبار التجريبي (Test-Run & Approval Gate)

## حالة المرحلة: ✅ مكتمل ومُختبَر آلياً (`test_pipeline_one_video_first_gate`)

## تدفق الحالة (State Machine)

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> running : POST /api/job/start (معالجة الفيديو الأول فقط)
    running --> awaiting_approval : انتهاء الفيديو الأول وتجهيز عينة المعاينة
    awaiting_approval --> running : POST /api/job/approve (اعتماد واستكمال البقية بالتتابع)
    awaiting_approval --> stopped : POST /api/job/reject (حذف SRT التجريبي اختيارياً والعودة للإعدادات)
    running --> completed : اكتمال جميع الفيديوهات المتبقية
    running --> stopped : POST /api/job/stop (إلغاء فوري وقتل عمليات FFmpeg الفرعية)
```

## تفاصيل التنفيذ
1. **في المحرك (`backend/engine/pipeline.py`):**
   - يلتقط `JobManager._worker()` أول عنصر بحالة `pending` ويخزن معرّفه في `state["test_item_id"]`.
   - يشغّل `_process(test)` بالكامل حتى كتابة `VideoName.srt` بترميز UTF-8 في نفس مجلد الفيديو.
   - ينتقل المحرك فوراً إلى الحالة `awaiting_approval`، ويبني كائن `preview` يحتوي على أول 25 مقطعاً (`start`, `end`, `text`, `translation`) ومسار ملف الـ SRT، ثم ينتظر حدث `decision_evt.wait()` بدون استهلاك للمعالج.
   - لا يلمس المحرك الفيديو الثاني إطلاقاً إلا إذا استدعي `POST /api/job/approve`.
   - عند استدعاء `POST /api/job/reject`، يُحذف ملف `SRT` التجريبي (افتراضياً `discard=True`) ويعود العنصر إلى قائمة الانتظار ليتمكن المستخدم من تعديل النموذج أو الموجه وإعادة المحاولة.
2. **في الواجهة (`frontend/src/components/PreviewModal.tsx`):**
   - تظهر النافذة المنبثقة تلقائياً بمجرد رصد `job.status === "awaiting_approval"`.
   - تتيح قراءة المقارنة جنباً إلى جنب (النص الأصلي / الترجمة)، أو فتح ملف `.srt` مباشرة في النظام، أو إظهاره في المجلد.
   - تعرض الخيارات الثلاثة المطلوبة: **حفظ ملف الترجمة ومتابعة الإجراء على بقية الفيديوهات** (`approve`)، **حفظ ملف الترجمة فقط بدون متابعة** (`reject?discard=false`)، و**إلغاء بدون حفظ وبدون استكمال** (`reject?discard=true`).
