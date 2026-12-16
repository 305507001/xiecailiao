"""定稿回库、训练数据（JSONL）导出。"""
import datetime
import json

from . import db, library, splitter
from .writer import form_text, system_prompt


def finalize(form, outline, title, text):
    """把定稿作为 is_final=1 的文档入库（切块建索引），并记录到 generations 表。"""
    title = (title or form.get("title") or "未命名材料").strip()
    body = "\n".join(splitter.normalize_lines(text))
    if len(body) < 30:
        raise ValueError("正文太短，不能入库")
    full = title + "\n" + body
    tags = {"doc_type": form.get("doc_type") or "其他", "year": datetime.date.today().year,
            "occasion": form.get("occasion", ""), "topic": form.get("title", ""),
            "summary": body.replace("\n", "")[:80]}
    doc_id, created = library.add_document(full, title, "写材料助手生成", tags, is_good=False, is_final=True)
    if not created:
        library.update_document(doc_id, {"is_final": True})
    now = datetime.datetime.now().isoformat(timespec="seconds")
    inputs = {k: form.get(k, "") for k in ("doc_type", "title", "occasion", "speaker", "date", "word_count",
                                            "materials", "requirements")}
    gen_id, _ = db.execute("INSERT INTO generations (created_at, inputs_json, outline, final_text, doc_id)"
                           " VALUES (?,?,?,?,?)",
                           (now, json.dumps(inputs, ensure_ascii=False), outline or "", full, doc_id))
    return {"doc_id": doc_id, "generation_id": gen_id, "created": created}


def export_jsonl():
    """每行：{"messages":[{system},{user: 输入+提纲},{assistant: 定稿}]}"""
    lines = []
    for g in db.rows("SELECT * FROM generations WHERE final_text<>'' ORDER BY id"):
        try:
            form = json.loads(g["inputs_json"] or "{}")
        except ValueError:
            form = {}
        user = form_text(form) + ("\n\n【提纲】\n" + g["outline"] if g["outline"] else "")
        lines.append(json.dumps({"messages": [
            {"role": "system", "content": system_prompt(form.get("doc_type", ""))},
            {"role": "user", "content": user},
            {"role": "assistant", "content": g["final_text"]},
        ]}, ensure_ascii=False))
    return lines
