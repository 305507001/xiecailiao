"""对话式写作：理解一句话需求、判断用户每句话想做什么、改提纲、自由问答。

模型调用失败时都有规则兜底，保证流程能走下去。
"""
import re

from . import config
from .llm import LLMClient, LLMError
from .writer import clean_output, form_text, materials_for, pick_materials, reference_block, stable_prefix, system_prompt

DEFAULT_WORDS = {"讲话稿": 3000, "工作总结": 4000, "工作汇报": 3000, "通报": 1500, "心得体会": 1500,
                 "工作方案": 3000, "调研报告": 5000, "其他": 2500}
TYPE_HINTS = [("讲话", "讲话稿"), ("致辞", "讲话稿"), ("发言", "讲话稿"), ("动员", "讲话稿"),
              ("心得", "心得体会"), ("体会", "心得体会"), ("感悟", "心得体会"), ("通报", "通报"),
              ("方案", "工作方案"), ("调研", "调研报告"), ("汇报", "工作汇报"), ("述职", "工作汇报"),
              ("总结", "工作总结")]
ACTIONS = ("revise_outline", "rewrite_part", "rewrite_all", "add_material", "chat")


# ---------------- 理解需求 ----------------
def rule_intent(message, doc_types):
    msg = (message or "").strip()
    doc_type = "其他"
    for kw, t in TYPE_HINTS:
        if kw in msg and t in doc_types:
            doc_type = t
            break
    m = re.search(r"(\d{3,5})\s*字", msg)
    words = int(m.group(1)) if m else DEFAULT_WORDS.get(doc_type, 2500)
    title = re.sub(r"^(请|麻烦)?(帮我|给我|我要|我想|需要)?(写|起草|拟|弄)(一篇|一份|个|一个)?", "", msg)
    title = re.split(r"[，,。；;]", title)[0].strip()[:40] or msg[:40]
    occasion = ""
    om = re.search(r"在(.{2,30}?)上的", msg)
    if om:
        occasion = om.group(1)
    return {"doc_type": doc_type, "title": title, "occasion": occasion, "speaker": "", "date": "",
            "word_count": words, "requirements": ""}


def parse_intent(message, cfg):
    """一句话 → 写作要求。返回 (form, note)。"""
    doc_types = cfg.get("doc_types") or config.DEFAULT_DOC_TYPES
    form = rule_intent(message, doc_types)
    prompt = (
        "任务：理解需求。机关工作人员用一句话说了要写的材料。请提取写作要求，输出 JSON 对象，字段：\n"
        f'doc_type（只能从这些里选一个：{"、".join(doc_types)}），'
        "title（拟一个规范的材料标题，如“在全局警示教育大会上的讲话”），"
        "occasion（使用场合与对象，没说就根据材料推断一个常见场合，推断不了填空字符串），"
        "speaker（讲话人，没说填空字符串），word_count（目标字数，整数；没说就按这类材料的常见篇幅），"
        "requirements（用户提到的其他要求，如侧重点、语气，没有填空字符串）。只输出 JSON。\n\n"
        f"用户的话：{message}"
    )
    try:
        obj = LLMClient(cfg, timeout=60).chat_json([{"role": "user", "content": prompt}],
                                                   model=cfg.get("model_fast"), max_tokens=800, task="理解需求")
    except LLMError as e:
        return form, "没能调用模型理解需求（" + e.message + "），已按关键词识别，可点上方标签修改"
    dt = str(obj.get("doc_type") or "").strip()
    if dt in doc_types:
        form["doc_type"] = dt
    for k in ("title", "occasion", "speaker", "requirements"):
        v = str(obj.get(k) or "").strip()
        if v:
            form[k] = v
    try:
        wc = int(obj.get("word_count"))
        if 300 <= wc <= 20000:
            form["word_count"] = wc
    except (TypeError, ValueError):
        pass
    return form, ""


# ---------------- 判断每句话的意图 ----------------
PART_WORDS = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]


