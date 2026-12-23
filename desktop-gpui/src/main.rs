#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod api;
mod engine;

use gpui_kit::component::button::{Button, ButtonVariants};
use gpui_kit::prelude::FluentBuilder;
use gpui_kit::*;
use serde_json::json;

#[derive(Clone, Copy, PartialEq, Eq)]
enum Tab {
    Paths,
    Translation,
    Model,
    Log,
    About,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum ModelPanel {
    None,
    Translator,
    Asr,
    Ocr,
}

struct SubtitleGenApp {
    tab: Tab,
    model_panel: ModelPanel,
    online: bool,
    settings: api::Settings,
    model_status: api::ModelStatus,
    job: api::JobState,
    audit: Vec<api::AuditEntry>,
    folders: Vec<String>,
    notice: String,
    _engine: engine::EngineGuard,
}

impl SubtitleGenApp {
    fn new() -> Self {
        let guard = engine::ensure_started();
        let online = api::health();
        let settings = api::get_settings().unwrap_or_default();
        let model_status = if online { api::get_model_status() } else { Default::default() };
        let job = if online { api::get_job() } else { Default::default() };
        Self {
            tab: Tab::Paths,
            model_panel: ModelPanel::None,
            online,
            settings,
            model_status,
            job,
            audit: Vec::new(),
            folders: Vec::new(),
            notice: String::new(),
            _engine: guard,
        }
    }

    fn refresh(&mut self) {
        self.online = api::health();
        if self.online {
            if let Some(s) = api::get_settings() {
                self.settings = s;
            }
            self.model_status = api::get_model_status();
            self.job = api::get_job();
            if self.tab == Tab::Log {
                self.audit = api::get_audit();
            }
        }
    }

    fn save_patch(&mut self, patch: serde_json::Value) {
        if let Some(s) = api::put_settings(patch) {
            self.settings = s;
            self.model_status = api::get_model_status();
        }
    }

    fn card(&self) -> Div {
        div()
            .flex()
            .flex_col()
            .gap_3()
            .rounded_xl()
            .border_1()
            .border_color(rgb(0x1e293b))
            .bg(rgb(0x0f172a))
            .p_4()
    }

    fn render_sidebar(&self, cx: &mut Context<Self>) -> impl IntoElement {
        let tabs = [
            (Tab::Paths, "📂  إعداد المسارات", "المجلدات · الفحص · التشغيل"),
            (Tab::Translation, "🌐  الترجمة", "الإحصائيات · الطابور · التحكم"),
            (Tab::Model, "🧠  تهيئة النموذج", "LLM · Whisper · OCR"),
            (Tab::Log, "📜  السجل", "سجل العمليات والتدقيق"),
            (Tab::About, "ℹ️  عن البرنامج", "الإصدار والتقنيات"),
        ];

        let mut nav = div().flex().flex_col().gap_1().flex_1().p_3();
        for (t, title, sub) in tabs {
            let active = self.tab == t;
            nav = nav.child(
                div()
                    .id(SharedString::from(format!("nav-{title}")))
                    .cursor_pointer()
                    .flex()
                    .flex_col()
                    .gap_0p5()
                    .rounded_lg()
                    .px_3()
                    .py_2()
                    .bg(if active { rgb(0x064e3b) } else { rgb(0x020617) })
                    .border_1()
                    .border_color(if active { rgb(0x10b981) } else { rgb(0x0f172a) })
                    .on_click(cx.listener(move |this, _, _, cx| {
                        this.tab = t;
                        this.refresh();
                        cx.notify();
                    }))
                    .child(div().text_sm().font_weight(FontWeight::BOLD).text_color(rgb(0xf8fafc)).child(title))
                    .child(div().text_xs().text_color(rgb(0x94a3b8)).child(sub)),
            );
        }

        let status_txt = if !self.online {
            "○ المحرك غير متصل"
        } else if self.model_status.status == "connected" || self.model_status.status == "ready" {
            "● Local API: متصل"
        } else {
            "○ Local API: غير متصل"
        };

        div()
            .flex()
            .flex_col()
            .w(px(250.0))
            .h_full()
            .border_r_1()
            .border_color(rgb(0x1e293b))
            .bg(rgb(0x020617))
            .child(
                div()
                    .flex()
                    .items_center()
                    .gap_3()
                    .border_b_1()
                    .border_color(rgb(0x1e293b))
                    .px_4()
                    .py_4()
                    .child(
                        div()
                            .flex()
                            .items_center()
                            .justify_center()
                            .size(px(36.0))
                            .rounded_lg()
                            .bg(rgb(0x10b981))
                            .text_color(rgb(0x020617))
                            .font_weight(FontWeight::BOLD)
                            .child("ت"),
                    )
                    .child(
                        div()
                            .flex()
                            .flex_col()
                            .child(div().font_weight(FontWeight::BOLD).text_color(rgb(0xffffff)).child("SubtitleGen"))
                            .child(div().text_xs().text_color(rgb(0x94a3b8)).child("GPUI Kit · Native Rust")),
                    ),
            )
            .child(nav)
            .child(
                div()
                    .flex()
                    .flex_col()
                    .gap_2()
                    .border_t_1()
                    .border_color(rgb(0x1e293b))
                    .p_3()
                    .child(div().text_xs().text_color(rgb(0x34d399)).child(status_txt))
                    .child(
                        Button::new("refresh-btn")
                            .label("🔄 تحديث الحالة")
                            .on_click(cx.listener(|this, _, _, cx| {
                                this.refresh();
                                cx.notify();
                            })),
                    ),
            )
    }

