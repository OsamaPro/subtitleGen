import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("SUBGEN_DATA_DIR", str(tmp_path / "data"))
    from engine import settings
    settings._current = None
    yield


def test_srt_render_and_parse():
    from engine.srt import Segment, fmt_ts, parse_srt, render
    assert fmt_ts(3661.5) == "01:01:01,500"
    segs = [Segment(0, 1.2, "Hello", "مرحبا"), Segment(2, 3, "World", "عالم")]
    out = render(segs)
    assert "مرحبا" in out and "00:00:01,200" in out
    back = parse_srt(out)
    assert [s.text for s in back] == ["مرحبا", "عالم"]


def test_scanner_and_srt_naming(tmp_path):
    from engine.scanner import scan, srt_path_for
    (tmp_path / "a.mp4").write_bytes(b"x")
    (tmp_path / "b.MKV").write_bytes(b"x")
    (tmp_path / "b.srt").write_text("1")
    (tmp_path / "c.txt").write_text("x")
    res = {e.name: e for e in scan(str(tmp_path))}
    assert set(res) == {"a.mp4", "b.MKV"}
    assert res["b.MKV"].has_srt and not res["a.mp4"].has_srt
    assert srt_path_for(tmp_path / "a.mp4") == str(tmp_path / "a.srt")


def test_netguard_blocks_remote_allows_local():
    from engine import netguard
    netguard.install()
    with pytest.raises(netguard.NetworkBlockedError):
        socket.getaddrinfo("example.com", 443)
    with pytest.raises(netguard.NetworkBlockedError):
        socket.create_connection(("93.184.216.34", 80), timeout=1)
    socket.getaddrinfo("localhost", 80)  # must not raise
    assert netguard._host_allowed("cdn.huggingface.co") is False
    with netguard.allow(["huggingface.co"]):
        assert netguard._host_allowed("cdn-lfs.huggingface.co")
    assert not netguard._host_allowed("cdn-lfs.huggingface.co")


def test_translator_parsing():
    from engine.translator import _is_reasoning_leak, _parse
    assert _parse('<think>x</think>```json\n{"t":[{"id":1,"text":"أ"},{"id":2,"text":"ب"}]}\n```', [1, 2]) == {1: "أ", 2: "ب"}
    assert _parse('{"t":[{"id":1,"text":"أ"}]}', [1, 2]) is None
    assert _parse('["a","b"]', [5, 6]) == {5: "a", 6: "b"}
    # Reasoning model without <think> tag emitting prose + trailing JSON
    leaked = (
        'We need to translate the subtitle line: "冰棒 你说真的". This appears to be Chinese. '
        'So final translation: "آيس كريم، تقول إنها حقيقية؟" '
        'But we need to output JSON with id and text. So {"t": [{"id": 1, "text": "آيس كريم، تقول إنها حقيقية؟"}]}'
    )
    assert _parse(leaked, [1], "ar", {1: "冰棒 你说真的"}) == {1: "آيس كريم، تقول إنها حقيقية؟"}
    # Unopened closing </think> tag
    assert _parse('lots of thinking...</think>{"t":[{"id":1,"text":"مرحبا"}]}', [1], "ar") == {1: "مرحبا"}
    # Contamination guard blocks English reasoning from leaking into Arabic SRT
    assert _is_reasoning_leak(leaked, "冰棒 你说真的", "ar") is True
    assert _is_reasoning_leak("آيس كريم، تقول إنها حقيقية؟", "冰棒 你说真的", "ar") is False
    # Untranslated Chinese line rejected when target is Arabic
    from engine.translator import _is_untranslated
    assert _is_untranslated("那你自己打着回去吧", "那你自己打着回去吧", "ar") is True
    assert _is_untranslated("أحبها", "喜欢她", "ar") is False


def test_remote_api_rejected():
    from engine.translator import OpenAICompatBackend, TranslatorError
    with pytest.raises(TranslatorError):
        OpenAICompatBackend("https://api.openai.com/v1", "x", 0.2)
    OpenAICompatBackend("http://localhost:8000/v1", "x", 0.2)


