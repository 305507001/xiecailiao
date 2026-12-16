"""范文库：读文件 → 提取文字 → 打标签 → 切块入库。"""
import datetime
import hashlib
import io
import os
import re

from . import config, db, splitter
from .llm import LLMClient, LLMError
from .tokenizer import tokenize

SUPPORTED = (".docx", ".pdf", ".txt")
NEED_CONVERT = (".doc", ".wps", ".wpt", ".dot", ".rtf")

# 增删稿子时通知检索索引：fn(event, doc_id)，event 为 "add" / "remove" / "update"
listeners = []


class ImportProblem(Exception):
    """给用户看的导入问题（不是程序错误）。"""


def _notify(event, doc_id):
    for fn in listeners:
        fn(event, doc_id)


# ---------------- 提取文字 ----------------
def extract_text(filename, data):
    ext = os.path.splitext(filename)[1].lower()
    if ext in NEED_CONVERT:
        raise ImportProblem("这是旧格式文件，请先用 WPS 或 Word 打开，“另存为”docx 格式后再导入")
    if ext not in SUPPORTED:
        raise ImportProblem("不支持这种文件，只能导入 docx、pdf、txt")
    try:
        if ext == ".docx":
            return _docx_text(data)
        if ext == ".pdf":
            return _pdf_text(data)
        return _txt_text(data)
    except ImportProblem:
        raise
    except Exception as e:  # noqa: BLE001
        raise ImportProblem(f"文件读不出来，可能已损坏或加了密码（{type(e).__name__}）") from None


def _docx_text(data):
    import docx
    d = docx.Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            cells = []
            for c in row.cells:
                if c.text.strip() and c.text.strip() not in cells:
                    cells.append(c.text.strip())
            if cells:
                parts.append("　".join(cells))
    return "\n".join(parts)


def _pdf_text(data):
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:  # noqa: BLE001
            raise ImportProblem("PDF 加了密码，无法读取") from None
    lines = []
    for page in reader.pages:
        for ln in (page.extract_text() or "").split("\n"):
            ln = ln.strip()
            # 去掉页码行，如“— 3 —”“- 3 -”“3”
            if not ln or re.fullmatch(r"[—\-－\s]*\d+[—\-－\s]*", ln):
                continue
            lines.append(ln)
    if not lines:
        raise ImportProblem("PDF 里没有可复制的文字（可能是扫描件），请换 docx 或 txt")
    # PDF 每行是折行，按句末标点和层级标题重新合段
    paras, cur = [], ""
    for ln in lines:
        if cur and (splitter.heading_level(ln) or cur.endswith(("。", "！", "？", "：", "”")) or len(cur) < 25):
            paras.append(cur)
            cur = ln
        else:
            cur += ln
    if cur:
        paras.append(cur)
    return "\n".join(paras)


def _txt_text(data):
    for enc in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ImportProblem("文本文件编码无法识别，请另存为 UTF-8 编码")


def text_hash(text):
    norm = re.sub(r"\s+", "", text or "")
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


# ---------------- 打标签 ----------------
TYPE_KEYWORDS = [
    ("讲话", "讲话稿"), ("致辞", "讲话稿"), ("发言", "讲话稿"),
    ("心得", "心得体会"), ("体会", "心得体会"), ("感悟", "心得体会"),
    ("通报", "通报"), ("方案", "工作方案"), ("调研", "调研报告"),
    ("汇报", "工作汇报"), ("总结", "工作总结"), ("述职", "工作汇报"),
]


def rule_tags(title, filename, text, doc_types):
    name = (title or "") + " " + os.path.splitext(os.path.basename(filename or ""))[0]
    doc_type = "其他"
    for kw, t in TYPE_KEYWORDS:
        if kw in name and t in doc_types:
            doc_type = t
            break
    years = re.findall(r"(20\d{2})\s*年", text or "")
    year = None
    if years:
        # 优先标题年份，其次出现最多的年份
        ty = re.findall(r"(20\d{2})\s*年", name)
        year = int(ty[0]) if ty else int(max(set(years), key=years.count))
    first = re.sub(r"\s+", "", (text or ""))[:80]
    return {"doc_type": doc_type, "year": year, "occasion": "", "topic": "", "summary": first}


def llm_tags(title, text, doc_types, cfg):
    client = LLMClient(cfg, timeout=60)
    head = text[:1500]
    tail = text[-500:] if len(text) > 2000 else ""
    prompt = (
        "任务：打标签。阅读下面这篇机关材料，输出 JSON 对象，字段：\n"
        f'doc_type（只能从这些里选一个：{"、".join(doc_types)}），year（成文年份，整数，看不出填 null），'
        "occasion（使用场合，如“全局年终总结大会”，看不出填空字符串），topic（主题，10 字以内），"
        "summary（两句话的内容摘要）。只输出 JSON。\n\n"
        f"标题：{title}\n正文开头：\n{head}\n" + (f"正文结尾：\n{tail}\n" if tail else "")
    )
    obj = client.chat_json([{"role": "user", "content": prompt}], model=cfg.get("model_fast"), task="导入打标签")
    out = {}
    dt = str(obj.get("doc_type") or "").strip()
    out["doc_type"] = dt if dt in doc_types else None
    try:
        y = int(obj.get("year")) if obj.get("year") not in (None, "") else None
        out["year"] = y if y and 1980 <= y <= 2100 else None
    except (TypeError, ValueError):
        out["year"] = None
    for k in ("occasion", "topic", "summary"):
        out[k] = str(obj.get(k) or "").strip()
    return out