    fn render_paths(&self, cx: &mut Context<Self>) -> impl IntoElement {
        let llm_label = self
            .model_status
            .models
            .first()
            .cloned()
            .unwrap_or_else(|| if self.settings.api_model.is_empty() { "غير متصل".into() } else { self.settings.api_model.clone() });
        let is_ocr = self.settings.source_mode == "ocr";

        let mut folders_box = div().flex().flex_col().gap_2();
        if self.folders.is_empty() {
            folders_box = folders_box.child(div().text_xs().text_color(rgb(0x64748b)).child("لم يتم اختيار مجلدات بعد — اضغط «إضافة مجلد» بالأسفل."));
        } else {
            for (idx, f) in self.folders.iter().enumerate() {
                folders_box = folders_box.child(
                    div()
                        .flex()
                        .items_center()
                        .justify_between()
                        .rounded_lg()
                        .bg(rgb(0x020617))
                        .border_1()
                        .border_color(rgb(0x1e293b))
                        .px_3()
                        .py_2()
                        .child(div().text_xs().text_color(rgb(0xe2e8f0)).child(format!("{}. {}", idx + 1, f)))
                        .child(
                            Button::new(SharedString::from(format!("rm-dir-{idx}")))
                                .label("✕")
                                .on_click(cx.listener(move |this, _, _, cx| {
                                    if idx < this.folders.len() {
                                        this.folders.remove(idx);
                                        cx.notify();
                                    }
                                })),
                        ),
                );
            }
        }

        div()
            .flex()
            .flex_col()
            .gap_4()
            // Readiness grid
            .child(
                self.card().child(
                    div()
                        .flex()
                        .items_center()
                        .justify_between()
                        .gap_3()
                        .child(
                            div()
                                .flex()
                                .flex_1()
                                .gap_3()
                                .child(self.stat_tile("🤖 نموذج الترجمة", &llm_label))
                                .child(self.stat_tile("🎙️ تفريغ الصوت", &format!("{} ({})", self.settings.asr_backend, self.settings.whisper_model)))
                                .child(self.stat_tile("🖼️ محرك OCR", &self.settings.ocr_engine)),
                        )
                        .child(
                            Button::new("goto-model")
                                .label("⚙️ تهيئة النموذج")
                                .on_click(cx.listener(|this, _, _, cx| {
                                    this.tab = Tab::Model;
                                    cx.notify();
                                })),
                        ),
                ),
            )
            // Folder queue + extraction mode
            .child(
                self.card()
                    .child(div().font_weight(FontWeight::BOLD).text_color(rgb(0xf8fafc)).child("📂 مجلدات الفيديوهات وطريقة استخراج النص"))
                    .child(folders_box)
                    .child(
                        div()
                            .flex()
                            .gap_2()
                            .child(
                                Button::new("pick-folder")
                                    .label("➕ إضافة مجلد")
                                    .on_click(cx.listener(|this, _, _, cx| {
                                        if let Some(p) = rfd::FileDialog::new().pick_folder() {
                                            let s = p.to_string_lossy().to_string();
                                            if !this.folders.contains(&s) {
                                                this.folders.push(s);
                                            }
                                            cx.notify();
                                        }
                                    })),
                            )
                            .child(
                                Button::new("mode-ocr")
                                    .label(if is_ocr { "✓ قراءة الترجمة المطبوعة" } else { "قراءة الترجمة المطبوعة" })
                                    .on_click(cx.listener(|this, _, _, cx| {
                                        this.save_patch(json!({ "source_mode": "ocr" }));
                                        cx.notify();
                                    })),
                            )
                            .child(
                                Button::new("mode-asr")
                                    .label(if !is_ocr { "✓ تفريغ الصوت إلى نص" } else { "تفريغ الصوت إلى نص" })
                                    .on_click(cx.listener(|this, _, _, cx| {
                                        this.save_patch(json!({ "source_mode": "asr" }));
                                        cx.notify();
                                    })),
                            )
                            .child(
                                Button::new("start-job")
                                    .primary()
                                    .label("▶ بدء الترجمة")
                                    .on_click(cx.listener(|this, _, _, cx| {
                                        if this.folders.is_empty() {
                                            this.notice = "يرجى إضافة مجلد واحد على الأقل أولاً.".into();
                                        } else {
                                            match api::start_job(&this.folders) {
                                                Ok(()) => {
                                                    this.notice.clear();
                                                    this.tab = Tab::Translation;
                                                    this.refresh();
                                                }
                                                Err(e) => this.notice = e,
                                            }
                                        }
                                        cx.notify();
                                    })),
                            ),
                    ),
            )
    }

