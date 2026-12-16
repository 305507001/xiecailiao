"""全文核对：过时提法（标红）、数字日期（标黄）、占位符汇总、模型列出需人工核实的表述。

返回的每一项都带 start/end（在全文中的字符位置），前端据此高亮和定位。
"""
import re

from . import db
from .llm import LLMClient, LLMError

NUMBER_RX = re.compile(
    r"(?:\d{4}\s*年(?:\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?)?"      # 日期
    r"|\d{1,2}\s*月\s*\d{1,2}\s*日"
    r"|\d+(?:[.,，]\d+)*(?:\.\d+)?\s*(?:%|％|个百分点|万亿|亿元|万元|元|亿|万|千|百|余|多)?"
    r"|[零〇一二两三四五六七八九十百千万亿]+(?:点[零一二三四五六七八九]+)?(?:%|个百分点|万元|亿元))")
PLACEHOLDER_RX = re.compile(r"【(待补充|待核实引用)[：:]?([^】]*)】")


def find_terms(text):
    items = []
    for t in db.rows("SELECT term, status, replacement, note FROM terms WHERE status='过时' AND term<>''"):
        start = 0
        while True:
            i = text.find(t["term"], start)
            if i < 0:
                break
            items.append({"type": "outdated", "level": "red", "start": i, "end": i + len(t["term"]),
                          "text": t["term"],
                          "message": "过时提法" + (f"，建议改为“{t['replacement']}”" if t["replacement"] else "")
                                     + (f"（{t['note']}）" if t["note"] else ""),
                          "replacement": t["replacement"] or ""})
            start = i + len(t["term"])
    return items


def find_numbers(text):
    items = []
    for m in NUMBER_RX.finditer(text):
        s, e = m.span()
        val = m.group().strip()
        if not val:
            continue
        # 跳过层级序号：行首“1.”“（1）”
        ls = text.rfind("\n", 0, s) + 1
        if val.isdigit() and text[ls:s] in ("", "（", "(") and text[e:e + 1] in (".", "．", "、", "）", ")"):
            continue
        # 跳过纯中文小数字（“一是”“两手”），只保留带单位的
        if not re.search(r"\d", val) and not re.search(r"%|百分点|元", val):
            continue
        items.append({"type": "number", "level": "yellow", "start": s, "end": e, "text": val,
                      "message": "数字/日期，请核实"})
    return items


def find_placeholders(text):
    return [{"type": "placeholder", "level": "orange", "start": m.start(), "end": m.end(), "text": m.group(),
             "message": ("待补充：" if m.group(1) == "待补充" else "待核实引用：") + (m.group(2) or "").strip()}
            for m in PLACEHOLDER_RX.finditer(text)]


def llm_verify(text, cfg):
    client = LLMClient(cfg, timeout=90)
    prompt = (
        "任务：列出需核实的表述。下面是一篇机关材料初稿。请找出其中需要人工核实的表述：引用的政策文件、"
        "领导讲话、会议精神、口号、统计数据、政治提法等。输出 JSON 对象："
        '{"items":[{"text":"原文中的片段（必须与原文完全一致，不超过30字）","kind":"类别","reason":"为什么要核实"}]}。'
        "最多 20 条。只输出 JSON。\n\n" + text[:12000]
    )
    obj = client.chat_json([{"role": "user", "content": prompt}], model=cfg.get("model_fast"), max_tokens=2048, task="核对")
    out = []
    used = set()
    for it in obj.get("items") or []:
        if not isinstance(it, dict):
            continue
        frag = str(it.get("text") or "").strip().strip("“”\"")
        if not frag:
            continue
        i = text.find(frag)
        while i >= 0 and i in used:
            i = text.find(frag, i + 1)
        if i >= 0:
            used.add(i)
        out.append({"type": "verify", "level": "blue", "start": i if i >= 0 else None,
                    "end": i + len(frag) if i >= 0 else None, "text": frag,
                    "message": f"{it.get('kind') or '需核实'}：{it.get('reason') or '请人工核实'}"})
    return out


def check(text, cfg, use_llm=True):
    items = find_terms(text) + find_placeholders(text) + find_numbers(text)
    llm_note = ""
    if use_llm:
        try:
            items += llm_verify(text, cfg)
        except LLMError as e:
            llm_note = "模型核实没有完成（" + e.message + "），以下只列出本地检查结果"
    order = {"red": 0, "orange": 1, "blue": 2, "yellow": 3}
    items.sort(key=lambda x: (order[x["level"]], x["start"] if x["start"] is not None else 10 ** 9))
    summary = {
        "outdated": sum(1 for x in items if x["type"] == "outdated"),
        "placeholder": sum(1 for x in items if x["type"] == "placeholder"),
        "number": sum(1 for x in items if x["type"] == "number"),
        "verify": sum(1 for x in items if x["type"] == "verify"),
    }
    return {"items": items, "summary": summary, "note": llm_note}
