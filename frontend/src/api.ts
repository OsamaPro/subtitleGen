export const ENGINE = (import.meta.env.VITE_ENGINE_URL as string) || "http://127.0.0.1:8765";

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(ENGINE + path, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail ?? msg; } catch { /* ignore */ }
    throw new Error(msg);
  }
  return r.json() as Promise<T>;
}

export const api = {
  get: <T,>(p: string) => req<T>("GET", p),
  post: <T,>(p: string, b?: unknown) => req<T>("POST", p, b ?? {}),
  put: <T,>(p: string, b: unknown) => req<T>("PUT", p, b),
};

export type Settings = {
  source_mode: "ocr" | "asr";
  source_language: string;
  target_language: string;
  translator_backend: "openai" | "llama_cpp" | "transformers";
  api_base: string; api_model: string; api_key: string;
  gguf_dir: string; gguf_model_path: string;
  hf_cache_dir: string; hf_model_id: string;
  n_ctx: number; n_gpu_layers: number; temperature: number;
  top_p?: number; top_k?: number; min_p?: number; presence_penalty?: number;
  generation_preset?: "non_thinking" | "thinking" | "custom";
  reasoning_mode?: "off" | "on" | "auto";
  batch_size: number; context_lines: number; custom_prompt: string;
  custom_system_prompt?: string;
  two_stage_english?: boolean;
  name_translation_mode?: "standard" | "meaning" | "arabic";
  llama_server_bin?: string;
  llama_server_port?: number;
  llama_server_model?: string;
  llama_server_ple?: string;
  llama_server_mmproj?: string;
  llama_server_enable_vision?: boolean;
  llama_server_enable_engram?: boolean;
  llama_server_enable_mtp?: boolean;
  llama_server_spec_type?: "draft-mtp" | "draft-mtp,ngram-mod";
  llama_server_spec_draft_n_max?: number;
  llama_server_mmap?: boolean;
  llama_server_lazy_mode?: boolean;
  llama_server_cpu_ple_offload?: boolean;
  llama_server_flash_attn?: boolean;
  llama_server_kv_cache?: "f16" | "q8_0" | "q4_0";
  llama_server_jinja?: boolean;
  llama_server_ngl?: number;
  llama_server_ctx?: number;
  llama_server_extra_args?: string;
  asr_backend: "faster_whisper" | "whisper_cpp"; whisper_model: string; whisper_model_dir: string; whisper_device: string; vad_filter: boolean;
  ocr_engine: string; ocr_engines?: string[];
  unlimited_ocr2_api_base?: string; unlimited_ocr2_model?: string;
  unlimited_ocr2_model_path?: string; unlimited_ocr2_mmproj_path?: string;
  unlimited_ocr2_workflow?: "dual_port" | "two_pass";
  ocr_fps: number; ocr_languages: string;
  ocr_roi: { top: number; bottom: number; left: number; right: number };
  ocr_diff_threshold: number;
  overwrite_existing: boolean; recursive_scan: boolean; srt_bom: boolean; max_line_chars: number; ffmpeg_path: string;
  shutdown_on_complete: boolean;
};

export type LiveLogEntry = {
  kind: "read" | "translated";
  index: number;
  start: number;
  end: number;
  text: string;
  translation: string;
};

export type Item = {
  id: string; folder?: string; path: string; name: string; format?: string; size: number; duration?: number; srt_path: string;
  status: "pending" | "processing" | "done" | "failed" | "skipped";
  stage: string; stage_progress: number; progress: number; eta_seconds: number | null;
  started_at: number | null; finished_at: number | null; elapsed_seconds?: number | null; error: string; needs_download: string | null;
  segments: number; model: string; note: string; has_backup?: boolean; has_checkpoint?: boolean;
  active_model?: string; detected_lines?: number; translated_lines?: number; remaining_lines?: number;
  live_log?: LiveLogEntry[];
};

export type FolderSummary = {
  folder: string; name: string; total_videos: number; translated_videos: number;
  failed_videos: number; skipped_videos: number; total_segments: number;
  total_video_duration: number; total_translation_time: number; completed: boolean;
};

export type FolderDBState = {
  exists: boolean; db_path: string; summary: FolderSummary | null; settings?: Partial<Settings> | null;
  restorable_count: number; checkpoint_count?: number;
  videos: { name: string; status: string; segments: number; duration: number; elapsed_seconds: number | null; error: string; srt_path: string; srt_exists: boolean; has_backup: boolean; can_restore: boolean; checkpoint?: { translated_count: number; total_segments: number; source_mode: string; target_language: string } | null }[];
};

export type Preview = {
  item_id: string; name: string; srt_path: string; status: string; error: string; segments: number;
  sample: { start: number; end: number; text: string; translation: string }[];
};

export type SubtitleSource = {
  id: string; kind: "external" | "embedded"; label: string; path: string; format: string;
  language: string; language_label?: string; stream_index: number | null;
};

export type ScannedVideo = {
  path: string; name: string; size: number; has_srt: boolean; srt_path: string;
  subtitles?: SubtitleSource[];
  has_external_sub?: boolean;
  has_embedded_sub?: boolean;
  external_formats?: string[];
  embedded_formats?: string[];
  external_languages?: string[];
  embedded_languages?: string[];
};

export type SubtitlePrompt = {
  item_id: string; name: string; sources: SubtitleSource[];
};

