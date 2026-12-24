import { useState, type ReactNode } from "react";
import {
  api, fmtBytes, fmtDur, fmtTs, LANGS, pickFolders,
  type Capabilities, type FolderDBState, type Issue, type Item, type Job, type ModelStatus, type ScannedVideo, type Settings,
} from "../api";
import { Field, Modal, StatCard, Toggle } from "./ui";
import SubtitleEditorModal from "./SubtitleEditorModal";

/* ================================================================
 * 1) Thawabit wa al-i'idat al-aamman (Constants)
 * ================================================================ */

const STAGES: Record<string, string> = {
  extract: "استخراج الصوت",
  transcribe: "تفريغ صوتي",
  ocr: "قراءة الترجمة المطبوعة",
  translate: "ترجمة",
  write: "حفظ SRT",
  done: "تم",
};

const RUNNING_STATUSES: string[] = [
  "running", "paused", "awaiting_approval", "awaiting_subtitle_choice", "stopping",
];

const SOURCE_MODES = [
  { value: "ocr", label: "قراءة الترجمة المطبوعة" },
  { value: "asr", label: "تفريغ الصوت إلى نص" },
] as const;

const NAME_TRANSLATION_MODES = [
  { value: "standard", label: "الترجمة المعتادة للأسماء" },
  { value: "meaning", label: "ترجمة أسماء الشخصيات إلى معناها الفعلي" },
  { value: "arabic", label: "اختيار أسماء عربية للشخصيات حسب الحوارات" },
] as const;

const JOB_STATUS_STYLES: Record<string, { className: string; label: string }> = {
  running: { className: "bg-sky-500/20 text-sky-300", label: "قيد التشغيل" },
  paused: { className: "bg-amber-500/20 text-amber-300", label: "متوقف مؤقتاً" },
  awaiting_approval: { className: "bg-violet-500/20 text-violet-300", label: "بانتظار الاعتماد" },
  awaiting_subtitle_choice: { className: "bg-sky-500/20 text-sky-200", label: "بانتظار اختيار مصدر الترجمة" },
  stopping: { className: "bg-amber-500/20 text-amber-300", label: "جاري الإيقاف" },
  stopped: { className: "bg-slate-700 text-slate-300", label: "متوقف" },
  completed: { className: "bg-emerald-500/20 text-emerald-300", label: "مكتمل" },
  error: { className: "bg-rose-500/20 text-rose-300", label: "خطأ" },
  idle: { className: "bg-slate-700", label: "خامل" },
};

const STOP_TONES = {
  amber: { box: "border-amber-500/40 bg-amber-500/10 hover:bg-amber-500/20", title: "text-amber-200", desc: "text-amber-200/75" },
  sky: { box: "border-sky-500/40 bg-sky-500/10 hover:bg-sky-500/20", title: "text-sky-200", desc: "text-sky-200/75" },
  rose: { box: "border-rose-500/40 bg-rose-500/10 hover:bg-rose-500/20", title: "text-rose-200", desc: "text-rose-200/75" },
} as const;

type StopTone = keyof typeof STOP_TONES;
type ItemFilter = "all" | "pending" | "processing" | "done" | "failed";

type Props = {
  job: Job | null;
  settings: Settings;
  saveSettings: (p: Partial<Settings>) => Promise<void>;
  onConsent: (item: string) => void;
  refreshJob: () => void;
  onReloadSettings: () => void;
  view?: "paths" | "progress" | "all";
  status?: ModelStatus | null;
  caps?: Capabilities | null;
  onOpenModelSetup?: () => void;
  onStartNavigate?: () => void;
  onOpenOutputSettings?: () => void;
};

type FolderSummaryList = NonNullable<Job["folder_summaries"]>;
type FolderSummary = FolderSummaryList[number];
type LiveLogEntry = NonNullable<Item["live_log"]>[number];

/* ================================================================
 * 2) Pure helper functions
 * ================================================================ */

const clampPct = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 100);

const folderDisplayName = (dir: string) => dir.split(/[\\/]/).filter(Boolean).pop() || dir;

const videoFormatOf = (i: Item) => i.format || i.name.split(".").pop()?.toUpperCase() || "—";

const itemElapsedOf = (i: Item): number | null => {
  if (i.status === "processing" && i.started_at) return Math.max(0, Date.now() / 1000 - i.started_at);
  if (i.elapsed_seconds != null) return i.elapsed_seconds;
  if (i.started_at != null && i.finished_at != null) return Math.max(0, i.finished_at - i.started_at);
  return null;
};

const itemRowClassOf = (status: Item["status"]) =>
  status === "processing" ? "bg-sky-500/10"
    : status === "done" ? "bg-emerald-500/[0.03]"
      : status === "failed" ? "bg-rose-500/5"
        : "";

/* ================================================================
 * 3) State & actions logic (Hook)
 * ================================================================ */