def make_tags(title, filename, text, cfg, use_llm=True):
    """先规则兜底，再用模型覆盖；返回 (tags, 提示信息)。"""
    doc_types = cfg.get("doc_types") or config.DEFAULT_DOC_TYPES
    tags = rule_tags(title, filename, text, doc_types)
    # 标题里明确写了“讲话”“通报”等，以标题为准，不让模型改
    title_sure = tags["doc_type"] != "其他" and any(kw in (title or "") for kw, _ in TYPE_KEYWORDS)
    note = ""
    if use_llm and config.has_key(cfg):
        try:
            got = llm_tags(title, text, doc_types, cfg)
            for k, v in got.items():
                if v and not (k == "doc_type" and title_sure):
                    tags[k] = v
        except LLMError as e:
            note = "自动打标签失败（" + e.message + "），已按规则识别，可手动修改"
    elif use_llm:
        note = "未填写密钥，已按规则识别类型和年份，可手动修改"
    return tags, note


# ---------------- 入库 ----------------
def add_document(text, title, source_file, tags, is_good=False, is_final=False):
    """返回 (doc_id, 是否新建)。重复（内容相同）时返回已有 id 和 False。"""
    h = text_hash(text)
    exist = db.one("SELECT id, title FROM documents WHERE file_hash=?", (h,))
    if exist:
        return exist["id"], False
    chunks = splitter.split_document(text, title)
    now = datetime.datetime.now().isoformat(timespec="seconds")
    with db.connect() as c:
        cur = c.execute(
            "INSERT INTO documents (title, doc_type, year, occasion, topic, summary, is_final, is_good,"
            " source_file, file_hash, full_text, added_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (title, tags.get("doc_type") or "其他", tags.get("year"), tags.get("occasion", ""),
             tags.get("topic", ""), tags.get("summary", ""), int(bool(is_final)), int(bool(is_good)),
             source_file, h, text, now))
        doc_id = cur.lastrowid
        for ch in chunks:
            c.execute("INSERT INTO chunks (doc_id, level, heading, section_path, text, tokens)"
                      " VALUES (?,?,?,?,?,?)",
                      (doc_id, ch["level"], ch["heading"], ch["section_path"], ch["text"],
                       " ".join(tokenize(ch["section_path"] + " " + ch["text"]))))
    _notify("add", doc_id)
    return doc_id, True


def import_file(filename, data, doc_type="自动识别", is_good=False, is_final=False, cfg=None):
    """导入一个文件，返回给前端的结果 dict。"""
    cfg = cfg or config.load()
    base = os.path.basename(filename or "未命名")
    try:
        text = extract_text(base, data)
    except ImportProblem as e:
        return {"file": base, "status": "error", "message": str(e)}
    lines = splitter.normalize_lines(text)
    if sum(len(x) for x in lines) < 30:
        return {"file": base, "status": "error", "message": "文件里几乎没有文字，未导入"}
    text = "\n".join(lines)
    exist = db.one("SELECT id, title FROM documents WHERE file_hash=?", (text_hash(text),))
    if exist:
        return {"file": base, "status": "duplicate", "doc_id": exist["id"],
                "message": f"与库里已有的《{exist['title']}》内容相同，未重复导入"}
    title = splitter.guess_title(lines, os.path.splitext(base)[0])
    tags, note = make_tags(title, base, text, cfg)
    if doc_type and doc_type != "自动识别":
        tags["doc_type"] = doc_type
    doc_id, created = add_document(text, title, base, tags, is_good, is_final)
    n = db.one("SELECT COUNT(*) AS n FROM chunks WHERE doc_id=?", (doc_id,))["n"]
    msg = f"已导入：《{title}》（{tags.get('doc_type')}，{tags.get('year') or '年份未知'}，切成 {n} 段）"
    return {"file": base, "status": "ok", "doc_id": doc_id, "message": msg + ("；" + note if note else "")}


# ---------------- 查改删 ----------------
LIST_FIELDS = "id, title, doc_type, year, occasion, topic, summary, is_final, is_good, source_file, added_at"


def list_documents(doc_type="", year="", flag="", q=""):
    sql = f"SELECT {LIST_FIELDS}, length(full_text) AS chars FROM documents WHERE 1=1"
    params = []
    if doc_type:
        sql += " AND doc_type=?"
        params.append(doc_type)
    if year:
        sql += " AND year=?"
        params.append(int(year))
    if flag == "good":
        sql += " AND is_good=1"
    elif flag == "final":
        sql += " AND is_final=1"
    if q:
        sql += " AND (title LIKE ? OR full_text LIKE ? OR topic LIKE ? OR occasion LIKE ?)"
        params += ["%" + q + "%"] * 4
    sql += " ORDER BY year DESC, id DESC"
    return db.rows(sql, params)


def get_document(doc_id):
    d = db.one("SELECT * FROM documents WHERE id=?", (doc_id,))
    if d:
        d["chunks"] = db.rows("SELECT id, level, heading, section_path, length(text) AS chars"
                              " FROM chunks WHERE doc_id=? ORDER BY id", (doc_id,))
    return d


EDITABLE = ("title", "doc_type", "year", "occasion", "topic", "summary", "is_final", "is_good")


def update_document(doc_id, data):
    sets, params = [], []
    for k in EDITABLE:
        if k in data:
            v = data[k]
            if k == "year":
                v = int(v) if str(v).strip() else None
            elif k in ("is_final", "is_good"):
                v = int(bool(v))
            else:
                v = str(v or "").strip()
            sets.append(f"{k}=?")
            params.append(v)
    if not sets:
        return
    params.append(doc_id)
    db.execute(f"UPDATE documents SET {', '.join(sets)} WHERE id=?", params)
    _notify("update", doc_id)


def delete_document(doc_id):
    db.execute("DELETE FROM documents WHERE id=?", (doc_id,))
    _notify("remove", doc_id)
