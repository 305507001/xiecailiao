"""公文格式 Word 导出（参照 GB/T 9704-2012）。

- A4，页边距默认 上3.4 下2.9 左2.5 右2.5 厘米（按单位格式，可在设置里改）
- 标题 二号方正小标宋简体居中；讲话稿加副标题、讲话人和日期（三号楷体居中）
- 正文 三号仿宋_GB2312，首行缩进 2 字符，两端对齐，固定行距
- “一、”黑体；“（一）”楷体_GB2312 加粗；“1.”“（1）”仿宋（“1.”可加粗）；标题与正文同段时只改标题部分
- “一是……二是……”接在段落里，“一是”到第一个句末标点这一小段仿宋加粗
- 页码 宋体四号“–1–”，页脚外侧（双面打印：单页居右、双页居左）
- 中文字体一律通过 w:rFonts 的 w:eastAsia 设置
- 【待补充】【待核实引用】黄色高亮
"""
import io
import re

from docx import Document
from docx.enum.section import WD_SECTION  # noqa: F401
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt

from . import splitter

FONT_MAP = {
    "gb2312": {"title": ("方正小标宋简体", False), "body": "仿宋_GB2312", "kai": "楷体_GB2312",
               "hei": "黑体"},
    "windows": {"title": ("宋体", True), "body": "仿宋", "kai": "楷体", "hei": "黑体"},
}
SIZE_TITLE = Pt(22)   # 二号
SIZE_3 = Pt(16)       # 三号
SIZE_4 = Pt(14)       # 四号
LATIN_FONT = "Times New Roman"
PLACEHOLDER = re.compile(r"(【待补充[^】]*】|【待核实引用[^】]*】)")
SALUTATION = re.compile(r"^.{1,12}[：:]$")   # “同志们：”顶格


def set_run_font(run, east_asia, size, bold=False, latin=LATIN_FONT):
    run.font.size = size
    run.font.bold = bold
    run.font.name = latin
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), latin)
    rfonts.set(qn("w:hAnsi"), latin)
    rfonts.set(qn("w:eastAsia"), east_asia)
    rfonts.set(qn("w:cs"), latin)


def add_text(par, text, east_asia, size, bold=False, highlight=True):
    """写入一段文字；占位符单独成 run 并黄色高亮。"""
    for piece in PLACEHOLDER.split(text):
        if not piece:
            continue
        run = par.add_run(piece)
        set_run_font(run, east_asia, size, bold)
        if highlight and PLACEHOLDER.fullmatch(piece):
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW


# “一是……；二是……”：跟在段落里，“一是”到第一个标点（逗号、句号、分号等）这一小段用仿宋加粗
POINT_RX = re.compile(r"(?:(?<=^)|(?<=[。；;！？：:，,\s]))([一二三四五六七八九十]+是[^。；;！？，,]{1,40}?[。；;！？：:，,])")


def add_body(par, text, font):
    pos = 0
    for m in POINT_RX.finditer(text):
        if m.start(1) > pos:
            add_text(par, text[pos:m.start(1)], font, SIZE_3)
        add_text(par, m.group(1), font, SIZE_3, bold=True)
        pos = m.end(1)
    if pos < len(text):
        add_text(par, text[pos:], font, SIZE_3)


def format_par(par, line_pt, align=WD_ALIGN_PARAGRAPH.JUSTIFY, indent_chars=2, size=SIZE_3):
    pf = par.paragraph_format
    pf.alignment = align
    pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    pf.line_spacing = Pt(line_pt)
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    if indent_chars:
        pf.first_line_indent = Pt(size.pt * indent_chars)
        ind = par._p.get_or_add_pPr().find(qn("w:ind"))
        if ind is not None:
            ind.set(qn("w:firstLineChars"), str(indent_chars * 100))
    else:
        pf.first_line_indent = Pt(0)