function useDashboard({ job, settings, refreshJob, onReloadSettings }: Pick<Props, "job" | "settings" | "refreshJob" | "onReloadSettings">) {
  const [folders, setFolders] = useState<string[]>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem("folders") ?? "[]");
      if (Array.isArray(saved) && saved.length) return saved;
    } catch { /* ignore */ }
    const old = localStorage.getItem("folder") ?? "";
    return old ? [old] : [];
  });
  const [folderInput, setFolderInput] = useState("");
  const [dbStates, setDbStates] = useState<Record<string, FolderDBState>>({});
  const [restoreMsg, setRestoreMsg] = useState("");
  const [issues, setIssues] = useState<Issue[]>([]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [scanned, setScanned] = useState<ScannedVideo[] | null>(null);
  const [scanning, setScanning] = useState(false);
  const [scanErr, setScanErr] = useState("");
  const [filter, setFilter] = useState<ItemFilter>("all");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [stopModal, setStopModal] = useState(false);

  const running = job ? RUNNING_STATUSES.includes(job.status) : false;
  const items = job?.items ?? [];
  const by = (s: Item["status"]) => items.filter((i) => i.status === s);
  const processing = by("processing");
  const filteredItems = items.filter((i) => {
    if (filter === "all") return true;
    if (filter === "pending") return i.status === "pending";
    if (filter === "processing") return i.status === "processing";
    if (filter === "failed") return i.status === "failed";
    return i.status === "done" || i.status === "skipped";
  });

  const persistFolders = (next: string[]) => {
    setFolders(next);
    localStorage.setItem("folders", JSON.stringify(next));
    if (next[0]) localStorage.setItem("folder", next[0]);
  };

  const checkFolderDb = async (dir: string) => {
    try {
      const st = await api.get<FolderDBState>(`/api/folder/state?${new URLSearchParams({ folder: dir })}`);
      setDbStates((prev) => ({ ...prev, [dir]: st }));
    } catch { /* ignore */ }
  };

  const addFolders = (dirs: string[]) => {
    const cleaned = dirs.map((d) => d.trim()).filter(Boolean);
    if (!cleaned.length) return;
    const next = [...folders];
    for (const c of cleaned) {
      if (!next.includes(c)) next.push(c);
    }
    persistFolders(next);
    setFolderInput("");
    cleaned.forEach(checkFolderDb);
    scanFolder(next);
  };

  const moveFolder = (idx: number, delta: -1 | 1) => {
    const target = idx + delta;
    if (target < 0 || target >= folders.length) return;
    const next = [...folders];
    [next[idx], next[target]] = [next[target], next[idx]];
    persistFolders(next);
  };

  const removeFolder = (dir: string) => {
    const next = folders.filter((f) => f !== dir);
    persistFolders(next);
  };

  const restoreFolderState = async (dir: string) => {
    setRestoreMsg(""); setErr("");
    try {
      const res = await api.post<{ job: Job; settings: Settings | null; db: FolderDBState }>("/api/folder/load-state", {
        folder: dir,
        restore_settings: true,
      });
      setDbStates((prev) => ({ ...prev, [dir]: res.db }));
      refreshJob();
      if (res.settings) onReloadSettings();
      const cpTxt = res.db.checkpoint_count ? ` (${res.db.checkpoint_count} فيديو قابل للاستئناف من نقطة التوقف)` : "";
      setRestoreMsg(`✓ تمت استعادة إحصائيات المجلد وحالة التقدم والإعدادات السابقة${cpTxt}.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const deleteVideoBackup = async (dir: string, videoName: string) => {
    setRestoreMsg(""); setErr("");
    try {
      await api.post("/api/folder/delete-backup", { folder: dir, video_name: videoName, remove_srt_file: false });
      setRestoreMsg(`🗑️ تم حذف النسخة المحفوظة في قاعدة البيانات للفيديو ${videoName}.`);
      await checkFolderDb(dir);
      refreshJob();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const forceRetranslate = async (item: Item) => {
    setRestoreMsg(""); setErr("");
    const dir = item.folder || folders[0] || "";
    try {
      const pf = await api.post<{ ok: boolean; issues: Issue[] }>("/api/preflight");
      setIssues(pf.issues);
      if (!pf.ok) return;
      await api.post("/api/job/retranslate", { folder: dir, video_path: item.path, video_name: item.name });
      refreshJob();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const restoreFolderSrts = async (dir: string, videoName?: string) => {
    setRestoreMsg("");
    try {
      const res = await api.post<{ restored: string[]; count: number }>("/api/folder/restore-srt", {
        folder: dir,
        video_name: videoName ?? null,
      });
      setRestoreMsg(`✓ تم استرجاع ${res.count} ملف ترجمة من قاعدة بيانات المجلد.`);
      await checkFolderDb(dir);
      refreshJob();
      if (folders.length) scanFolder(folders);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const copyPath = async (id: string, path: string) => {
    try {
      await navigator.clipboard.writeText(path);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId((cur) => (cur === id ? null : cur)), 1800);
    } catch { /* ignore */ }
  };

  const scanFolder = async (targets?: string[]) => {
    const dirs = (targets ?? (folderInput.trim() ? [...folders, folderInput.trim()] : folders)).filter(Boolean);
    if (!dirs.length) return;
    setScanErr(""); setScanning(true);
    try {
      const all: ScannedVideo[] = [];
      for (const dir of dirs) {
        const q = new URLSearchParams({ folder: dir, recursive: String(settings.recursive_scan), check_subs: "true" });
        const part = await api.get<ScannedVideo[]>(`/api/scan?${q}`);
        all.push(...part);
        checkFolderDb(dir);
      }
      setScanned(all);
    } catch (e) {
      setScanErr(e instanceof Error ? e.message : String(e));
      setScanned(null);
    } finally {
      setScanning(false);
    }
  };

  const choose = async () => {
    const picked = await pickFolders();
    if (picked.length) addFolders(picked);
  };

  const start = async () => {
    const dirs = folderInput.trim() && !folders.includes(folderInput.trim()) ? [...folders, folderInput.trim()] : folders;
    if (!dirs.length) return;
    if (dirs.length !== folders.length) persistFolders(dirs);
    setErr(""); setBusy(true);
    try {
      const pf = await api.post<{ ok: boolean; issues: Issue[] }>("/api/preflight");
      setIssues(pf.issues);
      if (!pf.ok) return;
      await api.post("/api/job/start", { folders: dirs });
      refreshJob();
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  return {
    job,
    folders, folderInput, setFolderInput,
    dbStates, restoreMsg, issues, err, busy,
    scanned, scanning, scanErr,
    filter, setFilter, copiedId, stopModal, setStopModal,
    running, items, by, processing, filteredItems,
    persistFolders, addFolders, moveFolder, removeFolder,
    restoreFolderState, deleteVideoBackup, forceRetranslate, restoreFolderSrts,
    copyPath, scanFolder, choose, start,
  };
}

type DashboardCtl = ReturnType<typeof useDashboard>;

/* ================================================================
 * 4) UI sections
 * ================================================================ */

/* ---------- 4-1) Folders & queue ---------- */

function FolderQueueSection({ ctl }: { ctl: DashboardCtl }) {
  const { folders, folderInput, setFolderInput, running, scanning, restoreMsg, choose, scanFolder, persistFolders, addFolders } = ctl;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-bold text-slate-100">📁 مجلدات الفيديوهات</h2>
          <p className="text-[11px] text-slate-400">يمكنك اختيار مجلد واحد أو عدة مجلدات معاً؛ سينتقل البرنامج تلقائياً من مجلد لآخر بالترتيب.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button className="btn-primary h-9 px-4 text-xs" disabled={!!running} onClick={choose}>
            📁 اختيار مجلدات
          </button>
          <button
            className="btn-ghost h-9 px-3 text-xs"
            disabled={(!folders.length && !folderInput.trim()) || scanning}
            onClick={() => scanFolder()}
          >
            {scanning ? "⏳ جاري الفحص…" : "🔍 فحص الترجمات"}
          </button>
          {folders.length > 1 && !running && (
            <button
              className="btn-ghost h-9 px-3 text-xs text-slate-400 hover:border-rose-500/40 hover:text-rose-300"
              onClick={() => persistFolders([])}
            >
              🗑️ مسح الكل
            </button>
          )}
        </div>
      </div>

      <div className="flex gap-2">
        <input
          className="input ltr flex-1 text-left"
          value={folderInput}
          disabled={!!running}
          onChange={(e) => setFolderInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && folderInput.trim()) addFolders([folderInput]); }}
          placeholder="أو الصق مسار المجلد هنا ثم اضغط Enter  (مثال: D:\Videos\Season1)"
        />
        <button
          className="btn-ghost shrink-0 px-4 text-xs"
          disabled={!!running || !folderInput.trim()}
          onClick={() => addFolders([folderInput])}
        >
          ➕ إضافة للمسار
        </button>
      </div>

      {folders.length > 0 ? (
        <div className="space-y-1.5 rounded-xl border border-slate-800 bg-slate-950/60 p-2.5">
          <div className="flex items-center justify-between px-1 text-[11px] text-slate-400">
            <span>طابور التنفيذ ({folders.length} {folders.length === 1 ? "مجلد" : "مجلدات"})</span>
            {!running && folders.length > 1 && <span>استخدم ↑ ↓ لتغيير الترتيب</span>}
          </div>
          <div className="space-y-1.5">
            {folders.map((dir, idx) => (
              <FolderQueueRow key={dir} ctl={ctl} dir={dir} idx={idx} />
            ))}
          </div>
          {restoreMsg && <p className="px-1 pt-1 text-xs text-emerald-300">{restoreMsg}</p>}
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-slate-700 bg-slate-950/40 p-4 text-center text-xs text-slate-500">
          لم يتم إضافة أي مجلد بعد — اضغط <strong>📁 اختيار مجلدات</strong> لاختيار مجلد أو أكثر.
        </div>
      )}
    </div>
  );
}

function FolderQueueRow({ ctl, dir, idx }: { ctl: DashboardCtl; dir: string; idx: number }) {
  const { folders, dbStates, running, removeFolder, moveFolder, restoreFolderState, restoreFolderSrts } = ctl;
  const db = dbStates[dir];

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-800/90 bg-slate-900/80 px-3 py-2 text-xs transition hover:border-slate-700">
      <span className="grid h-6 w-6 shrink-0 place-items-center rounded-lg bg-emerald-500/20 text-[11px] font-bold text-emerald-300">
        {idx + 1}
      </span>
      <div className="min-w-0 flex-1">
        <div className="truncate font-semibold text-slate-100">{folderDisplayName(dir)}</div>
        <div className="ltr truncate text-left text-[11px] text-slate-500" title={dir}>{dir}</div>
      </div>
      <div className="flex items-center gap-1.5">
        {!running && (
          <button
            type="button"
            className="rounded-md border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 text-[11px] font-semibold text-sky-200 transition hover:bg-sky-500/25"
            title="فحص حالة الترجمة واستعادة الإحصائيات والتقدم والإعدادات قبل البدء"
            onClick={() => restoreFolderState(dir)}
          >
            🔍 فحص حالة الترجمة {db?.checkpoint_count ? `(🔄 ${db.checkpoint_count})` : ""}
          </button>
        )}
        {db?.exists && (
          <span className="rounded-md bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300" title="توجد قاعدة بيانات محفوظة لهذا المجلد">
            💾 DB
          </span>
        )}
        {db && db.restorable_count > 0 && (
          <button
            type="button"
            className="rounded-md bg-amber-500/20 px-2 py-1 text-[11px] font-semibold text-amber-200 hover:bg-amber-500/30"
            onClick={() => restoreFolderSrts(dir)}
          >
            ♻️ استرجاع {db.restorable_count} SRT
          </button>
        )}
        {!running && folders.length > 1 && (
          <>
            <button
              type="button"
              disabled={idx === 0}
              onClick={() => moveFolder(idx, -1)}
              className="rounded-md border border-slate-700 px-1.5 py-0.5 text-[11px] text-slate-300 hover:bg-slate-800 disabled:opacity-30"
              title="تحريك لأعلى"
            >
              ↑
            </button>
            <button
              type="button"
              disabled={idx === folders.length - 1}
              onClick={() => moveFolder(idx, 1)}
              className="rounded-md border border-slate-700 px-1.5 py-0.5 text-[11px] text-slate-300 hover:bg-slate-800 disabled:opacity-30"
              title="تحريك لأسفل"
            >
              ↓
            </button>
          </>
        )}
        {!running && (
          <button
            type="button"
            className="rounded-md px-2 py-0.5 text-slate-500 hover:bg-rose-500/15 hover:text-rose-300"
            onClick={() => removeFolder(dir)}
            title="إزالة المجلد"
          >
            ✕
          </button>
        )}
      </div>
    </div>
  );
}

/* ---------- 4-2) Settings & job controls ---------- */

function JobSettingsSection({ ctl, settings, saveSettings, refreshJob, hideActions, onStartNavigate }: {
  ctl: DashboardCtl;
  settings: Settings;
  saveSettings: Props["saveSettings"];
  refreshJob: Props["refreshJob"];
  hideActions?: boolean;
  onStartNavigate?: () => void;
}) {
  const { running } = ctl;

  return (
    <div className="grid gap-4 border-t border-slate-800/80 pt-4 md:grid-cols-[1.2fr_1fr_auto] md:items-end">
      <Field label="طريقة استخراج النص">
        <div className="grid grid-cols-2 rounded-xl border border-slate-700 bg-slate-950 p-1 text-sm">
          {SOURCE_MODES.map(({ value, label }) => (
            <button
              key={value}
              disabled={!!running}
              onClick={() => saveSettings({ source_mode: value })}
              className={`rounded-lg px-2 py-1.5 transition ${settings.source_mode === value ? "bg-emerald-500 font-semibold text-slate-950" : "text-slate-300 hover:bg-slate-800"}`}
            >
              {label}
            </button>
          ))}
        </div>
      </Field>

      <Field label="اللغة المستهدفة">
        <select
          className="input"
          value={settings.target_language}
          disabled={!!running}
          onChange={(e) => saveSettings({ target_language: e.target.value })}
        >
          {LANGS.map(([c, n]) => <option key={c} value={c}>{n}</option>)}
        </select>
      </Field>

      {!hideActions && <JobActions ctl={ctl} refreshJob={refreshJob} onStartNavigate={onStartNavigate} />}

      <div className="flex flex-wrap gap-6 md:col-span-3">
        <Toggle checked={settings.overwrite_existing} onChange={(v) => saveSettings({ overwrite_existing: v })} label="إعادة ترجمة الفيديوهات التي لها ملف SRT" />
        <Toggle checked={settings.recursive_scan} onChange={(v) => saveSettings({ recursive_scan: v })} label="فحص المجلدات الفرعية" />
        <Toggle
          checked={settings.two_stage_english ?? true}
          onChange={(v) => saveSettings({ two_stage_english: v })}
          label="🔁 الترجمة عبر الإنجليزية كوسيط (اللغة الأم ← الإنجليزية ← العربية)"
        />
      </div>

      <div className="space-y-1.5 border-t border-slate-800/70 pt-3 md:col-span-3">
        <span className="label">أسلوب ترجمة أسماء الشخصيات</span>
        <div className="flex flex-wrap gap-2 text-xs">
          {NAME_TRANSLATION_MODES.map(({ value, label }) => {
            const active = (settings.name_translation_mode ?? "standard") === value;
            return (
              <button
                key={value}
                type="button"
                disabled={!!running}
                onClick={() => saveSettings({ name_translation_mode: value })}
                className={`inline-flex items-center gap-2 rounded-xl border px-3 py-2 transition disabled:opacity-50 ${active
                  ? "border-emerald-500 bg-emerald-500/15 font-semibold text-emerald-200"
                  : "border-slate-700 bg-slate-950/70 text-slate-300 hover:border-slate-600"
                  }`}
              >
                <span className={`grid h-4 w-4 place-items-center rounded border text-[10px] ${active ? "border-emerald-400 bg-emerald-500 text-slate-950 font-bold" : "border-slate-600"}`}>
                  {active ? "✓" : ""}
                </span>
                {label}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function JobActions({ ctl, refreshJob, onStartNavigate }: { ctl: DashboardCtl; refreshJob: Props["refreshJob"]; onStartNavigate?: () => void }) {
  const { running, busy, folders, folderInput, job, start, setStopModal } = ctl;

  const handleStart = async () => {
    await start();
    onStartNavigate?.();
  };

  return (
    <div className="flex gap-2">
      {!running ? (
        <button className="btn-primary h-10 w-full px-6 md:w-auto" disabled={(!folders.length && !folderInput.trim()) || busy} onClick={handleStart}>
          ▶ بدء الترجمة (فيديو تجريبي أولاً)
        </button>
      ) : job?.status === "paused" ? (
        <>
          <button className="btn-primary h-10 px-5" onClick={() => api.post("/api/job/resume").then(refreshJob)}>
            ▶ استئناف
          </button>
          <button className="btn-danger h-10 px-4" onClick={() => setStopModal(true)}>
            ■ إيقاف
          </button>
        </>
      ) : (
        <>
          <button
            className="btn-ghost h-10 border-amber-500/40 bg-amber-500/15 px-4 text-amber-200 hover:bg-amber-500/25"
            disabled={job?.status !== "running"}
            onClick={() => api.post("/api/job/pause").then(refreshJob)}
          >
            ⏸️ إيقاف مؤقت
          </button>
          <button className="btn-danger h-10 px-5" disabled={job?.status === "stopping"} onClick={() => setStopModal(true)}>
            ■ إيقاف
          </button>
        </>
      )}
    </div>
  );
}

/* ---------- 4-3) Scan results ---------- */

function ScanChip({ className, children }: { className: string; children: ReactNode }) {
  return <span className={`rounded-full px-3 py-1 ${className}`}>{children}</span>;
}

function ScanResultsSection({ scanErr, scanned }: { scanErr: string; scanned: ScannedVideo[] | null }) {
  return (
    <section className="card space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">🔍 فحص الفيديوهات والترجمات قبل البدء</h3>
        {scanned && (
          <div className="flex flex-wrap gap-2 text-xs">
            <ScanChip className="bg-slate-800 text-slate-300">إجمالي: {scanned.length}</ScanChip>
            <ScanChip className="bg-sky-500/20 text-sky-300">مدمجة: {scanned.filter((v) => v.has_embedded_sub).length}</ScanChip>
            <ScanChip className="bg-emerald-500/20 text-emerald-300">خارجية: {scanned.filter((v) => v.has_external_sub).length}</ScanChip>
            <ScanChip className="bg-amber-500/20 text-amber-300">بدون ترجمة: {scanned.filter((v) => !v.has_embedded_sub && !v.has_external_sub).length}</ScanChip>
          </div>
        )}
      </div>

      {scanErr && <p className="text-sm text-rose-400">{scanErr}</p>}

      {scanned && (
        scanned.length === 0 ? (
          <p className="text-sm text-slate-500">لا توجد فيديوهات في هذا المجلد.</p>
        ) : (
          <div className="max-h-80 overflow-auto rounded-xl border border-slate-800">
            <table className="w-full text-xs">
              <thead className="sticky top-0 bg-slate-900 text-slate-400">
                <tr>
                  <th className="p-2 text-right font-medium">الفيديو</th>
                  <th className="p-2 text-right font-medium">الحجم</th>
                  <th className="p-2 text-right font-medium">ترجمة مدمجة</th>
                  <th className="p-2 text-right font-medium">ترجمة خارجية وصيغتها</th>
                  <th className="p-2 text-right font-medium">لغة الترجمة</th>
                </tr>
              </thead>
              <tbody>
                {scanned.map((v) => <ScannedVideoRow key={v.path} video={v} />)}
              </tbody>
            </table>
          </div>
        )
      )}
    </section>
  );
}

function ScannedVideoRow({ video: v }: { video: ScannedVideo }) {
  const extFiles = (v.subtitles ?? []).filter((x) => x.kind === "external");
  const langs = Array.from(new Set([...(v.embedded_languages ?? []), ...(v.external_languages ?? [])]));

  return (
    <tr className="border-t border-slate-800">
      <td className="max-w-xs truncate p-2 font-medium" title={v.path}>{v.name}</td>
      <td className="ltr whitespace-nowrap p-2 text-slate-400">{fmtBytes(v.size)}</td>
      <td className="p-2">
        {v.has_embedded_sub ? (
          <span className="rounded bg-sky-500/20 px-2 py-0.5 text-sky-300">
            ✓ مدمجة ({(v.embedded_formats ?? []).join(", ")})
          </span>
        ) : (
          <span className="text-slate-500">لا يوجد</span>
        )}
      </td>
      <td className="p-2">
        {v.has_external_sub ? (
          <span
            className="rounded bg-emerald-500/20 px-2 py-0.5 text-emerald-300"
            title={extFiles.map((f) => f.label).join(" | ")}
          >
            ✓ خارجية — الصيغة: {(v.external_formats ?? []).join(", ")}
          </span>
        ) : (
          <span className="text-slate-500">لا يوجد</span>
        )}
      </td>
      <td className="p-2">
        {langs.length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {langs.map((lg) => (
              <span key={lg} className="rounded bg-violet-500/20 px-2 py-0.5 text-violet-200">{lg}</span>
            ))}
          </div>
        ) : (
          <span className="text-slate-500">—</span>
        )}
      </td>
    </tr>
  );
}

/* ---------- 4-4) Missing requirements ---------- */

function IssuesSection({ issues, err, onConsent }: { issues: Issue[]; err: string; onConsent: Props["onConsent"] }) {
  return (
    <section className="card border-amber-500/40 bg-amber-500/5">
      <h3 className="mb-3 font-semibold text-amber-300">⚠ متطلبات ناقصة قبل البدء</h3>
      {err && <p className="mb-2 text-rose-400">{err}</p>}
      <ul className="space-y-2 text-sm">
        {issues.map((i) => (
          <li key={i.code} className="flex items-center justify-between gap-3">
            <span>{i.message}</span>
            {i.download && <button className="btn-ghost" onClick={() => onConsent(i.download!)}>طلب تنزيل (يتطلب موافقتك)</button>}
          </li>
        ))}
      </ul>
    </section>
  );
}

/* ---------- 4-5) Stats ---------- */

function StatsSection({ ctl }: { ctl: DashboardCtl }) {
  const { job, items, processing, by } = ctl;

  return (
    <section className="grid grid-cols-2 gap-4 md:grid-cols-5">
      <StatCard label="إجمالي الفيديوهات" value={items.length} tone="text-slate-100" sub={job?.folder ? <span className="ltr block truncate">{job.folder}</span> : "لم تبدأ مهمة"} />
      <StatCard label="غير مترجمة (انتظار)" value={by("pending").length} tone="text-amber-300" />
      <StatCard label="جاري ترجمتها" value={processing.length} tone="text-sky-300" sub={job?.eta_seconds != null ? `المتبقي الكلي ≈ ${fmtDur(job.eta_seconds)}` : undefined} />
      <StatCard label="تمت ترجمتها" value={by("done").length} tone="text-emerald-300" sub={by("skipped").length ? `${by("skipped").length} متخطاة (SRT موجود)` : undefined} />
      <StatCard label="فشلت" value={by("failed").length} tone="text-rose-300" />
    </section>
  );
}

/* ---------- 4-6) Job status & shutdown banner ---------- */

function JobStatusSection({ job }: { job: Job | null }) {
  return (
    <>
      {job && job.status !== "idle" && (
        <div className="flex items-center gap-3 text-sm text-slate-400">
          <JobBadge status={job.status} /> <span>{job.message}</span>
          {job.model && <span className="ltr mr-auto truncate text-xs text-slate-500">{job.model}</span>}
        </div>
      )}

      {job?.shutdown_scheduled && (
        <div className="card border-rose-500/50 bg-rose-500/10 text-sm font-semibold text-rose-200">
          ⚡ اكتملت ترجمة جميع المجلدات — تم تفعيل الإطفاء الإجباري للجهاز خلال 15 ثانية!
        </div>
      )}
    </>
  );
}

/* ---------- 4-7) Folder summaries ---------- */

function FolderSummariesSection({ summaries }: { summaries: FolderSummaryList }) {
  return (
    <section className="card space-y-3">
      <h3 className="font-semibold">📊 ملخص إنجاز المجلدات</h3>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {summaries.map((sm) => <FolderSummaryCard key={sm.folder} summary={sm} />)}
      </div>
    </section>
  );
}

function FolderSummaryCard({ summary: sm }: { summary: FolderSummary }) {
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => api.post("/api/open", { path: sm.folder, reveal: false }).catch(() => {})}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          api.post("/api/open", { path: sm.folder, reveal: false }).catch(() => {});
        }
      }}
      title={`انقر لفتح المجلد: ${sm.folder}`}
      className={`cursor-pointer space-y-2 rounded-xl border p-4 text-xs transition hover:brightness-110 ${sm.completed ? "border-emerald-500/40 bg-emerald-500/10 hover:border-emerald-400" : "border-slate-800 bg-slate-950/60 hover:border-slate-600"}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="truncate font-bold text-slate-100" title={sm.folder}>📁 {sm.name}</span>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${sm.completed ? "bg-emerald-500/20 text-emerald-300" : "bg-sky-500/20 text-sky-300"}`}>
          {sm.completed ? "✓ مكتمل · فتح ↗" : "⏳ قيد التنفيذ · فتح ↗"}
        </span>
      </div>
      <div className="grid grid-cols-2 gap-2 pt-1">
        <SummaryStat label="الفيديوهات المترجمة" value={`${sm.translated_videos} / ${sm.total_videos}`} valueClass="text-emerald-300" />
        <SummaryStat label="إجمالي المقاطع" value={sm.total_segments} valueClass="text-sky-300" />
        <SummaryStat label="إجمالي طول الفيديوهات" value={fmtTs(sm.total_video_duration)} valueClass="text-slate-200" ltr />
        <SummaryStat label="وقت الترجمة الكلي" value={fmtDur(sm.total_translation_time)} valueClass="text-amber-300" />
      </div>
    </div>
  );
}

function SummaryStat({ label, value, valueClass, ltr }: { label: string; value: ReactNode; valueClass: string; ltr?: boolean }) {
  return (
    <div className="rounded-lg bg-slate-900/70 p-2">
      <span className="block text-[10px] text-slate-400">{label}</span>
      <span className={`text-sm font-bold ${ltr ? "ltr block" : ""} ${valueClass}`}>{value}</span>
    </div>
  );
}

/* ---------- 4-8) Processing videos ---------- */

function ProcessingSection({ ctl }: { ctl: DashboardCtl }) {
  const { processing, job } = ctl;

  return (
    <Section title="⏳ قيد المعالجة" empty="لا يوجد فيديو قيد المعالجة" count={processing.length}>
      {processing.map((i) => <ProcessingCard key={i.id} item={i} job={job} />)}
    </Section>
  );
}

function ProcessingCard({ item: i, job }: { item: Item; job: Job | null }) {
  const pct = clampPct(i.progress);
  const stagePct = clampPct(i.stage_progress);
  const elapsed = i.started_at ? Math.max(0, Date.now() / 1000 - i.started_at) : null;

  return (
    <div className="space-y-4 rounded-2xl border border-sky-500/40 bg-gradient-to-br from-slate-900 via-sky-950/30 to-slate-900 p-5 shadow-lg shadow-sky-950/30">
      {/* Header: spinner + title + percentage + timings */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <div className="relative flex h-10 w-10 shrink-0 items-center justify-center">
            <span className="absolute inset-0 rounded-full border-2 border-sky-500/20" />
            <span className="absolute inset-0 animate-spin rounded-full border-2 border-transparent border-t-sky-400 border-r-emerald-400" />
            <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-sky-400" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="truncate text-base font-bold text-slate-100">{i.name}</span>
              {i.id === job?.test_item_id && (
                <span className="rounded-full border border-violet-400/40 bg-violet-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-violet-200">
                  🧪 فيديو تجريبي
                </span>
              )}
            </div>
            <p className="mt-0.5 text-xs text-sky-300/90">
              المرحلة الحالية: <strong>{STAGES[i.stage] ?? (i.stage || "جاري التجهيز")}</strong> ({stagePct}%)
            </p>
          </div>
        </div>

        <div className="flex items-center gap-4 text-left">
          <div className="space-y-0.5 text-xs text-slate-400">
            {elapsed != null && <div>المنقضي: <span className="text-slate-200">{fmtDur(elapsed)}</span></div>}
            <div>المتبقي: <span className="text-sky-300">≈ {fmtDur(i.eta_seconds)}</span></div>
          </div>
          <div className="rounded-xl border border-sky-500/30 bg-slate-950/70 px-3.5 py-1.5 text-center">
            <span className="ltr block text-xl font-black text-sky-300">{pct}%</span>
          </div>
        </div>
      </div>

      {/* Overall animated progress bar */}
      <div className="relative h-3 w-full overflow-hidden rounded-full bg-slate-800/90">
        <div
          className="relative h-full overflow-hidden rounded-full bg-gradient-to-l from-emerald-400 via-sky-400 to-sky-500 transition-all duration-500"
          style={{ width: `${Math.max(pct, 3)}%` }}
        >
          <div className="animate-shimmer absolute inset-0 bg-gradient-to-r from-transparent via-white/35 to-transparent" />
        </div>
      </div>

      {/* Visual stage stepper */}
      <StageSteps mode={job?.mode ?? "asr"} current={i.stage} stageProgress={i.stage_progress} />

      {/* Live telemetry: active model & line counters */}
      <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
        <TelemetryCard
          label="🤖 النموذج المنفّذ"
          value={i.active_model || job?.model || "—"}
          valueClass="ltr mt-0.5 block truncate font-semibold text-slate-200"
          title={i.active_model || job?.model || ""}
        />
        <TelemetryCard label="📝 الأسطر المكتشفة" value={i.detected_lines ?? 0} valueClass="mt-0.5 block text-base font-bold text-sky-300" />
        <TelemetryCard label="✅ تمت ترجمتها" value={i.translated_lines ?? 0} valueClass="mt-0.5 block text-base font-bold text-emerald-300" />
        <TelemetryCard label="⏳ المتبقي للترجمة" value={i.remaining_lines ?? 0} valueClass="mt-0.5 block text-base font-bold text-amber-300" />
      </div>

      {/* Live mini-log of read & translated lines */}
      <LiveLogCard log={i.live_log} />
    </div>
  );
}

function TelemetryCard({ label, value, valueClass, title }: { label: string; value: ReactNode; valueClass: string; title?: string }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-950/70 px-3 py-2 text-xs">
      <span className="block text-[11px] text-slate-500">{label}</span>
      <span className={valueClass} title={title}>{value}</span>
    </div>
  );
}

function LiveLogCard({ log }: { log?: Item["live_log"] }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-950/85 p-3">
      <div className="mb-2 flex items-center justify-between text-xs">
        <span className="font-semibold text-slate-300">📜 السجل الحي للنصوص المقروءة والمترجمة</span>
        <span className="text-[11px] text-slate-500">آخر {(log ?? []).length} سطور</span>
      </div>
      {!(log && log.length) ? (
        <p className="py-2 text-xs text-slate-500">جاري استخراج الأسطر الأولى…</p>
      ) : (
        <div className="max-h-52 space-y-1.5 overflow-auto pr-1 text-xs">
          {[...log].reverse().map((entry, idx) => (
            <LiveLogEntryRow key={`${entry.kind}-${entry.index}-${idx}`} entry={entry} />
          ))}
        </div>
      )}
    </div>
  );
}

function LiveLogEntryRow({ entry }: { entry: LiveLogEntry }) {
  return (
    <div className="rounded-lg border border-slate-800/80 bg-slate-900/70 p-2">
      <div className="mb-1 flex items-center justify-between gap-2 text-[11px] text-slate-500">
        <span className="flex items-center gap-1.5">
          <span className={`rounded px-1.5 py-0.5 font-semibold ${entry.kind === "translated" ? "bg-emerald-500/20 text-emerald-300" : "bg-sky-500/20 text-sky-300"}`}>
            {entry.kind === "translated" ? "مترجم" : "مقروء"} #{entry.index}
          </span>
        </span>
        <span className="ltr">{fmtTs(entry.start)} → {fmtTs(entry.end)}</span>
      </div>
      <p className="ltr text-left text-slate-300" dir="auto">{entry.text}</p>
      {entry.translation && (
        <p className="mt-1 border-t border-slate-800/80 pt-1 text-emerald-200" dir="auto">{entry.translation}</p>
      )}
    </div>
  );
}

/* ---------- 4-9) Items log table ---------- */

function ItemsTableSection({ ctl, onConsent }: { ctl: DashboardCtl; onConsent: Props["onConsent"] }) {
  const { items, processing, filteredItems, by, filter, setFilter } = ctl;
  const [editing, setEditing] = useState<Item | null>(null);

  const tabs: Array<[ItemFilter, string]> = [
    ["all", `الكل (${items.length})`],
    ["pending", `⏱ بانتظار الدور (${by("pending").length})`],
    ["processing", `⚡ جاري الترجمة (${processing.length})`],
    ["done", `✅ محفوظ (${by("done").length + by("skipped").length})`],
    ["failed", `❌ فشل (${by("failed").length})`],
  ];

  return (
    <section className="card space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="font-semibold">
          📋 سجل الفيديوهات وحالة الترجمة <span className="text-xs text-slate-500">({filteredItems.length} / {items.length})</span>
        </h3>
        <div className="flex flex-wrap gap-1.5 text-xs">
          {tabs.map(([k, lbl]) => (
            <button
              key={k}
              type="button"
              onClick={() => setFilter(k)}
              className={`rounded-lg border px-3 py-1 transition ${filter === k
                ? "border-emerald-500/60 bg-emerald-500/15 font-semibold text-emerald-200"
                : "border-slate-800 bg-slate-950/60 text-slate-400 hover:border-slate-700 hover:text-slate-200"
                }`}
            >
              {lbl}
            </button>
          ))}
        </div>
      </div>

      {filteredItems.length === 0 ? (
        <p className="py-4 text-sm text-slate-500">لا توجد فيديوهات في هذا التصنيف.</p>
      ) : (
        <div className="overflow-auto rounded-xl border border-slate-800">
          <table className="w-full text-xs">
            <thead className="bg-slate-900/90 text-slate-400">
              <tr>
                <th className="w-16 p-2.5 text-center font-medium">الترتيب</th>
                <th className="p-2.5 text-right font-medium">اسم الفيديو</th>
                <th className="p-2.5 text-center font-medium">الصيغة</th>
                <th className="p-2.5 text-right font-medium">الحجم</th>
                <th className="p-2.5 text-right font-medium">طول الفيديو</th>
                <th className="p-2.5 text-right font-medium">وقت الترجمة</th>
                <th className="p-2.5 text-right font-medium">النموذج</th>
                <th className="p-2.5 text-right font-medium">الحالة</th>
                <th className="p-2.5 text-right font-medium">مسار SRT</th>
                <th className="p-2.5 text-center font-medium">الترجمة</th>
              </tr>
            </thead>
            <tbody>
              {filteredItems.map((i, idx) => (
                <ItemRow key={i.id} ctl={ctl} item={i} index={idx} total={filteredItems.length} onConsent={onConsent} onEdit={setEditing} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && <SubtitleEditorModal item={editing} onClose={() => setEditing(null)} />}
    </section>
  );
}

function ItemRow({ ctl, item: i, index, total, onConsent, onEdit }: {
  ctl: DashboardCtl;
  item: Item;
  index: number;
  total: number;
  onConsent: Props["onConsent"];
  onEdit: (i: Item) => void;
}) {
  const elapsed = itemElapsedOf(i);
  const ext = videoFormatOf(i);

  return (
    <tr className={`border-t border-slate-800/80 transition hover:bg-slate-800/30 ${itemRowClassOf(i.status)}`}>
      <td className="whitespace-nowrap p-2 text-center">
        <div className="inline-flex items-center gap-1">
          <span className="w-5 text-[11px] font-semibold text-slate-400">{index + 1}</span>
          <button
            type="button"
            disabled={index === 0 || i.status === "processing"}
            onClick={() => api.post("/api/job/reorder-item", { item_id: i.id, direction: -1 })}
            className="rounded px-1 text-[10px] text-slate-400 hover:bg-slate-800 hover:text-white disabled:opacity-25"
            title="نقل للأعلى في الطابور"
          >
            ▲
          </button>
          <button
            type="button"
            disabled={index === total - 1 || i.status === "processing"}
            onClick={() => api.post("/api/job/reorder-item", { item_id: i.id, direction: 1 })}
            className="rounded px-1 text-[10px] text-slate-400 hover:bg-slate-800 hover:text-white disabled:opacity-25"
            title="نقل للأسفل في الطابور"
          >
            ▼
          </button>
        </div>
      </td>
      <td className="max-w-xs truncate p-2.5 font-medium text-slate-100" title={i.path}>
        <span className="ml-1.5 text-slate-500">🎬</span>
        {i.name}
      </td>
      <td className="p-2.5 text-center">
        <span className="ltr rounded-md border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] font-semibold text-slate-300">
          {ext}
        </span>
      </td>
      <td className="ltr whitespace-nowrap p-2.5 text-slate-400">{fmtBytes(i.size)}</td>
      <td className="ltr whitespace-nowrap p-2.5 text-slate-400">
        {i.duration && i.duration > 0 ? fmtTs(i.duration) : "—"}
      </td>
      <td className="whitespace-nowrap p-2.5">
        {elapsed != null ? (
          <span className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium ${i.status === "processing" ? "bg-sky-500/15 text-sky-300" : "bg-slate-900 text-slate-300"}`}>
            ⏱ {fmtDur(elapsed)}
          </span>
        ) : (
          <span className="text-slate-500">—</span>
        )}
      </td>
      <td className="max-w-[180px] p-2.5">
        {(i.model || i.active_model) ? (
          <span
            className="ltr block truncate rounded-md border border-slate-800 bg-slate-950/70 px-2 py-0.5 text-left text-[11px] text-slate-300"
            title={i.model || i.active_model}
          >
            🤖 {i.model || i.active_model}
          </span>
        ) : (
          <span className="text-slate-500">—</span>
        )}
      </td>
      <td className="p-2.5">
        <StatusBadgeCell item={i} onConsent={onConsent} />
      </td>
      <td className="p-2.5">
        <SrtPathCell ctl={ctl} item={i} />
      </td>
      <td className="p-2.5 text-center">
        <div className="flex flex-wrap items-center justify-center gap-1">
          <button
            type="button"
            disabled={i.status === "pending" || i.status === "processing"}
            onClick={() => onEdit(i)}
            className="whitespace-nowrap rounded-lg border border-sky-500/40 bg-sky-500/10 px-2 py-1 text-[11px] font-semibold text-sky-200 transition hover:bg-sky-500/20 disabled:cursor-not-allowed disabled:opacity-30"
            title="عرض وتعديل ملف الترجمة"
          >
            ✏️ عرض وتعديل
          </button>
          {(i.status === "failed" || i.status === "done" || i.status === "skipped") && (
            <>
              <button
                type="button"
                disabled={!!ctl.running}
                onClick={async () => {
                  try {
                    await api.post("/api/job/retry-item", { item_id: i.id });
                  } catch (e) {
                    alert((e as Error).message);
                  }
                }}
                className="whitespace-nowrap rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-2 py-1 text-[11px] font-semibold text-emerald-200 transition hover:bg-emerald-500/20 disabled:cursor-not-allowed disabled:opacity-30"
                title="إعادة ترجمة هذا الفيديو"
              >
                🔄 إعادة
              </button>
              <button
                type="button"
                disabled={!!ctl.running}
                onClick={async () => {
                  if (!confirm(`هل تريد حذف أي ترجمة سابقة أو حفظ مرحلي للفيديو "${i.name}"؟`)) return;
                  try {
                    await api.post("/api/job/clear-item", { item_id: i.id });
                  } catch (e) {
                    alert((e as Error).message);
                  }
                }}
                className="whitespace-nowrap rounded-lg border border-rose-500/40 bg-rose-500/10 px-2 py-1 text-[11px] font-semibold text-rose-200 transition hover:bg-rose-500/20 disabled:cursor-not-allowed disabled:opacity-30"
                title="حذف أي عملية ترجمة سابقة على هذا الفيديو"
              >
                🗑️ حذف
              </button>
            </>
          )}
        </div>
      </td>
    </tr>
  );
}