    fn render_translation(&self, cx: &mut Context<Self>) -> impl IntoElement {
        let total = self.job.items.len();
        let done = self.job.items.iter().filter(|i| i.status == "done" || i.status == "skipped").count();
        let failed = self.job.items.iter().filter(|i| i.status == "failed").count();
        let pending = self.job.items.iter().filter(|i| i.status == "pending").count();

        let mut rows = div().flex().flex_col().gap_2();
        if self.job.items.is_empty() {
            rows = rows.child(div().text_xs().text_color(rgb(0x64748b)).child("لا توجد فيديوهات في الطابور حالياً."));
        } else {
            for (idx, it) in self.job.items.iter().enumerate() {
                let id_up = it.id.clone();
                let id_dn = it.id.clone();
                let id_retry = it.id.clone();
                let id_clear = it.id.clone();
                let pct = (it.progress.clamp(0.0, 1.0) * 100.0).round() as u32;
                rows = rows.child(
                    div()
                        .flex()
                        .items_center()
                        .justify_between()
                        .gap_3()
                        .rounded_lg()
                        .border_1()
                        .border_color(rgb(0x1e293b))
                        .bg(rgb(0x020617))
                        .px_3()
                        .py_2()
                        .child(
                            div()
                                .flex()
                                .items_center()
                                .gap_2()
                                .child(div().text_xs().text_color(rgb(0x64748b)).child(format!("#{}", idx + 1)))
                                .child(div().text_sm().text_color(rgb(0xf1f5f9)).child(it.name.clone()))
                                .child(div().text_xs().text_color(rgb(0x38bdf8)).child(format!("[{} · {}%]", it.status, pct))),
                        )
                        .child(
                            div()
                                .flex()
                                .gap_1()
                                .child(Button::new(SharedString::from(format!("up-{idx}"))).label("▲").on_click(cx.listener(move |this, _, _, cx| {
                                    api::post_json("/api/job/reorder-item", json!({ "item_id": id_up, "direction": -1 }));
                                    this.refresh();
                                    cx.notify();
                                })))
                                .child(Button::new(SharedString::from(format!("dn-{idx}"))).label("▼").on_click(cx.listener(move |this, _, _, cx| {
                                    api::post_json("/api/job/reorder-item", json!({ "item_id": id_dn, "direction": 1 }));
                                    this.refresh();
                                    cx.notify();
                                })))
                                .child(Button::new(SharedString::from(format!("retry-{idx}"))).label("🔄 إعادة").on_click(cx.listener(move |this, _, _, cx| {
                                    api::post_json("/api/job/retry-item", json!({ "item_id": id_retry }));
                                    this.refresh();
                                    cx.notify();
                                })))
                                .child(Button::new(SharedString::from(format!("clr-{idx}"))).label("🗑️ حذف").on_click(cx.listener(move |this, _, _, cx| {
                                    api::post_json("/api/job/clear-item", json!({ "item_id": id_clear }));
                                    this.refresh();
                                    cx.notify();
                                }))),
                        ),
                );
            }
        }

        div()
            .flex()
            .flex_col()
            .gap_4()
            // Control bar
            .child(
                self.card().child(
                    div()
                        .flex()
                        .items_center()
                        .justify_between()
                        .child(
                            div()
                                .flex()
                                .gap_2()
                                .child(Button::new("pause-btn").label("⏸️ إيقاف مؤقت").on_click(cx.listener(|this, _, _, cx| {
                                    api::post_empty("/api/job/pause");
                                    this.refresh();
                                    cx.notify();
                                })))
                                .child(Button::new("resume-btn").primary().label("▶ استئناف").on_click(cx.listener(|this, _, _, cx| {
                                    api::post_empty("/api/job/resume");
                                    this.refresh();
                                    cx.notify();
                                })))
                                .child(Button::new("stop-btn").label("■ إيقاف").on_click(cx.listener(|this, _, _, cx| {
                                    api::post_json("/api/job/stop", json!({ "mode": "immediate" }));
                                    this.refresh();
                                    cx.notify();
                                }))),
                        )
                        .child(div().text_xs().text_color(rgb(0x94a3b8)).child(format!("الحالة: {}", self.job.status))),
                ),
            )
            // 4-column stats grid
            .child(
                div()
                    .flex()
                    .gap_3()
                    .child(self.stat_tile("الإجمالي", &total.to_string()))
                    .child(self.stat_tile("مكتمل", &done.to_string()))
                    .child(self.stat_tile("بانتظار الدور", &pending.to_string()))
                    .child(self.stat_tile("فشل", &failed.to_string())),
            )
            // Queue table
            .child(
                self.card()
                    .child(div().font_weight(FontWeight::BOLD).text_color(rgb(0xf8fafc)).child("📋 سجل الفيديوهات وطابور الترجمة"))
                    .child(rows),
            )
    }

