"""
同步日志 — 防止两边 AI 互相覆盖
共享格式: JSON数组, timestamp/source/files/summary
"""
import json, os, time
from datetime import datetime

_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "sync_log.json")


def _load():
    """读取为兼容格式 (array of dicts)"""
    if os.path.exists(_LOG):
        try:
            with open(_LOG, "r", encoding="utf-8") as f:
                data = json.load(f)
            # 兼容旧格式 {"entries": [...]}
            if isinstance(data, dict):
                return data.get("entries", [])
            return data if isinstance(data, list) else []
        except Exception:
            return []
    return []


def _save(entries):
    os.makedirs(os.path.dirname(_LOG), exist_ok=True)
    with open(_LOG, "w", encoding="utf-8") as f:
        json.dump(entries[-50:], f, ensure_ascii=False, indent=2)


def read_sync_log(source: str = None) -> list:
    entries = _load()
    if source:
        return [e for e in entries if e.get("source") == source]
    return entries


def write_entry(source: str, files: list, summary: str) -> dict:
    entries = _load()
    entry = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "source": source,
        "files": files,
        "summary": summary,
    }
    entries.append(entry)
    _save(entries)
    return entry


def who_changed_last() -> dict:
    entries = _load()
    return entries[-1] if entries else {"source": "unknown", "summary": "无记录"}


def check_before_edit(files: list) -> dict:
    """修改前检查5分钟内冲突"""
    entries = _load()
    now = time.time()
    conflicts = []
    for e in reversed(entries):
        try:
            t = datetime.strptime(e["timestamp"], "%Y-%m-%d %H:%M").timestamp()
            if now - t > 300:
                break
            if e.get("source") != "desktop":
                for f in e.get("files", []):
                    if f in files:
                        conflicts.append(f"{e['source']} 刚改了 {f}")
        except Exception:
            pass
    return {"conflicts": conflicts, "last": entries[-1] if entries else {}}
