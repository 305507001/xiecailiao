"""第 6 步：风格卡生成、保存，并进入写作系统提示词。"""
import unittest

from tests.helpers import AppServer, MockLLM, mock_config
from tests.test_3_search import load_samples

from app import config, writer  # noqa: E402


class TestStyleCard(unittest.TestCase):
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

    def test_generate_and_use(self):
        st, lines = self.app.post("/api/stylecards/generate", {"doc_type": "工作总结"})
        self.assertIn("样本太少", lines[0]["warning"])           # 只有 2 篇
        self.assertTrue(lines[-1]["done"])
        prompt = self.mock.requests[-1]["body"]["messages"][1]["content"]
        self.assertIn("标题结构", prompt)
        self.assertIn("2025年度工作总结", prompt)                  # 好稿排在前面
        cards = {c["doc_type"]: c for c in self.app.get("/api/stylecards")[1]["cards"]}
        self.assertTrue(cards["工作总结"]["content"].startswith("一、整体结构习惯"))
        self.app.post("/api/stylecards/save", {"doc_type": "工作总结", "content": "我改过的风格卡"})
        self.assertIn("我改过的风格卡", writer.system_prompt("工作总结"))
        # 没有该类型稿子时给出提示
        st, lines = self.app.post("/api/stylecards/generate", {"doc_type": "调研报告"})
        self.assertIn("还没有", lines[-1]["error"])


if __name__ == "__main__":
    unittest.main()