    fn render_model(&self, cx: &mut Context<Self>) -> impl IntoElement {
        let mut root = div()
            .flex()
            .flex_col()
            .gap_4()
            .child(
                self.card()
                    .child(div().font_weight(FontWeight::BOLD).text_color(rgb(0xf8fafc)).child("📊 ملخص الجاهزية — اختر المكوّن لتهيئته"))
                    .child(
                        div()
                            .flex()
                            .gap_3()
                            .child(Button::new("panel-tr").label("🤖 نموذج الترجمة (LLM)").on_click(cx.listener(|this, _, _, cx| {
                                this.model_panel = if this.model_panel == ModelPanel::Translator { ModelPanel::None } else { ModelPanel::Translator };
                                cx.notify();
                            })))
                            .child(Button::new("panel-asr").label("🎙️ نموذج الصوت (Whisper)").on_click(cx.listener(|this, _, _, cx| {
                                this.model_panel = if this.model_panel == ModelPanel::Asr { ModelPanel::None } else { ModelPanel::Asr };
                                cx.notify();
                            })))
                            .child(Button::new("panel-ocr").label("🖼️ محرك OCR").on_click(cx.listener(|this, _, _, cx| {
                                this.model_panel = if this.model_panel == ModelPanel::Ocr { ModelPanel::None } else { ModelPanel::Ocr };
                                cx.notify();
                            }))),
                    ),
            );

        if self.model_panel == ModelPanel::Translator {
            root = root.child(
                self.card()
                    .child(div().font_weight(FontWeight::BOLD).text_color(rgb(0xf8fafc)).child("🤖 تهيئة نموذج الترجمة (LLM)"))
                    .child(div().text_xs().text_color(rgb(0x94a3b8)).child(format!("المحرك الحالي: {} · العنوان: {}", self.settings.translator_backend, self.settings.api_base)))
                    .child(
                        div()
                            .flex()
                            .gap_2()
                            .child(Button::new("be-openai").label("خادم API محلي").on_click(cx.listener(|this, _, _, cx| {
                                this.save_patch(json!({ "translator_backend": "openai" }));
                                cx.notify();
                            })))
                            .child(Button::new("be-llama").label("ملف GGUF / llama-server").on_click(cx.listener(|this, _, _, cx| {
                                this.save_patch(json!({ "translator_backend": "llama_cpp" }));
                                cx.notify();
                            })))
                            .child(Button::new("preset-fast").label("⚡ Non-thinking Mode").on_click(cx.listener(|this, _, _, cx| {
                                this.save_patch(json!({ "generation_preset": "non_thinking" }));
                                cx.notify();
                            })))
                            .child(Button::new("preset-think").label("🧠 Thinking Mode").on_click(cx.listener(|this, _, _, cx| {
                                this.save_patch(json!({ "generation_preset": "thinking" }));
                                cx.notify();
                            }))),
                    ),
            );
        } else if self.model_panel == ModelPanel::Asr {
            root = root.child(
                self.card()
                    .child(div().font_weight(FontWeight::BOLD).text_color(rgb(0xf8fafc)).child("🎙️ تهيئة نموذج الصوت (Whisper)"))
                    .child(div().text_xs().text_color(rgb(0x94a3b8)).child(format!("المحرك: {} · النموذج: {}", self.settings.asr_backend, self.settings.whisper_model))),
            );
        } else if self.model_panel == ModelPanel::Ocr {
            root = root.child(
                self.card()
                    .child(div().font_weight(FontWeight::BOLD).text_color(rgb(0xf8fafc)).child("🖼️ تهيئة محرك قراءة الترجمة المطبوعة (OCR)"))
                    .child(
                        div()
                            .flex()
                            .gap_2()
                            .child(Button::new("ocr-rapid").label("RapidOCR").on_click(cx.listener(|this, _, _, cx| {
                                this.save_patch(json!({ "ocr_engine": "rapidocr" }));
                                cx.notify();
                            })))
                            .child(Button::new("ocr-u2").label("Unlimited-OCR-2 (GGUF)").on_click(cx.listener(|this, _, _, cx| {
                                this.save_patch(json!({ "ocr_engine": "unlimited_ocr2" }));
                                cx.notify();
                            })))
                            .child(Button::new("wf-dual").label("⚡ منفذان بالتبادل").on_click(cx.listener(|this, _, _, cx| {
                                this.save_patch(json!({ "unlimited_ocr2_workflow": "dual_port" }));
                                cx.notify();
                            })))
                            .child(Button::new("wf-two").label("📋 مرحلتان (OCR ثم ترجمة)").on_click(cx.listener(|this, _, _, cx| {
                                this.save_patch(json!({ "unlimited_ocr2_workflow": "two_pass" }));
                                cx.notify();
                            }))),
                    ),
            );
        }
        root
    }

