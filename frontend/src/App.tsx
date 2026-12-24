import { useCallback, useEffect, useState } from "react";
import { api, ENGINE, type Capabilities, type Job, type ModelStatus, type Settings, type SystemInfo } from "./api";
import { usePoll } from "./hooks";
import Dashboard from "./components/Dashboard";
import SettingsPage from "./components/SettingsPage";
import AuditLog from "./components/AuditLog";
import AboutPage from "./components/AboutPage";
import ConsentModal from "./components/ConsentModal";
import PreviewModal from "./components/PreviewModal";
import SubtitleChoiceModal from "./components/SubtitleChoiceModal";
import { Modal, StatusPill } from "./components/ui";

type Tab = "paths" | "translation" | "model" | "log" | "about";

const NAV: { key: Tab; icon: string; title: string; sub: string }[] = [
  { key: "paths", icon: "📂", title: "إعداد المسارات", sub: "المجلدات · الفحص · التشغيل" },
  { key: "translation", icon: "🌐", title: "الترجمة", sub: "الإحصائيات · قيد المعالجة · السجل · الإعدادات" },
  { key: "model", icon: "🧠", title: "تهيئة النموذج", sub: "LLM · llama-server · Whisper" },
  { key: "log", icon: "📜", title: "السجل", sub: "سجل العمليات والتدقيق" },
  { key: "about", icon: "ℹ️", title: "عن البرنامج", sub: "الإصدار والتقنيات" },
];

