//! Blocking HTTP client for the local SubtitleGen FastAPI engine (127.0.0.1:8765).
use reqwest::blocking::Client;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::time::Duration;

const BASE: &str = "http://127.0.0.1:8765";

fn client() -> Client {
    Client::builder()
        .timeout(Duration::from_secs(10))
        .build()
        .unwrap_or_else(|_| Client::new())
}

#[derive(Clone, Debug, Default, Deserialize, Serialize)]
pub struct Settings {
    #[serde(default)]
    pub source_mode: String,
    #[serde(default)]
    pub source_language: String,
    #[serde(default)]
    pub target_language: String,
    #[serde(default)]
    pub translator_backend: String,
    #[serde(default)]
    pub api_base: String,
    #[serde(default)]
    pub api_model: String,
    #[serde(default)]
    pub gguf_model_path: String,
    #[serde(default)]
    pub asr_backend: String,
    #[serde(default)]
    pub whisper_model: String,
    #[serde(default)]
    pub ocr_engine: String,
    #[serde(default)]
    pub generation_preset: String,
    #[serde(default)]
    pub unlimited_ocr2_workflow: String,
    #[serde(default)]
    pub unlimited_ocr2_api_base: String,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct ModelStatus {
    #[serde(default)]
    pub status: String,
    #[serde(default)]
    pub models: Vec<String>,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct JobItem {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub path: String,
    #[serde(default)]
    pub status: String,
    #[serde(default)]
    pub stage: String,
    #[serde(default)]
    pub progress: f32,
    #[serde(default)]
    pub error: String,
    #[serde(default)]
    pub model: String,
    #[serde(default)]
    pub srt_path: String,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct JobState {
    #[serde(default)]
    pub status: String,
    #[serde(default)]
    pub message: String,
    #[serde(default)]
    pub items: Vec<JobItem>,
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct AuditEntry {
    #[serde(default)]
    pub ts: String,
    #[serde(default)]
    pub event: String,
    #[serde(default)]
    pub level: String,
}

pub fn health() -> bool {
    client().get(format!("{BASE}/api/health")).send().map(|r| r.status().is_success()).unwrap_or(false)
}

pub fn get_settings() -> Option<Settings> {
    client().get(format!("{BASE}/api/settings")).send().ok()?.json().ok()
}

pub fn put_settings(patch: Value) -> Option<Settings> {
    client().put(format!("{BASE}/api/settings")).json(&patch).send().ok()?.json().ok()
}

pub fn get_model_status() -> ModelStatus {
    client().get(format!("{BASE}/api/models/status")).send().ok().and_then(|r| r.json().ok()).unwrap_or_default()
}

pub fn get_job() -> JobState {
    client().get(format!("{BASE}/api/job")).send().ok().and_then(|r| r.json().ok()).unwrap_or_default()
}

pub fn get_audit() -> Vec<AuditEntry> {
    client().get(format!("{BASE}/api/audit")).send().ok().and_then(|r| r.json().ok()).unwrap_or_default()
}

pub fn start_job(folders: &[String]) -> Result<(), String> {
    let r = client()
        .post(format!("{BASE}/api/job/start"))
        .json(&json!({ "folders": folders }))
        .send()
        .map_err(|e| e.to_string())?;
    if r.status().is_success() { Ok(()) } else { Err(r.text().unwrap_or_default()) }
}

pub fn post_empty(path: &str) {
    let _ = client().post(format!("{BASE}{path}")).json(&json!({})).send();
}

pub fn post_json(path: &str, body: Value) {
    let _ = client().post(format!("{BASE}{path}")).json(&body).send();
}
