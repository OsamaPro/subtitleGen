import { useState } from "react";
import { api, type SubtitlePrompt } from "../api";
import { Modal, Toggle } from "./ui";

type Choice = "detected_only" | "detected_and_ocr" | "ocr_only";

const OPTIONS: { id: Choice; title: string; desc: string }[] = [
  {
    id: "detected_only",
    title: "الاعتماد على ملف الترجمة المكتشف فقط وتوليد ملف ترجمة خارجي SRT",
    desc: "أسرع وأدق — يقرأ الترجمة المدمجة أو الخارجية مباشرة ويترجمها دون فحص الإطارات بالـ OCR.",
  },
  {
    id: "detected_and_ocr",
    title: "ترجمة ملف الترجمة المكتشف + ترجمة النصوص المحروقة مع الفيديو نفسه",
    desc: "يدمج الترجمة المكتشفة مع النصوص المطبوعة على الشاشة (مع إزالة التكرار تلقائياً) ثم يترجم الكل.",
  },
  {
    id: "ocr_only",
    title: "ترجمة النصوص المحروقة مع الفيديو فقط",
    desc: "يتجاهل الترجمة المدمجة/الخارجية ويعتمد فقط على قراءة النصوص المطبوعة على الفيديو عبر OCR.",
  },
];

export default function SubtitleChoiceModal({ prompt, onDone }: { prompt: SubtitlePrompt; onDone: () => void }) {
  const [choice, setChoice] = useState<Choice>("detected_only");
  const [sourceId, setSourceId] = useState<string>(prompt.sources[0]?.id ?? "");
  const [applyAll, setApplyAll] = useState(false);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    setBusy(true);
    try {
      await api.post("/api/job/subtitle-choice", {
        choice,
        source_id: sourceId || prompt.sources[0]?.id,
        apply_to_all: applyAll,
      });
      onDone();
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="💬 تم اكتشاف مصدر ترجمة مدمج أو خارجي" wide>
      <div className="space-y-4 text-sm">
        <p className="rounded-xl border border-sky-500/30 bg-sky-500/10 p-3 text-sky-200">
          تم العثور على ترجمة جاهزة للفيديو <strong className="ltr">{prompt.name}</strong>. اختر كيف ترغب في التعامل معها:
        </p>

        <div className="space-y-1.5">
          <span className="label">مصدر الترجمة المكتشف ({prompt.sources.length})</span>
          <div className="space-y-1.5">
            {prompt.sources.map((src) => (
              <label
                key={src.id}
                className={`flex cursor-pointer items-center gap-3 rounded-xl border p-2.5 text-xs transition ${
                  sourceId === src.id ? "border-emerald-500 bg-emerald-500/10" : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                }`}
              >
                <input
                  type="radio"
                  name="sub-source"
                  checked={sourceId === src.id}
                  onChange={() => setSourceId(src.id)}
                  className="accent-emerald-500"
                />
                <span className="font-semibold text-slate-200">{src.label}</span>
                {src.language_label && (
                  <span className="rounded bg-violet-500/20 px-2 py-0.5 text-[11px] text-violet-200">{src.language_label}</span>
                )}
                <span className="ltr mr-auto truncate text-[11px] text-slate-500">{src.format.toUpperCase()}</span>
              </label>
            ))}
          </div>
        </div>

        <div className="space-y-2">
          <span className="label">اختر طريقة المعالجة</span>
          {OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setChoice(opt.id)}
              className={`block w-full rounded-xl border p-3 text-right transition ${
                choice === opt.id
                  ? "border-emerald-500 bg-emerald-500/10"
                  : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
              }`}
            >
              <div className="font-semibold text-slate-100">{opt.title}</div>
              <div className="mt-0.5 text-xs text-slate-400">{opt.desc}</div>
            </button>
          ))}
        </div>

        <div className="pt-1">
          <Toggle
            checked={applyAll}
            onChange={setApplyAll}
            label="تطبيق هذا الاختيار على كل الفيديوهات القادمة في هذه المهمة"
          />
        </div>

        <div className="flex justify-end gap-2 pt-2">
          <button
            className="btn-danger"
            disabled={busy}
            onClick={async () => { setBusy(true); try { await api.post("/api/job/stop"); onDone(); } finally { setBusy(false); } }}
          >
            إيقاف المهمة
          </button>
          <button className="btn-primary" disabled={busy} onClick={submit}>
            {busy ? "جاري المتابعة…" : "متابعة الترجمة"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
