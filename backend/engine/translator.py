"""Local LLM translation: OpenAI-compatible local API, llama-cpp-python (GGUF), Transformers (hf-cache)."""
from __future__ import annotations

import json
import re
import threading
from typing import Callable
from urllib.parse import urlparse

from .ffmpeg import Cancelled
from .srt import Segment

LANG_NAMES = {
    "ar": "Arabic", "en": "English", "fr": "French", "es": "Spanish", "de": "German", "it": "Italian",
    "pt": "Portuguese", "ru": "Russian", "tr": "Turkish", "fa": "Persian", "ur": "Urdu", "hi": "Hindi",
    "zh": "Chinese (Simplified)", "ja": "Japanese", "ko": "Korean", "id": "Indonesian", "ms": "Malay",
    "nl": "Dutch", "pl": "Polish", "sv": "Swedish", "he": "Hebrew", "bn": "Bengali", "auto": "the source language",
}


class TranslatorError(RuntimeError):
    pass


def _assert_local(url: str) -> None:
    host = (urlparse(url).hostname or "").lower()
    from .netguard import _is_local_ip, _is_local_name
    if not (_is_local_ip(host) or _is_local_name(host)):
        raise TranslatorError(f"API host '{host}' is not local. Only local model servers are allowed.")


_active_clients_lock = threading.Lock()
_active_clients: set = set()


def abort_active() -> None:
    """Immediately closes any in-flight local API HTTP clients so the server aborts GPU generation."""
    with _active_clients_lock:
        clients = list(_active_clients)
        _active_clients.clear()
    for cl in clients:
        try:
            cl.close()
        except Exception:
            pass


class Backend:
    label = "backend"

    def chat(self, messages: list[dict], max_tokens: int = 2048, cancel: threading.Event | None = None) -> str:
        raise NotImplementedError


