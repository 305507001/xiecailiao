"""估算一次典型写作的 token 用量（模拟接口，按前端的实际调用顺序）。

    python -m tests.bench_tokens
模拟：8000 字素材 → 理解需求 → 提纲 → 写 5 部分 → 核对 → 对话改 2 段（每次改完按前端逻辑核对）→ 批注改 2 处。
"""
import random

from tests.helpers import AppServer, MockLLM, mock_config
from tests.test_3_search import load_samples

from app import config, usage  # noqa: E402

LOCAL_CHECK_AFTER_EDIT = None   # None：读前端的做法；测试里可强制


def long_materials(n=8000):
    random.seed(1)
    topics = ["党风廉政建设", "警示教育", "作风建设", "安全生产", "营商环境", "乡村振兴", "基层党组织", "财务管理"]
    paras, total = [], 0
    while total < n:
        t = random.choice(topics)
        p = f"关于{t}：今年我局在{t}方面开展专项行动{random.randint(2, 20)}次，覆盖干部职工{random.randint(100, 900)}人次，" \
            f"发现问题{random.randint(3, 40)}个，已整改{random.randint(1, 30)}个，形成制度{random.randint(1, 9)}项。" * 2
        paras.append(p)
        total += len(p)
    return "\n".join(paras)


def run(local_check_after_edit):
    load_samples()
    mock = MockLLM().start()
    # 真实每部分约 600 字，模拟接口默认太短，这里把“写作”的回复拉长到接近真实
    from tests import mock_llm
    def longer(messages, body):
        text = "\n".join(str(m.get("content", "")) for m in messages)
        if "任务：写作" in text:
            base = mock_llm._reply(messages, body)
            return (base + "\n") * max(1, 600 // max(1, len(base)))
        return None
    mock.override = longer
    config.save(mock_config(mock))
    app = AppServer()
    usage.clear()
    try:
        form = app.post("/api/chat/start", {"message": "我要写集体廉政谈话暨警示教育大会稿"})[1]["form"]
        form["materials"] = long_materials()
        doc_ids = [r["doc_id"] for r in app.post("/api/search", form)[1]["results"]]
        outline = app.post("/api/outline", {"form": form, "doc_ids": doc_ids})[1][-1]["text"]
        parts = app.post("/api/parse_outline", {"outline": outline, "form": form})[1]["parts"]
        written = [""] * len(parts)
        for i in range(len(parts)):
            written[i] = app.post("/api/section", {"form": form, "outline": outline, "part_index": i,
                                                   "written": written, "doc_ids": doc_ids})[1][-1]["text"]
        full = "\n".join(written)
        app.post("/api/check", {"text": full})
        for i, ins in ((1, "多写点案例"), (2, "更精炼")):
            app.post("/api/chat/route", {"message": ins, "stage": "written", "parts": [p["name"] for p in parts]})
            written[i] = app.post("/api/section", {"form": form, "outline": outline, "part_index": i, "written": written,
                                                   "doc_ids": doc_ids, "instruction": ins, "current_text": written[i]})[1][-1]["text"]
            app.post("/api/check", {"text": "\n".join(written), "use_llm": not local_check_after_edit})
        for i in (1, 3):
            sel = written[i][10:40]
            app.post("/api/revise_selection", {"form": form, "part_text": written[i], "selected": sel, "instruction": "更具体"})
        return usage.summary(1)
    finally:
        app.stop()
        mock.stop()


def show(title, s):
    print(f"\n== {title}")
    print(f"{'用途':<8}{'次数':>5}{'输入':>9}{'其中缓存':>9}{'输出':>8}")
    for r in s["tasks"]:
        print(f"{r['task']:<8}{r['calls']:>5}{r['in']:>9}{r['hit']:>9}{r['out']:>8}")
    t = s["total"]
    print(f"{'合计':<8}{t['calls']:>5}{t['in']:>9}{t['hit']:>9}{t['out']:>8}   未命中缓存的输入：{t['in'] - t['hit']}")
    return t


if __name__ == "__main__":
    show("当前做法", run(local_check_after_edit=False))
