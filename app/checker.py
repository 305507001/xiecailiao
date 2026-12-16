"""全文核对：过时提法（标红）、数字日期（标黄）、占位符汇总、模型列出需人工核实的表述。

返回的每一项都带 start/end（在全文中的字符位置），前端据此高亮和定位。
"""
import re
import urllib.parse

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


PUBLIC_KINDS = ("讲话", "文件", "政策", "口号", "提法", "精神", "法规", "法律", "条例", "论述", "指示")


def llm_verify(text, cfg):
    client = LLMClient(cfg, timeout=90)
    prompt = (
        "任务：列出需核实的表述。下面是一篇机关材料初稿。请找出其中需要人工核实的表述：引用的政策文件、"
        "领导讲话、会议精神、口号、政治提法、本单位的会议和批示等。数字、日期程序已另外标出，不要再列。"
        "每条注明 scope：public 表示公开可查的内容（中央和上级领导的讲话原话、中央文件、法规政策、公开口号和提法），"
        "internal 表示只有本单位才知道的情况（本单位的会议名称、领导姓名职务、内部批示、内部数据）。输出 JSON 对象："
        '{"items":[{"text":"原文中的片段（必须与原文完全一致，不超过30字）","kind":"类别","scope":"public或internal",'
        '"reason":"为什么要核实"}]}。最多 20 条。只输出 JSON。\n\n' + text[:12000]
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
        kind = str(it.get("kind") or "需核实")
        scope = it.get("scope")
        if scope not in ("public", "internal"):
            scope = "public" if any(k in kind for k in PUBLIC_KINDS) else "internal"
        out.append({"type": "verify", "level": "blue", "scope": scope, "start": i if i >= 0 else None,
                    "end": i + len(frag) if i >= 0 else None, "text": frag,
                    "message": ("公开引用·" if scope == "public" else "单位内部情况·需你确认·")
                               + f"{kind}：{it.get('reason') or '请人工核实'}"})
    return out


def mark_verified(items):
    """提法库里标为“规范”的条目当作已核实白名单：命中的“需核实”改为绿色“已核实”。"""
    ok = [t for t in db.rows("SELECT term, note FROM terms WHERE status='规范'") if len(t["term"]) >= 4]
    for it in items:
        if it["type"] != "verify":
            continue
        for t in ok:
            if t["term"] in it["text"] or it["text"] in t["term"]:
                it.update(type="verified", level="green",
                          message="已核实（提法库）" + (f"：{t['note']}" if t["note"] else ""))
                break


# ---------------- 一键去搜索（在用户的浏览器里打开） ----------------
OFFICIAL_SITES = ("people.com.cn", "xinhuanet.com", "news.cn", "qstheory.cn", "12371.cn", "gov.cn")


def search_query_text(text, limit=30):
    """原话太长时截取前面一段（百度对搜索词有长度限制），尽量截在标点处。"""
    t = re.sub(r"[“”\"'‘’]", "", text or "").strip()
    if len(t) <= limit:
        return t
    cut = t[:limit]
    m = list(re.finditer(r"[，。；、！？,;]", cut))
    return cut[:m[-1].start()] if m and m[-1].start() >= 10 else cut


def search_url(text, engine="baidu"):
    q = search_query_text(text)
    if engine == "bing":
        sites = " OR ".join("site:" + s for s in OFFICIAL_SITES)
        return "https://cn.bing.com/search?q=" + urllib.parse.quote(f'"{q}" ({sites})')
    return "https://www.baidu.com/s?wd=" + urllib.parse.quote(f'"{q}"')


def check(text, cfg, use_llm=True):
    items = find_terms(text) + find_placeholders(text) + find_numbers(text)
    llm_note = ""
    if use_llm:
        try:
            items += llm_verify(text, cfg)
        except LLMError as e:
            llm_note = "模型核实没有完成（" + e.message + "），以下只列出本地检查结果"
    mark_verified(items)
    order = {"red": 0, "orange": 1, "blue": 2, "yellow": 3, "green": 4}
    items.sort(key=lambda x: (order[x["level"]], x["start"] if x["start"] is not None else 10 ** 9))
    summary = {
        "outdated": sum(1 for x in items if x["type"] == "outdated"),
        "placeholder": sum(1 for x in items if x["type"] == "placeholder"),
        "number": sum(1 for x in items if x["type"] == "number"),
        "verify": sum(1 for x in items if x["type"] == "verify"),
        "verified": sum(1 for x in items if x["type"] == "verified"),
    }
    return {"items": items, "summary": summary, "note": llm_note}