export type Job = {
  id: string | null;
  status: "idle" | "running" | "paused" | "awaiting_approval" | "awaiting_subtitle_choice" | "stopping" | "stopped" | "completed" | "error";
  folder: string; folders?: string[]; folder_summaries?: FolderSummary[]; shutdown_scheduled?: boolean;
  stop_after_current?: boolean;
  mode: string; target_language: string; model: string; items: Item[];
  test_item_id: string | null; approved: boolean; preview: Preview | null; subtitle_prompt: SubtitlePrompt | null;
  message: string; started_at: number | null; finished_at: number | null; eta_seconds: number | null; user: string;
};

export type SystemInfo = { user: string; host: string; os: string; machine: string; version: string; data_dir: string; hf_cache: string; netguard: boolean };
export type ModelStatus = { backend: string; status: "connected" | "disconnected" | "loading" | "ready"; models: string[]; detail: string };
export type GGUFValidation = {
  valid: boolean;
  path: string;
  name: string;
  size_bytes: number;
  gguf_version: number | null;
  llama_cpp_installed: boolean;
  code: string;
  message: string;
};

export type APITestResult = {
  ok: boolean;
  status: "connected" | "loading" | "disconnected";
  latency_ms: number | null;
  models: string[];
  selected_model_found: boolean;
  detail: string;
  message: string;
};

export type ASRValidation = {
  valid: boolean;
  input_path: string;
  resolved_path: string | null;
  backend: string;
  code: string;
  message: string;
  detected_files: string[];
  missing_files: string[];
  size_bytes: number;
  discovered_models: { name: string; path: string; size: number }[];
  load_verified?: boolean;
  active_device?: string | null;
};

export type RuntimeInfo = {
  translator: { loaded: boolean; label: string; status: string; backend: string };
  asr: { loaded: boolean; label: string; device: string };
  ocr: { loaded: boolean; label: string };
  gpu: { name: string; vram_used_mb: number; vram_total_mb: number; utilization_pct: number } | null;
  ram: { used_mb: number; total_mb: number; percent: number } | null;
};

export type Capabilities = {
  ffmpeg: { path: string | null; version: string }; ocr_engines: string[]; asr_backends: string[];
  translator_backends: string[]; cuda: boolean; platform: string; whisper_local: Record<string, boolean>;
  whisper_manual?: ASRValidation | null;
};
export type DownloadReq = {
  id: string; item_id: string; name: string; size: number; dest: string; hosts: string[]; source: string;
  status: "awaiting_consent" | "downloading" | "done" | "error" | "denied"; progress: number; downloaded: number; error: string;
};
export type CatalogItem = { id: string; name: string; size: number; dest: string; hosts: string[]; source: string };
export type AuditEntry = { ts: string; user: string; host: string; level: string; action: string; model: string | null; details: Record<string, unknown> };
export type Issue = { code: string; message: string; download: string | null };

export const LANGS: [string, string][] = [
  ["ar", "العربية"], ["en", "English"], ["fr", "Français"], ["es", "Español"], ["de", "Deutsch"], ["it", "Italiano"],
  ["pt", "Português"], ["ru", "Русский"], ["tr", "Türkçe"], ["fa", "فارسی"], ["ur", "اردو"], ["hi", "हिन्दी"],
  ["zh", "中文"], ["ja", "日本語"], ["ko", "한국어"], ["id", "Indonesia"], ["nl", "Nederlands"], ["he", "עברית"],
];

export const fmtBytes = (n: number) => {
  if (!n) return "0 B";
  const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; let v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v >= 10 || i === 0 ? 0 : 1)} ${u[i]}`;
};

export const fmtDur = (s: number | null | undefined) => {
  if (s == null || !isFinite(s)) return "—";
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = s % 60;
  return h ? `${h}س ${m}د` : m ? `${m}د ${ss}ث` : `${ss}ث`;
};

export const fmtTs = (s: number) => {
  const ms = Math.round(s * 1000);
  const h = Math.floor(ms / 3600000), m = Math.floor((ms % 3600000) / 60000), sec = Math.floor((ms % 60000) / 1000);
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
};

export const isTauri = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

export async function pickFolder(): Promise<string | null> {
  if (isTauri()) {
    const { open } = await import("@tauri-apps/plugin-dialog");
    const r = await open({ directory: true, multiple: false, title: "اختر مجلد الفيديوهات" });
    return typeof r === "string" ? r : null;
  }
  return window.prompt("أدخل المسار الكامل لمجلد الفيديوهات") || null;
}

export async function pickFolders(): Promise<string[]> {
  if (isTauri()) {
    const { open } = await import("@tauri-apps/plugin-dialog");
    const r = await open({ directory: true, multiple: true, title: "اختر مجلداً أو أكثر للفيديوهات" });
    if (Array.isArray(r)) return r.filter((x): x is string => typeof x === "string");
    return typeof r === "string" ? [r] : [];
  }
  const p = window.prompt("أدخل المسار الكامل لمجلد الفيديوهات");
  return p ? [p] : [];
}

export async function pickFile(exts: string[], title: string): Promise<string | null> {
  if (isTauri()) {
    const { open } = await import("@tauri-apps/plugin-dialog");
    const r = await open({ directory: false, multiple: false, title, filters: [{ name: exts.join(","), extensions: exts }] });
    return typeof r === "string" ? r : null;
  }
  return window.prompt(title) || null;
}
