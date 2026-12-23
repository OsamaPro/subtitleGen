import type { ReactNode } from "react";

export function Modal({ title, children, onClose, wide }: { title: string; children: ReactNode; onClose?: () => void; wide?: boolean }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className={`card max-h-[90vh] w-full overflow-auto ${wide ? "max-w-5xl" : "max-w-lg"}`}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-bold">{title}</h2>
          {onClose && <button className="text-slate-400 hover:text-white" onClick={onClose} aria-label="إغلاق">✕</button>}
        </div>
        {children}
      </div>
    </div>
  );
}

export function ProgressBar({ value, tone = "emerald" }: { value: number; tone?: "emerald" | "sky" | "amber" }) {
  const color = { emerald: "bg-emerald-500", sky: "bg-sky-500", amber: "bg-amber-500" }[tone];
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
      <div className={`h-full ${color} transition-all duration-500`} style={{ width: `${Math.round(Math.min(1, Math.max(0, value)) * 100)}%` }} />
    </div>
  );
}

const PILL: Record<string, [string, string]> = {
  connected: ["bg-emerald-500", "متصل"],
  ready: ["bg-sky-500", "جاهز (يُحمّل عند الاستخدام)"],
  loading: ["bg-amber-400 animate-pulse", "جاري التحميل"],
  disconnected: ["bg-rose-500", "غير متصل"],
};

export function StatusPill({ status, label }: { status: string; label?: string }) {
  const [c, t] = PILL[status] ?? PILL.disconnected;
  return (
    <span className="inline-flex items-center gap-2 rounded-full border border-slate-700 bg-slate-900 px-3 py-1 text-xs">
      <span className={`h-2.5 w-2.5 rounded-full ${c}`} />
      {label ? `${label}: ` : ""}{t}
    </span>
  );
}

export function StatCard({ label, value, tone, sub }: { label: string; value: ReactNode; tone: string; sub?: ReactNode }) {
  return (
    <div className="card flex flex-col gap-1 p-4">
      <span className="text-xs text-slate-400">{label}</span>
      <span className={`text-3xl font-bold ${tone}`}>{value}</span>
      {sub && <span className="text-xs text-slate-500">{sub}</span>}
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: ReactNode }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-slate-500">{hint}</span>}
    </label>
  );
}

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <button type="button" onClick={() => onChange(!checked)} className="flex items-center gap-3 text-sm text-slate-300">
      <span className={`relative h-6 w-11 rounded-full transition ${checked ? "bg-emerald-500" : "bg-slate-700"}`}>
        <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white transition-all ${checked ? "right-0.5" : "right-5.5"}`} />
      </span>
      {label}
    </button>
  );
}