def rule_route(message, stage, part_names):
    msg = message or ""
    if stage != "written":
        if re.search(r"补充|素材|数据|案例|情况是|我们单位|我局|本单位", msg) and len(msg) > 30:
            return {"action": "add_material", "part_index": None, "instruction": msg}
        if re.search(r"[？?]$|怎么|为什么|什么是|多少字合适", msg) and not re.search(r"提纲|部分|改|加|删", msg):
            return {"action": "chat", "part_index": None, "instruction": msg}
        return {"action": "revise_outline", "part_index": None, "instruction": msg}
    if re.search(r"提纲|结构|加一部分|增加一部分|删掉.*部分|调整顺序", msg):
        return {"action": "revise_outline", "part_index": None, "instruction": msg}
    if "开头" in msg:
        return {"action": "rewrite_part", "part_index": 0, "instruction": msg}
    if "结尾" in msg:
        return {"action": "rewrite_part", "part_index": len(part_names) - 1, "instruction": msg}
    m = re.search(r"第([一二三四五六七八九十])(部分|段|大部分)|([一二三四五六七八九十])、", msg)
    if m:
        n = PART_WORDS.index(m.group(1) or m.group(3)) + 1
        if n < len(part_names) - 1:
            return {"action": "rewrite_part", "part_index": n, "instruction": msg}
    for i, name in enumerate(part_names):
        core = re.sub(r"^[一二三四五六七八九十]+、", "", name)[:6]
        if core and core in msg:
            return {"action": "rewrite_part", "part_index": i, "instruction": msg}
    if re.search(r"补充|素材|数据|案例", msg) and len(msg) > 30:
        return {"action": "add_material", "part_index": None, "instruction": msg}
    if re.search(r"[？?]$", msg):
        return {"action": "chat", "part_index": None, "instruction": msg}
    return {"action": "rewrite_all", "part_index": None, "instruction": msg}


def route(message, stage, part_names, cfg):
    """stage: outline（只有提纲）/ written（已写出正文）。"""
    fallback = rule_route(message, stage, part_names)
    parts = "\n".join(f"{i}：{n}" for i, n in enumerate(part_names)) or "（还没有）"
    prompt = (
        "任务：判断意图。你在帮机关工作人员写材料，" + ("目前只有提纲，还没写正文。" if stage != "written" else "正文已经写出来了。")
        + "\n材料的各部分（编号：名称）：\n" + parts + "\n\n"
        "根据用户的话判断要做什么，输出 JSON 对象："
        '{"action":"…","part_index":整数或null,"instruction":"转述给写作者的修改要求，简洁明确"}。action 只能是：\n'
        "revise_outline（修改提纲/结构，如增删部分、调整重点）；"
        "rewrite_part（只改正文的某一部分，part_index 填编号）；"
        "rewrite_all（按要求重写全文，如整体压缩字数、改语气）；"
        "add_material（用户在补充本单位的数据、案例、做法等素材）；"
        "chat（用户在提问或闲聊，不需要改稿）。"
        + ("还没写正文时不要选 rewrite_part 和 rewrite_all。" if stage != "written" else "")
        + "只输出 JSON。\n\n用户的话：" + message
    )
    try:
        obj = LLMClient(cfg, timeout=40).chat_json([{"role": "user", "content": prompt}],
                                                   model=cfg.get("model_fast"), max_tokens=400, task="判断意图")
    except LLMError:
        return fallback
    action = obj.get("action")
    if action not in ACTIONS:
        return fallback
    if stage != "written" and action in ("rewrite_part", "rewrite_all"):
        action = "revise_outline"
    idx = obj.get("part_index")
    try:
        idx = int(idx) if idx is not None else None
    except (TypeError, ValueError):
        idx = None
    if action == "rewrite_part" and (idx is None or not 0 <= idx < len(part_names)):
        return fallback if fallback["action"] == "rewrite_part" else {**fallback, "action": "rewrite_all"}
    return {"action": action, "part_index": idx, "instruction": str(obj.get("instruction") or message).strip()}


