"""第 1 步：配置、大模型客户端、测试连接。"""
import unittest

from tests.helpers import AppServer, MockLLM, fresh_data_dir, mock_config

from app import config  # noqa: E402
from app.llm import LLMClient, LLMError  # noqa: E402


class TestLLMAndConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fresh_data_dir()
        cls.mock = MockLLM().start()
        cls.app = AppServer()

    @classmethod
    def tearDownClass(cls):
        cls.app.stop()
        cls.mock.stop()

    def test_thinking_param_only_for_deepseek(self):
        c = LLMClient(dict(config.DEFAULTS, api_key="k"))
        self.assertEqual(c.build_body([])["thinking"], {"type": "disabled"})
        self.assertNotIn("thinking", LLMClient(mock_config(self.mock)).build_body([]))

    def test_chat_and_stream_ignore_reasoning(self):
        c = LLMClient(mock_config(self.mock))
        self.assertEqual(c.chat([{"role": "user", "content": "hi"}]), "好")
        text = "".join(c.stream([{"role": "user", "content": "任务：风格卡"}]))
        self.assertTrue(text.startswith("一、整体结构习惯"))
        self.assertNotIn("让我想想", text)

    def test_errors_translated_and_retry(self):
        cases = {"bad-key": "密钥不对", "no-money": "余额不足", "too-fast": "太频繁",
                 "model-missing": "模型名称不对"}
        for key, words in cases.items():
            c = LLMClient(mock_config(self.mock, key), retry_wait=0)
            with self.assertRaises(LLMError) as cm:
                c.chat([{"role": "user", "content": "hi"}])
            self.assertIn(words, cm.exception.message)
        with self.assertRaises(LLMError) as cm:
            LLMClient(mock_config(self.mock, "slow"), timeout=1, retries=0).chat([])
        self.assertIn("超时", cm.exception.message)
        self.assertEqual(LLMClient(mock_config(self.mock, "flaky"), retry_wait=0).chat([]), "好")

    def test_config_api_and_test_connection(self):
        st, d = self.app.get("/api/config")
        self.assertFalse(d["has_key"])
        st, d = self.app.post("/api/config", mock_config(self.mock))
        self.assertTrue(d["has_key"])
        self.assertEqual(config.load()["base_url"], self.mock.url)
        st, d = self.app.post("/api/test_connection", {})
        self.assertTrue(d["ok"], d)
        st, d = self.app.post("/api/test_connection", {"api_key": "bad-key"})
        self.assertFalse(d["ok"])
        self.assertIn("密钥不对", d["results"][0]["message"])
        # 首页能打开
        st, body, ctype = self.app.request("GET", "/", raw=True)
        self.assertEqual(st, 200)
        self.assertIn("AI 生成内容为初稿".encode(), body)


if __name__ == "__main__":
    unittest.main()
