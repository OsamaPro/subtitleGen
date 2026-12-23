import { useRef, useState } from "react";
import { api, fmtTs, pickFile } from "../api";

export type Roi = { top: number; bottom: number; left: number; right: number };

type FrameRes = { image: string; duration: number; timestamp: number; video_path: string };

const PRESETS: { label: string; roi: Roi }[] = [
  { label: "أسفل الفيديو (قياسي)", roi: { top: 0.70, bottom: 0.98, left: 0.05, right: 0.95 } },
  { label: "شريط ضيق أسفل (أسرع)", roi: { top: 0.78, bottom: 0.96, left: 0.08, right: 0.92 } },
  { label: "أعلى الفيديو", roi: { top: 0.02, bottom: 0.24, left: 0.05, right: 0.95 } },
  { label: "كامل الإطار", roi: { top: 0.0, bottom: 1.0, left: 0.0, right: 1.0 } },
];

export function OcrRoiPicker({
  roi,
  onChange,
  onCommit,
}: {
  roi: Roi;
  onChange: (r: Roi) => void;
  onCommit: (r: Roi) => void;
}) {
  const [videoPath, setVideoPath] = useState("");
  const [frame, setFrame] = useState<FrameRes | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [dragStart, setDragStart] = useState<{ x: number; y: number } | null>(null);
  const boxRef = useRef<HTMLDivElement | null>(null);

  const loadFrame = async (path: string, opts: { timestamp?: number; ratio?: number }) => {
    setLoading(true);
    setErr("");
    try {
      const res = await api.post<FrameRes>("/api/ocr/frame", { video_path: path, ...opts });
      setFrame(res);
      setVideoPath(res.video_path);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const chooseVideo = async () => {
    const p = await pickFile(["mp4", "mkv", "avi", "mov", "webm", "ts", "m4v"], "اختر فيديو لمعاينة منطقة الترجمة");
    if (p) await loadFrame(p, { ratio: 0.25 });
  };

  const relPos = (e: React.MouseEvent<HTMLDivElement>) => {
    const el = boxRef.current;
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    return { x, y };
  };

  const onMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    const pt = relPos(e);
    if (pt) setDragStart(pt);
  };

  const onMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!dragStart) return;
    const pt = relPos(e);
    if (!pt) return;
    const next: Roi = {
      left: Number(Math.min(dragStart.x, pt.x).toFixed(2)),
      right: Number(Math.max(dragStart.x, pt.x).toFixed(2)),
      top: Number(Math.min(dragStart.y, pt.y).toFixed(2)),
      bottom: Number(Math.max(dragStart.y, pt.y).toFixed(2)),
    };
    if (next.right - next.left >= 0.05 && next.bottom - next.top >= 0.04) {
      onChange(next);
    }
  };

  const onMouseUp = () => {
    if (dragStart) {
      setDragStart(null);
      onCommit(roi);
    }
  };

  const areaPct = Math.max(1, Math.round((roi.bottom - roi.top) * (roi.right - roi.left) * 100));
  const savedPct = Math.max(0, 100 - areaPct);

  return (
    <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-sm font-semibold text-slate-200">🎯 تحديد منطقة الترجمة بصرياً على لقطة الفيديو</div>
          <p className="text-[11px] text-slate-400">
            اختر فيديو واسحب بالماوس مباشرةً فوق منطقة ظهور الترجمة (أو استخدم أشرطة الضبط) لتقليل زمن القراءة.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] text-emerald-300">
            مساحة المسح: {areaPct}% (توفير {savedPct}%)
          </span>
          <button type="button" className="btn-primary px-3 py-1.5 text-xs" onClick={chooseVideo} disabled={loading}>
            {loading ? "⏳ جاري استخراج اللقطة…" : "🎬 اختيار فيديو للمعاينة"}
          </button>
        </div>
      </div>

      {err && <p className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs text-rose-200">{err}</p>}

      {/* Interactive video frame preview */}
      <div
        ref={boxRef}
        onMouseDown={onMouseDown}
        onMouseMove={onMouseMove}
        onMouseUp={onMouseUp}
        onMouseLeave={onMouseUp}
        className="relative mx-auto aspect-video w-full max-w-2xl cursor-crosshair select-none overflow-hidden rounded-xl border border-slate-700 bg-slate-950"
      >
        {frame ? (
          <img src={frame.image} alt="لقطة الفيديو" draggable={false} className="h-full w-full object-contain" />
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-center text-xs text-slate-500">
            <span className="text-3xl">🖼️</span>
            <span>اضغط «اختيار فيديو للمعاينة» لعرض لقطة حقيقية وتحديد مكان الترجمة عليها</span>
          </div>
        )}

        {/* Dimmed mask outside ROI + crisp green ROI box */}
        <div
          className="pointer-events-none absolute border-2 border-emerald-400 bg-emerald-400/20 shadow-[0_0_0_9999px_rgba(2,6,23,0.55)]"
          style={{
            top: `${roi.top * 100}%`,
            height: `${Math.max(0.02, roi.bottom - roi.top) * 100}%`,
            left: `${roi.left * 100}%`,
            width: `${Math.max(0.02, roi.right - roi.left) * 100}%`,
          }}
        >
          <span className="absolute right-1.5 top-1 rounded bg-emerald-500 px-1.5 py-0.5 text-[10px] font-bold text-slate-950">
            منطقة القراءة (OCR)
          </span>
        </div>
      </div>

      {/* Timestamp scrubber when a video is loaded */}
      {frame && frame.duration > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/70 px-3 py-2 text-xs">
          <span className="text-slate-400">زمن اللقطة:</span>
          <span className="ltr font-mono text-emerald-300">{fmtTs(frame.timestamp)}</span>
          <input
            type="range"
            min={0}
            max={Math.max(1, Math.floor(frame.duration))}
            value={Math.floor(frame.timestamp)}
            className="flex-1 accent-emerald-500"
            onChange={(e) => setFrame({ ...frame, timestamp: Number(e.target.value) })}
            onMouseUp={(e) => loadFrame(videoPath, { timestamp: Number((e.target as HTMLInputElement).value) })}
          />
          <div className="flex gap-1">
            {[0.1, 0.25, 0.5, 0.75].map((r) => (
              <button
                key={r}
                type="button"
                className="rounded bg-slate-800 px-2 py-0.5 text-[10px] hover:bg-slate-700"
                onClick={() => loadFrame(videoPath, { ratio: r })}
              >
                {Math.round(r * 100)}%
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Quick presets */}
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <span className="text-slate-400">قوالب سريعة:</span>
        {PRESETS.map((p) => (
          <button
            key={p.label}
            type="button"
            onClick={() => {
              onChange(p.roi);
              onCommit(p.roi);
            }}
            className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] hover:border-emerald-500/50 hover:bg-slate-800"
          >
            {p.label}
          </button>
        ))}
      </div>

      {/* Precision sliders */}
      <div className="grid grid-cols-2 gap-3 text-xs md:grid-cols-4">
        {(["top", "bottom", "left", "right"] as const).map((k) => (
          <label key={k} className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/50 px-2.5 py-1.5">
            <span className="w-10 text-slate-400">{{ top: "أعلى", bottom: "أسفل", left: "يسار", right: "يمين" }[k]}</span>
            <input
              type="range"
              min={0}
              max={1}
              step={0.01}
              value={roi[k]}
              className="flex-1 accent-emerald-500"
              onChange={(e) => onChange({ ...roi, [k]: Number(e.target.value) })}
              onMouseUp={() => onCommit(roi)}
              onTouchEnd={() => onCommit(roi)}
            />
            <span className="w-8 text-left font-mono">{Math.round(roi[k] * 100)}%</span>
          </label>
        ))}
      </div>
    </div>
  );
}