# ---------------- 改提纲、自由问答 ----------------
def stream_revise_outline(cfg, form, outline, instruction, doc_ids):
    wc = form.get("word_count") or 3000
    # 与“生成提纲”相同的开头，可命中缓存
    prefix, picked = stable_prefix(form, " ".join([instruction, str(form.get("title") or "")]), 5000,
                                   with_refs=reference_block(doc_ids))
    user = (
        prefix
        + (f"【素材中与修改意见相关的部分】\n{picked}\n\n" if picked else "")
        + "任务：修改提纲。请按修改意见修改下面的提纲，输出修改后的完整提纲。\n\n"
        f"【当前提纲】\n{outline.strip()}\n\n【修改意见】\n{instruction.strip()}\n\n"
        "保持原来的格式：“标题：”“开头要点：……（约N字）”“一、……（约N字）”“（一）……：写什么”“结尾要点：……（约N字）”。"
        f"各部分字数加起来约 {wc} 字（修改意见另有要求的除外）。只输出提纲，不要其他说明。"
    )
    messages = [{"role": "system", "content": system_prompt(form.get("doc_type"))},
                {"role": "user", "content": user}]
    buf = []
    for piece in LLMClient(cfg).stream(messages, model=cfg.get("model_write"), max_tokens=2048, task="改提纲"):
        buf.append(piece)
        yield {"t": piece}
    yield {"done": True, "text": clean_output("".join(buf))}


def stream_reply(cfg, form, outline, message):
    user = (
        "任务：对话。你在帮机关工作人员写材料，下面是目前的写作要求和提纲。请简洁回答用户的问题（不超过 300 字），"
        "不要直接改写材料；如需改稿，提醒用户直接说修改意见。\n\n"
        f"【写作要求】\n{form_text(form, '')}\n\n【当前提纲】\n{(outline or '（还没有）').strip()}\n\n用户的话：{message}"
    )
    messages = [{"role": "system", "content": system_prompt(form.get("doc_type"))},
                {"role": "user", "content": user}]
    buf = []
    for piece in LLMClient(cfg).stream(messages, model=cfg.get("model_fast"), max_tokens=800, task="问答"):
        buf.append(piece)
        yield {"t": piece}
    yield {"done": True, "text": clean_output("".join(buf))}


# ---------------- 批注修改：只改选中的文字 ----------------
def _selection_materials(form, selected, part_text, budget=1200):
    m = (form.get("materials") or "").strip()
    return m if len(m) <= budget else pick_materials(m, selected + " " + part_text[:300], budget)


def stream_revise_selection(cfg, form, part_text, selected, instruction):
    user = (
        "任务：修改选段。下面是一篇材料中的一部分，用户选中了其中一段文字并提出了修改意见。"
        "请只改写选中的文字，使它与前后文自然衔接。\n\n"
        f"【写作要求】\n{form_text(form, _selection_materials(form, selected, part_text))}\n\n"
        f"【所在部分全文（供参考上下文）】\n{part_text.strip()}\n\n"
        f"【选中的文字】\n{selected.strip()}\n\n"
        f"【修改意见】\n{instruction.strip() or '润色，使表达更准确、规范'}\n\n"
        "只输出改写后的这段文字本身，用来直接替换选中的文字；不要输出前后其他内容，不要加引号或解释。"
        "选中的文字如果包含层级标题（如“一、”“（一）”），保留标题序号。"
    )
    messages = [{"role": "system", "content": system_prompt(form.get("doc_type"))},
                {"role": "user", "content": user}]
    buf = []
    max_tokens = min(4096, max(512, len(selected) * 3))
    for piece in LLMClient(cfg).stream(messages, model=cfg.get("model_write"), max_tokens=max_tokens, task="批注修改"):
        buf.append(piece)
        yield {"t": piece}
    text = "".join(buf).strip().strip("“”\"")
    # 选中的是单行时，不要让模型多出空行；多行时去掉 Markdown 符号
    text = clean_output(text) if "\n" in selected.strip() else re.sub(r"\s*\n\s*", "", text)
    yield {"done": True, "text": text}