export default function App() {
  const [tab, setTab] = useState<Tab>("paths");
  const [settings, setSettings] = useState<Settings | null>(null);
  const [system, setSystem] = useState<SystemInfo | null>(null);
  const [caps, setCaps] = useState<Capabilities | null>(null);
  const [consentItem, setConsentItem] = useState<string | null>(null);
  const [outputSettingsModal, setOutputSettingsModal] = useState(false);

  const [health, healthErr] = usePoll(() => api.get<{ ok: boolean }>("/api/health"), 3000);
  const online = !!health && !healthErr;
  const [job, , refreshJob] = usePoll(() => api.get<Job>("/api/job"), 1000);
  const [status, , refreshStatus] = usePoll(() => api.get<ModelStatus>("/api/models/status"), 4000);

  const loadStatic = useCallback(() => {
    api.get<Settings>("/api/settings").then(setSettings).catch(() => {});
    api.get<SystemInfo>("/api/system").then(setSystem).catch(() => {});
    api.get<Capabilities>("/api/capabilities").then(setCaps).catch(() => {});
  }, []);
  useEffect(() => { if (online) loadStatic(); }, [online, loadStatic]);

  const saveSettings = async (patch: Partial<Settings>) => {
    setSettings(await api.put<Settings>("/api/settings", patch));
    refreshStatus();
    if ("ffmpeg_path" in patch || "hf_cache_dir" in patch || "whisper_model_dir" in patch || "asr_backend" in patch) {
      api.get<Capabilities>("/api/capabilities").then(setCaps);
    }
  };

  if (!online || !settings) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-4 text-center">
        <div className="h-12 w-12 animate-spin rounded-full border-4 border-slate-700 border-t-emerald-500" />
        <p className="text-lg">جاري تشغيل محرك المعالجة المحلي…</p>
        <p className="ltr text-xs text-slate-500">{ENGINE} {healthErr && `— ${healthErr}`}</p>
      </div>
    );
  }

  const running = job?.status === "running" || job?.status === "paused";
  const current = NAV.find((n) => n.key === tab)!;

  return (
    <div className="flex h-full">
      {/* ---------- Sidebar ---------- */}
      <aside className="flex w-64 shrink-0 flex-col border-l border-slate-800 bg-slate-950/80">
        <div className="flex items-center gap-3 border-b border-slate-800 px-5 py-4">
          <span className="grid h-10 w-10 place-items-center rounded-xl bg-gradient-to-br from-emerald-400 to-emerald-600 text-lg font-black text-slate-950 shadow-lg shadow-emerald-500/20">ت</span>
          <div>
            <h1 className="font-bold leading-tight">SubtitleGen</h1>
            <p className="text-[11px] text-slate-400">مترجم الفيديو المحلي</p>
          </div>
        </div>
        <nav className="flex-1 space-y-1 p-3">
          {NAV.map((n) => (
            <button key={n.key} onClick={() => setTab(n.key)}
              className={`group flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-right transition ${tab === n.key ? "bg-emerald-500/10 text-white ring-1 ring-emerald-500/40" : "text-slate-400 hover:bg-slate-900 hover:text-white"}`}>
              <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-lg text-base ${tab === n.key ? "bg-emerald-500/20" : "bg-slate-900 group-hover:bg-slate-800"}`}>{n.icon}</span>
              <span className="min-w-0">
                <span className="block text-sm font-semibold">{n.title}</span>
                <span className="block truncate text-[10px] text-slate-500">{n.sub}</span>
              </span>
              {n.key === "translation" && running && <span className="mr-auto h-2 w-2 animate-pulse rounded-full bg-emerald-400" />}
            </button>
          ))}
        </nav>
        <div className="space-y-2 border-t border-slate-800 p-3 text-xs">
          {status && <StatusPill status={status.status} label="Local API" />}
          {system?.netguard && <div className="rounded-lg border border-emerald-700/50 bg-emerald-900/20 px-3 py-1.5 text-emerald-300" title="أي اتصال خارجي محظور إلا بموافقتك">🛡️ الشبكة محمية</div>}
          <div className="text-[10px] text-slate-500">{system?.os} · v{system?.version} {system && `· 👤 ${system.user}`}</div>
        </div>
      </aside>

      {/* ---------- Content ---------- */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-3 border-b border-slate-800 bg-slate-900/60 px-6 py-3 backdrop-blur">
          <span className="text-xl">{current.icon}</span>
          <div>
            <h2 className="font-bold leading-tight">{current.title}</h2>
            <p className="text-[11px] text-slate-400">{current.sub}</p>
          </div>
          {running && (
            <button onClick={() => setTab("translation")} className="mr-auto rounded-full border border-emerald-500/40 bg-emerald-500/10 px-3 py-1 text-xs text-emerald-300">
              ● مهمة ترجمة قيد التشغيل{job?.status === "paused" ? " (متوقفة مؤقتاً)" : ""}
            </button>
          )}
        </header>

        <main className="flex-1 overflow-auto p-6">
          {tab === "paths" && (
            <Dashboard
              view="paths"
              job={job}
              settings={settings}
              saveSettings={saveSettings}
              onConsent={setConsentItem}
              refreshJob={refreshJob}
              onReloadSettings={loadStatic}
              status={status}
              caps={caps}
              onOpenModelSetup={() => setTab("model")}
              onStartNavigate={() => setTab("translation")}
            />
          )}
          {tab === "translation" && (
            <Dashboard
              view="progress"
              job={job}
              settings={settings}
              saveSettings={saveSettings}
              onConsent={setConsentItem}
              refreshJob={refreshJob}
              onReloadSettings={loadStatic}
              onOpenOutputSettings={() => setOutputSettingsModal(true)}
            />
          )}
          {tab === "model" && <SettingsPage view="model" settings={settings} saveSettings={saveSettings} status={status} caps={caps} onConsent={setConsentItem} />}
          {tab === "log" && <AuditLog />}
          {tab === "about" && <AboutPage system={system} />}
        </main>

        <footer className="flex justify-between border-t border-slate-800 px-6 py-2 text-[11px] text-slate-500">
          <span>{system?.machine}</span>
          <span className="ltr">{system?.data_dir}</span>
        </footer>
      </div>

      {outputSettingsModal && (
        <Modal title="✍️ إعدادات الترجمة والمخرجات" wide onClose={() => setOutputSettingsModal(false)}>
          <SettingsPage view="translation" settings={settings} saveSettings={saveSettings} status={status} caps={caps} onConsent={setConsentItem} />
        </Modal>
      )}
      {consentItem && <ConsentModal itemId={consentItem} onClose={(done) => { setConsentItem(null); if (done) loadStatic(); }} />}
      {job?.status === "awaiting_subtitle_choice" && job.subtitle_prompt && (
        <SubtitleChoiceModal prompt={job.subtitle_prompt} onDone={refreshJob} />
      )}
      {job?.status === "awaiting_approval" && job.preview && <PreviewModal job={job} onDone={refreshJob} />}
    </div>
  );
}
