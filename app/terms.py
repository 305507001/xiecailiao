"""提法库：规范/过时提法。支持 txt/csv/xlsx 批量导入（每行：提法,状态,替换为,备注）。"""
import io
import re
import zipfile
import xml.etree.ElementTree as ET

from . import db

STATUSES = ("规范", "过时")


def normalize_status(status, replacement=""):
    s = (status or "").strip()
    if s in STATUSES:
        return s
    if s in ("不规范", "废止", "淘汰", "旧", "错误"):
        return "过时"
    return "过时" if (replacement or "").strip() else "规范"


def list_terms(q=""):
    if q:
        return db.rows("SELECT * FROM terms WHERE term LIKE ? OR replacement LIKE ? OR note LIKE ? ORDER BY status DESC, term",
                       ["%" + q + "%"] * 3)
    return db.rows("SELECT * FROM terms ORDER BY status DESC, term")


def upsert(term, status="", replacement="", note=""):
    term = (term or "").strip()
    if not term:
        raise ValueError("提法不能为空")
    status = normalize_status(status, replacement)
    db.execute("INSERT INTO terms (term, status, replacement, note) VALUES (?,?,?,?)"
               " ON CONFLICT(term) DO UPDATE SET status=excluded.status, replacement=excluded.replacement,"
               " note=excluded.note", (term, status, (replacement or "").strip(), (note or "").strip()))


def update(term_id, term, status, replacement, note):
    term = (term or "").strip()
    if not term:
        raise ValueError("提法不能为空")
    db.execute("UPDATE terms SET term=?, status=?, replacement=?, note=? WHERE id=?",
               (term, normalize_status(status, replacement), (replacement or "").strip(), (note or "").strip(), term_id))


def delete(term_id):
    db.execute("DELETE FROM terms WHERE id=?", (term_id,))


# ---------------- 批量导入 ----------------
def rows_from_text(data):
    for enc in ("utf-8-sig", "gb18030"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("文件编码无法识别，请另存为 UTF-8")
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        out.append([x.strip() for x in re.split(r"[,，\t]", line)])
    return out


def _col_index(ref):
    letters = re.match(r"[A-Z]+", ref).group()
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def rows_from_xlsx(data):
    """不依赖 openpyxl，直接读 xlsx 里的 XML（第一个工作表）。"""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("不是有效的 xlsx 文件（旧版 xls 请另存为 xlsx）") from None
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
        for si in root.findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
    sheets = sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
    if not sheets:
        raise ValueError("xlsx 里没有工作表")
    sheets.sort(key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
    root = ET.fromstring(z.read(sheets[0]))
    out = []
    for row in root.iter("{%s}row" % ns["m"]):
        cells = {}
        for c in row.findall("m:c", ns):
            t = c.get("t")
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter("{%s}t" % ns["m"]))
            else:
                v = c.find("m:v", ns)
                val = v.text if v is not None else ""
                if t == "s" and val:
                    val = shared[int(val)]
            cells[_col_index(c.get("r", "A1"))] = (val or "").strip()
        if cells:
            out.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return out


def import_file(filename, data):
    name = (filename or "").lower()
    if name.endswith(".xlsx"):
        rows = rows_from_xlsx(data)
    elif name.endswith((".txt", ".csv")):
        rows = rows_from_text(data)
    elif name.endswith(".xls"):
        raise ValueError("旧版 xls 请先另存为 xlsx")
    else:
        raise ValueError("只支持 txt、csv、xlsx 文件")
    added = skipped = 0
    for r in rows:
        r = (r + ["", "", "", ""])[:4]
        if not r[0] or r[0] in ("提法", "术语"):
            skipped += 1
            continue
        upsert(*r)
        added += 1
    return {"added": added, "skipped": skipped}
