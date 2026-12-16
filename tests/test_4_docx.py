"""第 4 步：公文格式导出（固定文本测排版）。"""
import io
import os
import unittest

from tests.helpers import fresh_data_dir

from docx import Document  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402

from app import config  # noqa: E402
from app.docx_export import build_docx  # noqa: E402

TEXT = """同志们：
今天召开大会，主要任务是部署全年工作。全年完成投资【待补充：投资金额】万元。
一、提高政治站位
（一）加强组织领导。一是成立工作专班，明确分工；二是压实责任，层层传导压力。
1.明确分工。由【待核实引用：上级文件名称】规定。
（1）细化措施。按月调度。
同志们，让我们共同努力！"""

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")


def east_asia(run):
    return run._element.rPr.find(qn("w:rFonts")).get(qn("w:eastAsia"))


class TestDocx(unittest.TestCase):
    def setUp(self):
        fresh_data_dir()

    def build(self, **cfg):
        c = dict(config.DEFAULTS, **cfg)
        data = build_docx("关于做好2026年\n重点工作的讲话", TEXT, c, doc_type="讲话稿",
                          subtitle="在全局工作会议上的讲话", speaker="局长 王某某", date="2026年1月5日")
        os.makedirs(OUT_DIR, exist_ok=True)
        with open(os.path.join(OUT_DIR, f"示例_{c['font_scheme']}.docx"), "wb") as f:
            f.write(data)   # 留一份，方便人工用 WPS/Word/LibreOffice 打开查看
        return Document(io.BytesIO(data))

    def test_layout_gb2312(self):
        d = self.build()
        s = d.sections[0]
        self.assertEqual([round(x.mm) for x in (s.top_margin, s.bottom_margin, s.left_margin, s.right_margin)],
                         [34, 29, 25, 25])                 # 单位格式：上3.4 下2.9 左2.5 右2.5 厘米
        self.assertEqual((round(s.page_width.mm), round(s.page_height.mm)), (210, 297))
        p = d.paragraphs
        # 两行标题：二号方正小标宋，居中
        self.assertEqual((east_asia(p[0].runs[0]), p[0].runs[0].font.size.pt), ("方正小标宋简体", 22))
        self.assertEqual(p[1].text, "重点工作的讲话")
        # 副标题、讲话人：三号楷体
        self.assertEqual(p[2].text, "——在全局工作会议上的讲话")
        self.assertEqual(east_asia(p[2].runs[0]), "楷体_GB2312")
        self.assertIn("王某某", p[3].text)
        self.assertEqual(p[4].text, "")                       # 空一行
        self.assertEqual(p[5].paragraph_format.first_line_indent.pt, 0)  # 称呼顶格
        body = p[6]
        self.assertEqual((east_asia(body.runs[0]), body.runs[0].font.size.pt), ("仿宋_GB2312", 16))
        self.assertEqual(body.paragraph_format.line_spacing.pt, 28)
        self.assertEqual(body.paragraph_format.first_line_indent.pt, 32)
        hl = [r for r in body.runs if r.font.highlight_color]
        self.assertEqual(hl[0].text, "【待补充：投资金额】")
        self.assertEqual(east_asia(p[7].runs[0]), "黑体")
        # “（一）”同段：只有标题部分楷体加粗；“一是……”“二是……”仿宋加粗，接在同一段
        self.assertEqual([(r.text, east_asia(r), bool(r.bold)) for r in p[8].runs],
                         [("（一）加强组织领导。", "楷体_GB2312", True), ("一是成立工作专班，", "仿宋_GB2312", True),
                          ("明确分工；", "仿宋_GB2312", False), ("二是压实责任，", "仿宋_GB2312", True),
                          ("层层传导压力。", "仿宋_GB2312", False)])
        self.assertTrue(p[9].runs[0].bold)                    # 三级加粗
        self.assertFalse(p[10].runs[0].bold)                  # 四级不加粗
        # 奇偶页不同页脚，页码“— PAGE —”
        self.assertTrue(d.settings.odd_and_even_pages_header_footer)
        odd, even = s.footer.paragraphs[0], s.even_page_footer.paragraphs[0]
        self.assertEqual((odd.alignment, even.alignment), (2, 0))   # 右、左
        self.assertIn("PAGE", odd._p.xml)
        self.assertTrue(odd.text.startswith("–") and odd.text.endswith("–"))      # 样式“–1–”
        self.assertEqual(odd.runs[0].font.size.pt, 14)

    def test_windows_fonts(self):
        d = self.build(font_scheme="windows", heading3_bold=False)
        p = d.paragraphs
        self.assertEqual(east_asia(p[0].runs[0]), "宋体")
        self.assertTrue(p[0].runs[0].bold)
        self.assertEqual(east_asia(p[6].runs[0]), "仿宋")
        self.assertEqual(east_asia(p[8].runs[0]), "楷体")
        self.assertFalse(p[9].runs[0].bold)


if __name__ == "__main__":
    unittest.main()
