"""模拟 GitHub Releases 接口，测试在线更新用。

    python -m tests.mock_github 18090 版本号 安装包1 [安装包2 ...]   （手动实测、Windows 打包验证时用）
"""
import hashlib
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app.version import GITHUB_REPO  # noqa: E402


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, data, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        m = self.server.mock
        m.requests.append({"path": self.path, "auth": self.headers.get("Authorization", "")})
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        if self.path == f"/repos/{GITHUB_REPO}/releases/latest":
            if not m.tag:
                return self._send(404, b'{"message":"Not Found"}')
            assets = [{"name": n, "size": len(d), "url": f"{base}/assets/{n}"} for n, d in m.files.items()]
            sums = "".join(f"{m.sums.get(n) or hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in m.files.items())
            m.files_sums = sums.encode()
            assets.append({"name": "SHA256SUMS.txt", "size": len(sums), "url": f"{base}/assets/SHA256SUMS.txt"})
            rel = {"tag_name": m.tag, "name": m.tag, "body": m.notes, "published_at": "2026-12-16T00:00:00Z", "assets": assets}
            return self._send(200, json.dumps(rel).encode())
        if self.path.startswith(f"/repos/{GITHUB_REPO}/releases?"):
            rels = [{"tag_name": m.tag, "body": m.notes}] + [{"tag_name": t, "body": b} for t, b in m.history]
            return self._send(200, json.dumps(rels).encode())
        if self.path.startswith("/assets/"):
            name = self.path[len("/assets/"):]
            if name == "SHA256SUMS.txt":
                return self._send(200, m.files_sums, "application/octet-stream")
            if name in m.files:
                # 模拟 GitHub：先跳转到另一个“存储服务器”地址
                if not self.headers.get("X-Storage"):
                    self.send_response(302)
                    self.send_header("Location", f"http://localhost:{self.server.server_address[1]}/storage/{name}")
                    self.end_headers()
                    return
            return self._send(404, b"{}")
        if self.path.startswith("/storage/"):
            name = self.path[len("/storage/"):]
            if name in m.files:
                return self._send(200, m.files[name], "application/octet-stream")
        self._send(404, b"{}")


class MockGitHub:
    def __init__(self, port=0, tag="", files=None, notes="修复若干问题"):
        self.tag, self.files, self.notes, self.sums = tag, files or {}, notes, {}
        self.requests, self.files_sums = [], b""
        self.history = []             # 更早的发布：[(版本, 说明), ...]
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), _H)
        self.httpd.daemon_threads = True
        self.httpd.mock = self

    @property
    def url(self):
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def start(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


if __name__ == "__main__":
    # python -m tests.mock_github 端口 版本号 安装包1 [安装包2 ...]（按文件名作为发布附件名）
    port, tag, paths = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
    files = {}
    for path in paths:
        with open(path, "rb") as f:
            files[os.path.basename(path)] = f.read()
    m = MockGitHub(port, tag, files, notes="（模拟）新版本")
    print(f"模拟 GitHub 已启动：{m.url}  版本 {tag}")
    m.httpd.serve_forever()
