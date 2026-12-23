"""Per-folder lightweight JSON database (`.subtitlegen.db.json`) for persisting job state,
folder summaries, and compressed SRT backups so deleted `.srt` files can be restored anytime."""
from __future__ import annotations

import base64
import json
import os
import time
import zlib
from pathlib import Path

DB_FILENAME = ".subtitlegen.db.json"


def db_path(folder: str | os.PathLike) -> Path:
    return Path(folder) / DB_FILENAME


def _encode_srt(text: str) -> str:
    return base64.b64encode(zlib.compress(text.encode("utf-8"), level=6)).decode("ascii")


def _decode_srt(b64: str) -> str:
    return zlib.decompress(base64.b64decode(b64.encode("ascii"))).decode("utf-8")


def load_db(folder: str | os.PathLike) -> dict:
    p = db_path(folder)
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("videos", {})
                return data
        except Exception:
            pass
    return {"version": 1, "folder": str(folder), "updated_at": None, "summary": None, "videos": {}}


def save_db(folder: str | os.PathLike, data: dict) -> Path:
    p = db_path(folder)
    data["folder"] = str(folder)
    data["updated_at"] = time.time()
    tmp = str(p) + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)
    return p


def save_folder_settings(folder: str | os.PathLike, settings_dict: dict) -> None:
    """Stores the settings used for this folder (excluding secrets like api_key)."""
    data = load_db(folder)
    data["settings"] = {k: v for k, v in settings_dict.items() if k != "api_key"}
    save_db(folder, data)


def save_checkpoint(folder: str | os.PathLike, video_name: str, source_mode: str,
                    target_language: str, src_label: str, segments: list, translated_count: int) -> None:
    """Saves extracted & partially translated segments so an interrupted video resumes from the exact line."""
    data = load_db(folder)
    prev = data["videos"].get(video_name, {"name": video_name})
    prev["checkpoint"] = {
        "source_mode": source_mode,
        "target_language": target_language,
        "src_label": src_label,
        "translated_count": translated_count,
        "total_segments": len(segments),
        "updated_at": time.time(),
        "segments": [
            {"start": float(s.start), "end": float(s.end), "text": s.text, "translation": s.translation or ""}
            for s in segments
        ],
    }
    prev["status"] = "interrupted"
    prev["segments"] = len(segments)
    data["videos"][video_name] = prev
    save_db(folder, data)


def load_checkpoint(folder: str | os.PathLike, video_name: str, source_mode: str,
                    target_language: str) -> dict | None:
    """Returns a saved checkpoint if it matches the requested source_mode & target_language."""
    data = load_db(folder)
    v = data.get("videos", {}).get(video_name)
    cp = v.get("checkpoint") if isinstance(v, dict) else None
    if not isinstance(cp, dict) or not cp.get("segments"):
        return None
    if cp.get("source_mode") != source_mode or cp.get("target_language") != target_language:
        return None
    return cp


def record_video(folder: str | os.PathLike, item: dict, srt_content: str | None = None) -> None:
    """Persists a single video's state (and optional compressed SRT content) into the folder DB."""
    data = load_db(folder)
    elapsed = None
    if item.get("started_at") and item.get("finished_at"):
        elapsed = round(max(0.0, item["finished_at"] - item["started_at"]), 2)
    prev = data["videos"].get(item["name"], {})
    entry = {
        "name": item["name"],
        "path": item["path"],
        "format": item.get("format", ""),
        "size": item.get("size", 0),
        "duration": item.get("duration", 0.0),
        "status": item["status"],
        "segments": item.get("segments", 0),
        "elapsed_seconds": elapsed,
        "model": item.get("model", ""),
        "error": item.get("error", ""),
        "srt_path": item.get("srt_path", ""),
        "updated_at": time.time(),
        "srt_b64": _encode_srt(srt_content) if srt_content else prev.get("srt_b64", ""),
    }
    # Keep checkpoint if video failed/interrupted; clear it once fully done
    if item["status"] != "done" and prev.get("checkpoint"):
        entry["checkpoint"] = prev["checkpoint"]
    data["videos"][item["name"]] = entry
    save_db(folder, data)


