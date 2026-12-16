"""写作历史的保存、列表、读取、改名、删除；界面风格默认国民党风格。"""
import unittest

from tests.helpers import AppServer, fresh_data_dir

from app import config  # noqa: E402


class TestWritings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fresh_data_dir()
        cls.app = AppServer()

    @classmethod
    def tearDownClass(cls):
        cls.app.stop()

    def test_crud(self):
        state = {"form": {"title": "警示教育大会讲话"}, "msgs": [{"role": "user", "html": "我要写警示教育大会稿"}],
                 "doc": {"title": "在警示教育大会上的讲话", "texts": ["同志们：", "一、……"]}}
        wid = self.app.post("/api/writings/save", {"title": "警示教育大会讲话", "state": state})[1]["id"]
        self.assertEqual(self.app.post("/api/writings/save", {"id": wid, "title": "改过", "state": state})[1]["id"], wid)
        self.app.post("/api/writings/save", {"title": "第二篇", "state": {}})
        items = self.app.get("/api/writings")[1]["writings"]
        self.assertEqual(len(items), 2)
        w = self.app.get(f"/api/writings/{wid}")[1]
        self.assertEqual(w["state"]["doc"]["texts"][0], "同志们：")
        self.app.post(f"/api/writings/{wid}/rename", {"title": "新名字"})
        self.assertEqual(self.app.get(f"/api/writings/{wid}")[1]["title"], "新名字")
        self.app.request("DELETE", f"/api/writings/{wid}")
        self.assertEqual(len(self.app.get("/api/writings")[1]["writings"]), 1)

    def test_theme_default(self):
        self.assertEqual(config.load()["ui_theme"], "kmt")
        self.assertEqual(config.save({"ui_theme": "red"})["ui_theme"], "red")
        self.assertEqual(config.save({"ui_theme": "bad"})["ui_theme"], "kmt")


if __name__ == "__main__":
    unittest.main()