    fn render_log(&self) -> impl IntoElement {
        let mut list = div().flex().flex_col().gap_1();
        for e in self.audit.iter().rev().take(25) {
            list = list.child(div().text_xs().text_color(rgb(0xcbd5e1)).child(format!("[{}] {} — {}", e.ts, e.level, e.event)));
        }
        self.card()
            .child(div().font_weight(FontWeight::BOLD).text_color(rgb(0xf8fafc)).child("📜 سجل العمليات والتدقيق"))
            .child(list)
    }

    fn render_about(&self) -> impl IntoElement {
        self.card()
            .child(div().text_lg().font_weight(FontWeight::BOLD).text_color(rgb(0x34d399)).child("SubtitleGen v0.2.0 — GPUI Kit Edition"))
            .child(div().text_sm().text_color(rgb(0xe2e8f0)).child("برمجة: Osama Alshami عن طريق أدوات الذكاء الاصطناعي"))
            .child(div().text_xs().text_color(rgb(0x94a3b8)).child("واجهة سطح مكتب أصلية مسرّعة ببطاقة الرسوميات (Rust + GPUI Kit) متصلة بمحرك Python FastAPI المحلي بالكامل بدون إنترنت."))
    }

    fn stat_tile(&self, label: &str, value: &str) -> Div {
        div()
            .flex()
            .flex_col()
            .flex_1()
            .gap_1()
            .rounded_lg()
            .border_1()
            .border_color(rgb(0x1e293b))
            .bg(rgb(0x020617))
            .p_3()
            .child(div().text_xs().text_color(rgb(0x94a3b8)).child(label.to_string()))
            .child(div().text_sm().font_weight(FontWeight::BOLD).text_color(rgb(0xf8fafc)).child(value.to_string()))
    }
}

impl Render for SubtitleGenApp {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let content: AnyElement = match self.tab {
            Tab::Paths => self.render_paths(cx).into_any_element(),
            Tab::Translation => self.render_translation(cx).into_any_element(),
            Tab::Model => self.render_model(cx).into_any_element(),
            Tab::Log => self.render_log().into_any_element(),
            Tab::About => self.render_about().into_any_element(),
        };

        div()
            .flex()
            .size_full()
            .bg(rgb(0x020617))
            .text_color(rgb(0xf8fafc))
            .child(self.render_sidebar(cx))
            .child(
                div()
                    .flex()
                    .flex_col()
                    .flex_1()
                    .gap_4()
                    .p_6()
                    .when(!self.notice.is_empty(), |el| {
                        el.child(
                            div()
                                .rounded_lg()
                                .border_1()
                                .border_color(rgb(0xf59e0b))
                                .bg(rgb(0x451a03))
                                .px_3()
                                .py_2()
                                .text_xs()
                                .text_color(rgb(0xfde68a))
                                .child(self.notice.clone()),
                        )
                    })
                    .child(content),
            )
    }
}

fn main() {
    application()
        .with_assets(assets::Assets)
        .run(|cx| {
            init(cx);
            open_window(WindowOptions::default(), cx, |_, cx| {
                cx.new(|_| SubtitleGenApp::new())
            })
            .detach_and_log_err(cx);
        });
}
