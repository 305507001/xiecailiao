"""模拟 OpenAI 兼容接口，所有测试都用它，不消耗真实额度。

用法：
    srv = MockLLM(); srv.start(); cfg["base_url"] = srv.url ...; srv.stop()
也可单独运行：python -m tests.mock_llm 18080  （手动点界面时用）

按密钥模拟错误：
    bad-key → 401，no-money → 402，too-fast → 429，slow → 超时（睡 3 秒），
    flaky → 第一次 500，之后正常，model-missing → 400 Model Not Exist
按请求内容里的“任务：xxx”返回固定内容，见 _reply()。
流式时先发几条 reasoning_content（应被忽略），再发正文。
"""
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OUTLINE = """标题：关于2026年度工作的总结
开头要点：概述全年工作总体情况（约200字）
一、主要工作成效（约600字）
（一）抓好党建引领：写组织建设和学习教育
（二）推进重点任务：写重点项目进展
二、存在的问题和不足（约400字）
（一）工作创新不够：写创新方面的差距
三、下一步工作打算（约500字）
（一）强化责任落实：写具体措施
结尾要点：表态鼓劲（约150字）"""

SECTION_TEXT = {
    "开头": "今年以来，在上级党委的坚强领导下，我们坚持以习近平新时代中国特色社会主义思想为指导，各项工作取得了新进展。全年共完成重点任务【待补充：重点任务数量】项，同比增长12.5%。",
    "一、": "一、主要工作成效\n（一）抓好党建引领。坚持把党的政治建设摆在首位，全年召开党组会议24次，开展集中学习研讨。\n（二）推进重点任务。围绕中心工作，狠抓项目落实，2026年3月完成年度计划的30%。",
    "二、": "二、存在的问题和不足\n（一）工作创新不够。一些同志思想观念跟不上形势，仍然存在“等靠要”思想，抓落实的办法不多。",
    "三、": "三、下一步工作打算\n（一）强化责任落实。认真贯彻【待核实引用：上级会议精神】，坚持“两手抓、两手都要硬”，确保各项任务落到实处。",
    "结尾": "同志们，新的一年任务艰巨、使命光荣。让我们更加紧密地团结起来，真抓实干，奋力开创各项工作新局面！",
}

STYLE_CARD = """一、整体结构习惯：通常分为三大部分，按“成绩—问题—打算”展开。
二、开头套路：先交代背景和总体评价，再引出正文。
三、结尾套路：以“同志们”领起，号召鼓劲。
四、小标题风格：四字或八字对仗，动宾结构为主。
五、常用表述和本单位特有说法：“两手抓、两手都要硬”“抓铁有痕、踏石留印”。
六、句式与语气特点：多用排比，语气坚定。
七、常见篇幅：3000至5000字。"""


def _task(messages):
    text = "\n".join(str(m.get("content", "")) for m in messages)
    m = re.search(r"任务[：:]\s*((?:打标签|生成提纲|写作|列出需核实|风格卡|理解需求|判断意图|修改提纲|对话|修改选段)\S*)", text)
    return (m.group(1) if m else ""), text


