"""第 5 步：提纲 → 分段写 → 核对 全流程（模拟接口）。"""
import unittest

from tests.helpers import AppServer, MockLLM, mock_config
from tests.test_3_search import load_samples

from app import config  # noqa: E402

FORM = {"doc_type": "工作总结", "title": "2026年度工作总结", "occasion": "年终总结会",
        "word_count": 2000, "materials": "全年建成高标准农田1.1万亩，粮食生产稳定。"}


class TestFlow(unittest.TestCase):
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

    def test_full_flow(self):
        res = self.app.post("/api/search", FORM)[1]["results"]
        self.assertIn("2025年度", res[0]["title"])
        doc_ids = [r["doc_id"] for r in res]

        # 提纲（流式）
        st, lines = self.app.post("/api/outline", {"form": FORM, "doc_ids": doc_ids})
        self.assertEqual(st, 200)
        done = lines[-1]
        self.assertTrue(done["done"])
        self.assertEqual("".join(x.get("t", "") for x in lines).strip(), done["text"])
        parts = done["parsed"]["parts"]
        self.assertEqual([p["name"] for p in parts],
                         ["开头", "一、主要工作成效", "二、存在的问题和不足", "三、下一步工作打算", "结尾"])
        self.assertEqual(parts[1]["words"], 600)
        sys_prompt = self.mock.requests[-1]["body"]["messages"][0]["content"]
        self.assertIn("一律不得编造", sys_prompt)
        user_prompt = self.mock.requests[-1]["body"]["messages"][1]["content"]
        self.assertIn("标题结构", user_prompt)       # 带了范文的标题结构

        # 分段写
        written = []
        for i in range(len(parts)):
            st, lines = self.app.post("/api/section", {"form": FORM, "outline": done["text"], "part_index": i,
                                                       "written": written, "doc_ids": doc_ids})
            self.assertTrue(lines[-1].get("done"), lines[-1])
            written.append(lines[-1]["text"])
        last_prompt = self.mock.requests[-1]["body"]["messages"][1]["content"]
        self.assertIn("前面已写过的要点", last_prompt)
        self.assertIn("一、主要工作成效", last_prompt)
        self.assertIn("相似段落", last_prompt)

        # 核对
        full = "\n".join(written)
        d = self.app.post("/api/check", {"text": full})[1]
        kinds = {x["type"] for x in d["items"]}
        self.assertEqual(kinds, {"placeholder", "number", "verify"})
        self.assertEqual(d["summary"]["placeholder"], 2)
        nums = [x["text"] for x in d["items"] if x["type"] == "number"]
        self.assertIn("12.5%", nums)
        self.assertIn("2026年3月", nums)
        self.assertNotIn("1", nums)                    # “1.”这类序号不算
        for x in d["items"]:
            if x["start"] is not None:
                self.assertEqual(full[x["start"]:x["end"]], x["text"])

    def test_llm_error_in_stream(self):
        config.save({"api_key": "no-money"})
        try:
            st, lines = self.app.post("/api/outline", {"form": FORM, "doc_ids": []})
            self.assertIn("余额不足", lines[-1]["error"])
        finally:
            config.save({"api_key": "test-key"})


if __name__ == "__main__":
    unittest.main()
