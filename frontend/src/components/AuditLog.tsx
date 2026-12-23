import { api, type AuditEntry } from "../api";
import { usePoll } from "../hooks";

const ACTIONS: Record<string, string> = {
  job_started: "بدء مهمة", job_finished: "انتهاء مهمة", test_run_ready: "جاهزية الاختبار التجريبي",
  test_run_approved: "اعتماد الاختبار", test_run_rejected: "رفض الاختبار", video_translated: "ترجمة فيديو",
  video_failed: "فشل فيديو", settings_changed: "تعديل الإعدادات", download_requested: "طلب تنزيل",
  consent_granted: "منح إذن تنزيل", consent_denied: "رفض إذن تنزيل", download_completed: "اكتمال تنزيل",
  download_failed: "فشل تنزيل", job_stop_requested: "طلب إيقاف", job_error: "خطأ في المهمة", file_opened: "فتح ملف",
  engine_started: "تشغيل المحرك", asr_model_validated: "التحقق من نموذج الصوت",
  gguf_model_validated: "التحقق من نموذج GGUF", api_tested: "فحص خادم API",
  subtitle_detected: "اكتشاف ترجمة مدمجة/خارجية", subtitle_choice_selected: "اختيار مصدر الترجمة",
  srt_restored: "استرجاع ملف ترجمة SRT", system_shutdown_scheduled: "جدولة إطفاء الجهاز",
  job_paused: "إيقاف مؤقت للمهمة", job_resumed: "استئناف المهمة", job_stop_after_current_requested: "إيقاف بعد الفيديو الحالي",
};
const LEVEL: Record<string, string> = { info: "text-slate-300", warn: "text-amber-300", error: "text-rose-300" };

export default function AuditLog() {
  const [rows] = usePoll(() => api.get<AuditEntry[]>("/api/audit?limit=300"), 3000);
  return (
    <section className="card">
      <h3 className="mb-3 font-semibold">📜 سجل النظام والمستخدم</h3>
      <div className="max-h-[70vh] overflow-auto">
        <table className="w-full text-xs">
          <thead className="sticky top-0 bg-slate-900 text-slate-400">
            <tr>{["الوقت", "المستخدم", "العملية", "النموذج", "التفاصيل"].map((h) => <th key={h} className="p-2 text-right font-medium">{h}</th>)}</tr>
          </thead>
          <tbody>
            {(rows ?? []).map((r, i) => (
              <tr key={i} className={`border-t border-slate-800 align-top ${LEVEL[r.level] ?? ""}`}>
                <td className="ltr whitespace-nowrap p-2 text-slate-500">{r.ts.replace("T", " ").slice(0, 19)}</td>
                <td className="whitespace-nowrap p-2">{r.user}<span className="block text-[10px] text-slate-500">{r.host}</span></td>
                <td className="whitespace-nowrap p-2 font-semibold">{ACTIONS[r.action] ?? r.action}</td>
                <td className="ltr max-w-56 truncate p-2 text-left text-slate-400" title={r.model ?? ""}>{r.model ?? "—"}</td>
                <td className="ltr max-w-xl break-all p-2 text-left text-slate-500">{Object.entries(r.details).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join("  ·  ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows?.length && <p className="p-4 text-sm text-slate-500">لا توجد سجلات بعد</p>}
      </div>
    </section>
  );
}
