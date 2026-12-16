"""jieba 分词 + 公文停用词。"""
import logging
import re
import threading

import jieba

jieba.setLogLevel(logging.WARNING)

# 公文高频虚词、套话（区分度低），自拟
STOPWORDS = set("""
的 了 和 与 及 以及 并 并且 或 或者 在 对 对于 把 将 被 由 从 向 为 为了 以 于 是 有 也 都 就 还 又 再
这 那 这个 那个 这些 那些 其 之 所 等 等等 着 过 上 下 中 里 后 前 时 来 去 到 给 让 使 要 会 能 可 可以
应 应当 应该 必须 进一步 不断 切实 认真 积极 大力 全面 深入 坚持 加强 推进 推动 抓好 做好 进行 开展
实现 提高 提升 我们 你们 他们 大家 各位 同志 同志们 一个 一些 方面 工作 情况 问题 有关 相关 一是 二是 三是
四是 五是 六是 首先 其次 再次 最后 同时 因此 所以 但是 但 而 而且 如果 虽然 即 既 已 已经 正在 目前 当前
通过 根据 按照 围绕 结合 关于 以来 方面 不 没有 很 更 最 非常 特别 主要 重要 一定 坚决 务必 着力
""".split())

_KEEP = re.compile(r"[一-鿿A-Za-z0-9]")
_init_lock = threading.Lock()
_ready = False

# 让常见公文词组不被切碎
_WORDS = ["全面从严治党", "党风廉政建设", "主体责任", "监督责任", "一岗双责", "中央八项规定", "四风",
          "形式主义", "官僚主义", "营商环境", "乡村振兴", "安全生产", "意识形态", "主题教育", "警示教育",
          "存在问题", "下一步", "工作打算", "高质量发展", "基层党组织", "党建引领", "作风建设", "民生实事"]


def _ensure():
    global _ready
    if _ready:
        return
    with _init_lock:
        if not _ready:
            for w in _WORDS:
                jieba.add_word(w)
            jieba.initialize()
            _ready = True


def tokenize(text):
    _ensure()
    out = []
    for w in jieba.lcut(text or ""):
        w = w.strip()
        if not w or w in STOPWORDS or not _KEEP.search(w):
            continue
        if len(w) == 1 and not w.isdigit() and not ("一" <= w <= "鿿"):
            continue
        out.append(w.lower())
    return out
