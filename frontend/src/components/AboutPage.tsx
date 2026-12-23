import type { SystemInfo } from "../api";

const STACK: { icon: string; title: string; items: string[] }[] = [
  {
    icon: "🖥️",
    title: "واجهة سطح المكتب",
    items: ["Tauri v2 (Rust)", "React 18", "TypeScript", "Tailwind CSS v4", "Vite"],
  },
  {
    icon: "⚙️",
    title: "محرك المعالجة الخلفي",
    items: ["Python", "FastAPI", "Uvicorn", "PyInstaller Sidecar", "Netguard (حظر الشبكة)"],
  },
  {
    icon: "🎬",
    title: "الصوت والفيديو والـ OCR",
    items: ["FFmpeg", "Faster-Whisper", "whisper.cpp", "RapidOCR / PaddleOCR / EasyOCR"],
  },
  {
    icon: "🧠",
    title: "النماذج المحلية والتسريع",
    items: ["GGUF (llama-cpp-python)", "Local OpenAI API (Ollama / LM Studio)", "Transformers (hf-cache)", "NVIDIA CUDA / DirectML / Apple Metal"],
  },
];

const HIGHLIGHTS = [
  { icon: "🔒", title: "خصوصية كاملة بدون إنترنت", desc: "جميع العمليات تعمل محلياً على جهازك مع حظر برمجي لأي اتصال خارجي إلا بموافقتك الصريحة." },
  { icon: "🧪", title: "بوابة الاختبار التجريبي", desc: "يعالج أول فيديو فقط للمعاينة والاعتماد قبل استكمال بقية الطابور." },
  { icon: "💾", title: "قاعدة بيانات ونقاط استئناف", desc: "حفظ تلقائي لملفات SRT ونقاط استئناف مرحلية لكل مجلد مع إمكانية الاسترجاع الفوري." },
  { icon: "⚡", title: "تسريع عتادي وإدارة ذكية للذاكرة", desc: "دعم كروت NVIDIA CUDA وDirectML وApple Metal مع مراقبة VRAM وتفريغ النماذج (Eject)." },
];

export default function AboutPage({ system }: { system: SystemInfo | null }) {
  const version = system?.version ?? "0.1.0";

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Hero */}
      <section className="card relative overflow-hidden border-emerald-500/30 bg-gradient-to-br from-slate-900 via-slate-900 to-emerald-950/30 p-7">
        <div className="flex flex-wrap items-center justify-between gap-6">
          <div className="flex items-center gap-4">
            <div className="grid h-16 w-16 shrink-0 place-items-center rounded-2xl bg-gradient-to-br from-emerald-400 to-teal-600 text-3xl font-black text-slate-950 shadow-lg shadow-emerald-500/20">
              ت
            </div>
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2.5">
                <h2 className="text-2xl font-black tracking-tight text-white">SubtitleGen</h2>
                <span className="ltr rounded-full border border-emerald-500/40 bg-emerald-500/15 px-3 py-0.5 text-xs font-bold text-emerald-300">
                  v{version}
                </span>
              </div>
              <p className="text-sm text-slate-300">تطبيق سطح المكتب الاحترافي لترجمة الفيديوهات محلياً بالذكاء الاصطناعي</p>
            </div>
          </div>

          <div className="rounded-2xl border border-slate-700/80 bg-slate-950/70 px-4 py-3 text-xs">
            <span className="block text-[11px] text-slate-400">تطوير وبرمجة</span>
            <span className="mt-0.5 block text-sm font-bold text-emerald-300">
              برمجة Osama Alshami عن طريق أدوات الذكاء الاصطناعي
            </span>
          </div>
        </div>
      </section>

      {/* Overview */}
      <section className="card space-y-4">
        <h3 className="text-base font-bold text-slate-100">📖 لمحة عن البرنامج</h3>
        <p className="leading-relaxed text-sm text-slate-300">
          <strong>SubtitleGen</strong> هو تطبيق سطح مكتب متكامل يعمل على نظامي <strong>Windows</strong> و<strong>macOS</strong> لترجمة مقاطع الفيديو والأفلام والمسلسلات محلياً بالكامل دون الحاجة للاتصال بالإنترنت. يدعم التطبيق استخراج النصوص عبر <strong>التفريغ الصوتي (Whisper)</strong> أو <strong>قراءة الترجمة المطبوعة (OCR)</strong> أو اكتشاف الترجمات المدمجة والخارجية، ثم ترجمتها باستخدام نماذج اللغة المحلية (<strong>GGUF</strong> أو خوادم <strong>Local API</strong> أو <strong>hf-cache</strong>) مع مراعاة سياق الحوارات والضمائر، وتوليد ملفات <code>.srt</code> بترميز <strong>UTF-8</strong> في نفس مسار كل فيديو.
        </p>

        <div className="grid gap-3 pt-1 sm:grid-cols-2">
          {HIGHLIGHTS.map((h) => (
            <div key={h.title} className="rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
              <div className="flex items-center gap-2 font-semibold text-slate-100">
                <span>{h.icon}</span>
                <span>{h.title}</span>
              </div>
              <p className="mt-1 text-xs leading-relaxed text-slate-400">{h.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Tech Stack */}
      <section className="card space-y-4">
        <h3 className="text-base font-bold text-slate-100">🛠️ التقنيات المستخدمة في البرنامج</h3>
        <div className="grid gap-4 md:grid-cols-2">
          {STACK.map((group) => (
            <div key={group.title} className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-100">
                <span>{group.icon}</span>
                <span>{group.title}</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {group.items.map((tech) => (
                  <span
                    key={tech}
                    className="ltr rounded-lg border border-slate-700/80 bg-slate-900 px-2.5 py-1 text-xs text-slate-300"
                  >
                    {tech}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Runtime Info */}
      {system && (
        <section className="card flex flex-wrap items-center justify-between gap-3 text-xs text-slate-400">
          <span>النظام: <strong className="text-slate-200">{system.os} ({system.machine})</strong></span>
          <span>المستخدم: <strong className="text-slate-200">{system.user}</strong></span>
          <span>حماية الشبكة: <strong className="text-emerald-300">{system.netguard ? "مفعّلة 🛡️" : "غير مفعّلة"}</strong></span>
        </section>
      )}
    </div>
  );
}