def _reply(messages, body):
    task, text = _task(messages)
    if task.startswith("打标签"):
        year = re.search(r"(20\d{2})年", text)
        return json.dumps({"doc_type": "工作总结", "year": int(year.group(1)) if year else 2025,
                           "occasion": "年终总结会", "topic": "年度工作",
                           "summary": "总结了全年工作。提出了下一步打算。"}, ensure_ascii=False)
    if task.startswith("理解需求"):
        return json.dumps({"doc_type": "讲话稿", "title": "在全局集体廉政谈话暨警示教育大会上的讲话",
                           "occasion": "全局集体廉政谈话暨警示教育大会，全体干部", "speaker": "",
                           "word_count": 3000, "requirements": ""}, ensure_ascii=False)
    if task.startswith("判断意图"):
        said = text.split("用户的话：")[-1]
        if "开头" in said:
            act = {"action": "rewrite_part", "part_index": 0}
        elif "全文" in said:
            act = {"action": "rewrite_all", "part_index": None}
        elif "补充" in said:
            act = {"action": "add_material", "part_index": None}
        elif said.strip().endswith(("？", "?")):
            act = {"action": "chat", "part_index": None}
        else:
            act = {"action": "revise_outline", "part_index": None}
        if "目前只有提纲" in text and act["action"] in ("rewrite_part", "rewrite_all"):
            act = {"action": "revise_outline", "part_index": None}
        return json.dumps(dict(act, instruction=said.strip()), ensure_ascii=False)
    if task.startswith("修改提纲"):
        return OUTLINE.replace("三、下一步工作打算（约500字）", "三、下一步工作打算（约500字）\n（二）加强作风建设：写作风建设举措")
    if task.startswith("修改选段"):
        sel = text.split("【选中的文字】\n")[-1].split("\n\n")[0]
        return "（改后）" + sel
    if task.startswith("对话"):
        return "这类讲话一般三千字左右，分三个部分比较合适。"
    if task.startswith("生成提纲"):
        return OUTLINE
    if task.startswith("写作"):
        m = re.search(r"本部分[：:]\s*(\S+)", text)
        part = m.group(1) if m else ""
        for key, val in SECTION_TEXT.items():
            if part.startswith(key):
                return val + ("（已按意见修改）" if "【修改意见】" in text else "")
        return "（模拟）" + part + "部分正文。"
    if task.startswith("列出需核实"):
        return json.dumps({"items": [
            {"text": "习近平新时代中国特色社会主义思想", "kind": "政治提法", "scope": "public", "reason": "请核对规范表述"},
            {"text": "两手抓、两手都要硬", "kind": "口号", "scope": "public", "reason": "请核实出处"},
            {"text": "全年召开党组会议24次", "kind": "本单位会议", "scope": "internal", "reason": "请核实次数"},
        ]}, ensure_ascii=False)
    if task.startswith("风格卡"):
        return STYLE_CARD
    return "好"


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def _send_json(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        srv = self.server.mock
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        auth = self.headers.get("Authorization", "")
        key = auth.replace("Bearer ", "")
        with srv.lock:
            srv.requests.append({"path": self.path, "body": body, "key": key})
            srv.counts[key] = srv.counts.get(key, 0) + 1
            count = srv.counts[key]
        if not self.path.endswith("/chat/completions"):
            return self._send_json(404, {"error": {"message": "Not Found"}})
        if key == "bad-key":
            return self._send_json(401, {"error": {"message": "Authentication Fails, Your api key is invalid"}})
        if key == "no-money":
            return self._send_json(402, {"error": {"message": "Insufficient Balance"}})
        if key == "too-fast":
            return self._send_json(429, {"error": {"message": "Rate Limit Reached"}})
        if key == "model-missing":
            return self._send_json(400, {"error": {"message": "Model Not Exist"}})
        if key == "slow":
            time.sleep(3)
        if key == "flaky" and count == 1:
            return self._send_json(500, {"error": {"message": "internal error"}})

        messages = body.get("messages") or []
        content = srv.override(messages, body) if srv.override else None
        if content is None:
            content = _reply(messages, body)
        model = body.get("model", "mock")
        usage = srv.usage_for(messages, content)

        if not body.get("stream"):
            return self._send_json(200, {
                "id": "mock", "object": "chat.completion", "model": model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                             "finish_reason": "stop"}],
                "usage": usage,
            })

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def emit(delta):
            obj = {"id": "mock", "object": "chat.completion.chunk", "model": model,
                   "choices": [{"index": 0, "delta": delta}]}
            self.wfile.write(b"data: " + json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n\n")
            self.wfile.flush()

        try:
            emit({"role": "assistant", "content": ""})
            for t in ("让我想想", "……"):
                emit({"reasoning_content": t})
            step = srv.chunk_size
            for i in range(0, len(content), step):
                emit({"content": content[i:i + step]})
                if srv.chunk_delay:
                    time.sleep(srv.chunk_delay)
            if (body.get("stream_options") or {}).get("include_usage"):
                self.wfile.write(b"data: " + json.dumps({"id": "mock", "choices": [], "usage": usage}).encode() + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


class MockLLM:
    def __init__(self, port=0, chunk_size=8, chunk_delay=0.0):
        self.requests = []
        self.prefixes = []
        self.counts = {}
        self.lock = threading.Lock()
        self.override = None          # 可设为 fn(messages, body) -> str 或 None
        self.chunk_size = chunk_size
        self.chunk_delay = chunk_delay
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
        self.httpd.daemon_threads = True
        self.httpd.mock = self
        self.thread = None

    def usage_for(self, messages, content):
        """模拟 DeepSeek 用量：1 个汉字约 1 个 token；开头与以前请求相同的部分按 64 token 一块算缓存命中。"""
        text = "\u0001".join(f"{m.get('role')}:{m.get('content')}" for m in messages)
        with self.lock:
            best = 0
            for old in self.prefixes:
                n = 0
                for a, b in zip(old, text):
                    if a != b:
                        break
                    n += 1
                best = max(best, n)
            self.prefixes.append(text)
        return {"prompt_tokens": len(text), "completion_tokens": len(content),
                "prompt_cache_hit_tokens": best // 64 * 64, "prompt_cache_miss_tokens": len(text) - best // 64 * 64}

    @property
    def url(self):
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def start(self):
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def reset(self):
        with self.lock:
            self.requests.clear()
            self.counts.clear()
            self.prefixes.clear()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18080
    m = MockLLM(port=port, chunk_delay=0.02)
    print(f"模拟接口已启动：{m.url}  （设置页“接口地址”填这个，密钥随便填）")
    m.httpd.serve_forever()
