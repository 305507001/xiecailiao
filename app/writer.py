"""写作流程：提纲 → 分段写。提示词都在这里。"""
import re

from . import db, splitter
from .docx_export import clean_line
from .llm import LLMClient
from .search import retriever
from .tokenizer import tokenize

# 省 token：素材不长时整份放在每次请求的固定开头（DeepSeek 会按缓存价计费）；
# 素材很长时，每一步只挑和这一步相关的段落。
MATERIALS_FULL = 5000
MATERIALS_PICK = 2500
SIMILAR_CHARS = 600

HARD_RULES = """【必须遵守的硬规则】
1. 素材里没有的数据、人名、单位名、时间、文件名称，一律不得编造，用“【待补充：xxx】”占位，例如“【待补充：全年完成投资额】”。
2. 不得虚构上级讲话原文或文件原文；需要引用时写成“【待核实引用：xxx】”。
3. 不使用 Markdown 符号（不用 #、**、- 列表），直接输出公文正文；层级标题只用“一、”“（一）”两级。
   “（一）”下面的要点用“一是……；二是……；三是……”接在同一段里写，不另起一段，不用“1.”“（1）”。
4. 风格参照范文，但不得整段照抄范文。
5. 语言规范、庄重、简洁，符合党政机关公文习惯。"""


def system_prompt(doc_type):
    parts = [f"你是机关单位的资深文字材料撰稿人，擅长写{doc_type or '各类公文材料'}。你写的是初稿，交给人工审定。",
             HARD_RULES]
    card = db.one("SELECT content FROM style_cards WHERE doc_type=?", (doc_type,)) if doc_type else None
    if card and (card.get("content") or "").strip():
        parts.append("【本单位“" + doc_type + "”风格卡（写作时遵照）】\n" + card["content"].strip())
    return "\n\n".join(parts)


def form_text(form, materials=None):
    """materials=None 用完整素材；传字符串则用它代替（传 "" 表示不带素材）。"""
    m = form.get("materials") if materials is None else materials
    rows = [("材料类型", form.get("doc_type")), ("标题或主题", form.get("title")),
            ("场合与对象", form.get("occasion")), ("讲话人", form.get("speaker")),
            ("目标字数", form.get("word_count")), ("要点与素材", m),
            ("上级精神或会议要求", form.get("requirements"))]
    return "\n".join(f"{k}：{v}" for k, v in rows if str(v or "").strip())


def _material_pieces(text):
    pieces = []
    for para in splitter.normalize_lines(text):
        if len(para) <= 400:
            pieces.append(para)
            continue
        buf = ""
        for sent in re.split(r"(?<=[。！？；])", para):
            if buf and len(buf) + len(sent) > 300:
                pieces.append(buf)
                buf = ""
            buf += sent
        if buf:
            pieces.append(buf)
    return pieces


def pick_materials(text, query, budget):
    """从长素材里挑和 query 最相关的段落，总长不超过 budget，按原顺序拼回。"""
    pieces = _material_pieces(text)
    q = set(tokenize(query))
    scored = []
    for i, p in enumerate(pieces):
        hit = len(q & set(tokenize(p)))
        scored.append((hit / (1 + len(p) / 300) ** 0.5, i, p))
    chosen, total = [], 0
    for sc, i, p in sorted(scored, key=lambda x: (-x[0], x[1])):
        if total + len(p) > budget:
            continue
        chosen.append((i, p))
        total += len(p)
    return "\n".join(p for i, p in sorted(chosen))


def materials_for(form, query, budget=MATERIALS_PICK):
    """返回 (放在固定开头的素材, 本步另给的相关素材)。"""
    m = (form.get("materials") or "").strip()
    if len(m) <= MATERIALS_FULL:
        return m, ""
    return f"（素材共 {len(m)} 字，较长，每一步只给出相关的部分）", pick_materials(m, query, budget)


def stable_prefix(form, query, budget, with_refs=None):
    """一次写作中各步请求都相同的开头：写作要求与素材（+ 参照范文）。返回 (开头文字, 本步相关素材)。"""
    fixed, picked = materials_for(form, query, budget)
    text = f"【写作要求与素材】\n{form_text(form, fixed)}\n\n"
    if with_refs is not None:
        text += f"【参照范文（只学结构和写法，不照抄）】\n{with_refs or '（无）'}\n\n"
    return text, picked