function StatusBadgeCell({ item: i, onConsent }: { item: Item; onConsent: Props["onConsent"] }) {
  return (
    <>
      {i.status === "pending" && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-0.5 font-semibold text-amber-300">
            <span>⏱</span> بانتظار الدور
          </span>
          {i.has_checkpoint && (
            <span className="rounded-md bg-sky-500/20 px-2 py-0.5 text-[11px] font-semibold text-sky-200" title="سيتم الاستئناف من آخر سطر مترجم دون إعادة العمل">
              🔄 {i.note || "نقطة استئناف"}
            </span>
          )}
        </div>
      )}
      {i.status === "processing" && (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-sky-400/40 bg-sky-500/15 px-2.5 py-0.5 font-semibold text-sky-200">
          <span className="h-3 w-3 animate-spin rounded-full border-2 border-sky-400/30 border-t-sky-300" />
          جاري الترجمة ({Math.round(i.progress * 100)}%)
        </span>
      )}
      {i.status === "done" && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 font-semibold text-emerald-300">
            ✓ محفوظ
          </span>
          <span className="rounded-md bg-slate-900 px-2 py-0.5 text-[11px] text-slate-300">
            📝 {i.segments} مقطع
          </span>
        </div>
      )}
      {i.status === "skipped" && (
        <span className="inline-flex items-center gap-1 rounded-full border border-slate-700 bg-slate-800/70 px-2.5 py-0.5 text-slate-300">
          ⏭ محفوظ مسبقاً
        </span>
      )}
      {i.status === "failed" && (
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1 rounded-full border border-rose-500/40 bg-rose-500/15 px-2.5 py-0.5 font-semibold text-rose-300">
            ✕ فشل
          </span>
          <p className="max-w-xs break-words text-[11px] text-rose-300/90">{i.error || "خطأ غير معروف"}</p>
          {i.needs_download && (
            <button className="btn-ghost px-2 py-0.5 text-[11px]" onClick={() => onConsent(i.needs_download!)}>
              طلب تنزيل
            </button>
          )}
        </div>
      )}
    </>
  );
}