def _add_field(par, instr, east_asia, size):
    def fld(t):
        r = par.add_run()
        set_run_font(r, east_asia, size, latin=east_asia)
        el = OxmlElement("w:fldChar")
        el.set(qn("w:fldCharType"), t)
        r._element.append(el)
    fld("begin")
    r = par.add_run()
    set_run_font(r, east_asia, size, latin=east_asia)
    it = OxmlElement("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = instr
    r._element.append(it)
    fld("separate")
    r = par.add_run("1")
    set_run_font(r, east_asia, size, latin=east_asia)
    fld("end")


def _page_number_footer(footer, odd):
    par = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    for r in list(par.runs):
        r._element.getparent().remove(r._element)
    pf = par.paragraph_format
    # 页脚外侧（双面打印：单页居右、双页居左），样式“–1–”，宋体四号
    pf.alignment = WD_ALIGN_PARAGRAPH.RIGHT if odd else WD_ALIGN_PARAGRAPH.LEFT
    font = "宋体"
    r = par.add_run("–")
    set_run_font(r, font, SIZE_4, latin=font)
    _add_field(par, "PAGE", font, SIZE_4)
    r = par.add_run("–")
    set_run_font(r, font, SIZE_4, latin=font)


def clean_line(line):
    """去掉可能残留的 Markdown 符号。"""
    line = re.sub(r"^\s*#{1,6}\s*", "", line)
    line = line.replace("**", "").replace("__", "")
    line = re.sub(r"^\s*[-*•]\s+", "", line)
    return line.strip()


def build_docx(title, text, cfg, doc_type="", subtitle="", speaker="", date=""):
    fonts = FONT_MAP.get(cfg.get("font_scheme"), FONT_MAP["gb2312"])
    line_pt = float(cfg.get("line_spacing_pt") or 28)
    h3_bold = bool(cfg.get("heading3_bold", True))
    body_font = fonts["body"]

    doc = Document()
    # 默认样式也设成仿宋三号，避免空段落显示为宋体
    normal = doc.styles["Normal"]
    normal.font.size = SIZE_3
    normal.font.name = LATIN_FONT
    rpr = normal.element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.insert(0, rf)
    rf.set(qn("w:eastAsia"), body_font)

    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.top_margin, sec.bottom_margin = Cm(float(cfg.get("margin_top_cm", 3.4))), Cm(float(cfg.get("margin_bottom_cm", 2.9)))
    sec.left_margin, sec.right_margin = Cm(float(cfg.get("margin_left_cm", 2.5))), Cm(float(cfg.get("margin_right_cm", 2.5)))
    sec.header_distance = Mm(15)
    sec.footer_distance = Mm(25)
    doc.settings.odd_and_even_pages_header_footer = True
    _page_number_footer(sec.footer, odd=True)
    _page_number_footer(sec.even_page_footer, odd=False)

    # 标题（可多行）
    title_font, title_bold = fonts["title"]
    title_lines = [t.strip() for t in (title or "").split("\n") if t.strip()]
    for tl in title_lines:
        p = doc.add_paragraph()
        format_par(p, max(line_pt, 30), WD_ALIGN_PARAGRAPH.CENTER, 0, SIZE_TITLE)
        add_text(p, tl, title_font, SIZE_TITLE, title_bold)

    is_speech = doc_type == "讲话稿"
    lines = [clean_line(x) for x in (text or "").replace("\r", "").split("\n")]
    lines = [x for x in lines if x]
    # 正文开头若重复了标题/副标题，去掉
    while lines and (lines[0] in title_lines or lines[0].replace(" ", "") == (title or "").replace("\n", "").replace(" ", "")):
        lines.pop(0)
    if is_speech:
        while lines and (lines[0].startswith("——") or (speaker and speaker in lines[0] and len(lines[0]) < 40)):
            lines.pop(0)
        if subtitle:
            sub = subtitle if subtitle.startswith("——") else "——" + subtitle
            p = doc.add_paragraph()
            format_par(p, line_pt, WD_ALIGN_PARAGRAPH.CENTER, 0)
            add_text(p, sub, fonts["kai"], SIZE_3)
        sp = "　".join(x for x in (speaker, date) if x)
        if sp:
            p = doc.add_paragraph()
            format_par(p, line_pt, WD_ALIGN_PARAGRAPH.CENTER, 0)
            add_text(p, sp, fonts["kai"], SIZE_3)

    if title_lines:
        p = doc.add_paragraph()   # 标题与正文之间空一行
        format_par(p, line_pt, indent_chars=0)

    for i, line in enumerate(lines):
        p = doc.add_paragraph()
        lvl = splitter.heading_level(line)
        if lvl == 0:
            if i == 0 and SALUTATION.match(line):
                format_par(p, line_pt, indent_chars=0)
            else:
                format_par(p, line_pt)
            add_body(p, line, body_font)
            continue
        format_par(p, line_pt)
        head, rest = splitter.split_heading(line)
        if lvl == 1:
            add_text(p, head, fonts["hei"], SIZE_3)
        elif lvl == 2:
            add_text(p, head, fonts["kai"], SIZE_3, bold=True)       # “（一）”楷体加粗
        else:
            add_text(p, head, body_font, SIZE_3, bold=(lvl == 3 and h3_bold))
        if rest:
            add_body(p, rest, body_font)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def safe_filename(title):
    name = re.sub(r'[\\/:*?"<>|\r\n]+', "", (title or "").replace("\n", ""))[:60].strip()
    return (name or "材料") + ".docx"
