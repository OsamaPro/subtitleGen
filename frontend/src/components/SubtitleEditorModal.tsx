import { useEffect, useMemo, useState } from "react";
import { api, fmtTs, type Item } from "../api";
import { Modal } from "./ui";

type Cue = { start: number; end: number; text: string; orig?: string; en?: string };

// Detect lines left in a non-Arabic script (CJK, Latin, Cyrillic, Hangul, Kana…)
const FOREIGN = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7afA-Za-z\u0400-\u04ff]/;
const ARABIC = /[\u0600-\u06ff]/;
const needsFix = (t: string) => !!t.trim() && FOREIGN.test(t) && !ARABIC.test(t);

export default function SubtitleEditorModal({ item, onClose }: { item: Item; onClose: () => void }) {
  const [cues, setCues] = useState<Cue[]>([]);
  const [orig, setOrig] = useState<string[]>([]);
  const [hasOrig, setHasOrig] = useState(false);
  const [hasEn, setHasEn] = useState(false);
  const [showEn, setShowEn] = useState(false);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [busyIdx, setBusyIdx] = useState<number | null>(null);
  const [bulk, setBulk] = useState(false);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const [onlyIssues, setOnlyIssues] = useState(false);
  const [query, setQuery] = useState("");

  useEffect(() => {
    api.get<{ cues: Cue[]; has_orig?: boolean; has_en?: boolean }>(`/api/srt?path=${encodeURIComponent(item.srt_path)}`)
      .then((r) => {
        setCues(r.cues);
        setOrig(r.cues.map((c) => c.text));
        setHasOrig(!!r.has_orig);
        setHasEn(!!r.has_en);
      })
      .catch((e) => setErr((e as Error).message))
      .finally(() => setLoading(false));
  }, [item.srt_path]);

  const dirty = useMemo(() => cues.some((c, i) => c.text !== orig[i]), [cues, orig]);
  const issues = useMemo(() => cues.map((c, i) => (needsFix(c.text) ? i : -1)).filter((i) => i >= 0), [cues]);
  const visible = cues
    .map((c, i) => ({ c, i }))
    .filter(({ c, i }) => {
      if (onlyIssues && !issues.includes(i)) return false;
      if (!query) return true;
      const q = query.toLowerCase();
      return (
        c.text.toLowerCase().includes(q) ||
        (c.orig || "").toLowerCase().includes(q) ||
        (c.en || "").toLowerCase().includes(q)
      );
    });

  const setText = (i: number, text: string) => setCues((prev) => prev.map((c, k) => (k === i ? { ...c, text } : c)));

  const translateOne = async (i: number, list = cues) => {
    setBusyIdx(i);
    try {
      const targetSrc = list[i].en || list[i].orig || list[i].text;
      const before = list.slice(Math.max(0, i - 3), i).map((c) => [c.en || c.orig || c.text, c.text]);
      const after = list.slice(i + 1, i + 3).map((c) => c.en || c.orig || c.text);
      const r = await api.post<{ text: string }>("/api/srt/translate-line", { text: targetSrc, before, after });
      setText(i, r.text);
      return r.text;
    } catch (e) {
      setMsg(`✕ تعذرت ترجمة السطر ${i + 1}: ${(e as Error).message}`);
      return null;
    } finally {
      setBusyIdx(null);
    }
  };

  const translateAllIssues = async () => {
    setBulk(true);
    setMsg("");
    let ok = 0;
    for (const i of issues) {
      if ((await translateOne(i)) != null) ok++;
    }
    setBulk(false);
    setMsg(`✓ تمت ترجمة ${ok} من ${issues.length} سطر غير مترجم — لا تنسَ الحفظ.`);
  };

  const save = async () => {
    setSaving(true);
    try {
      await api.put("/api/srt", {
        path: item.srt_path,
        cues: cues.map((c) => ({ start: c.start, end: c.end, text: c.text })),
      });
      setOrig(cues.map((c) => c.text));
      setMsg("✓ تم حفظ ملف الترجمة بنجاح.");
    } catch (e) {
      setMsg(`✕ ${(e as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title={`✏️ محرر الترجمة — ${item.name}`} wide onClose={() => { if (!dirty || confirm("توجد تعديلات غير محفوظة. هل تريد الإغلاق؟")) onClose(); }}>
      {loading ? (
        <p className="py-10 text-center text-sm text-slate-400">جاري تحميل ملف الترجمة…</p>
      ) : err ? (
        <p className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">{err}</p>
      ) : (
        <div className="space-y-3">
          {/* toolbar */}
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-800 bg-slate-950/60 p-2.5 text-xs">
            <span className="rounded-md bg-slate-800 px-2 py-1">{cues.length} سطر</span>
            <span className={`rounded-md px-2 py-1 ${issues.length ? "bg-amber-500/15 text-amber-300" : "bg-emerald-500/15 text-emerald-300"}`}>
              {issues.length ? `⚠ ${issues.length} سطر غير مترجم` : "✓ كل الأسطر مترجمة"}
            </span>
            <input className="input h-8 w-44 py-1 text-xs" placeholder="بحث في النص…" value={query} onChange={(e) => setQuery(e.target.value)} />
            <button type="button" onClick={() => setOnlyIssues(!onlyIssues)}
              className={`rounded-lg border px-2.5 py-1 ${onlyIssues ? "border-amber-500/60 bg-amber-500/15 text-amber-200" : "border-slate-700 text-slate-300"}`}>
              غير المترجم فقط
            </button>
            <button
              type="button"
              disabled={!hasEn}
              onClick={() => setShowEn(!showEn)}
              title={hasEn ? "إظهار أو إخفاء النص الإنجليزي المرحلي من مجلد lang/" : "لا يوجد ملف إنجليزي مرحلي (lang/*.en.srt) لهذا الفيديو"}
              className={`rounded-lg border px-2.5 py-1 disabled:cursor-not-allowed disabled:opacity-40 ${showEn ? "border-sky-500/60 bg-sky-500/15 text-sky-200" : "border-slate-700 text-slate-300"
                }`}
            >
              🇬🇧 {showEn ? "إخفاء الإنجليزية (المرحلية)" : "إظهار الإنجليزية (المرحلية)"}
            </button>
            <div className="mr-auto flex gap-2">
              <button type="button" className="btn-ghost px-3 py-1 text-xs" disabled={!issues.length || bulk || busyIdx !== null} onClick={translateAllIssues}>
                {bulk ? "⏳ جاري الترجمة…" : "🌐 ترجمة كل الناقص"}
              </button>
              <button type="button" className="btn-primary px-4 py-1 text-xs" disabled={!dirty || saving} onClick={save}>
                {saving ? "⏳ حفظ…" : "💾 حفظ التعديلات"}
              </button>
            </div>
          </div>
          {msg && <p className="rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-xs text-amber-200">{msg}</p>}

          {/* cues */}
          <div className="max-h-[60vh] overflow-auto rounded-xl border border-slate-800">
            <table className="w-full text-xs">
              <thead className="sticky top-0 z-10 bg-slate-900 text-slate-400">
                <tr>
                  <th className="w-10 p-2 text-center font-medium">#</th>
                  <th className="w-36 p-2 text-right font-medium">التوقيت</th>
                  {hasOrig && <th className="w-1/4 p-2 text-right font-medium">النص قبل الترجمة</th>}
                  {showEn && hasEn && <th className="w-1/4 p-2 text-left font-medium">النص الإنجليزي (المرحلي)</th>}
                  <th className="p-2 text-right font-medium">النص المترجم</th>
                  <th className="w-24 p-2 text-center font-medium">إجراء</th>
                </tr>
              </thead>
              <tbody>
                {visible.map(({ c, i }) => {
                  const bad = needsFix(c.text);
                  const changed = c.text !== orig[i];
                  return (
                    <tr key={i} className={`border-t border-slate-800/70 ${bad ? "bg-amber-500/5" : ""}`}>
                      <td className="p-2 text-center text-slate-500">{i + 1}</td>
                      <td className="ltr whitespace-nowrap p-2 text-left text-[11px] text-slate-400">{fmtTs(c.start)} → {fmtTs(c.end)}</td>
                      {hasOrig && (
                        <td className="p-2 align-top text-slate-300">
                          <div className="whitespace-pre-wrap rounded-lg border border-slate-800/80 bg-slate-950/50 px-2 py-1.5 text-xs leading-relaxed">
                            {c.orig || "—"}
                          </div>
                        </td>
                      )}
                      {showEn && hasEn && (
                        <td className="ltr p-2 align-top text-left text-sky-200/90">
                          <div className="whitespace-pre-wrap rounded-lg border border-sky-500/20 bg-sky-950/20 px-2 py-1.5 text-xs leading-relaxed">
                            {c.en || "—"}
                          </div>
                        </td>
                      )}
                      <td className="p-1.5 align-top">
                        <textarea rows={Math.min(3, Math.max(1, c.text.split("\n").length))} value={c.text} onChange={(e) => setText(i, e.target.value)}
                          className={`w-full resize-y rounded-lg border bg-slate-950 px-2 py-1.5 text-sm leading-relaxed outline-none focus:border-emerald-500 ${bad ? "border-amber-500/50" : changed ? "border-sky-500/50" : "border-slate-800"}`} />
                      </td>
                      <td className="p-2 text-center align-top">
                        <button type="button" disabled={busyIdx !== null || bulk} onClick={() => translateOne(i)}
                          className={`whitespace-nowrap rounded-lg border px-2 py-1 text-[11px] transition disabled:opacity-40 ${bad ? "border-amber-500/50 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25" : "border-slate-700 text-slate-300 hover:bg-slate-800"}`}>
                          {busyIdx === i ? "⏳" : "ترجمة"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Modal>
  );
}
