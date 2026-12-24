import { useEffect, useState } from "react";
import { api, fmtBytes, LANGS, pickFile, pickFolder, type APITestResult, type ASRValidation, type Capabilities, type CatalogItem, type GGUFValidation, type ModelStatus, type RuntimeInfo, type Settings } from "../api";
import { usePoll } from "../hooks";
import { Field, Modal, ProgressBar, StatusPill, Toggle } from "./ui";
import { LlamaServerCard } from "./LlamaServerCard";
import { OcrRoiPicker } from "./OcrRoiPicker";

type Local = { gguf: { name: string; path: string; size: number }[]; hf: { id: string; size: number; kind: string; complete: boolean }[]; hf_cache: string };

const PRESETS: [string, string][] = [
  ["llama.cpp server", "http://localhost:8080/v1"], ["Ollama", "http://localhost:11434/v1"],
  ["LM Studio", "http://localhost:1234/v1"], ["مخصص :8000", "http://localhost:8000/v1"],
];

type Props = { settings: Settings; saveSettings: (p: Partial<Settings>) => Promise<void>; status: ModelStatus | null; caps: Capabilities | null; onConsent: (id: string) => void; view?: "translation" | "model" };

export default function SettingsPage({ settings: s, saveSettings: save, status, caps, onConsent, view = "model" }: Props) {
  const showModel = view === "model";
  const showTranslation = view === "translation";
  const [modelPanel, setModelPanel] = useState<"none" | "translator" | "asr" | "ocr" | "tools">("none");
  const [local, setLocal] = useState<Local | null>(null);
  const [catalog, setCatalog] = useState<CatalogItem[]>([]);
  const [draft, setDraft] = useState(s);
  const [asrVal, setAsrVal] = useState<ASRValidation | null>(null);
  const [asrChecking, setAsrChecking] = useState(false);
  const [ggufVal, setGgufVal] = useState<GGUFValidation | null>(null);
  const [ggufChecking, setGgufChecking] = useState(false);
  const [apiRes, setApiRes] = useState<APITestResult | null>(null);
  const [apiChecking, setApiChecking] = useState(false);
  const [ejectMsg, setEjectMsg] = useState("");
  const [ejectTone, setEjectTone] = useState<"info" | "ok" | "warn" | "err">("info");
  const [ejecting, setEjecting] = useState(false);
  const [switchPending, setSwitchPending] = useState<{ kind: "gguf" | "hf"; newPath: string; newLabel: string } | null>(null);
  const [promptModal, setPromptModal] = useState(false);
  const [promptText, setPromptText] = useState("");
  const [defaultPromptText, setDefaultPromptText] = useState("");
  const [promptSaving, setPromptSaving] = useState(false);
  const [promptMsg, setPromptMsg] = useState("");
  const [runtime, , refreshRuntime] = usePoll(() => api.get<RuntimeInfo>("/api/models/runtime"), 3000);

  const openPromptModal = async () => {
    setPromptMsg("");
    setPromptModal(true);
    try {
      const r = await api.get<{ default_prompt: string; active_prompt: string; is_custom: boolean }>("/api/translation/prompt");
      setDefaultPromptText(r.default_prompt);
      setPromptText(r.active_prompt);
    } catch (e) {
      setPromptMsg((e as Error).message);
    }
  };

  const notify = (msg: string, tone: "info" | "ok" | "warn" | "err" = "info") => {
    setEjectMsg(msg); setEjectTone(tone);
  };

  const ejectModel = async (target: "translator" | "asr" | "ocr" | "all", label?: string) => {
    setEjecting(true);
    notify(`🟠 جاري إخراج ${label ? `النموذج (${label})` : "النموذج"} وتحرير الذاكرة…`, "warn");
    try {
      const r = await api.post<{ ok: boolean; ejected: string[]; message: string }>("/api/models/eject", { target });
      notify(r.ejected.length ? `✅ تم إخراج ${label ? `النموذج (${label})` : "النموذج"} وتحرير الذاكرة (RAM/VRAM) بنجاح.` : r.message, "ok");
      refreshRuntime();
    } catch (e) {
      notify(e instanceof Error ? e.message : String(e), "err");
    } finally {
      setEjecting(false);
    }
  };

  const loadModelNow = async (target: "translator" | "asr", label?: string) => {
    setEjecting(true);
    notify(`🔵 جاري استدعاء وتحميل ${label ? `النموذج (${label})` : "النموذج الجديد"} في الذاكرة…`, "info");
    try {
      const r = await api.post<{ ok: boolean; label: string; message: string }>("/api/models/load", { target });
      notify(`🟢 النموذج (${r.label}) يعمل حالياً في الذاكرة وجاهز للترجمة.`, "ok");
      refreshRuntime();
    } catch (e) {
      notify(`✕ فشل تحميل النموذج: ${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setEjecting(false);
    }
  };

  const onSelectGguf = (newPath: string) => {
    if (!newPath) { save({ gguf_model_path: "" }); return; }
    const shortName = newPath.split(/[\\/]/).pop() || newPath;
    if (runtime?.translator.loaded && runtime.translator.backend === "llama_cpp" && s.gguf_model_path && s.gguf_model_path !== newPath) {
      setSwitchPending({ kind: "gguf", newPath, newLabel: shortName });
    } else {
      save({ gguf_model_path: newPath });
      notify(`📌 تم تحديد النموذج (${shortName}) — اضغط "تحميل الآن" لتشغيله في الذاكرة أو سيُحمّل تلقائياً عند بدء الترجمة.`, "info");
    }
  };
  useEffect(() => setDraft(s), [s]);
  const loadLocal = () => api.get<Local>("/api/models/local").then(setLocal).catch(() => { });
  useEffect(() => { loadLocal(); api.get<CatalogItem[]>("/api/downloads/catalog").then(setCatalog).catch(() => { }); }, [s.gguf_dir, s.hf_cache_dir]);

  const checkGguf = async (pathOverride?: string) => {
    const p = (pathOverride ?? draft.gguf_model_path ?? "").trim();
    if (!p) { setGgufVal(null); return; }
    setGgufChecking(true);
    try {
      setGgufVal(await api.post<GGUFValidation>("/api/models/validate-gguf", { path: p }));
    } catch (e) {
      setGgufVal({
        valid: false, path: p, name: "", size_bytes: 0, gguf_version: null,
        llama_cpp_installed: false, code: "error", message: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setGgufChecking(false);
    }
  };

  const checkApi = async (baseOverride?: string) => {
    const base = (baseOverride ?? draft.api_base ?? "").trim();
    setApiChecking(true);
    try {
      const res = await api.post<APITestResult>("/api/models/test-api", {
        api_base: base, api_key: draft.api_key, api_model: draft.api_model,
      });
      setApiRes(res);
      if (res.ok && res.models.length === 1 && res.models[0] !== draft.api_model) {
        setDraft((d) => ({ ...d, api_model: res.models[0] }));
        await save({ api_model: res.models[0] });
      }
    } catch (e) {
      setApiRes({
        ok: false, status: "disconnected", latency_ms: null, models: [],
        selected_model_found: false, detail: "", message: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setApiChecking(false);
    }
  };

  useEffect(() => {
    if (s.translator_backend === "llama_cpp" && s.gguf_model_path.trim()) {
      checkGguf(s.gguf_model_path);
    } else {
      setGgufVal(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [s.gguf_model_path, s.translator_backend]);

  const checkAsrDir = async (pathOverride?: string, loadTest = false) => {
    const targetPath = (pathOverride ?? draft.whisper_model_dir ?? "").trim();
    if (!targetPath) { setAsrVal(null); return; }
    setAsrChecking(true);
    try {
      const r = await api.post<ASRValidation>("/api/asr/validate", {
        path: targetPath,
        backend: s.asr_backend,
        model: s.whisper_model,
        device: s.whisper_device,
        load_test: loadTest,
      });
      setAsrVal(r);
    } catch (e) {
      setAsrVal({
        valid: false, input_path: targetPath, resolved_path: null, backend: s.asr_backend,
        code: "error", message: e instanceof Error ? e.message : String(e),
        detected_files: [], missing_files: [], size_bytes: 0, discovered_models: [],
      });
    } finally {
      setAsrChecking(false);
    }
  };

  useEffect(() => {
    if (s.whisper_model_dir.trim()) {
      checkAsrDir(s.whisper_model_dir, false);
    } else {
      setAsrVal(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [s.whisper_model_dir, s.asr_backend, s.whisper_model]);

  const text = (k: keyof Settings, ltr = true) => ({
    className: `input ${ltr ? "ltr text-left" : ""}`,
    value: String(draft[k] ?? ""),
    onChange: (e: { target: { value: string } }) => setDraft({ ...draft, [k]: e.target.value }),
    onBlur: () => draft[k] !== s[k] && save({ [k]: draft[k] } as Partial<Settings>),
  });
  const num = (k: keyof Settings, step = 1) => ({
    type: "number", step, className: "input ltr text-left", value: Number(draft[k]),
    onChange: (e: { target: { value: string } }) => setDraft({ ...draft, [k]: Number(e.target.value) }),
    onBlur: () => draft[k] !== s[k] && save({ [k]: draft[k] } as Partial<Settings>),
  });

  return (
    <div className="grid gap-6 xl:grid-cols-2">
      {showModel && (
        <>
          {/* ---------- Readiness Summary Card ---------- */}
          <section className="card space-y-3 border-emerald-500/20 bg-gradient-to-br from-slate-900 via-slate-900 to-emerald-950/15 xl:col-span-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-base font-bold">📊 ملخص جاهزية النماذج والنظام</h3>
                <p className="text-xs text-slate-400">نظرة سريعة على حالة كل محرك قبل بدء الترجمة.</p>
              </div>
              {status && <StatusPill status={status.status} label="حالة المترجم" />}
            </div>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
                <div className="text-slate-400">🤖 نموذج الترجمة</div>
                <div className="mt-1 truncate font-semibold text-slate-100 ltr text-left">
                  {s.translator_backend === "openai"
                    ? (apiRes?.models?.[0] || status?.models?.[0] || s.api_model || "بانتظار التحقق")
                    : s.translator_backend === "llama_cpp"
                      ? (s.gguf_model_path ? s.gguf_model_path.split(/[\\/]/).pop() : "غير محدد")
                      : (s.hf_model_id || "غير محدد")}
                </div>
                <div className={`mt-1 text-[11px] ${status?.status === "connected" || status?.status === "ready" ? "text-emerald-400" : "text-rose-400"}`}>
                  {status?.status === "connected" || status?.status === "ready" ? "● جاهز للعمل" : "○ غير متصل"}
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
                <div className="text-slate-400">🎙️ تفريغ الصوت (ASR)</div>
                <div className="mt-1 truncate font-semibold text-slate-100">{s.asr_backend} · {s.whisper_model}</div>
                <div className={`mt-1 text-[11px] ${caps?.asr_backends.length ? "text-emerald-400" : "text-amber-400"}`}>
                  {caps?.asr_backends.length ? "● جاهز للعمل" : "○ غير مثبّت"}
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
                <div className="text-slate-400">🖼️ قراءة المطبوعة (OCR)</div>
                <div className="mt-1 truncate font-semibold text-slate-100">{(s.ocr_engines?.length ? s.ocr_engines.join(" + ") : s.ocr_engine)}</div>
                <div className={`mt-1 text-[11px] ${(s.ocr_engine === "unlimited_ocr2" || caps?.ocr_engines.length) ? "text-emerald-400" : "text-amber-400"}`}>
                  {(s.ocr_engine === "unlimited_ocr2" || caps?.ocr_engines.length) ? "● جاهز للعمل" : "○ غير مثبّت"}
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
                <div className="text-slate-400">🧰 FFmpeg</div>
                <div className="mt-1 truncate font-semibold text-slate-100">{caps?.ffmpeg.path ? "مثبّت ومتاح" : "غير موجود"}</div>
                <div className={`mt-1 text-[11px] ${caps?.ffmpeg.path ? "text-emerald-400" : "text-rose-400"}`}>
                  {caps?.ffmpeg.path ? "● جاهز للعمل" : "○ يتطلب ضبط المسار"}
                </div>
              </div>
            </div>
          </section>

          <section className="card space-y-4 xl:col-span-2">
            <div>
              <h3 className="text-base font-bold">🎛️ اختر المكوّن الذي تريد تهيئته</h3>
              <p className="text-xs text-slate-400">تبقى خيارات التهيئة مخفية للحفاظ على بساطة الواجهة وتظهر فقط عند اختيار المكوّن المطلوب.</p>
            </div>
            <div className="grid gap-3 md:grid-cols-4">
              {([
                ["translator", "🤖", "نموذج الترجمة (LLM)", s.translator_backend === "openai" ? "API محلي" : s.translator_backend === "llama_cpp" ? "GGUF / llama-server" : "Transformers"],
                ["asr", "🎙️", "نموذج الصوت (Whisper)", `${s.asr_backend} · ${s.whisper_model}`],
                ["ocr", "🖼️", "محرك OCR (المطبوعة)", (s.ocr_engines?.length ? s.ocr_engines.join(" + ") : s.ocr_engine)],
                ["tools", "🧰", "FFmpeg والحزم", caps?.ffmpeg.path ? "FFmpeg جاهز" : "يتطلب ضبط"],
              ] as const).map(([key, icon, title, sub]) => {
                const active = modelPanel === key;
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setModelPanel(active ? "none" : key)}
                    className={`flex flex-col items-start gap-1 rounded-xl border p-4 text-right transition ${active
                        ? "border-emerald-500 bg-emerald-500/10 text-white ring-1 ring-emerald-500/40"
                        : "border-slate-800 bg-slate-950/60 text-slate-300 hover:border-slate-700 hover:bg-slate-900"
                      }`}
                  >
                    <div className="flex w-full items-center justify-between">
                      <span className="text-2xl">{icon}</span>
                      <span className={`rounded-full px-2 py-0.5 text-[10px] ${active ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-800 text-slate-400"}`}>
                        {active ? "مفتوح ▲" : "إعداد ▼"}
                      </span>
                    </div>
                    <div className="mt-1 text-sm font-bold">{title}</div>
                    <div className="ltr truncate text-[11px] text-slate-400">{sub}</div>
                  </button>
                );
              })}
            </div>
          </section>
        </>
      )}

      {showModel && modelPanel === "translator" && (<>
        {/* ---------- Live Model & Memory Manager ---------- */}
        <section className="card space-y-4 border-sky-500/30 bg-gradient-to-br from-slate-900 via-slate-900 to-sky-950/20 xl:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="font-bold text-slate-100">⚡ إدارة النماذج النشطة واستهلاك الذاكرة</h3>
              <p className="text-[11px] text-slate-400">متابعة فورية للنماذج المحمّلة حالياً في الذاكرة (VRAM / RAM) مع إمكانية التبديل أو التفريغ.</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={ejecting}
                onClick={() => ejectModel("all", "جميع النماذج")}
                className="btn-ghost border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-200 hover:bg-amber-500/20"
              >
                ⏏️ تفريغ كل النماذج (Eject All)
              </button>
            </div>
          </div>

          {/* Live status / lifecycle notification toast */}
          {ejectMsg && (
            <div className={`flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-xs font-medium ${ejectTone === "ok"
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                : ejectTone === "warn"
                  ? "border-amber-500/40 bg-amber-500/10 text-amber-200"
                  : ejectTone === "err"
                    ? "border-rose-500/40 bg-rose-500/10 text-rose-200"
                    : "border-sky-500/40 bg-sky-500/10 text-sky-200"
              }`}>
              <span className="flex items-center gap-2">
                {ejecting && <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" />}
                {ejectMsg}
              </span>
              {!ejecting && (
                <button type="button" className="opacity-70 hover:opacity-100" onClick={() => setEjectMsg("")}>✕</button>
              )}
            </div>
          )}

          {/* Hardware memory bars (GPU VRAM + System RAM) */}
          {(runtime?.gpu || runtime?.ram) && (
            <div className="grid gap-3 md:grid-cols-2">
              {runtime.gpu && (
                <div className="space-y-1.5 rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-semibold text-emerald-300">🎮 {runtime.gpu.name}</span>
                    <span className="ltr text-[11px] text-slate-300">
                      {(runtime.gpu.vram_used_mb / 1024).toFixed(1)} / {(runtime.gpu.vram_total_mb / 1024).toFixed(1)} GB VRAM ({runtime.gpu.utilization_pct}% GPU)
                    </span>
                  </div>
                  <ProgressBar value={runtime.gpu.vram_used_mb / Math.max(1, runtime.gpu.vram_total_mb)} tone="emerald" />
                </div>
              )}
              {runtime.ram && (
                <div className="space-y-1.5 rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-sky-300">💾 ذاكرة النظام (RAM)</span>
                    <span className="ltr text-[11px] text-slate-300">
                      {(runtime.ram.used_mb / 1024).toFixed(1)} / {(runtime.ram.total_mb / 1024).toFixed(1)} GB ({runtime.ram.percent}%)
                    </span>
                  </div>
                  <ProgressBar value={runtime.ram.used_mb / Math.max(1, runtime.ram.total_mb)} tone="sky" />
                </div>
              )}
            </div>
          )}

          {/* Active model slots */}
          <div className="grid gap-3 md:grid-cols-3">
            {/* Translator slot */}
            <div className={`space-y-2 rounded-xl border p-3 text-xs ${runtime?.translator.loaded ? "border-emerald-500/40 bg-emerald-500/5" : "border-slate-800 bg-slate-950/60"
              }`}>
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-slate-200">🧠 نموذج الترجمة</span>
                <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-semibold ${runtime?.translator.loaded ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-800 text-slate-400"
                  }`}>
                  <span className={`h-2 w-2 rounded-full ${runtime?.translator.loaded ? "bg-emerald-400 animate-pulse" : "bg-slate-500"}`} />
                  {runtime?.translator.loaded ? "يعمل حالياً" : "غير محمّل"}
                </span>
              </div>
              <p className="ltr truncate text-left text-[11px] text-slate-300" title={runtime?.translator.label || ""}>
                {runtime?.translator.loaded ? runtime.translator.label : "لا يوجد نموذج ترجمة محمّل في الذاكرة"}
              </p>
              <div className="flex gap-1.5 pt-0.5">
                {s.translator_backend !== "openai" && (
                  <>
                    <button
                      type="button"
                      disabled={ejecting || (!s.gguf_model_path && !s.hf_model_id)}
                      onClick={() => loadModelNow("translator", s.gguf_model_path.split(/[\\/]/).pop() || s.hf_model_id)}
                      className="btn-ghost flex-1 py-1 text-[11px] text-sky-300 hover:border-sky-500/50"
                    >
                      ⚡ تحميل الآن
                    </button>
                    <button
                      type="button"
                      disabled={ejecting || !runtime?.translator.loaded}
                      onClick={() => ejectModel("translator", runtime?.translator.label)}
                      className="btn-ghost py-1 text-[11px] text-amber-200 hover:border-amber-500/50"
                    >
                      ⏏️ Eject
                    </button>
                  </>
                )}
              </div>
            </div>

            {/* ASR slot */}
            <div className={`space-y-2 rounded-xl border p-3 text-xs ${runtime?.asr.loaded ? "border-emerald-500/40 bg-emerald-500/5" : "border-slate-800 bg-slate-950/60"
              }`}>
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-slate-200">🎙️ نموذج الصوت (Whisper)</span>
                <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-semibold ${runtime?.asr.loaded ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-800 text-slate-400"
                  }`}>
                  <span className={`h-2 w-2 rounded-full ${runtime?.asr.loaded ? "bg-emerald-400 animate-pulse" : "bg-slate-500"}`} />
                  {runtime?.asr.loaded ? `يعمل (${runtime.asr.device})` : "غير محمّل"}
                </span>
              </div>
              <p className="ltr truncate text-left text-[11px] text-slate-300" title={runtime?.asr.label || ""}>
                {runtime?.asr.loaded ? runtime.asr.label : "لا يوجد نموذج صوت محمّل في الذاكرة"}
              </p>
              <div className="flex gap-1.5 pt-0.5">
                <button
                  type="button"
                  disabled={ejecting}
                  onClick={() => loadModelNow("asr", s.whisper_model_dir.split(/[\\/]/).pop() || s.whisper_model)}
                  className="btn-ghost flex-1 py-1 text-[11px] text-sky-300 hover:border-sky-500/50"
                >
                  ⚡ تحميل الآن
                </button>
                <button
                  type="button"
                  disabled={ejecting || !runtime?.asr.loaded}
                  onClick={() => ejectModel("asr", runtime?.asr.label)}
                  className="btn-ghost py-1 text-[11px] text-amber-200 hover:border-amber-500/50"
                >
                  ⏏️ Eject
                </button>
              </div>
            </div>

            {/* OCR slot */}
            <div className={`space-y-2 rounded-xl border p-3 text-xs ${runtime?.ocr.loaded ? "border-emerald-500/40 bg-emerald-500/5" : "border-slate-800 bg-slate-950/60"
              }`}>
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-slate-200">🖼️ محرك OCR</span>
                <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-semibold ${runtime?.ocr.loaded ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-800 text-slate-400"
                  }`}>
                  <span className={`h-2 w-2 rounded-full ${runtime?.ocr.loaded ? "bg-emerald-400 animate-pulse" : "bg-slate-500"}`} />
                  {runtime?.ocr.loaded ? "يعمل حالياً" : "غير محمّل"}
                </span>
              </div>
              <p className="ltr truncate text-left text-[11px] text-slate-300">
                {runtime?.ocr.loaded ? runtime.ocr.label : "غير محمّل في الذاكرة"}
              </p>
              <div className="flex gap-1.5 pt-0.5">
                <button
                  type="button"
                  disabled={ejecting || !runtime?.ocr.loaded}
                  onClick={() => ejectModel("ocr", runtime?.ocr.label)}
                  className="btn-ghost w-full py-1 text-[11px] text-amber-200 hover:border-amber-500/50"
                >
                  ⏏️ Eject تفريغ OCR
                </button>
              </div>
            </div>
          </div>
        </section>

        {/* ---------- translator ---------- */}
        <section className="card space-y-4 xl:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">🧠 نموذج الترجمة المحلي</h3>
            <div className="flex flex-wrap items-center gap-2">
              {status && <StatusPill status={status.status} label="حالة الاتصال" />}
              {s.translator_backend !== "openai" && (
                <button
                  type="button"
                  disabled={ejecting}
                  onClick={() => ejectModel("translator")}
                  className="btn-ghost border-amber-500/40 bg-amber-500/10 px-3 py-1 text-xs text-amber-200 hover:bg-amber-500/20"
                  title="تفريغ نموذج الترجمة من الذاكرة (RAM/VRAM) لتغييره"
                >
                  ⏏️ Eject تفريغ من الذاكرة
                </button>
              )}
            </div>
          </div>
          {ejectMsg && <p className="rounded-xl border border-slate-700 bg-slate-950/70 px-3 py-2 text-xs text-amber-200">{ejectMsg}</p>}
          <div className="grid grid-cols-3 gap-2 text-sm">
            {([["openai", "خادم API محلي (GGUF عبر llama.cpp / Ollama / LM Studio)"], ["llama_cpp", "ملف GGUF مباشر (llama-cpp-python)"], ["transformers", "نموذج من hf-cache (Transformers)"]] as const).map(([k, t]) => (
              <button key={k} onClick={() => save({ translator_backend: k })} disabled={k !== "openai" && !caps?.translator_backends.includes(k)}
                className={`rounded-xl border p-3 text-right transition disabled:opacity-40 ${s.translator_backend === k ? "border-emerald-500 bg-emerald-500/10" : "border-slate-700 hover:bg-slate-800"}`}>
                {t}{k !== "openai" && !caps?.translator_backends.includes(k) && <span className="block text-[11px] text-slate-500">المكتبة غير مثبتة</span>}
              </button>
            ))}
          </div>

          {s.translator_backend === "openai" && (
            <div className="space-y-3">
              <div className="grid gap-4 md:grid-cols-[2fr_1.2fr_1fr]">
                <Field label="عنوان خادم الـ API (OpenAI-compatible)" hint="العناوين المحلية فقط مسموحة (localhost أو الشبكة الداخلية)">
                  <div className="flex gap-2">
                    <input
                      className="input ltr flex-1 text-left"
                      value={draft.api_base}
                      placeholder="http://localhost:1234/v1"
                      onChange={(e) => setDraft({ ...draft, api_base: e.target.value })}
                      onBlur={() => draft.api_base !== s.api_base && save({ api_base: draft.api_base })}
                      onKeyDown={async (e) => {
                        if (e.key === "Enter") {
                          await save({ api_base: draft.api_base });
                          await checkApi(draft.api_base);
                        }
                      }}
                    />
                    <button
                      className="btn-primary shrink-0 px-3"
                      disabled={!draft.api_base.trim() || apiChecking}
                      onClick={async () => {
                        const patch: Partial<Settings> = {};
                        if (draft.api_base !== s.api_base) patch.api_base = draft.api_base;
                        if (draft.api_key !== s.api_key) patch.api_key = draft.api_key;
                        if (draft.api_model !== s.api_model) patch.api_model = draft.api_model;
                        if (Object.keys(patch).length) await save(patch);
                        await checkApi(draft.api_base);
                      }}
                    >
                      {apiChecking ? "⏳ فحص…" : "🔍 تحقق من الـ API"}
                    </button>
                  </div>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {PRESETS.map(([n, u]) => (
                      <button
                        key={u}
                        className="rounded-md bg-slate-800 px-2 py-0.5 text-[11px] hover:bg-slate-700"
                        onClick={async () => {
                          setDraft({ ...draft, api_base: u });
                          await save({ api_base: u });
                          await checkApi(u);
                        }}
                      >
                        {n}
                      </button>
                    ))}
                  </div>
                </Field>
                <Field label="اسم النموذج (اختر أو اكتب يدوياً)" hint={status?.detail}>
                  <input
                    className="input ltr text-left"
                    list="api-models-list"
                    value={draft.api_model}
                    placeholder="(افتراضي الخادم)"
                    onChange={(e) => setDraft({ ...draft, api_model: e.target.value })}
                    onBlur={() => draft.api_model !== s.api_model && save({ api_model: draft.api_model })}
                  />
                  <datalist id="api-models-list">
                    {Array.from(new Set([...(apiRes?.models ?? []), ...(status?.models ?? [])])).map((m) => (
                      <option key={m} value={m} />
                    ))}
                  </datalist>
                </Field>
                <Field label="مفتاح API (اختياري)"><input type="password" {...text("api_key")} /></Field>
              </div>

              {apiRes && (
                <div className={`space-y-1.5 rounded-xl border p-3 text-xs ${apiRes.ok
                    ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                    : apiRes.status === "loading"
                      ? "border-amber-500/40 bg-amber-500/10 text-amber-200"
                      : "border-rose-500/40 bg-rose-500/10 text-rose-200"
                  }`}>
                  <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                    <span>{apiRes.message}</span>
                    {apiRes.latency_ms != null && <span className="ltr text-[11px] opacity-80">{apiRes.latency_ms} ms</span>}
                  </div>
                  {apiRes.detail && !apiRes.ok && <p className="ltr break-all text-left text-[11px] opacity-80">{apiRes.detail}</p>}
                  {apiRes.models.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {apiRes.models.map((m) => (
                        <button
                          key={m}
                          type="button"
                          onClick={async () => { setDraft({ ...draft, api_model: m }); await save({ api_model: m }); }}
                          className={`ltr rounded-lg border px-2 py-0.5 text-[11px] transition ${s.api_model === m
                              ? "border-emerald-400 bg-emerald-500/20 text-emerald-200"
                              : "border-slate-700 bg-slate-900 text-slate-300 hover:border-emerald-500"
                            }`}
                        >
                          {m}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {s.translator_backend === "llama_cpp" && (
            <div className="space-y-3">
              <div className="grid gap-4 md:grid-cols-2">
                <Field label="مجلد نماذج GGUF">
                  <div className="flex gap-2"><input {...text("gguf_dir")} placeholder="(مسارات LM Studio الافتراضية)" />
                    <button className="btn-ghost shrink-0" onClick={async () => { const f = await pickFolder(); if (f) save({ gguf_dir: f }); }}>📁</button></div>
                </Field>
                <Field label="ملف النموذج (.gguf)">
                  <div className="flex gap-2">
                    <select className="input ltr" value={s.gguf_model_path} onChange={(e) => onSelectGguf(e.target.value)}>
                      <option value="">— اختر —</option>
                      {local?.gguf.map((g) => <option key={g.path} value={g.path}>{g.name} ({fmtBytes(g.size)})</option>)}
                      {s.gguf_model_path && !local?.gguf.some((g) => g.path === s.gguf_model_path) && <option value={s.gguf_model_path}>{s.gguf_model_path}</option>}
                    </select>
                    <button className="btn-ghost shrink-0" title="اختيار ملف GGUF" onClick={async () => { const f = await pickFile(["gguf"], "اختر ملف GGUF"); if (f) onSelectGguf(f); }}>📄</button>
                    <button
                      className="btn-primary shrink-0 px-3"
                      disabled={!s.gguf_model_path.trim() || ggufChecking}
                      onClick={() => checkGguf(s.gguf_model_path)}
                    >
                      {ggufChecking ? "⏳ فحص…" : "🔍 تحقق"}
                    </button>
                  </div>
                </Field>
                <Field label="طول السياق (n_ctx)"><input {...num("n_ctx", 512)} /></Field>
                <Field label="طبقات GPU (-1 = الكل، 0 = CPU)" hint="CUDA على ويندوز / Metal على Apple Silicon"><input {...num("n_gpu_layers")} /></Field>
              </div>

              {ggufVal && s.gguf_model_path.trim() && (
                <div className={`space-y-1 rounded-xl border p-3 text-xs ${ggufVal.valid
                    ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                    : "border-rose-500/40 bg-rose-500/10 text-rose-200"
                  }`}>
                  <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                    <span>{ggufVal.message}</span>
                    {ggufVal.size_bytes > 0 && <span className="ltr text-[11px] opacity-80">{fmtBytes(ggufVal.size_bytes)}</span>}
                  </div>
                  <p className="ltr break-all text-left text-[11px] opacity-80">{ggufVal.path}</p>
                </div>
              )}
            </div>
          )}

          {s.translator_backend === "transformers" && (
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="مسار hf-cache" hint={`الحالي: ${local?.hf_cache ?? ""}`}>
                <div className="flex gap-2"><input {...text("hf_cache_dir")} placeholder="(تلقائي)" />
                  <button className="btn-ghost shrink-0" onClick={async () => { const f = await pickFolder(); if (f) save({ hf_cache_dir: f }); }}>📁</button></div>
              </Field>
              <Field label="النموذج (بدون إنترنت)">
                <select className="input ltr" value={s.hf_model_id} onChange={(e) => save({ hf_model_id: e.target.value })}>
                  <option value="">— اختر —</option>
                  {local?.hf.filter((m) => m.kind === "llm").map((m) => <option key={m.id} value={m.id}>{m.id} ({fmtBytes(m.size)})</option>)}
                </select>
              </Field>
            </div>
          )}
        </section>

        {/* ---------- llama-server (only when non-API local GGUF mode is selected) ---------- */}
        {s.translator_backend === "llama_cpp" && (
          <div className="xl:col-span-2">
            <LlamaServerCard s={s} save={save} />
          </div>
        )}
      </>)}

      {showModel && modelPanel === "asr" && (
        /* ---------- ASR ---------- */
        <section className="card space-y-4 xl:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">🎙️ التفريغ الصوتي (Whisper)</h3>
            <button
              type="button"
              disabled={ejecting}
              onClick={() => ejectModel("asr")}
              className="btn-ghost border-amber-500/40 bg-amber-500/10 px-3 py-1 text-xs text-amber-200 hover:bg-amber-500/20"
              title="تفريغ نموذج الصوت من الذاكرة (RAM/VRAM)"
            >
              ⏏️ Eject نموذج الصوت
            </button>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="المحرك" hint={caps?.asr_backends.length ? `المثبت: ${caps.asr_backends.join(", ")}` : "لا يوجد محرك مثبت"}>
              <select className="input" value={s.asr_backend} onChange={(e) => save({ asr_backend: e.target.value as Settings["asr_backend"] })}>
                <option value="faster_whisper">faster-whisper (CUDA / CPU)</option>
                <option value="whisper_cpp">whisper.cpp (Metal / CPU)</option>
              </select>
            </Field>
            <Field label="النموذج القياسي" hint={s.whisper_model_dir.trim() ? "يتم حالياً استخدام المجلد المخصص أدناه" : (s.asr_backend === "faster_whisper" && caps ? (caps.whisper_local[s.whisper_model] ? "✓ موجود محلياً" : "غير موجود محلياً") : undefined)}>
              <div className="flex gap-2">
                <select className="input ltr" value={s.whisper_model} onChange={(e) => save({ whisper_model: e.target.value })}>
                  {["tiny", "base", "small", "medium", "large-v3", "large-v3-turbo"].map((m) => <option key={m} value={m}>{m}{caps?.whisper_local[m] ? " ✓" : ""}</option>)}
                </select>
                <button className="btn-ghost shrink-0" title="طلب تنزيل" onClick={() => onConsent(`${s.asr_backend === "whisper_cpp" ? "whispercpp" : "whisper"}:${s.whisper_model}`)}>⬇</button>
              </div>
            </Field>
          </div>

          <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
            <Field
              label="مجلد نموذج اكتشاف الصوت المخصص (يدوي — اختياري)"
              hint={s.asr_backend === "faster_whisper"
                ? "اختر المجلد الذي يحتوي على model.bin و config.json وملف المفردات (أو مجلد HuggingFace snapshot)"
                : "اختر المجلد الذي يحتوي على ملف ggml-*.bin أو حدد ملف .bin مباشرة"}
            >
              <div className="flex flex-wrap gap-2">
                <input
                  className="input ltr min-w-[200px] flex-1 text-left"
                  value={draft.whisper_model_dir}
                  placeholder={s.asr_backend === "faster_whisper" ? "D:\\Models\\faster-whisper-large-v3" : "D:\\Models\\ggml-small.bin"}
                  onChange={(e) => setDraft({ ...draft, whisper_model_dir: e.target.value })}
                  onBlur={async () => {
                    if (draft.whisper_model_dir !== s.whisper_model_dir) {
                      await save({ whisper_model_dir: draft.whisper_model_dir });
                    }
                  }}
                  onKeyDown={async (e) => {
                    if (e.key === "Enter") {
                      await save({ whisper_model_dir: draft.whisper_model_dir });
                      await checkAsrDir(draft.whisper_model_dir, false);
                    }
                  }}
                />
                <button
                  className="btn-ghost shrink-0"
                  title="اختيار مجلد النموذج"
                  onClick={async () => {
                    const f = await pickFolder();
                    if (f) {
                      setDraft({ ...draft, whisper_model_dir: f });
                      await save({ whisper_model_dir: f });
                    }
                  }}
                >
                  📁 مجلد
                </button>
                {s.asr_backend === "whisper_cpp" && (
                  <button
                    className="btn-ghost shrink-0"
                    title="اختيار ملف .bin"
                    onClick={async () => {
                      const f = await pickFile(["bin"], "اختر ملف نموذج whisper.cpp (.bin)");
                      if (f) {
                        setDraft({ ...draft, whisper_model_dir: f });
                        await save({ whisper_model_dir: f });
                      }
                    }}
                  >
                    📄 ملف
                  </button>
                )}
                <button
                  className="btn-primary shrink-0 px-3"
                  disabled={!draft.whisper_model_dir.trim() || asrChecking}
                  onClick={async () => {
                    if (draft.whisper_model_dir !== s.whisper_model_dir) {
                      await save({ whisper_model_dir: draft.whisper_model_dir });
                    }
                    await checkAsrDir(draft.whisper_model_dir, true);
                  }}
                >
                  {asrChecking ? "⏳ جاري الفحص…" : "🔍 تحقق"}
                </button>
                {draft.whisper_model_dir.trim() && (
                  <button
                    className="btn-ghost shrink-0 px-2.5 text-slate-400 hover:text-rose-300"
                    title="مسح المسار والعودة للاختيار القياسي"
                    onClick={async () => {
                      setDraft({ ...draft, whisper_model_dir: "" });
                      setAsrVal(null);
                      await save({ whisper_model_dir: "" });
                    }}
                  >
                    ✕
                  </button>
                )}
              </div>
            </Field>

            {asrVal && draft.whisper_model_dir.trim() && (
              <div className={`space-y-1.5 rounded-xl border p-3 text-xs ${asrVal.valid
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                  : asrVal.code === "multiple_models"
                    ? "border-amber-500/40 bg-amber-500/10 text-amber-200"
                    : "border-rose-500/40 bg-rose-500/10 text-rose-200"
                }`}>
                <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                  <span>{asrVal.message}</span>
                  <div className="flex items-center gap-2">
                    {asrVal.load_verified && (
                      <span className="rounded-full bg-emerald-500/20 px-2 py-0.5 text-[11px] text-emerald-300">
                        اختبار التحميل ناجح ({asrVal.active_device?.toUpperCase()})
                      </span>
                    )}
                    {asrVal.size_bytes > 0 && (
                      <span className="ltr text-[11px] opacity-80">{fmtBytes(asrVal.size_bytes)}</span>
                    )}
                  </div>
                </div>

                {asrVal.resolved_path && (
                  <p className="ltr break-all text-left text-[11px] opacity-80">
                    {asrVal.resolved_path}
                  </p>
                )}

                {asrVal.detected_files.length > 0 && (
                  <div className="flex flex-wrap gap-1 pt-0.5">
                    {asrVal.detected_files.map((f) => (
                      <span key={f} className="ltr rounded bg-slate-900/70 px-2 py-0.5 text-[11px] text-emerald-300">✓ {f}</span>
                    ))}
                  </div>
                )}

                {asrVal.missing_files.length > 0 && (
                  <div className="flex flex-wrap gap-1 pt-0.5">
                    {asrVal.missing_files.map((f) => (
                      <span key={f} className="ltr rounded bg-slate-900/70 px-2 py-0.5 text-[11px] text-rose-300">✕ {f}</span>
                    ))}
                  </div>
                )}

                {asrVal.discovered_models.length > 1 && (
                  <div className="space-y-1 pt-1">
                    <span className="block text-[11px] text-slate-300">النماذج المكتشفة داخل المجلد (اضغط لاختيار أحدها):</span>
                    <div className="flex flex-wrap gap-1.5">
                      {asrVal.discovered_models.map((m) => (
                        <button
                          key={m.path}
                          type="button"
                          className="ltr rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-200 hover:border-emerald-500 hover:text-emerald-300"
                          onClick={async () => {
                            setDraft({ ...draft, whisper_model_dir: m.path });
                            await save({ whisper_model_dir: m.path });
                          }}
                        >
                          {m.name} ({fmtBytes(m.size)})
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <Field label="المعالج">
              <select className="input" value={s.whisper_device} onChange={(e) => save({ whisper_device: e.target.value })}>
                <option value="auto">تلقائي {caps?.cuda ? "(CUDA متاح)" : ""}</option><option value="cuda">NVIDIA CUDA</option><option value="cpu">CPU</option>
              </select>
            </Field>
            <Field label="لغة المصدر">
              <select className="input" value={s.source_language} onChange={(e) => save({ source_language: e.target.value })}>
                <option value="auto">اكتشاف تلقائي</option>{LANGS.map(([c, n]) => <option key={c} value={c}>{n}</option>)}
              </select>
            </Field>
          </div>
          <Toggle checked={s.vad_filter} onChange={(v) => save({ vad_filter: v })} label="تصفية الصمت (VAD)" />
        </section>
      )}

      {showModel && modelPanel === "ocr" && (
        /* ---------- OCR (Multi-model + Visual Frame ROI Picker) ---------- */
        <section className="card space-y-5 xl:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="font-semibold">🖼️ محرك قراءة الترجمة المطبوعة (OCR)</h3>
              <p className="text-xs text-slate-400">يمكنك تفعيل محرك واحد أو عدة محركات OCR مع تحديد منطقة الترجمة بصرياً على لقطة من الفيديو.</p>
            </div>
            <button
              type="button"
              disabled={ejecting}
              onClick={() => ejectModel("ocr")}
              className="btn-ghost border-amber-500/40 bg-amber-500/10 px-3 py-1 text-xs text-amber-200 hover:bg-amber-500/20"
            >
              ⏏️ Eject محرك OCR
            </button>
          </div>

          <div className="space-y-2">
            <span className="label">اختر محركات / نماذج OCR (يمكن اختيار أكثر من نموذج)</span>
            <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-4">
              {([
                ["rapidocr", "RapidOCR (ONNX)", "سريع جداً وخفيف، يدعم CUDA و CPU"],
                ["paddle", "PaddleOCR", "دقة عالية للنصوص الصينية والآسيوية"],
                ["easyocr", "EasyOCR", "يدعم أكثر من 80 لغة بمرونة عالية"],
                ["unlimited_ocr2", "Unlimited-OCR-2 (GGUF)", "نموذج VLM محلي عبر llama-server + mmproj بدقة فائقة"],
              ] as const).map(([eng, title, desc]) => {
                const selectedList = s.ocr_engines && s.ocr_engines.length ? s.ocr_engines : [s.ocr_engine === "auto" ? "rapidocr" : s.ocr_engine];
                const checked = selectedList.includes(eng);
                const installed = eng === "unlimited_ocr2" || !caps || caps.ocr_engines.includes(eng);
                return (
                  <button
                    key={eng}
                    type="button"
                    onClick={() => {
                      const next = checked
                        ? selectedList.filter((x) => x !== eng)
                        : [...selectedList, eng];
                      const finalList = next.length ? next : [eng];
                      save({ ocr_engines: finalList, ocr_engine: finalList[0] });
                    }}
                    className={`flex flex-col items-start gap-1 rounded-xl border p-3 text-right transition ${checked
                        ? "border-emerald-500 bg-emerald-500/10 text-white"
                        : "border-slate-800 bg-slate-950/60 text-slate-300 hover:border-slate-700"
                      }`}
                  >
                    <div className="flex w-full items-center justify-between">
                      <span className="text-xs font-bold">{checked ? "☑" : "☐"} {title}</span>
                      <span className={`text-[10px] ${installed ? "text-emerald-400" : "text-amber-400"}`}>
                        {eng === "unlimited_ocr2" ? "VLM محلي" : installed ? "مثبّت" : "غير مثبّت"}
                      </span>
                    </div>
                    <span className="text-[11px] text-slate-400">{desc}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {(s.ocr_engine === "unlimited_ocr2" || (s.ocr_engines ?? []).includes("unlimited_ocr2")) && (
            <div className="space-y-3 rounded-xl border border-sky-500/30 bg-sky-500/5 p-3.5 text-xs">
              <div className="font-semibold text-sky-200">⚙️ إعدادات Unlimited-OCR-2 وربط معالج mmproj-Unlimited-OCR-2 (محلياً)</div>
              <div className="grid gap-3 md:grid-cols-2">
                <Field label="مسار نموذج Unlimited-OCR-2 (.gguf)" hint="اختر ملف النموذج المحلي مثل Unlimited-OCR-2-Q8_0.gguf">
                  <div className="flex gap-2">
                    <input
                      className="input ltr flex-1 text-left text-xs"
                      value={s.unlimited_ocr2_model_path ?? ""}
                      placeholder="D:\Models\Unlimited-OCR-2\Unlimited-OCR-2-Q8_0.gguf"
                      onChange={(e) => save({ unlimited_ocr2_model_path: e.target.value })}
                    />
                    <button
                      type="button"
                      className="btn-ghost shrink-0 px-2.5 text-xs"
                      onClick={async () => {
                        const p = await pickFile(["gguf"], "اختر ملف نموذج Unlimited-OCR-2 (.gguf)");
                        if (p) await save({ unlimited_ocr2_model_path: p });
                      }}
                    >
                      تصفح
                    </button>
                  </div>
                </Field>
                <Field label="مسار معالج الصور mmproj-Unlimited-OCR-2 (.gguf)" hint="اختر ملف mmproj-Unlimited-OCR-2-F16.gguf المحلي">
                  <div className="flex gap-2">
                    <input
                      className="input ltr flex-1 text-left text-xs"
                      value={s.unlimited_ocr2_mmproj_path ?? ""}
                      placeholder="D:\Models\Unlimited-OCR-2\mmproj-Unlimited-OCR-2-F16.gguf"
                      onChange={(e) => save({ unlimited_ocr2_mmproj_path: e.target.value })}
                    />
                    <button
                      type="button"
                      className="btn-ghost shrink-0 px-2.5 text-xs"
                      onClick={async () => {
                        const p = await pickFile(["gguf"], "اختر ملف mmproj-Unlimited-OCR-2 (.gguf)");
                        if (p) await save({ unlimited_ocr2_mmproj_path: p });
                      }}
                    >
                      تصفح
                    </button>
                  </div>
                </Field>
                <Field label="عنوان خادم Unlimited-OCR-2 المحلي" hint="خادم llama-server محلي منفصل مع --mmproj و --jinja">
                  <input
                    className="input ltr text-left text-xs"
                    value={s.unlimited_ocr2_api_base ?? "http://127.0.0.1:8081/v1"}
                    placeholder="http://127.0.0.1:8081/v1"
                    onChange={(e) => save({ unlimited_ocr2_api_base: e.target.value })}
                  />
                </Field>
                <Field label="اسم النموذج في الـ API (اختياري)">
                  <input
                    className="input ltr text-left text-xs"
                    value={s.unlimited_ocr2_model ?? ""}
                    placeholder="Unlimited-OCR-2-Q8_0"
                    onChange={(e) => save({ unlimited_ocr2_model: e.target.value })}
                  />
                </Field>
              </div>
              <div className="space-y-1.5">
                <div className="font-semibold text-slate-200">آلية تنسيق العمل بين Unlimited-OCR-2 ونموذج الترجمة:</div>
                <div className="grid gap-2 md:grid-cols-2">
                  {([
                    ["dual_port", "⚡ منفذان منفصلان بالتبادل (Dual-Port)", "تشغيل Unlimited-OCR-2 على :8081 ونموذج الترجمة على :8080 بالتوازي لكل فيديو — الأسرع."],
                    ["two_pass", "📋 مرحلتان: OCR لكل الفيديوهات ثم الترجمة", "استخراج وحفظ .ocr.orig.srt لجميع الفيديوهات أولاً، ثم إيقاف OCR وترجمتها بنموذج الترجمة — أقل استهلاكاً للـ VRAM."],
                  ] as const).map(([wf, title, desc]) => {
                    const active = (s.unlimited_ocr2_workflow ?? "dual_port") === wf;
                    return (
                      <button
                        key={wf}
                        type="button"
                        onClick={() => save({ unlimited_ocr2_workflow: wf })}
                        className={`rounded-xl border p-2.5 text-right transition ${active
                            ? "border-emerald-500 bg-emerald-500/15 text-emerald-100"
                            : "border-slate-800 bg-slate-950/60 text-slate-300 hover:border-slate-700"
                          }`}
                      >
                        <div className="font-bold">{title}</div>
                        <div className="mt-1 text-[11px] text-slate-400">{desc}</div>
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="flex items-center justify-between gap-2 text-[11px] text-slate-400">
                <span>أمر التشغيل الجاهز بالمسارات المحلية المختارة:</span>
                <button
                  type="button"
                  className="btn-ghost px-2 py-0.5 text-[11px]"
                  onClick={() => {
                    const m = s.unlimited_ocr2_model_path || "Unlimited-OCR-2-Q8_0.gguf";
                    const mm = s.unlimited_ocr2_mmproj_path || "mmproj-Unlimited-OCR-2-F16.gguf";
                    navigator.clipboard?.writeText(`llama-server -m "${m}" --mmproj "${mm}" --jinja --temp 0 -c 32768 --port 8081`);
                  }}
                >
                  📋 نسخ الأمر
                </button>
              </div>
              <pre className="ltr overflow-x-auto rounded-lg border border-slate-800 bg-slate-950 p-2 text-left font-mono text-[11px] text-slate-300">
                {`llama-server -m "${s.unlimited_ocr2_model_path || "Unlimited-OCR-2-Q8_0.gguf"}" --mmproj "${s.unlimited_ocr2_mmproj_path || "mmproj-Unlimited-OCR-2-F16.gguf"}" --jinja --temp 0 -c 32768 --port 8081`}
              </pre>
            </div>
          )}

          <div className="grid gap-4 md:grid-cols-3">
            <Field label="إطارات/ثانية (2-4)"><input {...num("ocr_fps", 0.5)} /></Field>
            <Field label="لغات النص المطبوع" hint="مثال: en أو ch_sim,en"><input {...text("ocr_languages")} /></Field>
            <Field label="حساسية تغيّر الإطار (أقل = أدق)"><input {...num("ocr_diff_threshold", 0.5)} /></Field>
          </div>

          <OcrRoiPicker
            roi={draft.ocr_roi}
            onChange={(r) => setDraft({ ...draft, ocr_roi: r })}
            onCommit={(r) => save({ ocr_roi: r })}
          />
        </section>
      )}

      {showTranslation && (<>
      {/* ---------- translation / output ---------- */}
      <section className="card space-y-4 xl:col-span-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-semibold">✍️ الترجمة والمخرجات</h3>
          <button
            type="button"
            onClick={openPromptModal}
            className="btn-ghost border-sky-500/40 bg-sky-500/10 px-3 py-1.5 text-xs font-semibold text-sky-200 hover:bg-sky-500/20"
          >
            📝 عرض برومبت الترجمة {s.custom_system_prompt?.trim() ? "(معدّل)" : ""}
          </button>
        </div>
        <div className="grid gap-4 md:grid-cols-4">
          <Field label="أسطر لكل دفعة"><input {...num("batch_size")} /></Field>
          <Field label="أسطر السياق"><input {...num("context_lines")} /></Field>
          <Field label="Temperature"><input {...num("temperature", 0.1)} /></Field>
          <Field label="أقصى حروف للسطر"><input {...num("max_line_chars")} /></Field>
        </div>
        <Field label="تعليمات إضافية للنموذج (اختياري)">
          <textarea rows={3} {...text("custom_prompt", false)} placeholder="مثال: استخدم الفصحى المبسطة، لا تترجم أسماء الأعلام…" />
        </Field>
        <Toggle checked={s.srt_bom} onChange={(v) => save({ srt_bom: v })} label="إضافة BOM لملف UTF-8 (لبعض المشغلات القديمة)" />
        <div className="rounded-xl border border-sky-500/30 bg-sky-500/5 p-3 space-y-2">
          <Toggle
            checked={s.two_stage_english ?? true}
            onChange={(v) => save({ two_stage_english: v })}
            label="🔁 الترجمة عبر الإنجليزية كوسيط (اللغة الأم ← الإنجليزية ← العربية)"
          />
          <p className="text-[11px] text-slate-400">
            عند إيقاف هذا الخيار تتم الترجمة مباشرةً من اللغة الأم إلى العربية. عند تفعيله تُحفظ الترجمة الإنجليزية المرحلية في مجلد <code className="ltr">lang/</code> ثم تُترجم إلى العربية.
          </p>
        </div>
      </section>
    </>)
}

{
  showModel && modelPanel === "tools" && (
    /* ---------- ffmpeg + downloads ---------- */
    <section className="card space-y-4 xl:col-span-2">
      <h3 className="font-semibold">🧰 FFmpeg والحزم الإضافية</h3>
      <Field label="مسار FFmpeg (اختياري)" hint={caps?.ffmpeg.path ? `✓ ${caps.ffmpeg.version}` : "✕ غير موجود"}>
        <div className="flex gap-2"><input {...text("ffmpeg_path")} placeholder={caps?.ffmpeg.path ?? ""} />
          <button className="btn-ghost shrink-0" onClick={async () => { const f = await pickFile(["exe", "*"], "اختر ffmpeg"); if (f) save({ ffmpeg_path: f }); }}>📄</button></div>
      </Field>
      <div>
        <span className="label">تنزيلات اختيارية — كل تنزيل يتطلب موافقتك الصريحة</span>
        <ul className="max-h-64 divide-y divide-slate-800 overflow-auto rounded-xl border border-slate-800 text-sm">
          {catalog.map((c) => (
            <li key={c.id} className="flex items-center justify-between gap-2 p-2">
              <span>{c.name} <span className="text-xs text-slate-500">~{fmtBytes(c.size)}</span></span>
              <button className="btn-ghost px-2 py-1 text-xs" onClick={() => onConsent(c.id)}>طلب تنزيل</button>
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}

{
  promptModal && (
    <Modal title="📝 برومبت الترجمة الكامل (قابل للتعديل)" wide onClose={() => setPromptModal(false)}>
      <div className="space-y-3 text-xs">
        <p className="text-slate-400">
          هذا هو النص الكامل (System Prompt) الذي يُرسل للنموذج أثناء الترجمة. يمكنك تعديله بحرية أو إضافة تعليماتك، وسيتم حفظه في ملف الإعدادات لاستخدامه في كل عمليات الترجمة القادمة.
        </p>
        <textarea
          rows={14}
          value={promptText}
          onChange={(e) => setPromptText(e.target.value)}
          className="input ltr w-full resize-y font-mono text-xs leading-relaxed"
        />
        {promptMsg && (
          <p className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-emerald-200">{promptMsg}</p>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <button
            type="button"
            disabled={promptSaving}
            onClick={async () => {
              setPromptSaving(true);
              try {
                await save({ custom_system_prompt: "" });
                setPromptText(defaultPromptText);
                setPromptMsg("✓ تمت استعادة البرومبت الافتراضي بنجاح.");
              } finally {
                setPromptSaving(false);
              }
            }}
            className="btn-ghost border-amber-500/40 text-amber-200 hover:bg-amber-500/10"
          >
            ↩️ استعادة الافتراضي
          </button>
          <div className="flex gap-2">
            <button type="button" className="btn-ghost" onClick={() => setPromptModal(false)}>إغلاق</button>
            <button
              type="button"
              disabled={promptSaving || !promptText.trim()}
              onClick={async () => {
                setPromptSaving(true);
                try {
                  await save({ custom_system_prompt: promptText.trim() });
                  setPromptMsg("✓ تم حفظ البرومبت المخصص وسيُستخدم في جميع عمليات الترجمة القادمة.");
                } finally {
                  setPromptSaving(false);
                }
              }}
              className="btn-primary px-5"
            >
              {promptSaving ? "⏳ جاري الحفظ…" : "💾 حفظ البرومبت"}
            </button>
          </div>
        </div>
      </div>
    </Modal>
  )
}

{
  switchPending && (
    <Modal title="🔄 تبديل النموذج النشط في الذاكرة" onClose={() => setSwitchPending(null)}>
      <div className="space-y-4 text-sm">
        <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="text-slate-400">النموذج العامل حالياً:</span>
            <span className="ltr font-semibold text-amber-300">{runtime?.translator.label}</span>
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-slate-400">النموذج الجديد المختار:</span>
            <span className="ltr font-semibold text-emerald-300">{switchPending.newLabel}</span>
          </div>
        </div>
        <p className="text-xs text-slate-400">
          يوجد نموذج محمّل حالياً في الذاكرة. يمكنك تفريغه وتحميل النموذج الجديد فوراً، أو حفظ الاختيار ليُحمّل تلقائياً عند بدء الترجمة.
        </p>
        <div className="flex flex-wrap justify-end gap-2">
          <button className="btn-ghost" onClick={() => setSwitchPending(null)}>إلغاء</button>
          <button
            className="btn-ghost border-sky-500/40 text-sky-200"
            onClick={async () => {
              const p = switchPending;
              setSwitchPending(null);
              await save({ gguf_model_path: p.newPath });
              notify(`📌 تم حفظ النموذج (${p.newLabel}) — سيُحمّل عند بدء الترجمة.`, "info");
            }}
          >
            حفظ فقط
          </button>
          <button
            className="btn-primary"
            onClick={async () => {
              const p = switchPending;
              setSwitchPending(null);
              await ejectModel("translator", runtime?.translator.label);
              await save({ gguf_model_path: p.newPath });
              await loadModelNow("translator", p.newLabel);
            }}
          >
            ⏏️ تفريغ الحالي وتحميل الجديد الآن
          </button>
        </div>
      </div>
    </Modal>
  )
}
    </div >
  );
}