def record_summary(folder: str | os.PathLike, summary: dict) -> None:
    data = load_db(folder)
    data["summary"] = summary
    save_db(folder, data)


def inspect_folder_db(folder: str | os.PathLike) -> dict:
    """Returns stored DB summary + list of videos with `has_backup` and `srt_missing` flags."""
    data = load_db(folder)
    videos = []
    restorable = 0
    for v in data.get("videos", {}).values():
        has_backup = bool(v.get("srt_b64"))
        srt_p = v.get("srt_path") or str(Path(folder) / (Path(v["name"]).stem + ".srt"))
        exists = os.path.isfile(srt_p)
        can_restore = has_backup and not exists
        if can_restore:
            restorable += 1
        cp = v.get("checkpoint") if isinstance(v.get("checkpoint"), dict) else None
        videos.append({
            "name": v["name"],
            "status": v.get("status", ""),
            "segments": v.get("segments", 0),
            "duration": v.get("duration", 0.0),
            "elapsed_seconds": v.get("elapsed_seconds"),
            "error": v.get("error", ""),
            "srt_path": srt_p,
            "srt_exists": exists,
            "has_backup": has_backup,
            "can_restore": can_restore,
            "checkpoint": {
                "translated_count": cp.get("translated_count", 0),
                "total_segments": cp.get("total_segments", 0),
                "source_mode": cp.get("source_mode", ""),
                "target_language": cp.get("target_language", ""),
            } if cp else None,
        })
    return {
        "exists": db_path(folder).is_file(),
        "db_path": str(db_path(folder)),
        "summary": data.get("summary"),
        "settings": data.get("settings"),
        "restorable_count": restorable,
        "checkpoint_count": sum(1 for v in videos if v["checkpoint"]),
        "videos": videos,
    }


def delete_video_backup(folder: str | os.PathLike, video_name: str, remove_srt_file: bool = False) -> dict:
    """Deletes a video's stored SRT backup & checkpoint from `.subtitlegen.db.json` (and optionally its disk `.srt`)."""
    data = load_db(folder)
    removed_db = False
    removed_file = False
    v = data.get("videos", {}).get(video_name)
    if isinstance(v, dict):
        srt_p = v.get("srt_path") or str(Path(folder) / (Path(video_name).stem + ".srt"))
        v.pop("srt_b64", None)
        v.pop("checkpoint", None)
        if remove_srt_file:
            data["videos"].pop(video_name, None)
            if os.path.isfile(srt_p):
                os.remove(srt_p)
                removed_file = True
        removed_db = True
        save_db(folder, data)
    elif remove_srt_file:
        srt_p = str(Path(folder) / (Path(video_name).stem + ".srt"))
        if os.path.isfile(srt_p):
            os.remove(srt_p)
            removed_file = True
    return {"removed_db": removed_db, "removed_file": removed_file}


def restore_srt(folder: str | os.PathLike, video_name: str | None = None, bom: bool = False) -> list[str]:
    """Restores one or all missing `.srt` files from `.subtitlegen.db.json`."""
    data = load_db(folder)
    restored: list[str] = []
    targets = [data["videos"][video_name]] if video_name and video_name in data["videos"] else list(data["videos"].values())
    for v in targets:
        b64 = v.get("srt_b64")
        if not b64:
            continue
        srt_p = v.get("srt_path") or str(Path(folder) / (Path(v["name"]).stem + ".srt"))
        if video_name is None and os.path.isfile(srt_p):
            continue
        content = _decode_srt(b64)
        tmp = srt_p + ".part"
        with open(tmp, "w", encoding="utf-8-sig" if bom else "utf-8", newline="\n") as f:
            f.write(content)
        os.replace(tmp, srt_p)
        restored.append(srt_p)
    return restored
