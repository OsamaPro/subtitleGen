import { useState } from "react";
import { api, fmtTs, type Job } from "../api";
import { Modal } from "./ui";

/** Test-run completion & approval gate shown after the first video is processed. */
export default function PreviewModal({ job, onDone }: { job: Job; onDone: () => void }) {
  const p = job.preview!;
  const [busy, setBusy] = useState(false);
  const act = async (fn: () => Promise<unknown>) => { setBusy(true); try { await fn(); onDone(); } finally { setBusy(false); } };
  const remaining = job.items.filter((i) => i.status === "pending" && i.id !== p.item_id).length;

  return (
    <Modal title="✅ إنجاز الفيديو التجريبي — معاينة واعتماد" wide>
      <div className="space-y-4 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="font-semibold">{p.name}</p>
            <p className="text-xs text-slate-400">{p.segments} مقطع · النموذج: <span className="ltr">{job.model}</span></p>
          </div>
          {p.status === "done" && (
            <div className="flex gap-2">
              <button className="btn-ghost" onClick={() => api.post("/api/open", { path: p.srt_path })}>فتح ملف SRT</button>
              <button className="btn-ghost" onClick={() => api.post("/api/open", { path: p.srt_path, reveal: true })}>إظهار في المجلد</button>
            </div>
          )}
        </div>

        {p.status !== "done" ? (
          <p className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-rose-300">فشلت معالجة الفيديو الأول: {p.error}</p>
        ) : (
          <div className="max-h-[50vh] overflow-auto rounded-xl border border-slate-800">
            <table className="w-full text-xs">
              <thead className="sticky top-0 bg-slate-900 text-slate-400">
                <tr><th className="p-2 text-right">الوقت</th><th className="p-2 text-left">النص الأصلي</th><th className="p-2 text-right">الترجمة</th></tr>
              </thead>
              <tbody>
                {p.sample.map((s, i) => (
                  <tr key={i} className="border-t border-slate-800 align-top">
                    <td className="ltr whitespace-nowrap p-2 text-slate-500">{fmtTs(s.start)} → {fmtTs(s.end)}</td>
                    <td className="ltr p-2 text-left text-slate-300" dir="auto">{s.text}</td>
                    <td className="p-2 text-base text-emerald-200" dir="auto">{s.translation}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="text-xs text-slate-400">متبقٍ في قائمة الانتظار: {remaining} فيديو — ستُعالج بالتتابع فيديو بعد فيديو.</p>
        <div className="flex flex-wrap justify-end gap-2 pt-1">
          <button
            className="btn-danger"
            disabled={busy}
            title="خروج من النافذة بدون حفظ الترجمة وبدون استكمال التنفيذ"
            onClick={() => act(() => api.post("/api/job/reject?discard=true"))}
          >
            إلغاء (بدون حفظ وبدون استكمال)
          </button>
          {p.status === "done" && (
            <button
              className="btn-ghost border-emerald-500/40 text-emerald-200 hover:bg-emerald-500/15"
              disabled={busy}
              onClick={() => act(() => api.post("/api/job/reject?discard=false"))}
            >
              حفظ ملف الترجمة فقط بدون متابعة
            </button>
          )}
          <button
            className="btn-primary"
            disabled={busy || (remaining === 0 && p.status !== "done")}
            onClick={() => act(() => api.post("/api/job/approve"))}
          >
            حفظ ملف الترجمة ومتابعة الإجراء على بقية الفيديوهات
          </button>
        </div>
      </div>
    </Modal>
  );
}
