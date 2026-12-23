import { useEffect, useState } from "react";
import { api, pickFile, type Settings } from "../api";
import { Field, Toggle } from "./ui";

type VerifyCheck = { id: string; ok: boolean; label: string; detail: string };
type VerifyRes = {
  ok: boolean;
  checks: VerifyCheck[];
  companions: { shards: string[]; missing_shards: string[]; ple_candidates: string[]; mmproj_candidates: string[] };
  command: string[];
};
type ServerStatus = {
  running: boolean;
  pid: number | null;
  exit_code: number | null;
  api_base: string;
  command: string[];
  logs: string[];
  prompt_tps?: number | null;
  gen_tps?: number | null;
};

export function LlamaServerCard({
  s,
  save,
}: {
  s: Settings;
  save: (p: Partial<Settings>) => Promise<void>;
}) {
  const [status, setStatus] = useState<ServerStatus | null>(null);
  const [verify, setVerify] = useState<VerifyRes | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [copied, setCopied] = useState(false);

  const refreshStatus = async () => {
    try {
      const st = await api.get<ServerStatus>("/api/llama-server/status");
      setStatus(st);
    } catch {
      /* ignore */
    }
  };

  useEffect(() => {
    refreshStatus();
    const id = setInterval(refreshStatus, 4000);
    return () => clearInterval(id);
  }, []);

  const runDetect = async (modelPath: string) => {
    if (!modelPath.trim()) return;
    try {
      const d = await api.post<{
        shards: string[];
        missing_shards: string[];
        ple_candidates: string[];
        mmproj_candidates: string[];
      }>("/api/llama-server/detect", { model_path: modelPath });
      const patch: Partial<Settings> = { llama_server_model: modelPath };
      if (d.ple_candidates.length > 0 && !s.llama_server_ple) {
        patch.llama_server_ple = d.ple_candidates[0];
        patch.llama_server_enable_engram = true;
      }
      if (d.mmproj_candidates.length > 0 && !s.llama_server_mmproj) {
        patch.llama_server_mmproj = d.mmproj_candidates[0];
      }
      await save(patch);
      setMsg(
        `تم اكتشاف ${d.shards.length} جزء للنموذج` +
          (d.missing_shards.length ? ` (تنبيه: ${d.missing_shards.length} أجزاء ناقصة!)` : "") +
          (d.ple_candidates.length ? ` • تم إيجاد ملف Engram` : "") +
          (d.mmproj_candidates.length ? ` • تم إيجاد ${d.mmproj_candidates.length} ملف mmproj للصور` : "")
      );
    } catch (e) {
      setMsg((e as Error).message);
    }
  };

  const runVerify = async () => {
    setBusy(true);
    setMsg("");
    try {
      const res = await api.post<VerifyRes>("/api/llama-server/verify", { settings: s });
      setVerify(res);
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const applyPreset = async (preset: "non_thinking" | "thinking" | "custom") => {
    if (preset === "thinking") {
      await save({
        generation_preset: "thinking",
        reasoning_mode: "on",
        temperature: 1.0,
        top_p: 0.95,
        top_k: 20,
        min_p: 0.0,
        presence_penalty: 0.0,
      });
    } else if (preset === "non_thinking") {
      await save({
        generation_preset: "non_thinking",
        reasoning_mode: "off",
        temperature: 0.7,
        top_p: 0.8,
        top_k: 20,
        min_p: 0.0,
        presence_penalty: 1.5,
      });
    } else {
      await save({ generation_preset: "custom" });
    }
  };

  const startServer = async () => {
    setBusy(true);
    setMsg("");
    try {
      const st = await api.post<ServerStatus>("/api/llama-server/start", { settings: s });
      setStatus(st);
      setMsg(`✓ تم تشغيل llama-server (PID: ${st.pid}) وربطه تلقائياً بالمنفذ ${st.api_base}`);
    } catch (e) {
      setMsg(`✗ ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const runAutoTune = async () => {
    setBusy(true);
    setMsg("");
    try {
      const res = await api.post<{ gpu: string; vram_gb: number; profile: string; patch: Partial<Settings> }>(
        "/api/llama-server/auto-tune",
        {}
      );
      await save(res.patch);
      setMsg(`⚡ ${res.profile}`);
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const stopServer = async () => {
    setBusy(true);
    setMsg("");
    try {
      const st = await api.post<ServerStatus>("/api/llama-server/stop", {});
      setStatus(st);
      setMsg("✓ تم إيقاف llama-server بنجاح.");
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const preset = s.generation_preset ?? "non_thinking";
  const cmdStr = (verify?.command?.length ? verify.command : status?.command ?? []).join(" ");

  return (
    <section className="card space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-base font-bold">
            إعدادات llama-server التلقائية (Qwen4 · Engram · MTP · قراءة الصور mmproj)
          </h3>
          <p className="text-xs text-slate-400">
            ضبط تلقائي لمعاملات Engram (--ple) و MTP و mmap/lazy-mode وتفريغ per_layer_token_embd=CPU، مع تمرير --mmproj لقراءة النصوص المصورة.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {status?.running && status.prompt_tps != null && (
            <span className="rounded-full border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 text-[11px] font-medium text-sky-200">
              معالجة: {status.prompt_tps.toFixed(1)} tok/s
            </span>
          )}
          {status?.running && status.gen_tps != null && (
            <span className="rounded-full border border-violet-500/40 bg-violet-500/15 px-2.5 py-1 text-[11px] font-medium text-violet-200">
              توليد: {status.gen_tps.toFixed(1)} tok/s
            </span>
          )}
          <span
            className={`rounded-full px-2.5 py-1 text-xs font-medium ${
              status?.running
                ? "border border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                : "border border-slate-700 bg-slate-800 text-slate-400"
            }`}
          >
            {status?.running ? `● يعمل (PID ${status.pid})` : "○ متوقف"}
          </span>
        </div>
      </div>

      {/* 1. Paths & Auto-detection */}
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="مسار llama-server.exe" hint="اتركه فارغاً للاكتشاف التلقائي من PATH — تأكد أنه إصدار حديث يدعم Qwen4">
          <div className="flex gap-2">
            <input
              className="input ltr flex-1 text-left text-xs"
              value={s.llama_server_bin ?? ""}
              placeholder="C:\llama.cpp\llama-server.exe"
              onChange={(e) => save({ llama_server_bin: e.target.value })}
            />
            <button
              className="btn-ghost shrink-0 px-2.5 text-xs"
              onClick={async () => {
                const p = await pickFile(["exe"], "اختر ملف llama-server.exe");
                if (p) await save({ llama_server_bin: p });
              }}
            >
              تصفح
            </button>
          </div>
        </Field>

        <Field label="ملف النموذج الأساسي (-m)" hint="اختر الجزء الأول (مثل Qwen4-...-00001-of-00002.gguf) وسيتم التحقق من بقية الأجزاء واكتشاف Engram و mmproj تلقائياً">
          <div className="flex gap-2">
            <input
              className="input ltr flex-1 text-left text-xs"
              value={s.llama_server_model ?? ""}
              placeholder="D:\Models\Qwen4-35B-A3B-UD-Q6_K_XL-00001-of-00002.gguf"
              onChange={(e) => save({ llama_server_model: e.target.value })}
            />
            <button
              className="btn-ghost shrink-0 px-2.5 text-xs"
              onClick={async () => {
                const p = await pickFile(["gguf"], "اختر ملف النموذج الأساسي (GGUF)");
                if (p) await runDetect(p);
              }}
            >
              تصفح
            </button>
            <button
              className="btn-ghost shrink-0 px-2.5 text-xs"
              disabled={!s.llama_server_model}
              onClick={() => runDetect(s.llama_server_model ?? "")}
            >
              اكتشاف تلقائي
            </button>
          </div>
        </Field>

        <Field label="مسار ملف Engram (--ple)" hint="يبقى مجلد engram في مكانه الأصلي (.gguf_file) ويعمل كبديل للجزء الثاني من النموذج">
          <div className="flex gap-2">
            <input
              className="input ltr flex-1 text-left text-xs"
              value={s.llama_server_ple ?? ""}
              placeholder="D:\Models\engram\Qwen4-35B-A3B-engram-Q8_0.gguf_file"
              onChange={(e) => save({ llama_server_ple: e.target.value })}
            />
            <button
              className="btn-ghost shrink-0 px-2.5 text-xs"
              onClick={async () => {
                const p = await pickFile(["gguf_file", "gguf"], "اختر ملف Engram (--ple)");
                if (p) await save({ llama_server_ple: p, llama_server_enable_engram: true });
              }}
            >
              تصفح
            </button>
          </div>
        </Field>

        <Field label="ملف قراءة الصور (--mmproj)" hint="مرّر mmproj-BF16.gguf أو mmproj-F16.gguf لتمكين قراءة وترجمة النصوص المصورة">
          <div className="flex gap-2">
            <input
              className="input ltr flex-1 text-left text-xs"
              value={s.llama_server_mmproj ?? ""}
              placeholder="D:\Models\mmproj-BF16.gguf"
              onChange={(e) => save({ llama_server_mmproj: e.target.value })}
            />
            <button
              className="btn-ghost shrink-0 px-2.5 text-xs"
              onClick={async () => {
                const p = await pickFile(["gguf"], "اختر ملف mmproj للصور");
                if (p) await save({ llama_server_mmproj: p, llama_server_enable_vision: true });
              }}
            >
              تصفح
            </button>
          </div>
        </Field>
      </div>

      {/* 2. Engram / MTP / Vision / Context toggles */}
      <div className="grid gap-3 rounded-xl border border-slate-800 bg-slate-950/50 p-3 md:grid-cols-3">
        <Toggle
          checked={s.llama_server_enable_engram ?? true}
          onChange={(v) => save({ llama_server_enable_engram: v })}
          label="تفعيل Engram (--ple)"
        />
        <Toggle
          checked={s.llama_server_enable_mtp ?? true}
          onChange={(v) => save({ llama_server_enable_mtp: v })}
          label="تفعيل MTP (--spec-type draft-mtp)"
        />
        <Toggle
          checked={s.llama_server_enable_vision ?? false}
          onChange={(v) => save({ llama_server_enable_vision: v })}
          label="تفعيل قراءة الصور (--mmproj)"
        />
        <Toggle
          checked={s.llama_server_mmap ?? true}
          onChange={(v) => save({ llama_server_mmap: v })}
          label="--load-mode mmap"
        />
        <Toggle
          checked={s.llama_server_lazy_mode ?? true}
          onChange={(v) => save({ llama_server_lazy_mode: v })}
          label="--lazy-mode on"
        />
        <Toggle
          checked={s.llama_server_cpu_ple_offload ?? true}
          onChange={(v) => save({ llama_server_cpu_ple_offload: v })}
          label="-ot per_layer_token_embd=CPU"
        />
        <Toggle
          checked={s.llama_server_flash_attn ?? true}
          onChange={(v) => save({ llama_server_flash_attn: v })}
          label="Flash Attention (-fa on)"
        />
        <Toggle
          checked={s.llama_server_jinja ?? true}
          onChange={(v) => save({ llama_server_jinja: v })}
          label="قالب المحادثة (--jinja)"
        />
      </div>

      <div className="grid gap-3 md:grid-cols-6">
        <Field label="حجم السياق (-c)">
          <input
            type="number"
            className="input ltr text-left"
            value={s.llama_server_ctx ?? 32768}
            onChange={(e) => save({ llama_server_ctx: Number(e.target.value) || 32768 })}
          />
        </Field>
        <Field label="طبقات GPU (-ngl)">
          <input
            type="number"
            className="input ltr text-left"
            value={s.llama_server_ngl ?? 99}
            onChange={(e) => save({ llama_server_ngl: Number(e.target.value) })}
          />
        </Field>
        <Field label="ضغط KV Cache">
          <select
            className="input ltr text-left text-xs"
            value={s.llama_server_kv_cache ?? "q8_0"}
            onChange={(e) => save({ llama_server_kv_cache: e.target.value as "f16" | "q8_0" | "q4_0" })}
          >
            <option value="q8_0">q8_0 (موصى به)</option>
            <option value="q4_0">q4_0 (توفير VRAM)</option>
            <option value="f16">f16 (بدون ضغط)</option>
          </select>
        </Field>
        <Field label="نوع MTP">
          <select
            className="input ltr text-left text-xs"
            value={s.llama_server_spec_type ?? "draft-mtp"}
            onChange={(e) => save({ llama_server_spec_type: e.target.value as "draft-mtp" | "draft-mtp,ngram-mod" })}
          >
            <option value="draft-mtp">draft-mtp</option>
            <option value="draft-mtp,ngram-mod">draft-mtp,ngram-mod</option>
          </select>
        </Field>
        <Field label="MTP n-max">
          <input
            type="number"
            className="input ltr text-left"
            value={s.llama_server_spec_draft_n_max ?? 2}
            onChange={(e) => save({ llama_server_spec_draft_n_max: Number(e.target.value) || 2 })}
          />
        </Field>
        <Field label="المنفذ (--port)">
          <input
            type="number"
            className="input ltr text-left"
            value={s.llama_server_port ?? 8080}
            onChange={(e) => save({ llama_server_port: Number(e.target.value) || 8080 })}
          />
        </Field>
      </div>

      {/* 3. Generation & Thinking / Non-thinking Mode */}
      <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/50 p-3">
        <div className="text-xs font-semibold text-slate-300">مواءمة الحرارة ووضع التفكير (Generation Mode)</div>
        <div className="grid gap-2 md:grid-cols-3">
          <button
            onClick={() => applyPreset("non_thinking")}
            className={`rounded-xl border p-2.5 text-right text-xs transition ${
              preset === "non_thinking"
                ? "border-emerald-500 bg-emerald-500/10 text-emerald-200"
                : "border-slate-700 hover:bg-slate-800"
            }`}
          >
            <div className="font-bold">⚡ Non-thinking Mode (مباشر وسريع)</div>
            <div className="mt-1 ltr text-[10px] text-slate-400">
              --reasoning off · temp 0.7 · top-p 0.8 · top-k 20 · min-p 0.0 · pres 1.5
            </div>
          </button>
          <button
            onClick={() => applyPreset("thinking")}
            className={`rounded-xl border p-2.5 text-right text-xs transition ${
              preset === "thinking"
                ? "border-sky-500 bg-sky-500/10 text-sky-200"
                : "border-slate-700 hover:bg-slate-800"
            }`}
          >
            <div className="font-bold">🧠 Thinking Mode (للنصوص المعقدة والمجازية)</div>
            <div className="mt-1 ltr text-[10px] text-slate-400">
              temp 1.0 · top-p 0.95 · top-k 20 · min-p 0.0
            </div>
          </button>
          <button
            onClick={() => applyPreset("custom")}
            className={`rounded-xl border p-2.5 text-right text-xs transition ${
              preset === "custom"
                ? "border-amber-500 bg-amber-500/10 text-amber-200"
                : "border-slate-700 hover:bg-slate-800"
            }`}
          >
            <div className="font-bold">🎛️ مخصص (Custom)</div>
            <div className="mt-1 text-[10px] text-slate-400">تعديل يدوي للحرارة و top-p و presence-penalty</div>
          </button>
        </div>

        {preset === "custom" && (
          <div className="mt-2 grid gap-2 md:grid-cols-5">
            <Field label="Temp">
              <input
                type="number"
                step="0.05"
                className="input ltr text-left text-xs"
                value={s.temperature}
                onChange={(e) => save({ temperature: Number(e.target.value) })}
              />
            </Field>
            <Field label="Top-P">
              <input
                type="number"
                step="0.05"
                className="input ltr text-left text-xs"
                value={s.top_p ?? 0.8}
                onChange={(e) => save({ top_p: Number(e.target.value) })}
              />
            </Field>
            <Field label="Top-K">
              <input
                type="number"
                className="input ltr text-left text-xs"
                value={s.top_k ?? 20}
                onChange={(e) => save({ top_k: Number(e.target.value) })}
              />
            </Field>
            <Field label="Min-P">
              <input
                type="number"
                step="0.01"
                className="input ltr text-left text-xs"
                value={s.min_p ?? 0.0}
                onChange={(e) => save({ min_p: Number(e.target.value) })}
              />
            </Field>
            <Field label="Presence Penalty">
              <input
                type="number"
                step="0.1"
                className="input ltr text-left text-xs"
                value={s.presence_penalty ?? 1.5}
                onChange={(e) => save({ presence_penalty: Number(e.target.value) })}
              />
            </Field>
          </div>
        )}
      </div>

      {/* 4. Actions: Auto-Tune, Verify, Start, Stop */}
      <div className="flex flex-wrap items-center gap-2">
        <button className="btn-ghost border-sky-500/40 bg-sky-500/10 text-sky-200 hover:bg-sky-500/20" disabled={busy} onClick={runAutoTune}>
          ⚡ ضبط تلقائي حسب عتاد جهازك (GPU Auto-Tune)
        </button>
        <button className="btn-ghost" disabled={busy} onClick={runVerify}>
          🔍 تحقق من الملفات والجاهزية
        </button>
        {!status?.running ? (
          <button className="btn-primary" disabled={busy} onClick={startServer}>
            ▶ تشغيل llama-server
          </button>
        ) : (
          <button
            className="rounded-xl border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs font-semibold text-rose-200 hover:bg-rose-500/25"
            disabled={busy}
            onClick={stopServer}
          >
            ■ إيقاف llama-server
          </button>
        )}
        {cmdStr && (
          <button
            className="btn-ghost text-xs"
            onClick={() => {
              navigator.clipboard?.writeText(cmdStr);
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            }}
          >
            {copied ? "✓ تم النسخ" : "📋 نسخ أمر التشغيل"}
          </button>
        )}
      </div>

      {msg && (
        <div className="rounded-xl border border-slate-700 bg-slate-950/70 px-3 py-2 text-xs text-amber-200">
          {msg}
        </div>
      )}

      {verify && (
        <div className="space-y-1.5 rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
          {verify.checks.map((c) => (
            <div key={c.id} className="flex items-start gap-2">
              <span className={c.ok ? "text-emerald-400" : "text-rose-400"}>{c.ok ? "✓" : "✗"}</span>
              <div>
                <span className="font-semibold text-slate-200">{c.label}: </span>
                <span className="text-slate-400">{c.detail}</span>
              </div>
            </div>
          ))}
        </div>
      )}

      {cmdStr && (
        <pre className="ltr overflow-x-auto rounded-xl border border-slate-800 bg-slate-950 p-2.5 text-left font-mono text-[11px] text-slate-300">
          {cmdStr}
        </pre>
      )}

      {status?.logs && status.logs.length > 0 && (
        <details className="rounded-xl border border-slate-800 bg-slate-950/70 p-2.5">
          <summary className="cursor-pointer text-xs font-semibold text-slate-300">
            سجل llama-server المباشر ({status.logs.length} سطر — سرعة المعالجة والتوليد)
          </summary>
          <pre className="ltr mt-2 max-h-48 overflow-auto text-left font-mono text-[10px] text-slate-400">
            {status.logs.join("\n")}
          </pre>
        </details>
      )}
    </section>
  );
}
