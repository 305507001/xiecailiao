"""检索：jieba 分词 + 自己实现的 BM25（篇级、段级两套索引）。

最终得分 = BM25 × 时间权重 × 质量权重
  时间权重 = max(0.4, 0.9 ** (今年 - 年份))，年份未知按 0.6
  质量权重 = 好稿或定稿 ×1.3

Retriever 是可替换的接口：以后可加向量检索（调用 /embeddings）做混合检索。
"""
import datetime
import math
import threading
from collections import Counter

from . import db, library
from .tokenizer import tokenize

K1, B = 1.5, 0.75
UNKNOWN_YEAR_WEIGHT = 0.6
QUALITY_BONUS = 1.3
MIN_SAME_TYPE = 3


class BM25:
    """可增量增删的 BM25 索引。"""

    def __init__(self):
        self.tf = {}            # key → Counter
        self.length = {}        # key → 词数
        self.df = Counter()
        self.total_len = 0

    def add(self, key, tokens):
        if key in self.tf:
            self.remove(key)
        c = Counter(tokens)
        self.tf[key] = c
        self.length[key] = len(tokens)
        self.total_len += len(tokens)
        self.df.update(c.keys())

    def remove(self, key):
        c = self.tf.pop(key, None)
        if c is None:
            return
        self.total_len -= self.length.pop(key)
        for t in c:
            self.df[t] -= 1
            if self.df[t] <= 0:
                del self.df[t]

    def scores(self, query_tokens, keys=None):
        n = len(self.tf)
        if not n:
            return {}
        avgdl = self.total_len / n or 1
        q = Counter(query_tokens)
        out = {}
        for key in (keys if keys is not None else self.tf.keys()):
            tf = self.tf.get(key)
            if not tf:
                continue
            dl = self.length[key]
            s = 0.0
            for t, qn in q.items():
                f = tf.get(t)
                if not f:
                    continue
                df = self.df.get(t, 0)
                idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                s += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * dl / avgdl))
            if s > 0:
                out[key] = s
        return out


def time_weight(year, this_year=None):
    if not year:
        return UNKNOWN_YEAR_WEIGHT
    this_year = this_year or datetime.date.today().year
    return max(0.4, 0.9 ** max(0, this_year - int(year)))


def quality_weight(meta):
    return QUALITY_BONUS if (meta.get("is_good") or meta.get("is_final")) else 1.0


class Retriever:
    """检索接口。"""

    def search_docs(self, query, doc_type="", top_k=8, recent_years=0):
        raise NotImplementedError

    def search_chunks(self, query, doc_type="", top_k=3, recent_years=0, exclude_doc_ids=()):
        raise NotImplementedError


