"""Job runner with the mandatory "one video first" approval gate.

States: idle -> running(test) -> awaiting_approval -> running -> completed
        awaiting_approval -> stopped (reject);  stop() at any time -> stopped
"""
from __future__ import annotations

import copy
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from . import asr, audit, folderdb, ocr, settings as st, subtitles, translator
from . import ffmpeg as ff
from .netguard import NetworkBlockedError
from .paths import data_dir
from .scanner import scan
from .srt import Segment, render, write_srt

WEIGHTS = {
    "asr": {"extract": 0.05, "transcribe": 0.55, "translate": 0.38, "write": 0.02},
    "ocr": {"ocr": 0.60, "translate": 0.38, "write": 0.02},
}


class JobManager:
    def __init__(self):
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.pause_evt = threading.Event()
        self.pause_evt.set()  # set = running, clear = paused
        self.stop_after_current = False
        self.decision_evt = threading.Event()
        self.decision: str | None = None
        self.sub_choice_evt = threading.Event()
        self.sub_choice: dict | None = None
        self.sub_policy: str | None = None
        self.thread: threading.Thread | None = None
        self.state = self._empty()
        self._ocr_engine = None

    # ------------------------------------------------------------------ public API
    @staticmethod
    def _empty() -> dict:
        return {"id": None, "status": "idle", "folder": "", "folders": [], "folder_summaries": [],
                "mode": "", "target_language": "", "model": "",
                "items": [], "test_item_id": None, "approved": False, "preview": None, "subtitle_prompt": None,
                "shutdown_scheduled": False, "stop_after_current": False,
                "message": "", "started_at": None, "finished_at": None, "eta_seconds": None, "user": audit.current_user()}

    def snapshot(self) -> dict:
        with self.lock:
            snap = {k: v for k, v in self.state.items() if not k.startswith("_")}
            snap["items"] = [{k: v for k, v in i.items() if not k.startswith("_")} for i in snap["items"]]
            return copy.deepcopy(snap)

    def is_busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, folder: str | list[str], recursive: bool | None = None, overwrite: bool | None = None) -> dict:
        if self.is_busy():
            raise RuntimeError("A job is already running")
        s = st.load()
        recursive = s.recursive_scan if recursive is None else recursive
        overwrite = s.overwrite_existing if overwrite is None else overwrite
        raw_folders = [folder] if isinstance(folder, str) else list(folder)
        folders = []
        for f in raw_folders:
            cf = (f or "").strip()
            if cf and cf not in folders:
                folders.append(cf)
        if not folders:
            raise ValueError("No folders specified")

        ffmpeg_bin = ff.find_ffmpeg(s.ffmpeg_path)
        all_entries: list[tuple[str, object]] = []
        for fld in folders:
            for e in scan(fld, recursive):
                all_entries.append((fld, e))

        durations: dict[str, float] = {}
        if ffmpeg_bin and all_entries:
            from concurrent.futures import ThreadPoolExecutor
            def _dur(pair):
                e = pair[1]
                try:
                    return e.path, float(ff.probe(ffmpeg_bin, e.path).get("duration") or 0.0)
                except Exception:
                    return e.path, 0.0
            with ThreadPoolExecutor(max_workers=min(8, max(1, os.cpu_count() or 4))) as pool:
                durations = dict(pool.map(_dur, all_entries))

        db_cache = {fld: folderdb.load_db(fld) for fld in folders}
        for fld in folders:
            try:
                folderdb.save_folder_settings(fld, s.to_dict())
            except Exception:
                pass
        items = []
        for fld, e in all_entries:
            skipped = e.has_srt and not overwrite
            ext = os.path.splitext(e.name)[1].lstrip(".").upper() or "—"
            prev = db_cache[fld].get("videos", {}).get(e.name, {})
            cp = prev.get("checkpoint") if isinstance(prev.get("checkpoint"), dict) else None
            cp_note = f"نقطة استئناف ({cp.get('translated_count', 0)}/{cp.get('total_segments', 0)})" if cp else ""
            prev_el = prev.get("elapsed_seconds") if skipped else None
            items.append({"id": uuid.uuid4().hex[:8], "folder": fld, "path": e.path, "name": e.name, "format": ext,
                          "size": e.size, "duration": durations.get(e.path, prev.get("duration", 0.0)),
                          "srt_path": e.srt_path, "status": "skipped" if skipped else "pending",
                          "stage": "", "stage_progress": 0.0, "progress": 1.0 if skipped else 0.0,
                          "eta_seconds": None, "started_at": 0.0 if prev_el is not None else None,
                          "finished_at": float(prev_el) if prev_el is not None else None,
                          "elapsed_seconds": float(prev_el) if prev_el is not None else None,
                          "error": "",
                          "needs_download": None, "segments": prev.get("segments", 0) if skipped else 0,
                          "model": prev.get("model", "") if skipped else "",
                          "has_backup": bool(prev.get("srt_b64")),
                          "has_checkpoint": bool(cp),
                          "active_model": "", "detected_lines": cp.get("total_segments", 0) if cp else 0,
                          "translated_lines": cp.get("translated_count", 0) if cp else 0,
                          "remaining_lines": max(0, cp.get("total_segments", 0) - cp.get("translated_count", 0)) if cp else 0,
                          "live_log": [],
                          "note": "SRT already exists" if skipped else cp_note})
        self.cancel.clear()
        self.pause_evt.set()
        self.stop_after_current = False
        self.decision_evt.clear()
        self.decision = None
        self.sub_choice_evt.clear()
        self.sub_choice = None
        self.sub_policy = None
        self._ocr_engine = None
        with self.lock:
            self.state = self._empty()
            self.state.update(id=uuid.uuid4().hex[:8], status="running", folder=folders[0], folders=folders,
                              folder_summaries=[], mode=s.source_mode,
                              target_language=s.target_language, model=self._model_label(s), items=items,
                              started_at=time.time(), _settings=s.to_dict())
            self._refresh_folder_summaries()
        pending = [i for i in items if i["status"] == "pending"]
        audit.log("job_started", model=self.state["model"], folders=folders, mode=s.source_mode,
                  target=s.target_language, videos=len(items), pending=len(pending))
        if not pending:
            with self.lock:
                self.state.update(status="completed", message="No videos to translate", finished_at=time.time())
                self._refresh_folder_summaries(persist=True)
            return self.snapshot()
        self.thread = threading.Thread(target=self._worker, daemon=True, name="subgen-job")
        self.thread.start()
        return self.snapshot()

    def approve(self) -> dict:
        with self.lock:
            if self.state["status"] != "awaiting_approval":
                raise RuntimeError("Job is not awaiting approval")
            self.decision = "approve"
        audit.log("test_run_approved", model=self.state["model"], folder=self.state["folder"])
        self.decision_evt.set()
        return self.snapshot()

    def reject(self, discard_output: bool = True) -> dict:
        with self.lock:
            if self.state["status"] != "awaiting_approval":
                raise RuntimeError("Job is not awaiting approval")
            self.decision = "reject"
            test = self._item(self.state["test_item_id"])
            if discard_output and test and test["status"] == "done" and os.path.exists(test["srt_path"]):
                os.remove(test["srt_path"])
                test["status"], test["note"] = "pending", "Test output discarded"
        audit.log("test_run_rejected", level="warn", model=self.state["model"], discarded=discard_output)
        self.decision_evt.set()
        return self.snapshot()

    def choose_subtitle(self, choice: str, source_id: str | None = None, apply_to_all: bool = False) -> dict:
        if choice not in ("detected_only", "detected_and_ocr", "ocr_only"):
            raise ValueError(f"Invalid subtitle choice: {choice}")
        with self.lock:
            if self.state["status"] != "awaiting_subtitle_choice":
                raise RuntimeError("Job is not awaiting a subtitle source choice")
            self.sub_choice = {"choice": choice, "source_id": source_id}
            if apply_to_all:
                self.sub_policy = choice
            self.state["subtitle_prompt"] = None
            self.state["status"] = "running"
        audit.log("subtitle_choice_selected", choice=choice, source_id=source_id, apply_to_all=apply_to_all)
        self.sub_choice_evt.set()
        return self.snapshot()

    def load_folder_state(self, folder: str, restore_settings: bool = True) -> dict:
        """Restores saved statistics, progress, checkpoints, and settings from `.subtitlegen.db.json`."""
        if self.is_busy():
            raise RuntimeError("Cannot load saved folder state while a job is running")
        data = folderdb.load_db(folder)
        restored_settings = None
        if restore_settings and isinstance(data.get("settings"), dict):
            restored_settings = st.save(data["settings"]).to_dict()
        entries = scan(folder, st.load().recursive_scan)
        items = []
        for e in entries:
            prev = data.get("videos", {}).get(e.name, {})
            cp = prev.get("checkpoint") if isinstance(prev.get("checkpoint"), dict) else None
            ext = os.path.splitext(e.name)[1].lstrip(".").upper() or "—"
            if e.has_srt:
                status = "done" if prev.get("status") == "done" else "skipped"
            elif prev.get("status") == "failed":
                status = "failed"
            else:
                status = "pending"
            el = prev.get("elapsed_seconds")
            items.append({
                "id": uuid.uuid4().hex[:8], "folder": folder, "path": e.path, "name": e.name, "format": ext,
                "size": e.size, "duration": prev.get("duration", 0.0), "srt_path": e.srt_path,
                "status": status, "stage": "done" if status == "done" else "",
                "stage_progress": 1.0 if status in ("done", "skipped") else 0.0,
                "progress": 1.0 if status in ("done", "skipped") else (
                    round(cp["translated_count"] / max(1, cp["total_segments"]), 3) if cp else 0.0
                ),
                "eta_seconds": None, "started_at": 0.0 if el is not None else None,
                "finished_at": float(el) if el is not None else None,
                "elapsed_seconds": float(el) if el is not None else None,
                "error": prev.get("error", ""), "needs_download": None,
                "segments": prev.get("segments", 0), "model": prev.get("model", ""),
                "has_backup": bool(prev.get("srt_b64")), "has_checkpoint": bool(cp),
                "active_model": "", "detected_lines": cp.get("total_segments", 0) if cp else prev.get("segments", 0),
                "translated_lines": cp.get("translated_count", 0) if cp else (prev.get("segments", 0) if status == "done" else 0),
                "remaining_lines": max(0, cp.get("total_segments", 0) - cp.get("translated_count", 0)) if cp else 0,
                "live_log": [],
                "note": f"نقطة استئناف ({cp.get('translated_count', 0)}/{cp.get('total_segments', 0)})" if cp else "",
            })
        with self.lock:
            self.state = self._empty()
            self.state.update(
                id=None, status="idle", folder=folder, folders=[folder],
                mode=(restored_settings or st.load().to_dict()).get("source_mode", "asr"),
                target_language=(restored_settings or st.load().to_dict()).get("target_language", "ar"),
                items=items,
                message="تمت استعادة حالة المجلد وإحصائياته من قاعدة البيانات المحفوظة",
            )
            self._refresh_folder_summaries(persist=False)
        audit.log("folder_state_restored", folder=folder, videos=len(items), restored_settings=bool(restored_settings))
        return {"job": self.snapshot(), "settings": restored_settings, "db": folderdb.inspect_folder_db(folder)}

    def sync_restored_items(self, folder: str, video_name: str | None = None) -> None:
        """Refreshes restored items in live state with their saved elapsed_seconds, segments, and model."""
        data = folderdb.load_db(folder)
        videos = data.get("videos", {})
        with self.lock:
            for i in self.state["items"]:
                if i.get("folder") != folder:
                    continue
                if video_name and i["name"] != video_name:
                    continue
                prev = videos.get(i["name"])
                if isinstance(prev, dict) and os.path.isfile(i["srt_path"]):
                    el = prev.get("elapsed_seconds")
                    i["status"] = "done"
                    i["progress"] = 1.0
                    i["segments"] = prev.get("segments", i.get("segments", 0))
                    i["model"] = prev.get("model", i.get("model", ""))
                    if el is not None:
                        i["elapsed_seconds"] = float(el)
                        i["started_at"] = 0.0
                        i["finished_at"] = float(el)
            self._refresh_folder_summaries(persist=False)

    def clear_item_backup(self, folder: str, video_name: str) -> None:
        with self.lock:
            for i in self.state["items"]:
                if i.get("folder") == folder and i["name"] == video_name:
                    i["has_backup"] = False
                    i["has_checkpoint"] = False

    def unload_ocr(self) -> bool:
        import gc
        had = self._ocr_engine is not None
        self._ocr_engine = None
        gc.collect()
        return had

    def retranslate_single(self, folder: str, video_path: str, video_name: str) -> dict:
        """Deletes the previous SRT & DB backup for one video and immediately re-translates it."""
        if self.is_busy():
            raise RuntimeError("توجد مهمة قيد التشغيل حالياً — أوقفها أولاً قبل إعادة ترجمة فيديو منفرد")
        folderdb.delete_video_backup(folder, video_name, remove_srt_file=True)
        s = st.load()
        srt_p = str(os.path.splitext(video_path)[0] + ".srt")
        if os.path.isfile(srt_p):
            os.remove(srt_p)
        ext = os.path.splitext(video_name)[1].lstrip(".").upper() or "—"
        size = os.path.getsize(video_path) if os.path.isfile(video_path) else 0
        ffmpeg_bin = ff.find_ffmpeg(s.ffmpeg_path)
        dur = 0.0
        if ffmpeg_bin and os.path.isfile(video_path):
            try:
                dur = float(ff.probe(ffmpeg_bin, video_path).get("duration") or 0.0)
            except Exception:
                pass
        item = {
            "id": uuid.uuid4().hex[:8], "folder": folder, "path": video_path, "name": video_name, "format": ext,
            "size": size, "duration": dur, "srt_path": srt_p, "status": "pending",
            "stage": "", "stage_progress": 0.0, "progress": 0.0,
            "eta_seconds": None, "started_at": None, "finished_at": None, "elapsed_seconds": None,
            "error": "", "needs_download": None, "segments": 0, "model": "",
            "has_backup": False, "has_checkpoint": False,
            "active_model": "", "detected_lines": 0, "translated_lines": 0, "remaining_lines": 0,
            "live_log": [], "note": "إعادة ترجمة إجبارية",
        }
        self.cancel.clear()
        self.pause_evt.set()
        self.stop_after_current = False
        self.decision_evt.clear()
        self.decision = None
        self.sub_choice_evt.clear()
        self.sub_choice = None
        self.sub_policy = None
        self._ocr_engine = None
        with self.lock:
            existing = [x for x in self.state["items"] if x["path"] != video_path]
            self.state = self._empty()
            self.state.update(
                id=uuid.uuid4().hex[:8], status="running", folder=folder,
                folders=list(dict.fromkeys([folder, *(x.get("folder", folder) for x in existing)])),
                mode=s.source_mode, target_language=s.target_language, model=self._model_label(s),
                items=[item, *existing], started_at=time.time(), _settings=s.to_dict(),
                message=f"إعادة ترجمة الفيديو: {video_name}",
            )
            self._refresh_folder_summaries()
        audit.log("video_retranslate_started", model=self.state["model"], video=video_path)

        def _single_worker():
            try:
                self._process(item)
                if self.cancel.is_set():
                    return self._finish("stopped", "تم إيقاف إعادة الترجمة")
                st_done = "completed" if item["status"] == "done" else "error"
                self._finish(st_done, f"اكتملت إعادة ترجمة {video_name}" if st_done == "completed" else item["error"])
            except Exception as e:  # noqa: BLE001
                self._finish("error", str(e))

        self.thread = threading.Thread(target=_single_worker, daemon=True, name="subgen-retranslate")
        self.thread.start()
        return self.snapshot()

    def pause(self) -> dict:
        with self.lock:
            if self.state["status"] != "running":
                return self.snapshot()
            self.pause_evt.clear()
            self.state["status"] = "paused"
            self.state["message"] = "المهمة متوقفة مؤقتاً — اضغط استئناف للمتابعة"
        audit.log("job_paused", level="info")
        return self.snapshot()

    def resume(self) -> dict:
        with self.lock:
            if self.state["status"] != "paused":
                return self.snapshot()
            self.state["status"] = "running"
            self.state["message"] = "تم استئناف الترجمة"
            self.pause_evt.set()
        audit.log("job_resumed", level="info")
        return self.snapshot()

    def stop(self, mode: str = "immediate") -> dict:
        if mode == "after_current":
            with self.lock:
                self.stop_after_current = True
                self.state["stop_after_current"] = True
                self.state["message"] = "سيتوقف البرنامج تلقائياً فور انتهاء الفيديو الحالي"
                if self.state["status"] == "paused":
                    self.state["status"] = "running"
                    self.pause_evt.set()
            audit.log("job_stop_after_current_requested", level="warn")
            return self.snapshot()
        self.cancel.set()
        self.pause_evt.set()
        self.decision_evt.set()
        self.sub_choice_evt.set()
        translator.abort_active()
        audit.log("job_stop_requested", level="warn", mode="immediate")
        with self.lock:
            if self.state["status"] in ("running", "paused", "awaiting_approval", "awaiting_subtitle_choice"):
                self.state["status"] = "stopping"
                self.state["subtitle_prompt"] = None
        return self.snapshot()

    # ------------------------------------------------------------------ internals
    def _item(self, iid):
        return next((i for i in self.state["items"] if i["id"] == iid), None)

    @staticmethod
    def _model_label(s) -> str:
        if s.translator_backend == "openai":
            tr = f"api:{s.api_model or 'default'}@{s.api_base}"
        elif s.translator_backend == "llama_cpp":
            tr = "gguf:" + os.path.basename(s.gguf_model_path or "?")
        else:
            tr = "hf:" + (s.hf_model_id or "?")
        if s.source_mode == "asr":
            src = f"whisper-dir:{os.path.basename(s.whisper_model_dir.rstrip('/\\\\'))}" if s.whisper_model_dir.strip() else f"whisper:{s.whisper_model}"
        else:
            src = f"ocr:{s.ocr_engine}"
        return f"{src} | {tr}"

    def _settings(self):
        return st.Settings.from_dict(self.state["_settings"])

    def _worker(self):
        try:
            pending = [i for i in self.state["items"] if i["status"] == "pending"]
            test = pending[0]
            with self.lock:
                self.state["test_item_id"] = test["id"]
                self.state["message"] = "Test run: processing the first video only"
            self._process(test)
            if self.cancel.is_set():
                return self._finish("stopped", "Stopped by user")

            with self.lock:
                self.state["status"] = "awaiting_approval"
                self.state["preview"] = self._preview(test)
                self.state["message"] = "Review the first video's subtitles, then approve or stop"
            audit.log("test_run_ready", model=self.state["model"], video=test["path"], status=test["status"])
            self.decision_evt.wait()
            if self.cancel.is_set() or self.decision != "approve":
                return self._finish("stopped", "Stopped after test run — adjust settings and start again")

            with self.lock:
                self.state.update(status="running", approved=True, message="Processing remaining videos")
            for item in pending[1:]:
                self.pause_evt.wait()
                if self.cancel.is_set():
                    return self._finish("stopped", "Stopped by user")
                if self.stop_after_current:
                    return self._finish("stopped", "تم إكمال الفيديو الحالي وإيقاف المهمة بناءً على طلبك")
                with self.lock:
                    self.state["folder"] = item.get("folder", self.state["folder"])
                self._process(item)
                if self.stop_after_current:
                    return self._finish("stopped", "تم إكمال الفيديو الحالي وإيقاف المهمة بناءً على طلبك")
            failed = sum(1 for i in self.state["items"] if i["status"] == "failed")
            self._finish("completed", f"Done ({failed} failed)" if failed else "All videos translated")
            if self._settings().shutdown_on_complete:
                self._schedule_shutdown()
        except Exception as e:  # noqa: BLE001
            audit.log("job_error", level="error", error=str(e))
            self._finish("error", str(e))

    def _refresh_folder_summaries(self, persist: bool = False):
        summaries = []
        for fld in self.state.get("folders", []):
            fitems = [i for i in self.state["items"] if i.get("folder") == fld]
            done_items = [i for i in fitems if i["status"] == "done"]
            failed_items = [i for i in fitems if i["status"] == "failed"]
            skipped_items = [i for i in fitems if i["status"] == "skipped"]
            pending_items = [i for i in fitems if i["status"] in ("pending", "processing")]
            tot_segs = sum(int(i.get("segments") or 0) for i in done_items)
            tot_vid_dur = round(sum(float(i.get("duration") or 0.0) for i in fitems), 2)
            tot_tr_time = round(sum(
                max(0.0, (i["finished_at"] - i["started_at"]))
                for i in done_items if i.get("started_at") and i.get("finished_at")
            ), 2)
            completed = len(fitems) > 0 and len(pending_items) == 0
            sm = {
                "folder": fld,
                "name": os.path.basename(fld.rstrip("/\\")) or fld,
                "total_videos": len(fitems),
                "translated_videos": len(done_items),
                "failed_videos": len(failed_items),
                "skipped_videos": len(skipped_items),
                "total_segments": tot_segs,
                "total_video_duration": tot_vid_dur,
                "total_translation_time": tot_tr_time,
                "completed": completed,
            }
            summaries.append(sm)
            if persist and completed:
                try:
                    folderdb.record_summary(fld, sm)
                except Exception:
                    pass
        self.state["folder_summaries"] = summaries

    def _schedule_shutdown(self):
        with self.lock:
            self.state["shutdown_scheduled"] = True
            self.state["message"] = "اكتملت ترجمة جميع المجلدات — جاري إطفاء الجهاز إجبارياً خلال 15 ثانية…"
        audit.log("system_shutdown_scheduled", level="warn", folders=self.state.get("folders", []))
        try:
            if sys.platform == "win32":
                subprocess.Popen(["shutdown", "/s", "/f", "/t", "15", "/c", "SubtitleGen completed all translations"])
            elif sys.platform == "darwin":
                subprocess.Popen(["osascript", "-e", 'tell application "System Events" to shut down'])
            else:
                subprocess.Popen(["shutdown", "-h", "+0"])
        except Exception as e:  # noqa: BLE001
            audit.log("system_shutdown_failed", level="error", error=str(e))

    def _finish(self, status: str, msg: str):
        with self.lock:
            self.state.update(status=status, message=msg, finished_at=time.time(), eta_seconds=0)
            for i in self.state["items"]:
                if i["status"] == "processing":
                    i["status"], i["note"] = "pending", "Interrupted"
            self._refresh_folder_summaries(persist=True)
        audit.log("job_finished", model=self.state["model"], status=status, message=msg)

    def _preview(self, item: dict) -> dict:
        segs = item.pop("_segments", [])
        return {"item_id": item["id"], "name": item["name"], "srt_path": item["srt_path"], "status": item["status"],
                "error": item["error"], "segments": len(segs),
                "sample": [{"start": s.start, "end": s.end, "text": s.text, "translation": s.translation}
                           for s in segs[:25]]}

    def _update_eta(self):
        items = self.state["items"]
        done = [i for i in items if i["status"] == "done" and i["started_at"] and i["finished_at"]]
        avg = sum(i["finished_at"] - i["started_at"] for i in done) / len(done) if done else None
        cur = next((i for i in items if i["status"] == "processing"), None)
        remaining = sum(1 for i in items if i["status"] == "pending")
        eta = cur["eta_seconds"] if cur and cur["eta_seconds"] is not None else None
        if avg is not None:
            eta = (eta or 0) + avg * remaining
        self.state["eta_seconds"] = eta

    def _stage(self, item: dict, mode: str, stage: str):
        weights = WEIGHTS[mode]
        order = list(weights)
        base = sum(weights[k] for k in order[:order.index(stage)])

        def cb(frac: float):
            self.pause_evt.wait()
            if self.cancel.is_set():
                raise ff.Cancelled()
            with self.lock:
                item["stage"], item["stage_progress"] = stage, round(frac, 4)
                item["progress"] = round(base + weights[stage] * frac, 4)
                el = time.time() - item["started_at"]
                item["eta_seconds"] = el / item["progress"] * (1 - item["progress"]) if item["progress"] > 0.02 else None
                self._update_eta()
        cb(0.0)
        return cb

    def _push_live(self, item: dict, kind: str, index: int, seg, total_detected: int | None = None,
                   translated_count: int | None = None):
        with self.lock:
            if total_detected is not None:
                item["detected_lines"] = total_detected
            if translated_count is not None:
                item["translated_lines"] = translated_count
            item["remaining_lines"] = max(0, item["detected_lines"] - item["translated_lines"])
            log = item.setdefault("live_log", [])
            log.append({
                "kind": kind,
                "index": index,
                "start": round(float(seg.start), 2),
                "end": round(float(seg.end), 2),
                "text": seg.text[:220],
                "translation": (seg.translation or "")[:220],
            })
            if len(log) > 15:
                del log[:-15]

    def _process(self, item: dict):
        s = self._settings()
        with self.lock:
            item.update(status="processing", started_at=time.time(), error="", needs_download=None, note="",
                        active_model="", detected_lines=0, translated_lines=0, remaining_lines=0, live_log=[])
        tmpdir = tempfile.mkdtemp(prefix="job-", dir=str(data_dir()))
        try:
            ffmpeg = ff.require_ffmpeg(s.ffmpeg_path)
            mode = s.source_mode
            work_folder = item.get("folder") or os.path.dirname(item["path"])
            info = ff.probe(ffmpeg, item["path"])
            lang_dir = os.path.join(work_folder, "lang")
            os.makedirs(lang_dir, exist_ok=True)
            stem = os.path.splitext(os.path.basename(item["path"]))[0]
            orig_ocr_path = os.path.join(lang_dir, f"{stem}.orig.srt")
            en_srt_path = os.path.join(lang_dir, f"{stem}.en.srt")
            # Auto-migrate legacy .ocr.orig.srt from root folder into lang/
            legacy_orig = os.path.splitext(item["path"])[0] + ".ocr.orig.srt"
            if os.path.isfile(legacy_orig) and not os.path.isfile(orig_ocr_path):
                try:
                    shutil.move(legacy_orig, orig_ocr_path)
                    audit.log("ocr_migrated_to_lang", src=legacy_orig, dst=orig_ocr_path)
                except Exception:
                    pass
            cp = folderdb.load_checkpoint(work_folder, item["name"], mode, s.target_language)
            if cp:
                segments = [
                    Segment(float(x["start"]), float(x["end"]), x["text"], x.get("translation", ""))
                    for x in cp["segments"]
                ]
                src_label = cp.get("src_label") or f"{mode}:checkpoint"
                already_tr = sum(1 for seg in segments if (seg.translation or "").strip())
                with self.lock:
                    item["detected_lines"] = len(segments)
                    item["translated_lines"] = already_tr
                    item["remaining_lines"] = max(0, len(segments) - already_tr)
                    item["note"] = f"استئناف من السطر {already_tr + 1}/{len(segments)}"
                audit.log("video_resumed_from_checkpoint", video=item["path"], already_translated=already_tr,
                          total=len(segments))
                self._stage(item, mode, "transcribe" if mode == "asr" else "ocr")(1.0)
            elif mode == "ocr" and os.path.isfile(orig_ocr_path):
                from .srt import parse_srt as _parse_srt
                raw_orig = open(orig_ocr_path, "r", encoding="utf-8-sig", errors="replace").read()
                segments = _parse_srt(raw_orig)
                src_label = "ocr:cached"
                with self.lock:
                    item["detected_lines"] = len(segments)
                    item["note"] = f"تم تحميل قراءة OCR المحفوظة ({len(segments)} سطر) دون إعادة القراءة"
                audit.log("ocr_loaded_from_cache", video=item["path"], path=orig_ocr_path, segments=len(segments))
                self._stage(item, mode, "ocr")(1.0)
            elif mode == "asr":
                if not info["has_audio"]:
                    raise RuntimeError("Video has no audio track")
                with self.lock:
                    item["active_model"] = f"whisper:{os.path.basename(s.whisper_model_dir.rstrip('/\\\\')) or s.whisper_model}"
                wav = os.path.join(tmpdir, "audio.wav")
                ff.extract_audio(ffmpeg, item["path"], wav, info["duration"],
                                 self._stage(item, mode, "extract"), self.cancel)
                segments, src_label = asr.transcribe(
                    wav, s, info["duration"], self._stage(item, mode, "transcribe"), self.cancel,
                    on_segment=lambda seg, cnt: self._push_live(item, "read", cnt, seg, total_detected=cnt),
                )
            else:
                detected = subtitles.detect_subtitles(ffmpeg, item["path"])
                choice = "ocr_only"
                chosen_src = detected[0] if detected else None
                if detected:
                    if self.sub_policy:
                        choice = self.sub_policy
                    else:
                        self.sub_choice_evt.clear()
                        self.sub_choice = None
                        with self.lock:
                            self.state["status"] = "awaiting_subtitle_choice"
                            self.state["subtitle_prompt"] = {
                                "item_id": item["id"],
                                "name": item["name"],
                                "sources": detected,
                            }
                            self.state["message"] = "تم اكتشاف ترجمة مدمجة أو خارجية — بانتظار اختيارك"
                        audit.log("subtitle_detected", video=item["path"], count=len(detected))
                        self.sub_choice_evt.wait()
                        if self.cancel.is_set() or not self.sub_choice:
                            raise ff.Cancelled()
                        choice = self.sub_choice["choice"]
                        sid = self.sub_choice.get("source_id")
                        if sid:
                            chosen_src = next((d for d in detected if d["id"] == sid), chosen_src)

                if choice == "detected_only" and chosen_src:
                    with self.lock:
                        item["active_model"] = f"sub:{chosen_src['kind']}:{chosen_src['format']}"
                    self._stage(item, mode, "ocr")(0.5)
                    segments = subtitles.load_subtitle_segments(ffmpeg, chosen_src, tmpdir)
                    for idx_s, seg in enumerate(segments[-8:], max(1, len(segments) - 7)):
                        self._push_live(item, "read", idx_s, seg, total_detected=len(segments))
                    self._stage(item, mode, "ocr")(1.0)
                    src_label = f"sub:{chosen_src['kind']}:{chosen_src['format']}"
                else:
                    if self._ocr_engine is None:
                        self._ocr_engine = ocr.OCREngine(
                            ocr.resolve_engine(s.ocr_engine),
                            s.ocr_languages,
                            gpu=asr.cuda_available(),
                            api_base=getattr(s, "unlimited_ocr2_api_base", "http://127.0.0.1:8081/v1"),
                            api_model=getattr(s, "unlimited_ocr2_model", ""),
                        )
                    with self.lock:
                        item["active_model"] = f"ocr:{self._ocr_engine.engine}"
                    ocr_segs = ocr.extract_segments(
                        item["path"], ffmpeg, s, self._ocr_engine,
                        self._stage(item, mode, "ocr"), self.cancel,
                        on_segment=lambda seg, cnt: self._push_live(item, "read", cnt, seg, total_detected=cnt),
                    )
                    if choice == "detected_and_ocr" and chosen_src:
                        det_segs = subtitles.load_subtitle_segments(ffmpeg, chosen_src, tmpdir)
                        segments = subtitles.merge_segments(det_segs, ocr_segs)
                        src_label = f"sub+ocr:{self._ocr_engine.engine}"
                    else:
                        segments = ocr_segs
                        src_label = f"ocr:{self._ocr_engine.engine}"
                    # Save raw OCR text in original language so retries never re-run OCR
                    if segments:
                        try:
                            raw_txt = render(segments, False, s.max_line_chars)
                            with open(orig_ocr_path, "w", encoding="utf-8") as _f:
                                _f.write(raw_txt)
                            audit.log("ocr_cached", video=item["path"], path=orig_ocr_path, segments=len(segments))
                        except Exception:
                            pass
            if not segments:
                raise RuntimeError("No text/speech detected in this video")

            already_done = sum(1 for seg in segments if (seg.translation or "").strip())
            if not cp:
                try:
                    folderdb.save_checkpoint(work_folder, item["name"], mode, s.target_language,
                                             src_label, segments, already_done)
                except Exception:
                    pass

            with self.lock:
                item["detected_lines"] = len(segments)
                item["translated_lines"] = already_done
                item["remaining_lines"] = max(0, len(segments) - already_done)

            if s.source_language != "auto" and s.source_language == s.target_language:
                for idx_s, seg in enumerate(segments, 1):
                    seg.translation = seg.text
                with self.lock:
                    item["translated_lines"] = len(segments)
                    item["remaining_lines"] = 0
                tr_label = "none"
            else:
                backend = translator.get_backend(s)
                tr_label = backend.label
                task_id = translator.begin_task(backend, item["name"])
                audit.log("translation_task_started", task_id=task_id, file=item["name"], model=tr_label)
                with self.lock:
                    item["active_model"] = f"{src_label} → {tr_label}"
                    item["task_id"] = task_id

                def _on_batch(done_n: int, batch_pairs: list):
                    for idx_s, seg in batch_pairs[-6:]:
                        self._push_live(item, "translated", idx_s, seg, total_detected=len(segments),
                                        translated_count=done_n)
                    try:
                        folderdb.save_checkpoint(work_folder, item["name"], mode, s.target_language,
                                                 src_label, segments, done_n)
                    except Exception:
                        pass

                # Save original-language subtitle file inside <work_folder>/lang/
                if segments and not os.path.isfile(orig_ocr_path):
                    try:
                        with open(orig_ocr_path, "w", encoding="utf-8") as _f:
                            _f.write(render(segments, False, s.max_line_chars))
                    except Exception:
                        pass

                # Optional two-stage translation: Source -> English (saved in lang/) -> Arabic
                if getattr(s, "two_stage_english", True) and s.target_language == "ar" and s.source_language != "en":
                    from .srt import parse_srt as _parse_srt
                    en_segs: list[Segment] = []
                    if os.path.isfile(en_srt_path):
                        raw_en = open(en_srt_path, "r", encoding="utf-8-sig", errors="replace").read()
                        parsed_en = _parse_srt(raw_en)
                        if len(parsed_en) == len(segments):
                            en_segs = [Segment(seg.start, seg.end, en_s.text, "") for seg, en_s in zip(segments, parsed_en)]
                            with self.lock:
                                item["note"] = "تم تحميل المرحلة 1 (الإنجليزية) من مجلد lang/ — جاري الترجمة إلى العربية"
                    if not en_segs:
                        with self.lock:
                            item["note"] = "المرحلة 1/2: الترجمة من اللغة الأم إلى الإنجليزية…"
                        s_en = copy.copy(s)
                        s_en.target_language = "en"
                        s_en.custom_system_prompt = ""
                        stage_cb = self._stage(item, mode, "translate")
                        en_work = [Segment(seg.start, seg.end, seg.text, "") for seg in segments]
                        translator.translate_segments(
                            en_work, backend, s_en,
                            lambda p: stage_cb(p * 0.5),
                            self.cancel,
                        )
                        try:
                            with open(en_srt_path, "w", encoding="utf-8") as _f:
                                _f.write(render(en_work, True, s.max_line_chars))
                            audit.log("stage1_english_saved", path=en_srt_path, segments=len(en_work))
                        except Exception:
                            pass
                        en_segs = [Segment(seg.start, seg.end, (seg.translation or seg.text), "") for seg in en_work]

                    # Stage 2: English -> Arabic
                    with self.lock:
                        item["note"] = "المرحلة 2/2: الترجمة من الإنجليزية إلى العربية…"
                    s_ar = copy.copy(s)
                    s_ar.source_language = "en"
                    s_ar.target_language = "ar"
                    stage_cb = self._stage(item, mode, "translate")
                    translator.translate_segments(
                        en_segs, backend, s_ar,
                        lambda p: stage_cb(0.5 + p * 0.5),
                        self.cancel,
                        on_batch=_on_batch,
                    )
                    for orig_seg, ar_seg in zip(segments, en_segs):
                        orig_seg.translation = ar_seg.translation
                else:
                    translator.translate_segments(
                        segments, backend, s, self._stage(item, mode, "translate"), self.cancel,
                        on_batch=_on_batch,
                    )

            self._stage(item, mode, "write")(0.5)
            srt_text = render(segments, True, s.max_line_chars)
            write_srt(item["srt_path"], segments, bom=s.srt_bom, max_chars=s.max_line_chars)
            model = f"{src_label} | {tr_label}"
            fin = time.time()
            with self.lock:
                item.update(status="done", progress=1.0, stage="done", stage_progress=1.0, eta_seconds=0,
                            finished_at=fin,
                            elapsed_seconds=round(max(0.0, fin - item["started_at"]), 2) if item.get("started_at") else None,
                            segments=len(segments), model=model, has_backup=True)
                if item["id"] == self.state["test_item_id"]:
                    item["_segments"] = segments
                self._update_eta()
                self._refresh_folder_summaries(persist=True)
            try:
                folderdb.record_video(item.get("folder") or os.path.dirname(item["path"]), item, srt_content=srt_text)
            except Exception:
                pass
            audit.log("video_translated", model=model, video=item["path"], srt=item["srt_path"],
                      segments=len(segments), seconds=round(item["finished_at"] - item["started_at"], 1))
        except ff.Cancelled:
            with self.lock:
                item.update(status="pending", note="Cancelled", eta_seconds=None)
        except Exception as e:  # noqa: BLE001
            need = None
            if isinstance(e, ff.FFmpegMissing):
                need = "ffmpeg"
            elif isinstance(e, asr.ASRMissing):
                need = e.download_item
            elif isinstance(e, NetworkBlockedError) and s.source_mode == "ocr":
                need = f"ocr:{ocr.resolve_engine(s.ocr_engine)}"
            msg = str(e) or e.__class__.__name__
            if isinstance(e, NetworkBlockedError):
                msg = "A component tried to download data without consent and was blocked. " + msg
            with self.lock:
                item.update(status="failed", error=msg[:600], needs_download=need, finished_at=time.time(),
                            eta_seconds=None)
                self._refresh_folder_summaries(persist=True)
            try:
                folderdb.record_video(item.get("folder") or os.path.dirname(item["path"]), item)
            except Exception:
                pass
            audit.log("video_failed", level="error", video=item["path"], error=msg[:300], needs_download=need)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def clear_item(self, item_id: str) -> dict:
        """Delete any previous SRT, cached OCR (.ocr.orig.srt), and checkpoint for one video."""
        with self.lock:
            target = next((it for it in self.state["items"] if it["id"] == item_id), None)
            if not target:
                raise KeyError("الفيديو غير موجود في القائمة الحالية.")
            if target["status"] == "processing":
                raise RuntimeError("لا يمكن الحذف أثناء معالجة الفيديو.")
            srt_path = target.get("srt_path") or ""
            work_folder = target.get("folder") or os.path.dirname(target["path"])
            stem = os.path.splitext(os.path.basename(target["path"]))[0]
            lang_dir = os.path.join(work_folder, "lang")
            legacy_orig = os.path.splitext(target["path"])[0] + ".ocr.orig.srt"
            removed: list[str] = []
            for p in (
                srt_path,
                legacy_orig,
                os.path.join(lang_dir, f"{stem}.orig.srt"),
                os.path.join(lang_dir, f"{stem}.en.srt"),
            ):
                if p and os.path.isfile(p):
                    try:
                        os.remove(p)
                        removed.append(os.path.basename(p))
                    except OSError:
                        pass
            try:
                folderdb.clear_checkpoint(work_folder, target["name"])
            except Exception:
                pass
            target.update(status="pending", progress=0.0, stage="", stage_progress=0.0,
                          error="", note="تم حذف الترجمة السابقة", has_backup=False,
                          has_checkpoint=False, detected_lines=0, translated_lines=0, remaining_lines=0)
            self._refresh_folder_summaries(persist=True)
            audit.log("video_cleared", video=target["path"], removed=removed)
            return {"ok": True, "removed": removed}

    def retry_item(self, item_id: str) -> dict:
        """Re-run translation for a single failed/skipped/done video in the background."""
        with self.lock:
            if self.is_busy():
                raise RuntimeError("توجد مهمة قيد التشغيل حالياً — أوقفها أولاً.")
            target = next((it for it in self.state["items"] if it["id"] == item_id), None)
            if not target:
                raise KeyError("الفيديو غير موجود في القائمة الحالية.")
            target.update(status="pending", progress=0.0, stage="", stage_progress=0.0,
                          error="", note="إعادة الترجمة…")
            self.cancel.clear()
            self.pause_evt.set()
            self.stop_after_current = False
            self.state.update(status="running", message=f"إعادة ترجمة: {target['name']}")

        def _worker():
            try:
                self._process(target)
                with self.lock:
                    if self.state["status"] == "running":
                        self.state.update(status="completed", message="اكتملت إعادة الترجمة")
            except Exception as e:  # noqa: BLE001
                with self.lock:
                    self.state.update(status="error", message=str(e))

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True, "item_id": item_id}

    def reorder_item(self, item_id: str, direction: int) -> dict:
        """Move a video up (-1) or down (+1) in the job queue."""
        with self.lock:
            items = self.state["items"]
            idx = next((i for i, it in enumerate(items) if it["id"] == item_id), -1)
            if idx < 0:
                raise KeyError("الفيديو غير موجود في الطابور.")
            new_idx = idx + (-1 if direction < 0 else 1)
            if 0 <= new_idx < len(items):
                items[idx], items[new_idx] = items[new_idx], items[idx]
            return {"ok": True, "index": max(0, min(len(items) - 1, new_idx))}


manager = JobManager()
