"""风格卡：每种材料类型一张，从该类型稿子里总结写作风格。"""
import datetime

from . import db, splitter
from .llm import LLMClient
from .writer import clean_output

MAX_SAMPLES = 15
MIN_SAMPLES = 5
MAX_TOTAL_CHARS = 14000
SECTIONS = ["整体结构习惯（几大部分、常见框架）", "开头套路", "结尾套路", "小标题风格（对仗、字数、句式）",
            "常用表述和本单位特有说法", "句式与语气特点", "常见篇幅"]


def pick_samples(doc_type):
    """好稿、定稿、近年的优先，最多 15 篇。"""
    return db.rows(
        "SELECT id, title, year, full_text, is_good, is_final FROM documents WHERE doc_type=?"
        " ORDER BY (is_good OR is_final) DESC, COALESCE(year, 0) DESC, id DESC LIMIT ?",
        (doc_type, MAX_SAMPLES))


def sample_digest(doc, per_doc_chars):
    heads = [("　" * (lvl - 1)) + h for lvl, h in splitter.outline(doc["full_text"]) if lvl <= 3][:30]
    head, tail = splitter.opening_ending(doc["full_text"], 300)
    text = (f"《{doc['title']}》（{doc['year'] or '年份未知'}，全文约{len(doc['full_text'])}字）\n"
            f"标题结构：\n" + ("\n".join(heads) or "（无层级标题）") + f"\n开头：{head}\n" + (f"结尾：{tail}\n" if tail else ""))
    return text[:per_doc_chars]


def messages(doc_type, docs):
    per = max(600, MAX_TOTAL_CHARS // max(1, len(docs)))
    body = "\n\n".join(f"〔样稿{i}〕" + sample_digest(d, per) for i, d in enumerate(docs, 1))
    user = (f"任务：风格卡。下面是本单位{len(docs)}篇“{doc_type}”的标题结构和开头结尾。"
            "请总结本单位这类材料的写作风格，形成一张“风格卡”，供以后写同类材料时遵照。\n"
            "严格按以下栏目输出纯文本（不用 Markdown 符号），每栏 2～5 条，具体、可操作，多举本单位原话为例：\n"
            + "\n".join(f"{'一二三四五六七'[i]}、{s}" for i, s in enumerate(SECTIONS))
            + "\n\n" + body)
    return [{"role": "system", "content": "你是机关文字材料专家，善于总结写作风格。"},
            {"role": "user", "content": user}]


def list_cards(doc_types):
    cards = {r["doc_type"]: r for r in db.rows("SELECT doc_type, content, updated_at FROM style_cards")}
    counts = {r["doc_type"]: r["n"] for r in db.rows("SELECT doc_type, COUNT(*) AS n FROM documents GROUP BY doc_type")}
    out = []
    for t in doc_types:
        c = cards.get(t) or {}
        out.append({"doc_type": t, "content": c.get("content") or "", "updated_at": c.get("updated_at") or "",
                    "samples": counts.get(t, 0)})
    return out


def save(doc_type, content):
    now = datetime.datetime.now().isoformat(timespec="seconds")
    db.execute("INSERT INTO style_cards (doc_type, content, updated_at) VALUES (?,?,?)"
               " ON CONFLICT(doc_type) DO UPDATE SET content=excluded.content, updated_at=excluded.updated_at",
               (doc_type, content, now))
    return now


def stream_generate(cfg, doc_type):
    docs = pick_samples(doc_type)
    if not docs:
        yield {"error": f"范文库里还没有“{doc_type}”，请先导入几篇再生成"}
        return
    warn = f"样本太少（只有 {len(docs)} 篇），风格卡仅供参考" if len(docs) < MIN_SAMPLES else ""
    yield {"stage": f"正在根据 {len(docs)} 篇稿子总结风格……", "warning": warn}
    buf = []
    client = LLMClient(cfg)
    for piece in client.stream(messages(doc_type, docs), model=cfg.get("model_write"), max_tokens=3000, task="风格卡"):
        buf.append(piece)
        yield {"t": piece}
    text = clean_output("".join(buf))
    updated = save(doc_type, text)
    yield {"done": True, "text": text, "updated_at": updated, "warning": warn}