def reference_block(doc_ids, n=3):
    """勾选范文中前 n 篇：标题结构 + 开头结尾各约 300 字。"""
    out = []
    for i, doc_id in enumerate(list(doc_ids)[:n], 1):
        d = db.one("SELECT title, year, full_text FROM documents WHERE id=?", (int(doc_id),))
        if not d:
            continue
        heads = "\n".join(("　" * (lvl - 1)) + h for lvl, h in splitter.outline(d["full_text"]) if lvl <= 2)
        head, tail = splitter.opening_ending(d["full_text"])
        out.append(f"〔范文{i}〕《{d['title']}》（{d['year'] or '年份未知'}）\n标题结构：\n{heads or '（无层级标题）'}\n"
                   f"开头：{head}\n" + (f"结尾：{tail}\n" if tail else ""))
    return "\n".join(out)


def outline_messages(form, doc_ids):
    wc = form.get("word_count") or 3000
    prefix, picked = stable_prefix(form, " ".join(str(form.get(k) or "") for k in ("title", "occasion", "requirements")),
                                   5000, with_refs=reference_block(doc_ids))
    user = (
        prefix
        + (f"【素材中与主题相关的部分】\n{picked}\n\n" if picked else "")
        + "任务：生成提纲。\n请根据上面的写作要求和参照范文，为这篇材料拟一份详细提纲。\n\n"
        "【提纲格式】严格按下面格式输出纯文本，不要其他说明：\n"
        "标题：……\n"
        "开头要点：……（约N字）\n"
        "一、一级标题（约N字）\n"
        "（一）二级标题：这一部分写什么\n"
        "（二）二级标题：这一部分写什么\n"
        "二、一级标题（约N字）\n"
        "……\n"
        "结尾要点：……（约N字）\n"
        f"各部分字数加起来约 {wc} 字。素材里没有的具体数据，在提纲里注明“需补充”。"
    )
    return [{"role": "system", "content": system_prompt(form.get("doc_type"))},
            {"role": "user", "content": user}]


WORDS_RX = re.compile(r"[（(]\s*约?\s*(\d+)\s*字\s*[）)]")


def parse_outline(text, total_words=3000):
    """把提纲拆成写作部分：开头、各一级部分、结尾。"""
    title, parts = "", []
    opening = {"name": "开头", "heading": "", "brief": [], "words": None}
    ending = {"name": "结尾", "heading": "", "brief": [], "words": None}
    cur = None
    for raw in (text or "").splitlines():
        line = clean_line(raw)
        if not line:
            continue
        if line.startswith("标题") and line[2:3] in ("：", ":"):
            title = line[3:].strip()
            continue
        if line.startswith("开头"):
            cur = opening
        elif line.startswith("结尾"):
            cur = ending
        elif splitter.heading_level(line) == 1:
            m = WORDS_RX.search(line)
            heading = WORDS_RX.sub("", line).strip()
            cur = {"name": heading, "heading": heading, "brief": [], "words": int(m.group(1)) if m else None}
            parts.append(cur)
            continue
        if cur is None:
            cur = opening
        m = WORDS_RX.search(line)
        if m and cur["words"] is None and cur in (opening, ending):
            cur["words"] = int(m.group(1))
        cur["brief"].append(line)
    result = [opening] + parts + [ending]
    # 没写字数的按剩余平均分
    try:
        total = int(total_words)
    except (TypeError, ValueError):
        total = 3000
    known = sum(p["words"] or 0 for p in result)
    unknown = [p for p in result if not p["words"]]
    if unknown:
        rest = max(total - known, 150 * len(unknown))
        for p in unknown:
            share = rest // len(unknown)
            p["words"] = max(120, min(share, 300) if p["name"] in ("开头", "结尾") else share)
    return {"title": title, "parts": result}


def written_points(texts, limit=40):
    """前面已写过的要点：各级标题 + 每段第一句。"""
    pts = []
    for t in texts:
        for line in splitter.normalize_lines(t):
            lvl = splitter.heading_level(line)
            if lvl:
                pts.append(splitter.split_heading(line)[0])
            else:
                first = re.split(r"(?<=[。！？])", line)[0]
                pts.append(first[:50])
    return pts[-limit:]


