"""OFD、doc 导入。doc 样例由 macOS textutil 生成（Word 97-2003 格式）；OFD 按 GB/T 33190 结构拼装。"""
import io
import os
import re
import unittest
import urllib.parse
import zipfile

from tests.helpers import SAMPLES, AppServer, fresh_data_dir

from app import config, library  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
NS = 'xmlns:ofd="http://www.ofdspec.org/2016"'


def make_ofd(lines_by_page):
    """lines_by_page: [[(y, [(x, 文字), ...]), ...], ...]"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("OFD.xml", f'<ofd:OFD {NS} Version="1.0"><ofd:DocBody><ofd:DocInfo/>'
                              '<ofd:DocRoot>Doc_0/Document.xml</ofd:DocRoot></ofd:DocBody></ofd:OFD>')
        pages = "".join(f'<ofd:Page ID="{i + 10}" BaseLoc="Pages/Page_{i}/Content.xml"/>' for i in range(len(lines_by_page)))
        z.writestr("Doc_0/Document.xml", f'<ofd:Document {NS}><ofd:CommonData/><ofd:Pages>{pages}</ofd:Pages></ofd:Document>')
        for i, rows in enumerate(lines_by_page):
            objs = ""
            for y, segs in rows:
                for x, t in segs:
                    objs += (f'<ofd:TextObject ID="1" Boundary="{x} {y} 150 6" Font="3" Size="5.6">'
                             f'<ofd:TextCode X="0" Y="5">{t}</ofd:TextCode></ofd:TextObject>')
            z.writestr(f"Doc_0/Pages/Page_{i}/Content.xml",
                       f'<ofd:Page {NS}><ofd:Content><ofd:Layer ID="2">{objs}</ofd:Layer></ofd:Content></ofd:Page>')
    return buf.getvalue()


class TestFormats(unittest.TestCase):
    def test_doc_real_file(self):
        with open(os.path.join(FIX, "样例讲话.doc"), "rb") as f:
            text = library.extract_text("样例讲话.doc", f.read())
        with open(os.path.join(SAMPLES, "在全局警示教育大会上的讲话.txt"), encoding="utf-8") as f:
            orig = f.read()
        self.assertEqual(re.sub(r"\s+", "", text), re.sub(r"\s+", "", orig))
        # 其实是 docx 却叫 .doc：提示改扩展名
        with self.assertRaises(library.ImportProblem) as cm:
            library.extract_text("x.doc", b"PK\x03\x04junk")
        self.assertIn("改成 .docx", str(cm.exception))

    def test_ofd(self):
        data = make_ofd([
            [(20, [(40, "关于做好年度工作的通知")]),
             (40, [(30, "各科室："), ]),
             (50, [(30, "现将有关事项通知如下，请认真"), (120, "贯彻落实。")]),   # 同一行两个文字对象
             (60, [(30, "一、总体要求")]),
             (70, [(30, "坚持稳中求进工作总基调，完整准确全面贯彻新发展理念，")]), (78, [(30, "推动各项工作落实。")]),   # 折行要合段
             (280, [(95, "— 1 —")])],                                                     # 页码去掉
            [(20, [(30, "二、工作安排")]), (30, [(30, "按月调度，年底考核。")])],
        ])
        text = library.extract_text("通知.ofd", data)
        self.assertEqual(text.split("\n"), ["关于做好年度工作的通知", "各科室：", "现将有关事项通知如下，请认真贯彻落实。",
                                             "一、总体要求", "坚持稳中求进工作总基调，完整准确全面贯彻新发展理念，推动各项工作落实。", "二、工作安排", "按月调度，年底考核。"])

    def test_import_via_api(self):
        fresh_data_dir()
        config.save({"api_key": ""})
        app = AppServer()
        try:
            for name, data in (("样例讲话.doc", open(os.path.join(FIX, "样例讲话.doc"), "rb").read()),
                               ("通知.ofd", make_ofd([[(20, [(40, "关于2025年度安全生产检查情况的通报")]),
                                                      (30, [(30, "一、检查情况本次共检查12个单位，总体情况良好。")])]]))):
                r = app.post("/api/import", data, headers={"X-Filename": urllib.parse.quote(name)})[1]
                self.assertEqual(r["status"], "ok", r)
            r = app.post("/api/extract_text", open(os.path.join(FIX, "样例讲话.doc"), "rb").read(),
                         headers={"X-Filename": urllib.parse.quote("素材.doc")})[1]
            self.assertGreater(r["chars"], 1000)
        finally:
            app.stop()


if __name__ == "__main__":
    unittest.main()
