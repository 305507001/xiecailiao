"""第 2 步：导入与切分、去重、范文库接口。"""
import io
import os
import unittest
import urllib.parse

from tests.helpers import SAMPLES, AppServer, MockLLM, fresh_data_dir, mock_config

from app import config, splitter  # noqa: E402


def read_sample(name):
    with open(os.path.join(SAMPLES, name), "rb") as f:
        return f.read()


class TestSplitter(unittest.TestCase):
    def test_heading_levels_and_parts(self):
        text = read_sample("2025年度工作总结.txt").decode("utf-8")
        levels = [lvl for lvl, _ in splitter.outline(text)]
        self.assertEqual(sorted(set(levels)), [1, 2, 3])
        self.assertEqual(splitter.heading_level("（1）具体做法"), 4)
        self.assertEqual(splitter.split_heading("（一）加强组织领导。正文内容")[0], "（一）加强组织领导。")
        chunks = splitter.split_document(text)
        self.assertEqual(chunks[0]["section_path"], "开头")
        self.assertEqual([c["heading"] for c in chunks[1:]],
                         ["一、主要工作成效", "二、存在的问题和不足", "三、2026年工作打算"])

    def test_ending_and_long_section_split(self):
        text = read_sample("在全局警示教育大会上的讲话.txt").decode("utf-8")
        chunks = splitter.split_document(text)
        self.assertEqual(chunks[-1]["heading"], "结尾")
        self.assertTrue(chunks[-1]["text"].startswith("同志们，警钟长鸣"))
        # 构造一个超过 1500 字的一级部分，应按二级标题再切
        long = "标题\n开头一段。\n一、第一部分\n引语。\n（一）甲。" + "很长的内容。" * 300 + "\n（二）乙。内容。"
        ch = splitter.split_document(long)
        self.assertEqual([c["section_path"] for c in ch], ["开头", "一、第一部分 > （一）甲。", "一、第一部分 > （二）乙。"])
        self.assertIn("引语", ch[1]["text"])


class TestImportApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fresh_data_dir()
        cls.mock = MockLLM().start()
        config.save(mock_config(cls.mock))
        cls.app = AppServer()

    @classmethod
    def tearDownClass(cls):
        cls.app.stop()
        cls.mock.stop()

    def upload(self, name, data, doc_type="自动识别", good=False):
        return self.app.post("/api/import", data, headers={
            "X-Filename": urllib.parse.quote(name), "X-Doc-Type": urllib.parse.quote(doc_type),
            "X-Good": "1" if good else "0"})[1]

    def test_import_flow(self):
        # txt + 模型打标签（模拟接口返回工作总结、按正文年份）
        r = self.upload("2025年度工作总结.txt", read_sample("2025年度工作总结.txt"), good=True)
        self.assertEqual(r["status"], "ok", r)
        doc = self.app.get(f"/api/docs/{r['doc_id']}")[1]
        self.assertEqual((doc["doc_type"], doc["year"], doc["is_good"]), ("工作总结", 2025, 1))
        self.assertEqual(doc["title"], "2025年度工作总结")        # 标题保留文件名
        # 重复导入（即使文件名不同）
        r2 = self.upload("副本.txt", read_sample("2025年度工作总结.txt"))
        self.assertEqual(r2["status"], "duplicate")
        # docx，指定类型
        import docx
        d = docx.Document()
        for line in read_sample("在安全生产工作会议上的讲话.txt").decode("utf-8").splitlines():
            d.add_paragraph(line)
        buf = io.BytesIO()
        d.save(buf)
        r3 = self.upload("讲话.docx", buf.getvalue(), doc_type="讲话稿")
        self.assertEqual(r3["status"], "ok", r3)
        doc3 = self.app.get(f"/api/docs/{r3['doc_id']}")[1]
        self.assertEqual(doc3["doc_type"], "讲话稿")
        self.assertEqual(doc3["chunks"][-1]["heading"], "结尾")
        # .doc 友好提示，不崩溃
        r4 = self.upload("旧稿.doc", b"\xd0\xcf\x11\xe0junk")
        self.assertEqual(r4["status"], "error")
        self.assertIn("另存为", r4["message"])
        # 列表、筛选、改标签、删除
        docs = self.app.get("/api/docs?doc_type=" + urllib.parse.quote("讲话稿"))[1]["docs"]
        self.assertEqual(len(docs), 1)
        self.app.post(f"/api/docs/{r3['doc_id']}", {"year": "2023", "is_final": True})
        self.assertEqual(self.app.get(f"/api/docs/{r3['doc_id']}")[1]["year"], 2023)
        self.app.request("DELETE", f"/api/docs/{r3['doc_id']}")
        self.assertEqual(len(self.app.get("/api/docs")[1]["docs"]), 1)

    def test_rule_fallback_without_llm(self):
        from app.library import make_tags
        tags, note = make_tags("关于2022年度惠农补贴发放检查情况的通报", "x.txt",
                               "2022年10月开展检查", dict(config.load(), api_key="bad-key"))
        self.assertEqual((tags["doc_type"], tags["year"]), ("通报", 2022))
        self.assertIn("规则", note)


if __name__ == "__main__":
    unittest.main()
