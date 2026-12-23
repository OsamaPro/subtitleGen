import { useEffect, useState } from "react";
import { api, fmtBytes, type DownloadReq } from "../api";
import { Modal, ProgressBar } from "./ui";

/** Strict consent gate: nothing is downloaded until the user presses "approve". */
export default function ConsentModal({ itemId, onClose }: { itemId: string; onClose: (done: boolean) => void }) {
  const [req, setReq] = useState<DownloadReq | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    api.post<DownloadReq>("/api/downloads/request", { item_id: itemId }).then(setReq).catch((e) => setErr(String(e.message ?? e)));
  }, [itemId]);

  useEffect(() => {
    if (!req || req.status !== "downloading") return;
    const t = window.setInterval(async () => {
      const all = await api.get<DownloadReq[]>("/api/downloads");
      const me = all.find((r) => r.id === req.id);
      if (me) setReq(me);
    }, 700);
    return () => window.clearInterval(t);
  }, [req?.id, req?.status]);

  const approve = async () => req && setReq(await api.post<DownloadReq>(`/api/downloads/${req.id}/approve`));
  const deny = async () => { if (req) await api.post(`/api/downloads/${req.id}/deny`); onClose(false); };

  return (
    <Modal title="🔒 طلب إذن تنزيل" onClose={req?.status === "downloading" ? undefined : () => (req?.status === "done" ? onClose(true) : deny())}>
      {err && <p className="text-rose-400">{err}</p>}
      {!req && !err && <p className="text-slate-400">جاري تجهيز تفاصيل الطلب…</p>}
      {req && (
        <div className="space-y-4 text-sm">
          <p className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-amber-200">
            التطبيق لا ينزّل أي شيء تلقائياً. الاتصال بالإنترنت محظور برمجياً ولن يُفتح إلا للمضيفين المذكورين أدناه وفقط لهذا التنزيل بعد موافقتك.
          </p>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
            <dt className="text-slate-400">العنصر</dt><dd className="font-semibold">{req.name}</dd>
            <dt className="text-slate-400">الحجم التقريبي</dt><dd>{fmtBytes(req.size)}</dd>
            <dt className="text-slate-400">مسار الحفظ</dt><dd className="ltr break-all text-left text-xs">{req.dest}</dd>
            <dt className="text-slate-400">المصدر</dt><dd className="ltr break-all text-left text-xs">{req.source}</dd>
            <dt className="text-slate-400">المضيفون المسموحون</dt><dd className="ltr text-left text-xs">{req.hosts.join(", ")}</dd>
          </dl>
          {req.status === "downloading" && (
            <div className="space-y-1"><ProgressBar value={req.progress} tone="sky" />
              <p className="text-xs text-slate-400">{fmtBytes(req.downloaded)} / ~{fmtBytes(req.size)}</p></div>
          )}
          {req.status === "error" && <p className="text-rose-400">فشل التنزيل: {req.error}</p>}
          {req.status === "done" && <p className="text-emerald-400">✓ اكتمل التنزيل وأُغلق الوصول للشبكة مجدداً.</p>}
          <div className="flex justify-end gap-2 pt-2">
            {req.status === "awaiting_consent" && (<>
              <button className="btn-ghost" onClick={deny}>رفض</button>
              <button className="btn-primary" onClick={approve}>أوافق — ابدأ التنزيل</button>
            </>)}
            {(req.status === "done" || req.status === "error") && <button className="btn-primary" onClick={() => onClose(req.status === "done")}>إغلاق</button>}
          </div>
        </div>
      )}
    </Modal>
  );
}