class FakeBackend:
    label = "fake"

    def chat(self, messages, max_tokens=2048):
        payload = messages[-1]["content"].split("Translate:\n", 1)[-1]
        items = json.loads(payload)
        return json.dumps({"t": [{"id": i["id"], "text": "عربي:" + i["text"]} for i in items]}, ensure_ascii=False)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_pipeline_one_video_first_gate(tmp_path, monkeypatch):
    from engine import asr, pipeline, translator
    from engine.srt import Segment
    vids = tmp_path / "videos"
    vids.mkdir()
    for n in ("v1", "v2", "v3"):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10",
                        "-f", "lavfi", "-i", "sine=frequency=440", "-t", "2", "-shortest", str(vids / f"{n}.mp4")],
                       check=True)
    (vids / "v3.srt").write_text("existing", encoding="utf-8")

    monkeypatch.setattr(asr, "transcribe", lambda wav, s, d, progress=None, cancel=None, **kw:
                        ([Segment(0, 1, "Hello"), Segment(1, 2, "World")], "fake-asr"))
    monkeypatch.setattr(translator, "get_backend", lambda s: FakeBackend())

    m = pipeline.JobManager()
    snap = m.start(str(vids))
    assert [i["status"] for i in snap["items"]][1:] == ["pending", "skipped"]

    def wait(status, timeout=30):
        t0 = time.time()
        while time.time() - t0 < timeout:
            s = m.snapshot()
            if s["status"] == status:
                return s
            time.sleep(0.1)
        raise AssertionError(f"timeout waiting {status}: {m.snapshot()}")

    s = wait("awaiting_approval")
    assert s["items"][0]["status"] == "done" and s["items"][1]["status"] == "pending"
    assert s["preview"]["sample"][0]["translation"] in ("عربي:Hello", "عربي:عربي:Hello")
    content = (vids / "v1.srt").read_text(encoding="utf-8")
    assert "عربي:World" in content
    assert not (vids / "v2.srt").exists()

    m.approve()
    s = wait("completed")
    assert (vids / "v2.srt").exists()
    assert (vids / "v3.srt").read_text(encoding="utf-8") == "existing"

    from engine import audit
    actions = [e["action"] for e in audit.tail(50)]
    assert "test_run_approved" in actions and "video_translated" in actions


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_ocr_frame_diffing_and_segments(tmp_path):
    from engine import ocr, settings as st
    vid = tmp_path / "ocr.mp4"
    # 2s colorbars -> static frames, so frame diffing should only run OCR once!
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=320x240:r=4",
                    "-t", "2", str(vid)], check=True)

    calls = 0

    class DummyOCR:
        engine = "dummy"

        def read(self, img):
            nonlocal calls
            calls += 1
            return "Hardcoded line"

    s = st.Settings(ocr_fps=4.0, ocr_diff_threshold=4.0)
    segs = ocr.extract_segments(str(vid), "ffmpeg", s, DummyOCR())
    assert calls == 1  # frame diffing skipped identical frames!
    assert len(segs) == 1
    assert segs[0].text == "Hardcoded line"
    assert segs[0].end >= 1.5


def test_api_endpoints_and_consent():
    from fastapi.testclient import TestClient
    from engine.api import app

    with TestClient(app) as c:
        assert c.get("/api/health").json()["ok"] is True
        sys_info = c.get("/api/system").json()
        assert sys_info["user"] and "hf_cache" in sys_info
        caps = c.get("/api/capabilities").json()
        assert "accelerators" in caps and "openai" in caps["translator_backends"]

        # Settings round-trip
        r = c.put("/api/settings", json={"target_language": "fr", "source_mode": "ocr"})
        assert r.status_code == 200 and r.json()["target_language"] == "fr"

        # Consent gate: request -> awaiting_consent -> deny (never downloads without approve)
        cat = c.get("/api/downloads/catalog").json()
        assert any(i["id"] == "whisper:small" for i in cat)
        req = c.post("/api/downloads/request", json={"item_id": "whisper:small"}).json()
        assert req["status"] == "awaiting_consent"
        denied = c.post(f"/api/downloads/{req['id']}/deny").json()
        assert denied["status"] == "denied"

        # Audit log recorded actions
        aud = c.get("/api/audit").json()
        acts = {a["action"] for a in aud}
        assert {"engine_started", "settings_changed", "download_requested", "consent_denied"} <= acts


def _make_fw_dir(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / "model.bin").write_bytes(b"\x06\x00\x00\x00weights")
    (d / "config.json").write_text('{"alignment_heads": []}', encoding="utf-8")
    (d / "tokenizer.json").write_text('{"version": "1.0"}', encoding="utf-8")
    return d


