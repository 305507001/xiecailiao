"""第 7 步：提法库命中、定稿回库、训练数据导出。"""
import io
import json
import unittest
import urllib.parse
import zipfile

from tests.helpers import AppServer, MockLLM, mock_config
from tests.test_3_search import load_samples

from app import config  # noqa: E402
from app.search import retriever  # noqa: E402


def make_xlsx(rows):
    """手工拼一个最小 xlsx（共享字符串）。"""
    strings, sheet_rows = [], []
    for ri, row in enumerate(rows, 1):
        cells = []
        for ci, val in enumerate(row):
            strings.append(val)
            cells.append(f'<c r="{"ABCD"[ci]}{ri}" t="s"><v>{len(strings) - 1}</v></c>')
        sheet_rows.append(f'<row r="{ri}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/sharedStrings.xml", f'<sst {ns}>' + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>')
    return buf.getvalue()


class TestTermsFinalize(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        load_samples()
        cls.mock = MockLLM().start()
        config.save(mock_config(cls.mock))
        cls.app = AppServer()

    @classmethod
    def tearDownClass(cls):
        cls.app.stop()
        cls.mock.stop()

    def imp(self, name, data):
        return self.app.post("/api/terms/import", data, headers={"X-Filename": urllib.parse.quote(name)})[1]

    def test_terms_import_and_hit(self):
        r = self.imp("提法.txt", "提法,状态,替换为,备注\n党的十九大精神,过时,党的二十大精神,\n高质量发展,规范,,\n".encode("utf-8"))
        self.assertEqual((r["added"], r["skipped"]), (2, 1))
        r = self.imp("提法.xlsx", make_xlsx([["提法", "状态", "替换为", "备注"], ["两学一做", "过时", "主题教育", "按最新要求"]]))
        self.assertEqual(r["added"], 1)
        self.assertEqual(len(self.app.get("/api/terms")[1]["terms"]), 3)
        text = "我们深入学习党的十九大精神，推动高质量发展。\n开展两学一做学习。"
        items = self.app.post("/api/check", {"text": text, "use_llm": False})[1]["items"]
        red = [x for x in items if x["type"] == "outdated"]
        self.assertEqual([x["text"] for x in red], ["党的十九大精神", "两学一做"])
        self.assertEqual(red[0]["replacement"], "党的二十大精神")
        self.assertEqual(text[red[1]["start"]:red[1]["end"]], "两学一做")

    def test_finalize_and_jsonl(self):
        st, d = self.app.get("/api/export_jsonl")
        self.assertEqual(st, 400)                                  # 还没有定稿
        form = {"doc_type": "工作汇报", "title": "关于秸秆综合利用工作的汇报", "occasion": "县政府常务会",
                "materials": "全县秸秆综合利用率95%。"}
        text = "按照要求，现将秸秆综合利用工作汇报如下。\n一、工作成效\n全县秸秆综合利用率达到95%，同比提高2个百分点。"
        d = self.app.post("/api/finalize", {"form": form, "outline": "一、工作成效（约300字）",
                                            "title": form["title"], "text": text})[1]
        self.assertTrue(d["created"])
        doc = self.app.get(f"/api/docs/{d['doc_id']}")[1]
        self.assertEqual((doc["is_final"], doc["doc_type"]), (1, "工作汇报"))
        self.assertEqual(retriever.search_docs("秸秆综合利用", "工作汇报")[0]["doc_id"], d["doc_id"])   # 已建索引
        st, body, ctype = self.app.request("GET", "/api/export_jsonl", raw=True)
        rows = [json.loads(x) for x in body.decode("utf-8").splitlines()]
        self.assertEqual(len(rows), 1)
        roles = [m["role"] for m in rows[0]["messages"]]
        self.assertEqual(roles, ["system", "user", "assistant"])
        self.assertIn("【提纲】", rows[0]["messages"][1]["content"])
        self.assertIn("秸秆综合利用率达到95%", rows[0]["messages"][2]["content"])


if __name__ == "__main__":
    unittest.main()
