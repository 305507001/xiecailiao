"""测试公共工具：临时数据目录、模拟接口、启动本程序服务。"""
import json
import os
import shutil
import tempfile
import threading
import urllib.request

_TMP = tempfile.mkdtemp(prefix="xcl-test-")
os.environ["XCL_DATA_DIR"] = _TMP  # 必须在导入 app 之前设置

from tests.mock_llm import MockLLM  # noqa: E402

SAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "samples")


def fresh_data_dir():
    """清空临时数据目录，返回路径。"""
    for name in os.listdir(_TMP):
        p = os.path.join(_TMP, name)
        shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    return _TMP


def mock_config(mock, key="test-key"):
    return {"base_url": mock.url, "api_key": key, "model_write": "m-write", "model_fast": "m-fast"}


class AppServer:
    """在后台线程启动本程序的 Web 服务，提供 get/post 小工具。"""

    def __init__(self):
        from app.server import create_server
        self.httpd = create_server(0)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def request(self, method, path, body=None, headers=None, raw=False):
        data = None
        h = dict(headers or {})
        if body is not None:
            if isinstance(body, (bytes, bytearray)):
                data = bytes(body)
            else:
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                h.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                content = r.read()
                status = r.status
                ctype = r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            content, status, ctype = e.read(), e.code, e.headers.get("Content-Type", "")
        if raw:
            return status, content, ctype
        if "ndjson" in ctype:
            return status, [json.loads(x) for x in content.decode("utf-8").splitlines() if x.strip()]
        return status, json.loads(content.decode("utf-8")) if content else None

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, body=None, **kw):
        return self.request("POST", path, body if body is not None else {}, **kw)