def section_messages(form, outline_text, part_index, written, doc_ids, recent_years=0,
                     instruction="", current_text=""):
    parsed = parse_outline(outline_text, form.get("word_count") or 3000)
    parts = parsed["parts"]
    part = parts[part_index]
    query = " ".join([part["name"]] + part["brief"] + [form.get("title", "")])
    if part["name"] in ("开头", "结尾"):
        query += " " + part["name"]
    sims = retriever.search_chunks(query, form.get("doc_type", ""), top_k=3, recent_years=recent_years,
                                   prefer_doc_ids=[int(x) for x in doc_ids])
    sim_text = "\n\n".join(f"〔相似段落{i}〕出自《{s['title']}》（{s['year'] or '年份未知'}）{s['section_path']}：\n{s['text'][:SIMILAR_CHARS]}"
                           for i, s in enumerate(sims, 1)) or "（无）"
    prev = [w for w in written[:part_index] if (w or "").strip()]
    last_par = splitter.normalize_lines(prev[-1])[-1] if prev else ""
    points = written_points(prev)
    if part["name"] == "开头":
        how = "只写开头部分，不写任何层级标题。" + ("讲话稿以“同志们：”单独一行开头。" if form.get("doc_type") == "讲话稿" else "")
    elif part["name"] == "结尾":
        how = "只写结尾部分，不写层级标题，与前文自然衔接。"
    else:
        how = f"第一行原样写出一级标题“{part['heading']}”，下面按提纲写二级、三级标题和正文。只写这一部分。"
    prefix, picked = stable_prefix(form, query, MATERIALS_PICK)
    user = (
        # 以下两块在一次写作的各部分请求中完全相同，放在最前面以命中缓存
        prefix
        + f"【完整提纲（保证前后连贯）】\n{outline_text.strip()}\n\n"
        + f"任务：写作。\n本部分：{part['name']}\n\n"
        f"【本部分提纲要点】\n" + ("\n".join(part["brief"]) or "（见完整提纲）") + "\n\n"
        + (f"【与本部分相关的素材】\n{picked}\n\n" if picked else "")
        + f"【范文中的相似段落（参考写法，不得照抄）】\n{sim_text}\n\n"
        + (f"【上一部分最后一段】\n{last_par}\n\n" if last_par else "")
        + (f"【前面已写过的要点（不要重复）】\n" + "\n".join("· " + p for p in points) + "\n\n" if points else "")
        + (f"【本部分现有文字】\n{current_text.strip()}\n\n【修改意见】\n{instruction.strip()}\n\n"
           "请按修改意见重写本部分（现有文字中合理的内容可以保留）。" if instruction.strip() else "")
        + f"【要求】{how}本部分约 {part['words']} 字。直接输出正文，不要解释。"
    )
    return [{"role": "system", "content": system_prompt(form.get("doc_type"))},
            {"role": "user", "content": user}], part, sims


def clean_output(text):
    lines = [clean_line(x) for x in (text or "").replace("\r", "").split("\n")]
    return "\n".join(x for x in lines if x)


def stream_outline(cfg, form, doc_ids):
    client = LLMClient(cfg)
    yield {"stage": "正在生成提纲……"}
    buf = []
    for piece in client.stream(outline_messages(form, doc_ids), model=cfg.get("model_write"), max_tokens=2048,
                               task="出提纲"):
        buf.append(piece)
        yield {"t": piece}
    text = clean_output("".join(buf))
    yield {"done": True, "text": text, "parsed": parse_outline(text, form.get("word_count") or 3000)}


def stream_section(cfg, form, outline_text, part_index, written, doc_ids, instruction="", current_text=""):
    client = LLMClient(cfg)
    messages, part, sims = section_messages(form, outline_text, part_index, written, doc_ids,
                                            cfg.get("recent_years", 0), instruction, current_text)
    yield {"stage": f"正在写“{part['name']}”……", "refs": [
        {"title": s["title"], "year": s["year"], "section_path": s["section_path"]} for s in sims]}
    buf = []
    max_tokens = min(8000, max(4096, int(part["words"] * 2)))
    for piece in client.stream(messages, model=cfg.get("model_write"), max_tokens=max_tokens,
                               task="重写正文" if instruction else "写正文"):
        buf.append(piece)
        yield {"t": piece}
    yield {"done": True, "text": clean_output("".join(buf))}
