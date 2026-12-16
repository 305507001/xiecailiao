"""按公文层级标题切分。

一级 一、  二级 （一）  三级 1.  四级 （1）
第一个一级标题前 → “开头”；最后一部分里以“同志们”“最后”等起头的收尾 → “结尾”。
以一级标题为单位切块，单块超过约 1500 字再按二级标题切。
"""
import re

HEADING_PATTERNS = [
    (1, re.compile(r"^[一二三四五六七八九十]+、")),
    (2, re.compile(r"^[（(][一二三四五六七八九十]+[）)]")),
    (3, re.compile(r"^\d+[\.．、](?!\d)")),
    (4, re.compile(r"^[（(]\d+[）)]")),
]
ENDING_START = re.compile(r"^(同志们|最后|总之|总而言之|让我们|新的一年|站在新的起点)")
MAX_CHUNK = 1500


def heading_level(line):
    for lvl, rx in HEADING_PATTERNS:
        if rx.match(line):
            return lvl
    return 0


def split_heading(line):
    """“（一）加强组织领导。正文……” → ("（一）加强组织领导。", "正文……")。
    整行较短或没有句号时，整行都是标题。"""
    m = re.search(r"[。！？；：:]", line)
    if m and m.end() < len(line) and m.end() <= 60:
        return line[:m.end()], line[m.end():]
    return line, ""


def normalize_lines(text):
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("　", " ")
    lines = []
    for ln in text.split("\n"):
        ln = re.sub(r"[ \t\xa0]+", " ", ln).strip()
        if ln:
            lines.append(ln)
    return lines


def guess_title(lines, fallback=""):
    """第一行较短、不是层级标题、不像正文 → 当标题。"""
    if lines:
        first = lines[0]
        if len(first) <= 50 and heading_level(first) == 0 and not first.endswith(("。", "；", "：")):
            return first
    return fallback


def outline(text):
    """返回 [(级别, 标题部分)]，用于提纲和风格卡。"""
    out = []
    for ln in normalize_lines(text):
        lvl = heading_level(ln)
        if lvl:
            out.append((lvl, split_heading(ln)[0]))
    return out


def opening_ending(text, n=300):
    """开头约 n 字、结尾约 n 字（去掉标题行）。"""
    lines = normalize_lines(text)
    title = guess_title(lines)
    body = lines[1:] if title and lines and lines[0] == title else lines
    joined = "\n".join(body)
    head = joined[:n]
    tail = joined[-n:] if len(joined) > n * 2 else ""
    return head, tail


def split_document(text, title=None):
    """返回 chunks 列表：{level, heading, section_path, text}。"""
    lines = normalize_lines(text)
    if title is None:
        title = guess_title(lines)
    if title and lines and lines[0] == title:
        lines = lines[1:]

    # 按一级标题分组
    opening, sections, cur = [], [], None
    for ln in lines:
        if heading_level(ln) == 1:
            cur = {"heading": split_heading(ln)[0], "lines": [ln]}
            sections.append(cur)
        elif cur is None:
            opening.append(ln)
        else:
            cur["lines"].append(ln)

    chunks = []
    if opening:
        chunks.append({"level": 0, "heading": "开头", "section_path": "开头", "text": "\n".join(opening)})
    if not sections:
        # 没有层级标题：整篇按约 1500 字切
        if not opening:
            return chunks
        body = "\n".join(opening)
        if len(body) > MAX_CHUNK:
            chunks = [{"level": 0, "heading": f"第{i // MAX_CHUNK + 1}段", "section_path": f"第{i // MAX_CHUNK + 1}段",
                       "text": body[i:i + MAX_CHUNK]} for i in range(0, len(body), MAX_CHUNK)]
        return chunks

    # 结尾：最后一部分里，最后一个层级标题之后、以“同志们”“最后”等起头的段落
    ending = []
    last = sections[-1]["lines"]
    last_head_idx = max(i for i, ln in enumerate(last) if heading_level(ln))
    for i in range(last_head_idx + 1, len(last)):
        if ENDING_START.match(last[i]):
            ending = last[i:]
            del last[i:]
            break

    for sec in sections:
        body = "\n".join(sec["lines"])
        if len(body) <= MAX_CHUNK or not any(heading_level(x) == 2 for x in sec["lines"][1:]):
            chunks.append({"level": 1, "heading": sec["heading"], "section_path": sec["heading"], "text": body})
            continue
        # 按二级标题再切；一级标题和二级之前的引语并入第一个二级块
        groups, pre = [], []
        for ln in sec["lines"]:
            if heading_level(ln) == 2:
                groups.append([ln])
            elif groups:
                groups[-1].append(ln)
            else:
                pre.append(ln)
        for gi, g in enumerate(groups):
            h2 = split_heading(g[0])[0]
            text_lines = (pre + g) if gi == 0 else g
            chunks.append({"level": 2, "heading": h2, "section_path": sec["heading"] + " > " + h2,
                           "text": "\n".join(text_lines)})
    if ending:
        chunks.append({"level": 0, "heading": "结尾", "section_path": "结尾", "text": "\n".join(ending)})
    return chunks