function SrtPathCell({ ctl, item: i }: { ctl: DashboardCtl; item: Item }) {
  const { copiedId, running, copyPath, restoreFolderSrts, deleteVideoBackup, forceRetranslate } = ctl;

  return (
    <div className="flex items-center gap-1.5">
      <button
        type="button"
        onClick={() => copyPath(i.id, i.srt_path)}
        title="اضغط لنسخ مسار ملف SRT"
        className="ltr max-w-[260px] truncate rounded-lg border border-slate-800 bg-slate-950/70 px-2 py-1 text-left text-[11px] text-slate-300 transition hover:border-emerald-500/50 hover:text-emerald-200"
      >
        {copiedId === i.id ? "✓ تم النسخ!" : `📋 ${i.srt_path}`}
      </button>
      <button
        type="button"
        title="فتح مجلد الحفظ"
        className="btn-ghost shrink-0 px-2.5 py-1 text-[11px]"
        onClick={() => api.post("/api/open", { path: i.status === "done" || i.status === "skipped" ? i.srt_path : i.path, reveal: true })}
      >
        📂 فتح
      </button>
      {i.has_backup && i.folder && (
        <>
          <button
            type="button"
            title="استرجاع ملف SRT من قاعدة بيانات المجلد"
            className="btn-ghost shrink-0 px-2 py-1 text-[11px] text-amber-200 hover:border-amber-500/50"
            onClick={() => restoreFolderSrts(i.folder!, i.name)}
          >
            ♻️
          </button>
          <button
            type="button"
            title="حذف الترجمة المحفوظة في قاعدة البيانات لهذا الفيديو"
            className="btn-ghost shrink-0 px-2 py-1 text-[11px] text-rose-300 hover:border-rose-500/50"
            onClick={() => deleteVideoBackup(i.folder!, i.name)}
          >
            🗑️
          </button>
        </>
      )}
      {!running && (
        <button
          type="button"
          title="إجبار إعادة الترجمة وحذف الترجمة السابقة لهذا الفيديو"
          className="btn-ghost shrink-0 px-2 py-1 text-[11px] text-sky-300 hover:border-sky-500/50"
          onClick={() => forceRetranslate(i)}
        >
          🔄
        </button>
      )}
    </div>
  );
}

