"""Persistent user settings (JSON in the app data dir)."""
from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from .paths import data_dir

_lock = threading.RLock()


@dataclass
class Settings:
    # --- source / languages ---
    source_mode: str = "asr"              # "ocr" (hardcoded subs) | "asr" (audio)
    source_language: str = "auto"
    target_language: str = "ar"
    # --- translator ---
    translator_backend: str = "openai"    # "openai" (local OpenAI-compatible API) | "llama_cpp" | "transformers"
    api_base: str = "http://localhost:8000/v1"
    api_model: str = ""
    api_key: str = ""
    gguf_dir: str = ""
    gguf_model_path: str = ""
    hf_cache_dir: str = ""                # empty -> auto
    hf_model_id: str = ""
    n_ctx: int = 4096
    n_gpu_layers: int = -1
    temperature: float = 0.2
    top_p: float = 0.8
    top_k: int = 20
    min_p: float = 0.0
    presence_penalty: float = 1.5
    generation_preset: str = "non_thinking"   # "non_thinking" | "thinking" | "custom"
    reasoning_mode: str = "off"               # "off" | "on" | "auto"
    batch_size: int = 15
    context_lines: int = 4
    custom_prompt: str = ""
    custom_system_prompt: str = ""        # full editable system prompt override (empty -> default)
    two_stage_english: bool = True        # default ON: Source -> English (lang/*.en.srt) -> Arabic
    name_translation_mode: str = "standard"  # "standard" | "meaning" | "arabic"
    # --- llama-server (Qwen4 / Engram / MTP / Vision mmproj) ---
    llama_server_bin: str = ""                # path to llama-server.exe (empty -> auto from PATH)
    llama_server_port: int = 8080
    llama_server_model: str = ""              # -m <first shard gguf>
    llama_server_ple: str = ""                # --ple <engram gguf> (kept in its own engram/ folder)
    llama_server_mmproj: str = ""             # --mmproj <mmproj-BF16.gguf | mmproj-F16.gguf>
    llama_server_enable_vision: bool = False  # enable multimodal image reading via --mmproj
    llama_server_enable_engram: bool = True   # auto-pass --ple, --load-mode mmap, --lazy-mode on, -ot per_layer_token_embd=CPU
    llama_server_enable_mtp: bool = True      # --spec-type draft-mtp --spec-draft-n-max <N>
    llama_server_spec_type: str = "draft-mtp" # "draft-mtp" | "draft-mtp,ngram-mod"
    llama_server_spec_draft_n_max: int = 2
    llama_server_mmap: bool = True            # --load-mode mmap
    llama_server_lazy_mode: bool = True       # --lazy-mode on
    llama_server_cpu_ple_offload: bool = True # -ot per_layer_token_embd=CPU
    llama_server_flash_attn: bool = True      # -fa on
    llama_server_kv_cache: str = "q8_0"       # "f16" | "q8_0" | "q4_0" (--cache-type-k/v)
    llama_server_jinja: bool = True           # --jinja
    llama_server_ngl: int = 99                # -ngl 99
    llama_server_ctx: int = 32768             # -c 32768
    llama_server_extra_args: str = ""
    # --- ASR ---
    asr_backend: str = "faster_whisper"   # "faster_whisper" | "whisper_cpp"
    whisper_model: str = "small"
    whisper_model_dir: str = ""           # optional manual folder/file path for ASR model
    whisper_device: str = "auto"          # auto | cpu | cuda
    vad_filter: bool = True
    # --- OCR ---
    ocr_engine: str = "auto"              # auto | paddle | easyocr | rapidocr | unlimited_ocr2
    ocr_engines: list[str] = field(default_factory=lambda: ["rapidocr"])  # multi-model OCR selection
    unlimited_ocr2_api_base: str = "http://127.0.0.1:8081/v1"
    unlimited_ocr2_model: str = ""
    unlimited_ocr2_model_path: str = ""       # local path to Unlimited-OCR-2-*.gguf
    unlimited_ocr2_mmproj_path: str = ""      # local path to mmproj-Unlimited-OCR-2-F16.gguf
    unlimited_ocr2_workflow: str = "dual_port"  # "dual_port" | "two_pass"
    ocr_fps: float = 3.0
    ocr_languages: str = "en"
    ocr_roi: dict = field(default_factory=lambda: {"top": 0.70, "bottom": 0.98, "left": 0.05, "right": 0.95})
    ocr_diff_threshold: float = 4.0
    # --- output / misc ---
    overwrite_existing: bool = False
    recursive_scan: bool = False
    srt_bom: bool = False
    max_line_chars: int = 48
    ffmpeg_path: str = ""
    shutdown_on_complete: bool = False

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Settings":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _path():
    return data_dir() / "settings.json"


_current: Settings | None = None


def load() -> Settings:
    global _current
    with _lock:
        if _current is None:
            try:
                _current = Settings.from_dict(json.loads(_path().read_text(encoding="utf-8")))
            except Exception:
                _current = Settings()
        return Settings.from_dict(_current.to_dict())


def save(new: dict[str, Any]) -> Settings:
    global _current
    with _lock:
        merged = load().to_dict()
        merged.update({k: v for k, v in new.items() if k in merged})
        _current = Settings.from_dict(merged)
        _path().write_text(json.dumps(_current.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return load()