def test_manual_asr_folder_validation_and_api(tmp_path):
    from fastapi.testclient import TestClient
    from engine import asr
    from engine.api import app

    # 1) Non-existent path
    r0 = asr.validate_asr_path(str(tmp_path / "missing"), "faster_whisper")
    assert not r0["valid"] and r0["code"] == "not_found"

    # 2) PyTorch raw format detection
    pt_dir = tmp_path / "pt_whisper"
    pt_dir.mkdir()
    (pt_dir / "model.safetensors").write_bytes(b"safetensors")
    r_pt = asr.validate_asr_path(str(pt_dir), "faster_whisper")
    assert not r_pt["valid"] and r_pt["code"] == "pytorch_format"

    # 3) Incomplete CTranslate2 dir (missing config & vocab)
    inc_dir = tmp_path / "incomplete_fw"
    inc_dir.mkdir()
    (inc_dir / "model.bin").write_bytes(b"1234")
    r_inc = asr.validate_asr_path(str(inc_dir), "faster_whisper")
    assert not r_inc["valid"] and r_inc["code"] == "incomplete"
    assert "config.json" in r_inc["missing_files"]

    # 4) Valid direct faster-whisper directory
    fw_dir = _make_fw_dir(tmp_path / "my_whisper")
    r_ok = asr.validate_asr_path(str(fw_dir), "faster_whisper")
    assert r_ok["valid"] and r_ok["resolved_path"] == str(fw_dir.resolve())
    assert {"model.bin", "config.json", "tokenizer.json"} <= set(r_ok["detected_files"])

    # 5) HuggingFace snapshot parent folder
    hf_repo = tmp_path / "models--Systran--faster-whisper-small"
    snap = _make_fw_dir(hf_repo / "snapshots" / "rev123")
    r_snap = asr.validate_asr_path(str(hf_repo), "faster_whisper")
    assert r_snap["valid"] and r_snap["resolved_path"] == str(snap.resolve())

    # 6) Parent folder with multiple models -> discovery + match by model_name
    multi = tmp_path / "all_models"
    _make_fw_dir(multi / "small")
    _make_fw_dir(multi / "large-v3")
    r_multi = asr.validate_asr_path(str(multi), "faster_whisper", model_name="")
    assert not r_multi["valid"] and r_multi["code"] == "multiple_models"
    assert len(r_multi["discovered_models"]) == 2
    r_named = asr.validate_asr_path(str(multi), "faster_whisper", model_name="large-v3")
    assert r_named["valid"] and Path(r_named["resolved_path"]).name == "large-v3"

    # 7) whisper.cpp .bin validation & wrong-backend guard
    assert not asr.validate_asr_path(str(fw_dir), "whisper_cpp")["valid"]
    wcpp = tmp_path / "ggml-small.bin"
    wcpp.write_bytes(b"0" * 2048)
    r_cpp = asr.validate_asr_path(str(wcpp), "whisper_cpp")
    assert r_cpp["valid"] and r_cpp["resolved_path"] == str(wcpp.resolve())

    # 8) REST API `/api/asr/validate` & `/api/preflight`
    with TestClient(app) as c:
        v1 = c.post("/api/asr/validate", json={"path": str(fw_dir), "backend": "faster_whisper"}).json()
        assert v1["valid"] is True

        c.put("/api/settings", json={"source_mode": "asr", "asr_backend": "faster_whisper",
                                     "whisper_model_dir": str(inc_dir)})
        pf_bad = c.post("/api/preflight").json()
        assert any(i["code"] == "whisper_manual_dir" for i in pf_bad["issues"])

        c.put("/api/settings", json={"whisper_model_dir": str(fw_dir)})
        pf_good = c.post("/api/preflight").json()
        assert not any(i["code"] in ("whisper_manual_dir", "whisper_model") for i in pf_good["issues"])