/* ---------- 4-10) Stop options modal ---------- */

function StopModalContent({ job, refreshJob, onClose }: { job: Job | null; refreshJob: Props["refreshJob"]; onClose: () => void }) {
  return (
    <Modal title="⏸️ خيارات إيقاف المهمة" onClose={onClose}>
      <div className="space-y-3 text-sm">
        <p className="text-xs text-slate-400">اختر كيف ترغب في إيقاف عملية الترجمة الجارية:</p>

        {job?.status !== "paused" && (
          <StopOption
            icon="⏸️"
            tone="amber"
            title="إيقاف مؤقت مع إمكانية الاستئناف"
            desc="يُجمّد المعالجة مؤقتاً مع الاحتفاظ بكامل التقدم لتتمكن من الاستئناف لاحقاً بضغطة زر."
            onClick={async () => { await api.post("/api/job/pause"); onClose(); refreshJob(); }}
          />
        )}

        <StopOption
          icon="🏁"
          tone="sky"
          title="الانتهاء من ترجمة الفيديو الحالي والتوقف عن متابعة الترجمة"
          desc="يُكمل الفيديو الجاري حالياً ويحفظ ملف الـ SRT الخاص به ثم يتوقف دون الانتقال لباقي الطابور."
          onClick={async () => { await api.post("/api/job/stop?mode=after_current"); onClose(); refreshJob(); }}
        />

        <StopOption
          icon="🛑"
          tone="rose"
          title="إيقاف المهمة الجارية فوراً بشكل إجباري"
          desc="يُنهي العملية الجارية فوراً دون حفظ الفيديو الحالي غير المكتمل."
          onClick={async () => { await api.post("/api/job/stop?mode=immediate"); onClose(); refreshJob(); }}
        />

        <div className="flex justify-end pt-1">
          <button className="btn-ghost" onClick={onClose}>تراجع</button>
        </div>
      </div>
    </Modal>
  );
}

