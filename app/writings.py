"""写作历史：每篇材料一条记录，保存整个对话和全文的状态，左侧列表可切换、改名、删除。"""
import datetime
import json

from . import db


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def list_writings():
    return db.rows("SELECT id, title, created_at, updated_at FROM writings ORDER BY updated_at DESC, id DESC")


def get(wid):
    r = db.one("SELECT * FROM writings WHERE id=?", (wid,))
    if not r:
        return None
    try:
        r["state"] = json.loads(r.pop("state_json") or "{}")
    except ValueError:
        r["state"] = {}
    return r


def save(wid, title, state):
    """新建（wid 为空）或更新，返回 id。"""
    title = (title or "未命名材料").strip()[:60]
    data = json.dumps(state or {}, ensure_ascii=False)
    now = _now()
    if wid and db.one("SELECT id FROM writings WHERE id=?", (wid,)):
        db.execute("UPDATE writings SET title=?, state_json=?, updated_at=? WHERE id=?", (title, data, now, wid))
        return int(wid)
    new_id, _ = db.execute("INSERT INTO writings (title, created_at, updated_at, state_json) VALUES (?,?,?,?)",
                           (title, now, now, data))
    return new_id


def rename(wid, title):
    db.execute("UPDATE writings SET title=? WHERE id=?", ((title or "未命名材料").strip()[:60], wid))


def delete(wid):
    db.execute("DELETE FROM writings WHERE id=?", (wid,))