def test_gguf_and_api_validation(tmp_path):
    from fastapi.testclient import TestClient
    from engine.api import app

    good_gguf = tmp_path / "model.gguf"
    good_gguf.write_bytes(b"GGUF\x03\x00\x00\x00" + b"\x00" * 128)
    bad_gguf = tmp_path / "bad.gguf"
    bad_gguf.write_bytes(b"NOTG" + b"\x00" * 128)

    with TestClient(app) as c:
        r_ok = c.post("/api/models/validate-gguf", json={"path": str(good_gguf)}).json()
        assert r_ok["gguf_version"] == 3 and r_ok["code"] in ("ok", "lib_missing")
        r_bad = c.post("/api/models/validate-gguf", json={"path": str(bad_gguf)}).json()
        assert not r_bad["valid"] and r_bad["code"] == "bad_magic"
        r_miss = c.post("/api/models/validate-gguf", json={"path": str(tmp_path / "none.gguf")}).json()
        assert not r_miss["valid"] and r_miss["code"] == "not_found"

        # Remote API rejected; unreachable local API returns ok=False cleanly
        r_rem = c.post("/api/models/test-api", json={"api_base": "https://api.openai.com/v1"}).json()
        assert not r_rem["ok"]
        r_loc = c.post("/api/models/test-api", json={"api_base": "http://127.0.0.1:19999/v1"}).json()
        assert not r_loc["ok"] and r_loc["status"] == "disconnected"


def test_subtitle_detection_merge_and_wav_reader(tmp_path):
    import wave
    import numpy as np
    from engine import asr, subtitles
    from engine.srt import Segment

    # 1) _read_wav_f32 reads 16kHz PCM16 WAV cleanly without PyAV
    wav = tmp_path / "test.wav"
    with wave.open(str(wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes((np.zeros(1600, dtype=np.int16)).tobytes())
    arr = asr._read_wav_f32(str(wav))
    assert arr.dtype == np.float32 and len(arr) == 1600

    # 2) External subtitle detection (same stem / stem.lang)
    vid = tmp_path / "episode01.mp4"
    vid.write_bytes(b"0")
    ext_sub = tmp_path / "episode01.en.srt"
    ext_sub.write_text("1\n00:00:01,000 --> 00:00:03,000\nHello world\n", encoding="utf-8")
    detected = subtitles.detect_subtitles("", str(vid))
    assert len(detected) == 1 and detected[0]["kind"] == "external" and detected[0]["format"] == "srt"
    segs = subtitles.load_subtitle_segments("", detected[0], str(tmp_path))
    assert len(segs) == 1 and segs[0].text == "Hello world"

    # 3) Merge deduplicates overlapping similar OCR text and preserves unique hardcoded text
    ocr_segs = [Segment(1.1, 2.9, "Hello world"), Segment(5.0, 7.0, "Sign on wall")]
    merged = subtitles.merge_segments(segs, ocr_segs)
    assert [s.text for s in merged] == ["Hello world", "Sign on wall"]

    # 4) GET /api/scan?check_subs=true reports external subtitle format per video
    from fastapi.testclient import TestClient
    from engine.api import app
    (tmp_path / "episode01.ass").write_text("[Script Info]\n", encoding="utf-8")
    with TestClient(app) as c:
        res = c.get("/api/scan", params={"folder": str(tmp_path), "check_subs": "true"}).json()
        assert len(res) == 1
        assert res[0]["has_external_sub"] is True
        assert set(res[0]["external_formats"]) == {"ASS", "SRT"}
        assert res[0]["has_embedded_sub"] is False


def test_folder_db_and_srt_recovery(tmp_path):
    from fastapi.testclient import TestClient
    from engine import folderdb
    from engine.api import app

    vid = tmp_path / "clip.mp4"
    vid.write_bytes(b"0")
    srt = tmp_path / "clip.srt"
    srt_text = "1\n00:00:00,000 --> 00:00:02,000\nمرحبا بالعالم\n"
    srt.write_text(srt_text, encoding="utf-8")

    folderdb.record_video(tmp_path, {
        "name": "clip.mp4", "path": str(vid), "format": "MP4", "size": 1, "duration": 2.0,
        "status": "done", "segments": 1, "started_at": 10.0, "finished_at": 12.5,
        "model": "fake", "error": "", "srt_path": str(srt),
    }, srt_content=srt_text)
    assert folderdb.db_path(tmp_path).is_file()

    # Delete the .srt file and verify recovery via REST API
    srt.unlink()
    assert not srt.exists()
    with TestClient(app) as c:
        st = c.get("/api/folder/state", params={"folder": str(tmp_path)}).json()
        assert st["exists"] is True and st["restorable_count"] == 1
        res = c.post("/api/folder/restore-srt", json={"folder": str(tmp_path), "video_name": "clip.mp4"}).json()
        assert res["count"] == 1
    assert srt.exists() and "مرحبا بالعالم" in srt.read_text(encoding="utf-8")