function StopOption({ icon, tone, title, desc, onClick }: { icon: string; tone: StopTone; title: string; desc: string; onClick: () => void }) {
  const t = STOP_TONES[tone];
  return (
    <button
      type="button"
      className={`flex w-full items-start gap-3 rounded-xl border p-3.5 text-right transition ${t.box}`}
      onClick={onClick}
    >
      <span className="text-xl">{icon}</span>
      <div>
        <div className={`font-bold ${t.title}`}>{title}</div>
        <div className={`mt-0.5 text-xs ${t.desc}`}>{desc}</div>
      </div>
    </button>
  );
}

/* ================================================================
 * 5) Shared small components
 * ================================================================ */

function JobBadge({ status }: { status: Job["status"] }) {
  const { className, label } = JOB_STATUS_STYLES[status] ?? JOB_STATUS_STYLES.idle;
  return <span className={`rounded-full px-3 py-1 text-xs font-semibold ${className}`}>{label}</span>;
}

function StageSteps({ mode, current, stageProgress }: { mode: string; current: string; stageProgress: number }) {
  const steps = mode === "ocr" ? ["ocr", "translate", "write"] : ["extract", "transcribe", "translate", "write"];
  const idx = steps.indexOf(current);
  const pct = clampPct(stageProgress);

  return (
    <div className={`grid gap-2.5 ${steps.length === 4 ? "sm:grid-cols-4" : "sm:grid-cols-3"}`}>
      {steps.map((s, k) => {
        const done = idx > k || current === "done";
        const active = k === idx;
        return (
          <div
            key={s}
            className={`space-y-2 rounded-xl border p-3 transition ${done
              ? "border-emerald-500/40 bg-emerald-500/10"
              : active
                ? "border-sky-400/70 bg-sky-500/15 shadow-sm shadow-sky-500/20"
                : "border-slate-800 bg-slate-950/60 opacity-60"
              }`}
          >
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="flex items-center gap-2 font-semibold">
                {done ? (
                  <span className="grid h-5 w-5 place-items-center rounded-full bg-emerald-500 text-[11px] font-bold text-slate-950">✓</span>
                ) : active ? (
                  <span className="h-4 w-4 animate-spin rounded-full border-2 border-sky-400/30 border-t-sky-300" />
                ) : (
                  <span className="grid h-5 w-5 place-items-center rounded-full border border-slate-700 text-[10px] text-slate-400">{k + 1}</span>
                )}
                <span className={done ? "text-emerald-200" : active ? "text-sky-100" : "text-slate-400"}>
                  {STAGES[s]}
                </span>
              </span>
              <span className={`ltr text-[11px] font-semibold ${done ? "text-emerald-300" : active ? "text-sky-300" : "text-slate-500"}`}>
                {done ? "100%" : active ? `${pct}%` : "انتظار"}
              </span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
              <div
                className={`h-full rounded-full transition-all duration-500 ${done ? "w-full bg-emerald-400" : active ? "bg-sky-400" : "w-0"
                  }`}
                style={active ? { width: `${Math.max(pct, 6)}%` } : undefined}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}

function Section({ title, empty, count, children }: { title: string; empty: string; count: number; children: ReactNode }) {
  return (
    <section className="card">
      <h3 className="mb-3 font-semibold">{title} <span className="text-xs text-slate-500">({count})</span></h3>
      {count > 0 ? <div className="space-y-3">{children}</div> : <p className="text-sm text-slate-500">{empty}</p>}
    </section>
  );
}

/* ================================================================
 * 6) Main component
 * ================================================================ */

export default function Dashboard({
  job, settings, saveSettings, onConsent, refreshJob, onReloadSettings,
  view = "all", status, caps, onOpenModelSetup, onStartNavigate, onOpenOutputSettings,
}: Props) {
  const ctl = useDashboard({ job, settings, refreshJob, onReloadSettings });
  const [optsModal, setOptsModal] = useState(false);
  const showPaths = view === "all" || view === "paths";
  const showProgress = view === "all" || view === "progress";

  const llmReady = status?.status === "connected" || status?.status === "ready";
  const asrReady = !!(caps?.asr_backends.length);
  const ocrReady = settings.ocr_engine === "unlimited_ocr2" || !!(caps?.ocr_engines.length);

  return (
    <div className="space-y-6">
      {showPaths && (
        <>
          {/* ---- Model Readiness Strip ---- */}
          <section className="card flex flex-wrap items-center justify-between gap-3 border-slate-800 bg-slate-900/70 p-4">
            <div className="grid flex-1 gap-2.5 sm:grid-cols-3">
              <div className={`flex items-center gap-2.5 rounded-xl border px-3 py-2 text-xs ${llmReady ? "border-emerald-500/30 bg-emerald-500/5" : "border-rose-500/30 bg-rose-500/5"}`}>
                <span className="text-lg">🤖</span>
                <div className="min-w-0">
                  <div className="font-semibold text-slate-200">نموذج الترجمة</div>
                  <div className={`truncate text-[11px] ${llmReady ? "text-emerald-300" : "text-rose-300"}`}>
                    {llmReady ? (status?.models?.[0] || settings.api_model || "جاهز") : "غير متصل"}
                  </div>
                </div>
              </div>
              <div className={`flex items-center gap-2.5 rounded-xl border px-3 py-2 text-xs ${asrReady ? "border-emerald-500/30 bg-emerald-500/5" : "border-amber-500/30 bg-amber-500/5"}`}>
                <span className="text-lg">🎙️</span>
                <div className="min-w-0">
                  <div className="font-semibold text-slate-200">تفريغ الصوت</div>
                  <div className={`truncate text-[11px] ${asrReady ? "text-emerald-300" : "text-amber-300"}`}>
                    {asrReady ? `${settings.asr_backend} (${settings.whisper_model})` : "غير مثبّت"}
                  </div>
                </div>
              </div>
              <div className={`flex items-center gap-2.5 rounded-xl border px-3 py-2 text-xs ${ocrReady ? "border-emerald-500/30 bg-emerald-500/5" : "border-amber-500/30 bg-amber-500/5"}`}>
                <span className="text-lg">🖼️</span>
                <div className="min-w-0">
                  <div className="font-semibold text-slate-200">قراءة المطبوعة (OCR)</div>
                  <div className={`truncate text-[11px] ${ocrReady ? "text-emerald-300" : "text-amber-300"}`}>
                    {ocrReady ? (settings.ocr_engines?.join(" + ") || settings.ocr_engine) : "غير مثبّت"}
                  </div>
                </div>
              </div>
            </div>
            {onOpenModelSetup && (
              <button
                type="button"
                onClick={onOpenModelSetup}
                className="btn-ghost shrink-0 border-sky-500/40 bg-sky-500/10 px-4 py-2 text-xs font-semibold text-sky-200 hover:bg-sky-500/20"
              >
                ⚙️ تهيئة النموذج
              </button>
            )}
          </section>

          {/* ---- job setup ---- */}
          <section className="card space-y-5">
            <FolderQueueSection ctl={ctl} />
            <JobSettingsSection ctl={ctl} settings={settings} saveSettings={saveSettings} refreshJob={refreshJob} onStartNavigate={onStartNavigate} />
          </section>

          {(ctl.scanErr || ctl.scanned) && <ScanResultsSection scanErr={ctl.scanErr} scanned={ctl.scanned} />}

          {ctl.scanned && ctl.items.length > 0 && <ItemsTableSection ctl={ctl} onConsent={onConsent} />}

          {(ctl.issues.length > 0 || ctl.err) && (
            <IssuesSection issues={ctl.issues} err={ctl.err} onConsent={onConsent} />
          )}
        </>
      )}

      {showProgress && (
        <>
          <section className="card flex flex-wrap items-center justify-between gap-3 p-4">
            <JobActions ctl={ctl} refreshJob={refreshJob} />
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
              <span className="rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1">
                {settings.source_mode === "ocr" ? "🖼️ قراءة الترجمة المطبوعة" : "🎙️ تفريغ الصوت إلى نص"}
              </span>
              <span className="rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1">
                {settings.source_language} ← {settings.target_language}
              </span>
              <button
                type="button"
                disabled={!!ctl.running}
                onClick={() => setOptsModal(true)}
                className="btn-ghost px-3 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-40"
                title={ctl.running ? "لا يمكن تعديل الخيارات أثناء تشغيل الترجمة" : "تعديل طريقة استخراج النص واللغات"}
              >
                ⚙️ خيارات الاستخراج واللغة
              </button>
              {onOpenOutputSettings && (
                <button
                  type="button"
                  onClick={onOpenOutputSettings}
                  className="btn-ghost border-sky-500/40 bg-sky-500/10 px-3 py-1.5 text-xs text-sky-200 hover:bg-sky-500/20"
                  title="إعدادات الترجمة والمخرجات وبرومبت الترجمة والوسيط الإنجليزي"
                >
                  ✍️ الترجمة والمخرجات
                </button>
              )}
            </div>
          </section>

          <StatsSection ctl={ctl} />

          <JobStatusSection job={ctl.job} />

          {job?.folder_summaries && job.folder_summaries.some((s) => s.completed) && (
            <FolderSummariesSection summaries={job.folder_summaries} />
          )}

          <ProcessingSection ctl={ctl} />

          <section className="card border-rose-500/30 bg-rose-500/5 p-4">
            <Toggle
              checked={!!settings.shutdown_on_complete}
              onChange={(v) => saveSettings({ shutdown_on_complete: v })}
              label="⚡ إطفاء جهاز الكمبيوتر إجبارياً وإغلاق أي برامج عند الانتهاء من عملية الترجمة بالكامل"
            />
            <p className="mt-1 text-[11px] text-rose-300/80">
              تنبيه: سيتم إغلاق جميع البرامج وإطفاء الجهاز تلقائياً بعد 15 ثانية من اكتمال جميع المجلدات في الطابور.
            </p>
          </section>

          <ItemsTableSection ctl={ctl} onConsent={onConsent} />
        </>
      )}

      {optsModal && (
        <Modal title="⚙️ خيارات طريقة استخراج النص واللغة" wide onClose={() => setOptsModal(false)}>
          <JobSettingsSection ctl={ctl} settings={settings} saveSettings={saveSettings} refreshJob={refreshJob} hideActions />
          <div className="mt-4 flex justify-end">
            <button type="button" className="btn-primary px-5 py-1.5 text-xs" onClick={() => setOptsModal(false)}>تم</button>
          </div>
        </Modal>
      )}

      {ctl.stopModal && (
        <StopModalContent job={job} refreshJob={refreshJob} onClose={() => ctl.setStopModal(false)} />
      )}
    </div>
  );
}