class OpenAICompatBackend(Backend):
    def __init__(
        self,
        base: str,
        model: str,
        temperature: float,
        api_key: str = "",
        top_p: float | None = None,
        top_k: int | None = None,
        min_p: float | None = None,
        presence_penalty: float | None = None,
        reasoning_mode: str = "auto",
    ):
        _assert_local(base)
        self.base = base.rstrip("/")
        self.model = model
        self.temperature = temperature
        self.api_key = api_key
        self.top_p = top_p
        self.top_k = top_k
        self.min_p = min_p
        self.presence_penalty = presence_penalty
        self.reasoning_mode = (reasoning_mode or "auto").lower()
        self.label = f"api:{model or 'default'}"

    def chat(self, messages, max_tokens=2048, cancel: threading.Event | None = None):
        import httpx
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        payload: dict = {
            "model": self.model or "local",
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if self.top_p is not None:
            payload["top_p"] = self.top_p
        if self.top_k is not None:
            payload["top_k"] = self.top_k
        if self.min_p is not None:
            payload["min_p"] = self.min_p
        if self.presence_penalty is not None and self.presence_penalty > 0:
            payload["presence_penalty"] = self.presence_penalty
        if self.reasoning_mode == "off":
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        elif self.reasoning_mode == "on":
            payload["chat_template_kwargs"] = {"enable_thinking": True}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        client = httpx.Client(timeout=httpx.Timeout(900.0, connect=15.0))
        with _active_clients_lock:
            _active_clients.add(client)
        chunks: list[str] = []
        try:
            with client.stream("POST", f"{self.base}/chat/completions", json=payload, headers=headers) as r:
                if r.status_code >= 400:
                    body = r.read().decode("utf-8", errors="replace")
                    raise TranslatorError(f"Local API error {r.status_code}: {body[:300]}")
                ctype = (r.headers.get("content-type") or "").lower()
                if "text/event-stream" not in ctype:
                    data = json.loads(r.read().decode("utf-8", errors="replace"))
                    return data["choices"][0]["message"]["content"] or ""
                for line in r.iter_lines():
                    if cancel is not None and cancel.is_set():
                        raise Cancelled()
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        evt = json.loads(raw)
                        delta = evt["choices"][0].get("delta", {})
                        piece = delta.get("content") or ""
                        if piece:
                            chunks.append(piece)
                    except Exception:
                        continue
            return "".join(chunks)
        except Cancelled:
            raise
        except Exception as e:
            if cancel is not None and cancel.is_set():
                raise Cancelled() from e
            if isinstance(e, TranslatorError):
                raise
            raise TranslatorError(f"Local API unreachable at {self.base}: {e}") from e
        finally:
            with _active_clients_lock:
                _active_clients.discard(client)
            try:
                client.close()
            except Exception:
                pass


class LlamaCppBackend(Backend):
    def __init__(self, path: str, n_ctx: int, n_gpu_layers: int, temperature: float):
        from .paths import register_nvidia_dlls
        register_nvidia_dlls()
        from llama_cpp import Llama  # type: ignore
        import os
        if not os.path.isfile(path):
            raise TranslatorError(f"GGUF file not found: {path}")
        self.llm = Llama(model_path=path, n_ctx=n_ctx, n_gpu_layers=n_gpu_layers, verbose=False)
        self.temperature = temperature
        self.label = "gguf:" + os.path.basename(path)

    def chat(self, messages, max_tokens=2048, cancel: threading.Event | None = None):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        chunks: list[str] = []
        stream = self.llm.create_chat_completion(
            messages=messages, temperature=self.temperature, max_tokens=max_tokens, stream=True,
        )
        for part in stream:
            if cancel is not None and cancel.is_set():
                if hasattr(stream, "close"):
                    stream.close()
                raise Cancelled()
            delta = part.get("choices", [{}])[0].get("delta", {})
            piece = delta.get("content") or ""
            if piece:
                chunks.append(piece)
        return "".join(chunks)


class TransformersBackend(Backend):
    def __init__(self, model_id: str, cache_dir: str, temperature: float):
        from transformers import AutoModelForCausalLM, AutoTokenizer  # type: ignore
        kw = {"local_files_only": True}
        if cache_dir:
            kw["cache_dir"] = cache_dir
        self.tok = AutoTokenizer.from_pretrained(model_id, **kw)
        self.model = AutoModelForCausalLM.from_pretrained(model_id, torch_dtype="auto", device_map="auto", **kw)
        self.temperature = temperature
        self.label = "hf:" + model_id

    def chat(self, messages, max_tokens=2048, cancel: threading.Event | None = None):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        inputs = self.tok.apply_chat_template(messages, add_generation_prompt=True, return_tensors="pt",
                                              return_dict=True).to(self.model.device)
        gen = self.model.generate(**inputs, max_new_tokens=max_tokens, do_sample=self.temperature > 0,
                                  temperature=max(self.temperature, 1e-3))
        return self.tok.decode(gen[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)


_cache: dict[tuple, Backend] = {}
_lock = threading.Lock()
loading_state = {"status": "idle", "label": ""}  # idle | loading | loaded | error


def active_info() -> dict:
    with _lock:
        if _cache:
            b = next(iter(_cache.values()))
            return {"loaded": True, "label": getattr(b, "label", ""), "status": "loaded"}
        return {"loaded": False, "label": loading_state.get("label", ""), "status": loading_state.get("status", "idle")}


def unload() -> bool:
    """Ejects any loaded in-process LLM (llama-cpp / transformers) from RAM & GPU VRAM."""
    import gc
    had = False
    with _lock:
        for b in list(_cache.values()):
            had = True
            llm = getattr(b, "llm", None)
            if llm is not None and hasattr(llm, "close"):
                try:
                    llm.close()
                except Exception:
                    pass
        _cache.clear()
        loading_state.update(status="idle", label="")
    gc.collect()
    try:
        import torch  # type: ignore
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
    return had


def _resolve_gen_params(s) -> tuple[float, float, int, float, float, str]:
    preset = (getattr(s, "generation_preset", "non_thinking") or "non_thinking").lower()
    if preset == "thinking":
        return 1.0, 0.95, 20, 0.0, 0.0, "on"
    if preset == "non_thinking":
        return 0.7, 0.8, 20, 0.0, 1.5, "off"
    return (
        float(getattr(s, "temperature", 0.7)),
        float(getattr(s, "top_p", 0.8)),
        int(getattr(s, "top_k", 20)),
        float(getattr(s, "min_p", 0.0)),
        float(getattr(s, "presence_penalty", 1.5)),
        str(getattr(s, "reasoning_mode", "off") or "off"),
    )


def get_backend(s) -> Backend:
    if s.translator_backend == "openai":
        temp, top_p, top_k, min_p, pres, reasoning = _resolve_gen_params(s)
        return OpenAICompatBackend(
            s.api_base,
            s.api_model,
            temp,
            s.api_key,
            top_p=top_p,
            top_k=top_k,
            min_p=min_p,
            presence_penalty=pres,
            reasoning_mode=reasoning,
        )
    if s.translator_backend == "llama_cpp":
        key = ("llama", s.gguf_model_path, s.n_ctx, s.n_gpu_layers)
    elif s.translator_backend == "transformers":
        key = ("hf", s.hf_model_id, s.hf_cache_dir)
    else:
        raise TranslatorError(f"Unknown translator backend {s.translator_backend}")
    with _lock:
        if key not in _cache:
            _cache.clear()
            loading_state.update(status="loading", label=str(key[1]))
            try:
                if key[0] == "llama":
                    _cache[key] = LlamaCppBackend(s.gguf_model_path, s.n_ctx, s.n_gpu_layers, s.temperature)
                else:
                    _cache[key] = TransformersBackend(s.hf_model_id, s.hf_cache_dir, s.temperature)
                loading_state.update(status="loaded")
            except ImportError as e:
                loading_state.update(status="error")
                raise TranslatorError(f"Backend library missing: {e}") from e
            except Exception:
                loading_state.update(status="error")
                raise
        b = _cache[key]
        if hasattr(b, "temperature"):
            b.temperature = s.temperature
        return b


# ----------------------------------------------------------------------------- prompting

_NAME_RULES = {
    "standard": "Keep character names as natural phonetic transliterations (standard name translation) and use them consistently.",
    "meaning": "Translate character names and nicknames into their actual literal meaning in the target language, keeping each translated name consistent across all lines.",
    "arabic": "Replace foreign character names with fitting, natural Arabic names matching each character's gender and role in the dialogue, keeping every chosen Arabic name consistent across all lines.",
}


def _system_prompt(target: str, source: str, custom: str, name_mode: str = "standard",
                   custom_system_prompt: str = "") -> str:
    src = LANG_NAMES.get(source, source)
    tgt = LANG_NAMES.get(target, target)
    if (custom_system_prompt or "").strip():
        p = custom_system_prompt.strip().replace("{source}", src).replace("{target}", tgt)
        if custom.strip():
            p += "\nAdditional instructions: " + custom.strip()
        return p
    name_rule = _NAME_RULES.get(name_mode, _NAME_RULES["standard"])
    arabic_rule = ""
    if target == "ar":
        arabic_rule = (
            "- LANGUAGE REGISTER (CRITICAL): Translate strictly into fluent, natural, professional Modern Standard Arabic (العربية الفصحى السلسة والراقية). "
            "NEVER use colloquial or regional dialects (Egyptian, Levantine, Gulf, Maghrebi, etc. — e.g. NEVER use words like إيه، كده، عشان، بدي، شلون، هيك، مو، ما في، يلا). "
            "Use clear, expressive Modern Standard Arabic that fits professional cinema/TV dubbing and subtitling.\n"
            "- GENDER & PRONOUN PRECISION (CRITICAL): Always distinguish accurately between masculine and feminine (المذكر والمؤنث) "
            "in all verbs, pronouns, adjectives, and forms of address (e.g., أنتَ/أنتِ، هو/هي، قال/قالت، تفضّل/تفضّلي، عزيزي/عزيزتي) "
            "by tracking who is speaking and who is being addressed across the scene and dialogue.\n"
        )
    p = (
        f"You are a senior professional film and TV drama subtitle translator translating from {src} into {tgt}. "
        "Your top priority is natural, fluent, emotionally accurate dialogue that sounds authentic to native viewers:\n"
        f"{arabic_rule}"
        "- NEVER translate word-for-word or produce awkward literal calques whose meaning is unclear. "
        "Convey the true intended meaning, idioms, implied emotion, and conversational nuance naturally.\n"
        "- Carefully analyze the full dialogue context and event progression (both previous and upcoming lines) to determine who is speaking to whom, "
        "and maintain exact grammatical gender (masculine/feminine), pronouns (I/you/he/she/we/they), politeness level, and kinship/honorific terms.\n"
        f"- {name_rule}\n"
        "- Keep every subtitle cue concise, clear, and easy to read on screen. "
        "Translate EVERY single cue completely into the target language — NEVER leave any cue untranslated or in the source language. "
        "Each input cue has a unique id; never merge, skip, or split cues.\n"
        "- Do NOT include any reasoning, analysis, notes, or thinking steps. "
        'Reply ONLY with valid JSON: {"t": [{"id": <id>, "text": "<translation>"}, ...]} covering every id.'
    )
    if custom.strip():
        p += "\nAdditional instructions: " + custom.strip()
    return p


_THINK_PAIR = re.compile(r"<(?:think|thought|reasoning|analysis|reflection)>.*?</(?:think|thought|reasoning|analysis|reflection)>", re.S | re.I)
_THINK_CLOSE = re.compile(r"^.*?</(?:think|thought|reasoning|analysis|reflection)>", re.S | re.I)
_THINK_OPEN = re.compile(r"<(?:think|thought|reasoning|analysis|reflection)>.*$", re.S | re.I)
_LEAK_RE = re.compile(
    r"\b(?:we need to translate|the original is|this appears to be|final translation|let's think|"
    r"output json|subtitle line:|in arabic, we can|keep each line short|so translation:)\b",
    re.I,
)


def _strip_reasoning(text: str) -> str:
    text = _THINK_PAIR.sub("", text)
    text = _THINK_CLOSE.sub("", text)
    text = _THINK_OPEN.sub("", text)
    return text.strip()


def _is_untranslated(candidate: str, source_text: str, target_lang: str) -> bool:
    """Detects when the LLM echoed the source language instead of translating into `target_lang`."""
    c = (candidate or "").strip()
    s = (source_text or "").strip()
    if not c:
        return True
    if target_lang in ("ar", "fa", "ur"):
        # Any remaining CJK / Hangul / Kana characters means it was not translated into Arabic
        if any((0x3040 <= ord(ch) <= 0x30FF) or (0x4E00 <= ord(ch) <= 0x9FFF) or (0xAC00 <= ord(ch) <= 0xD7AF) for ch in c):
            return True
        ar_chars = sum(0x0600 <= ord(ch) <= 0x06FF for ch in c)
        src_letters = sum(ch.isalpha() for ch in s)
        if src_letters >= 2 and ar_chars == 0:
            return True
    elif target_lang and target_lang != "auto":
        if len(s) >= 4 and c.lower() == s.lower():
            return True
    return False


def _is_reasoning_leak(candidate: str, source_text: str, target_lang: str) -> bool:
    c = (candidate or "").strip()
    if not c:
        return True
    if _LEAK_RE.search(c):
        return True
    if target_lang in ("ar", "fa", "ur") and len(c) > 80:
        lat = sum("a" <= ch.lower() <= "z" for ch in c)
        ar = sum(0x0600 <= ord(ch) <= 0x06FF for ch in c)
        if lat > ar * 1.5:
            return True
    if len(c) > 180 and len(c) > max(40, len(source_text)) * 5:
        return True
    return False


def _extract_json(text: str):
    """Extracts the LAST valid top-level JSON payload (dict with `t`/`translations` or list) from `text`."""
    cleaned = _strip_reasoning(text)
    cleaned = re.sub(r"```(?:json)?|```", "", cleaned).strip()
    dec = json.JSONDecoder()
    for src in (cleaned, text):
        candidates = []
        for pos, ch in enumerate(src):
            if ch not in "{[":
                continue
            try:
                obj, end = dec.raw_decode(src, pos)
                if isinstance(obj, (dict, list)):
                    candidates.append((pos, end, obj))
            except json.JSONDecodeError:
                continue
        # Prefer the last dict containing "t"/"translations", else the last list
        for _, _, obj in reversed(candidates):
            if isinstance(obj, dict) and ("t" in obj or "translations" in obj):
                return obj
        for _, _, obj in reversed(candidates):
            if isinstance(obj, list):
                return obj
        if candidates:
            return candidates[-1][2]
    return None


def _parse(raw: str, ids: list[int], target_lang: str = "", sources: dict[int, str] | None = None,
           allow_partial: bool = False) -> dict[int, str] | None:
    data = _extract_json(raw)
    if isinstance(data, dict):
        data = data.get("t") or data.get("translations") or next((v for v in data.values() if isinstance(v, list)), None)
    if not isinstance(data, list):
        return None
    out: dict[int, str] = {}
    for i, item in enumerate(data):
        if isinstance(item, dict):
            try:
                k = int(item.get("id", ids[i] if i < len(ids) else -1))
            except (TypeError, ValueError):
                continue
            val = _strip_reasoning(str(item.get("text", ""))).strip()
            src_txt = (sources or {}).get(k, "")
            if val and not (target_lang and (_is_reasoning_leak(val, src_txt, target_lang) or _is_untranslated(val, src_txt, target_lang))):
                out[k] = val
        elif isinstance(item, str) and i < len(ids):
            k = ids[i]
            val = _strip_reasoning(item).strip()
            src_txt = (sources or {}).get(k, "")
            if val and not (target_lang and (_is_reasoning_leak(val, src_txt, target_lang) or _is_untranslated(val, src_txt, target_lang))):
                out[k] = val
    if all(i in out and out[i] for i in ids):
        return out
    return out if (allow_partial and out) else None


def _call_chat(backend: Backend, messages: list[dict], max_tokens: int, cancel: threading.Event | None) -> str:
    try:
        return backend.chat(messages, max_tokens, cancel=cancel)
    except TypeError:
        return backend.chat(messages, max_tokens)


def _single(backend: Backend, sysmsg: str, text: str, target_lang: str = "",
            ctx_before: list[Segment] | None = None, ctx_after: list[Segment] | None = None,
            cancel: threading.Event | None = None) -> str:
    tgt = LANG_NAMES.get(target_lang, target_lang or "the target language")
    ctx_lines = []
    if ctx_before:
        ctx_lines.append("Previous lines:\n" + "\n".join(
            f"- {c.text} => {c.translation}" if c.translation else f"- {c.text}" for c in ctx_before))
    if ctx_after:
        ctx_lines.append("Following lines:\n" + "\n".join(f"- {c.text}" for c in ctx_after))
    ctx_block = ("\n\n".join(ctx_lines) + "\n\n") if ctx_lines else ""

    def _valid(cand: str) -> bool:
        return bool(cand) and not _is_reasoning_leak(cand, text, target_lang) and not _is_untranslated(cand, text, target_lang)

    # Attempt 1: JSON with dialogue context
    raw = _call_chat(backend, [{"role": "system", "content": sysmsg},
                               {"role": "user", "content": ctx_block + json.dumps([{"id": 1, "text": text}], ensure_ascii=False)}],
                     1024, cancel)
    res = _parse(raw, [1], target_lang, {1: text})
    if res and _valid(res[1]):
        return res[1]
    m = re.findall(r'"text"\s*:\s*"([^"]+)"', raw)
    if m and _valid(m[-1].strip()):
        return m[-1].strip()

    # Attempts 2-3: Ultra-direct plain-text prompt with context & pronoun guidance
    for attempt in range(2):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        extra = " Your previous reply left source-language characters untranslated — translate EVERY word now." if attempt > 0 else ""
        raw2 = _call_chat(backend, [
            {"role": "system", "content": (
                f"Translate ONLY the target line into natural {tgt}, matching the dialogue pronouns and gender from context. "
                f"Output ONLY the translated line — no quotes, no reasoning, no source-language text.{extra}"
            )},
            {"role": "user", "content": f"{ctx_block}Target line to translate:\n{text}"},
        ], 256, cancel)
        clean2 = _strip_reasoning(raw2)
        for ln in reversed([x.strip().strip('"').strip("'").strip("«»") for x in clean2.splitlines() if x.strip()]):
            if _valid(ln):
                return ln
    return text


def translate_segments(segments: list[Segment], backend: Backend, s,
                       progress: Callable[[float], None] | None = None,
                       cancel: threading.Event | None = None,
                       on_batch: Callable[[int, list[tuple[int, Segment]]], None] | None = None) -> list[Segment]:
    if not segments:
        return segments
    sysmsg = _system_prompt(s.target_language, s.source_language, s.custom_prompt,
                            getattr(s, "name_translation_mode", "standard"),
                            getattr(s, "custom_system_prompt", ""))
    bs = max(1, int(s.batch_size))
    ctx_n = max(0, int(s.context_lines))
    total = len(segments)
    # Skip already-translated prefix when resuming from a saved checkpoint
    first_untranslated = next((i for i, seg in enumerate(segments) if not (seg.translation or "").strip()), total)
    if first_untranslated > 0 and progress:
        progress(min(1.0, first_untranslated / total))
    for start in range(first_untranslated, total, bs):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        batch = segments[start:start + bs]
        ids = list(range(start + 1, start + 1 + len(batch)))
        ctx = segments[max(0, start - ctx_n):start]
        nxt = segments[start + len(batch):min(total, start + len(batch) + 2)]
        user = ""
        if ctx:
            user += "Previous dialogue context (already translated, do not output):\n" + "\n".join(
                f"- {c.text} => {c.translation}" for c in ctx) + "\n\n"
        if nxt:
            user += "Upcoming dialogue context (for pronoun/flow reference only, do not output):\n" + "\n".join(
                f"- {n.text}" for n in nxt) + "\n\n"
        user += "Translate:\n" + json.dumps([{"id": i, "text": seg.text} for i, seg in zip(ids, batch)],
                                            ensure_ascii=False)
        src_map = {i: seg.text for i, seg in zip(ids, batch)}
        result: dict[int, str] = {}
        for _ in range(2):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            raw = _call_chat(backend, [{"role": "system", "content": sysmsg}, {"role": "user", "content": user}],
                             max(1024, 220 * len(batch)), cancel)
            parsed = _parse(raw, ids, s.target_language, src_map, allow_partial=True)
            if parsed:
                result.update(parsed)
            if all(i in result for i in ids):
                break
        for offset, (i, seg) in enumerate(zip(ids, batch)):
            if i in result:
                seg.translation = result[i]
            else:  # fallback: line by line with surrounding dialogue context
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                g_idx = start + offset
                seg.translation = _single(
                    backend, sysmsg, seg.text, s.target_language,
                    ctx_before=segments[max(0, g_idx - 2):g_idx],
                    ctx_after=segments[g_idx + 1:min(total, g_idx + 3)],
                    cancel=cancel,
                )
        done_n = start + len(batch)
        if on_batch:
            on_batch(done_n, list(zip(ids, batch)))
        if progress:
            progress(min(1.0, done_n / total))

    # Final sweep: ensure zero untranslated lines remain anywhere in the video
    for idx_f, seg in enumerate(segments):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        if _is_untranslated(seg.translation, seg.text, s.target_language):
            seg.translation = _single(
                backend, sysmsg, seg.text, s.target_language,
                ctx_before=segments[max(0, idx_f - 2):idx_f],
                ctx_after=segments[idx_f + 1:min(total, idx_f + 3)],
                cancel=cancel,
            )
    return segments


# ----------------------------------------------------------------------------- per-file tasks & single-line tools

_task_lock = threading.Lock()
_task_counter = 0
current_task: dict = {"id": 0, "file": "", "started_at": None}


def begin_task(backend: Backend, file_name: str) -> int:
    """Open a brand-new, isolated translation task for one subtitle file.
    Clears any in-process model KV/prompt cache so no context leaks from the previous file."""
    import time as _t
    global _task_counter
    with _task_lock:
        _task_counter += 1
        current_task.update(id=_task_counter, file=file_name, started_at=_t.time())
    llm = getattr(backend, "llm", None)
    if llm is not None and hasattr(llm, "reset"):
        try:
            llm.reset()
        except Exception:
            pass
    return _task_counter


def translate_line(text: str, s, before: list[tuple[str, str]] | None = None,
                   after: list[str] | None = None) -> str:
    """Translate a single cue on demand (manual fix for lines the model skipped)."""
    backend = get_backend(s)
    sysmsg = _system_prompt(s.target_language, s.source_language, s.custom_prompt,
                            getattr(s, "name_translation_mode", "standard"),
                            getattr(s, "custom_system_prompt", ""))
    ctx_b = [Segment(0, 0, src, tr) for src, tr in (before or [])]
    ctx_a = [Segment(0, 0, t) for t in (after or [])]
    return _single(backend, sysmsg, text, s.target_language, ctx_before=ctx_b, ctx_after=ctx_a)
