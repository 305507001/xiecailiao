"""用量统计：每次调用模型后记一行到 data/usage.jsonl，设置页按用途汇总。"""
import datetime
import json
import os
import threading

from . import paths

_lock = threading.Lock()


def _path():
    return os.path.join(paths.data_dir(), "usage.jsonl")


def _cache_hit(u):
    """DeepSeek：prompt_cache_hit_tokens；OpenAI 风格：prompt_tokens_details.cached_tokens。"""
    if u.get("prompt_cache_hit_tokens") is not None:
        return int(u.get("prompt_cache_hit_tokens") or 0)
    d = u.get("prompt_tokens_details") or {}
    return int(d.get("cached_tokens") or 0) if isinstance(d, dict) else 0


def record(task, model, u):
    if not isinstance(u, dict):
        return
    row = {"t": datetime.datetime.now().isoformat(timespec="seconds"), "task": task or "其他", "model": model or "",
           "in": int(u.get("prompt_tokens") or 0), "out": int(u.get("completion_tokens") or 0), "hit": _cache_hit(u)}
    try:
        with _lock, open(_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def summary(days=7):
    since = (datetime.date.today() - datetime.timedelta(days=days - 1)).isoformat()
    today = datetime.date.today().isoformat()
    tasks, total, today_total = {}, {"calls": 0, "in": 0, "out": 0, "hit": 0}, {"calls": 0, "in": 0, "out": 0, "hit": 0}
    try:
        with open(_path(), encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("t", "")[:10] < since:
            continue
        t = tasks.setdefault(r.get("task") or "其他", {"calls": 0, "in": 0, "out": 0, "hit": 0})
        for agg in (t, total) + ((today_total,) if r["t"][:10] == today else ()):
            agg["calls"] += 1
            agg["in"] += r.get("in", 0)
            agg["out"] += r.get("out", 0)
            agg["hit"] += r.get("hit", 0)
    rows = sorted(({"task": k, **v} for k, v in tasks.items()), key=lambda x: -(x["in"] + x["out"]))
    return {"days": days, "tasks": rows, "total": total, "today": today_total}


def clear():
    try:
        os.remove(_path())
    except OSError:
        pass