class BM25Retriever(Retriever):
    def __init__(self):
        self.lock = threading.RLock()
        self.built = False
        self.doc_index = BM25()
        self.chunk_index = BM25()
        self.meta = {}               # doc_id → 元数据
        self.chunk_meta = {}         # chunk_id → {doc_id, heading, section_path, text}
        self.doc_chunks = {}         # doc_id → [chunk_id]

    # ---------- 建索引 ----------
    def build(self):
        with self.lock:
            self.__init_state()
            for d in db.rows("SELECT id, title, doc_type, year, summary, is_good, is_final FROM documents"):
                self._load_doc(d)
            self.built = True

    def __init_state(self):
        self.doc_index, self.chunk_index = BM25(), BM25()
        self.meta, self.chunk_meta, self.doc_chunks = {}, {}, {}

    def _load_doc(self, d, chunks=None):
        doc_id = d["id"]
        if chunks is None:
            chunks = db.rows("SELECT id, level, heading, section_path, text, tokens FROM chunks"
                             " WHERE doc_id=? ORDER BY id", (doc_id,))
        self.meta[doc_id] = d
        all_tokens = tokenize(d.get("title") or "") * 2   # 标题加倍
        ids = []
        for c in chunks:
            toks = (c.get("tokens") or "").split()
            self.chunk_index.add(c["id"], toks)
            self.chunk_meta[c["id"]] = {"doc_id": doc_id, "level": c["level"], "heading": c["heading"],
                                        "section_path": c["section_path"], "text": c["text"]}
            ids.append(c["id"])
            all_tokens.extend(toks)
        self.doc_chunks[doc_id] = ids
        self.doc_index.add(doc_id, all_tokens)

    def _drop_doc(self, doc_id):
        self.doc_index.remove(doc_id)
        for cid in self.doc_chunks.pop(doc_id, []):
            self.chunk_index.remove(cid)
            self.chunk_meta.pop(cid, None)
        self.meta.pop(doc_id, None)

    def on_change(self, event, doc_id):
        """库增删改时增量更新。"""
        with self.lock:
            if not self.built:
                return
            self._drop_doc(doc_id)
            if event in ("add", "update"):
                d = db.one("SELECT id, title, doc_type, year, summary, is_good, is_final FROM documents"
                           " WHERE id=?", (doc_id,))
                if d:
                    self._load_doc(d)

    def ensure(self):
        if not self.built:
            self.build()

    # ---------- 检索 ----------
    def _allowed(self, meta, recent_years, this_year):
        if recent_years and meta.get("year"):
            return this_year - int(meta["year"]) < recent_years
        return True

    def search_docs(self, query, doc_type="", top_k=8, recent_years=0):
        """返回 [{doc_id, title, year, doc_type, summary, score, bm25, same_type, is_good, is_final}]"""
        self.ensure()
        this_year = datetime.date.today().year
        with self.lock:
            raw = self.doc_index.scores(tokenize(query))
            results = []
            for doc_id, meta in self.meta.items():
                if not self._allowed(meta, recent_years, this_year):
                    continue
                same = bool(doc_type) and meta.get("doc_type") == doc_type
                bm = raw.get(doc_id, 0.0)
                if bm <= 0 and not same:
                    continue
                base = bm if bm > 0 else 0.01   # 同类型但没命中关键词的，也给极小分数兜底
                score = base * time_weight(meta.get("year"), this_year) * quality_weight(meta)
                results.append({
                    "doc_id": doc_id, "title": meta.get("title"), "year": meta.get("year"),
                    "doc_type": meta.get("doc_type"), "summary": meta.get("summary") or "",
                    "is_good": meta.get("is_good"), "is_final": meta.get("is_final"),
                    "bm25": round(bm, 3), "score": round(score, 3), "same_type": same or not doc_type,
                })
        results.sort(key=lambda r: r["score"], reverse=True)
        if not doc_type:
            return results[:top_k]
        same = [r for r in results if r["same_type"]][:top_k]
        if len(same) >= MIN_SAME_TYPE:
            return same
        others = [r for r in results if not r["same_type"] and r["bm25"] > 0]
        return same + others[:MIN_SAME_TYPE - len(same)]

    def search_chunks(self, query, doc_type="", top_k=3, recent_years=0, exclude_doc_ids=(),
                      prefer_doc_ids=()):
        """段级检索：返回 [{chunk_id, doc_id, title, year, section_path, text, score}]。
        prefer_doc_ids：用户勾选的范文，加权 ×1.2；同类型其他稿子 ×1.0，非同类 ×0.8。"""
        self.ensure()
        this_year = datetime.date.today().year
        prefer = set(prefer_doc_ids or ())
        with self.lock:
            raw = self.chunk_index.scores(tokenize(query))
            results = []
            for cid, bm in raw.items():
                cm = self.chunk_meta.get(cid)
                meta = self.meta.get(cm["doc_id"]) if cm else None
                if not meta or cm["doc_id"] in exclude_doc_ids:
                    continue
                if not self._allowed(meta, recent_years, this_year):
                    continue
                w = 1.2 if cm["doc_id"] in prefer else (1.0 if (not doc_type or meta.get("doc_type") == doc_type) else 0.8)
                score = bm * time_weight(meta.get("year"), this_year) * quality_weight(meta) * w
                results.append({"chunk_id": cid, "doc_id": cm["doc_id"], "title": meta.get("title"),
                                "year": meta.get("year"), "section_path": cm["section_path"],
                                "text": cm["text"], "score": round(score, 3)})
        results.sort(key=lambda r: r["score"], reverse=True)
        return results[:top_k]


retriever = BM25Retriever()
library.listeners.append(retriever.on_change)


def build_query(form):
    """把写作表单拼成检索词。"""
    parts = [form.get("title", ""), form.get("occasion", ""), form.get("doc_type", ""),
             (form.get("materials") or "")[:400], (form.get("requirements") or "")[:200]]
    return " ".join(p for p in parts if p)
