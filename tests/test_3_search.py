"""第 3 步：BM25 检索与加权。"""
import datetime
import os
import unittest

from tests.helpers import SAMPLES, fresh_data_dir

from app import config, library  # noqa: E402
from app.search import retriever, time_weight  # noqa: E402


def load_samples():
    """导入全部样例稿子（不填密钥 → 按规则打标签，结果确定）。"""
    fresh_data_dir()
    config.save({"api_key": ""})
    retriever.build()
    ids = {}
    for name in sorted(os.listdir(SAMPLES)):
        with open(os.path.join(SAMPLES, name), "rb") as f:
            r = library.import_file(name, f.read(), is_good=name.startswith("2025"))
        ids[name] = r["doc_id"]
    return ids


class TestSearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ids = load_samples()

    def test_ranking_and_weights(self):
        res = retriever.search_docs("粮食生产 高标准农田 乡村振兴 工作总结", "工作总结")
        titles = [r["title"] for r in res]
        self.assertIn("2025年度", titles[0])         # 新稿 + 好稿排第一
        self.assertIn("2020年", titles[1])
        year = datetime.date.today().year
        for r in res:
            q = 1.3 if (r["is_good"] or r["is_final"]) else 1.0
            self.assertAlmostEqual(r["score"], round(r["bm25"] * time_weight(r["year"], year) * q, 3), places=2)
        self.assertEqual(time_weight(year - 20), 0.4)

    def test_type_fill_and_recent_years(self):
        res = retriever.search_docs("惠农补贴 检查 整改", "通报")
        self.assertTrue(res[0]["same_type"])
        self.assertEqual(len(res), 3)
        self.assertFalse(res[1]["same_type"])        # 同类不足 3 篇，补的标为非同类
        res = retriever.search_docs("粮食生产", "工作总结", recent_years=3)
        self.assertNotIn(2020, [r["year"] for r in res])

    def test_chunks_and_incremental(self):
        ch = retriever.search_chunks("存在的问题和不足 作风", "工作总结")
        self.assertIn("存在的问题", ch[0]["section_path"])
        self.assertEqual(sum("存在的问题" in c["section_path"] for c in ch), 2)
        doc_id = self.ids["2025年度工作总结.txt"]
        library.delete_document(doc_id)
        self.assertNotIn(doc_id, [r["doc_id"] for r in retriever.search_docs("粮食生产", "工作总结")])
        with open(os.path.join(SAMPLES, "2025年度工作总结.txt"), "rb") as f:   # 放回去，供其他用例使用
            self.ids["2025年度工作总结.txt"] = library.import_file("2025年度工作总结.txt", f.read(), is_good=True)["doc_id"]


if __name__ == "__main__":
    unittest.main()
