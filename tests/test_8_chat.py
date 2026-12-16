"""对话式写作：一句话理解需求、判断意图、改提纲、按意见重写、添加素材。"""
import unittest
import urllib.parse

from tests.helpers import AppServer, MockLLM, mock_config
from tests.test_3_search import load_samples

from app import chat, config  # noqa: E402

PARTS = ["开头", "一、主要工作成效", "二、存在的问题和不足", "三、下一步工作打算", "结尾"]


class TestChat(unittest.TestCase):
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

    def test_start_route_revise(self):
        d = self.app.post("/api/chat/start", {"message": "我要写集体廉政谈话暨警示教育大会稿"})[1]
        form = d["form"]
        self.assertEqual((form["doc_type"], form["word_count"]), ("讲话稿", 3000))
        self.assertIn("警示教育大会", form["title"])
        # 只有提纲时，“改开头”也按改提纲处理
        r = self.app.post("/api/chat/route", {"message": "开头再短一点", "stage": "outline", "parts": PARTS})[1]
        self.assertEqual(r["action"], "revise_outline")
        r = self.app.post("/api/chat/route", {"message": "开头再短一点", "stage": "written", "parts": PARTS})[1]
        self.assertEqual((r["action"], r["part_index"]), ("rewrite_part", 0))
        st, lines = self.app.post("/api/outline/revise", {"form": form, "outline": "一、甲（约500字）",
                                                          "instruction": "加一部分讲作风建设", "doc_ids": []})
        self.assertIn("加强作风建设", lines[-1]["text"])
        prompt = self.mock.requests[-1]["body"]["messages"][1]["content"]
        self.assertIn("加一部分讲作风建设", prompt)

    def test_rewrite_part_with_instruction(self):
        outline = "标题：x\n开头要点：概述（约200字）\n一、主要工作成效（约600字）\n结尾要点：鼓劲（约100字）"
        st, lines = self.app.post("/api/section", {"form": {"doc_type": "工作总结"}, "outline": outline,
                                                   "part_index": 0, "written": ["旧开头", "", ""],
                                                   "doc_ids": [], "instruction": "写短一点", "current_text": "旧开头"})
        self.assertTrue(lines[-1]["text"].endswith("（已按意见修改）"))
        prompt = self.mock.requests[-1]["body"]["messages"][1]["content"]
        self.assertIn("【本部分现有文字】\n旧开头", prompt)

    def test_revise_selection(self):
        st, lines = self.app.post("/api/revise_selection", {"form": {"doc_type": "讲话稿"}, "part_text": "甲。乙。丙。",
                                                            "selected": "乙。", "instruction": "更具体"})
        self.assertEqual(lines[-1]["text"], "（改后）乙。")
        prompt = self.mock.requests[-1]["body"]["messages"][1]["content"]
        self.assertIn("【修改意见】\n更具体", prompt)

    def test_search_url_and_scope(self):
        from app import checker
        u = checker.search_url("没有网络安全就没有国家安全，没有信息化就没有现代化")
        self.assertEqual(urllib.parse.unquote(u.split("wd=")[1]), '"没有网络安全就没有国家安全，没有信息化就没有现代化"')
        long = "要坚持以人民为中心的发展思想，把人民对美好生活的向往作为奋斗目标，扎实推进共同富裕"
        self.assertEqual(checker.search_query_text(long), "要坚持以人民为中心的发展思想")   # 超过 30 字截在标点处
        self.assertIn("site:people.com.cn", urllib.parse.unquote(checker.search_url("两手抓", "bing")))
        items = self.app.post("/api/check", {"text": "全年召开党组会议24次，坚持两手抓、两手都要硬。"})[1]["items"]
        scopes = {x["text"]: x["scope"] for x in items if x["type"] == "verify"}
        self.assertEqual(scopes["两手抓、两手都要硬"], "public")
        self.assertEqual(scopes["全年召开党组会议24次"], "internal")
        # 加入提法库（规范）后变成“已核实”
        self.app.post("/api/terms", {"term": "两手抓、两手都要硬", "status": "规范", "note": "邓小平同志提出"})
        items = self.app.post("/api/check", {"text": "全年召开党组会议24次，坚持两手抓、两手都要硬。"})[1]["items"]
        v = [x for x in items if x["text"] == "两手抓、两手都要硬"][0]
        self.assertEqual((v["type"], v["level"]), ("verified", "green"))
        self.assertIn("邓小平同志提出", v["message"])

    def test_rules_fallback_and_extract(self):
        f = chat.rule_intent("帮我写一篇主题教育心得体会，2000字", config.DEFAULT_DOC_TYPES)
        self.assertEqual((f["doc_type"], f["word_count"]), ("心得体会", 2000))
        self.assertEqual(chat.rule_route("第二部分多写点案例", "written", PARTS)["part_index"], 2)
        st, d = self.app.post("/api/extract_text", "全年查处违纪案件5起。\n开展警示教育12场。".encode("utf-8"),
                              headers={"X-Filename": urllib.parse.quote("素材.txt")})
        self.assertEqual(d["chars"], len("全年查处违纪案件5起。\n开展警示教育12场。"))


if __name__ == "__main__":
    unittest.main()
