"""极简 Web 框架（标准库 http.server），只监听 127.0.0.1。

处理函数签名：fn(req, *url_groups) → 返回
  - dict / list：JSON
  - Response：自定义
  - Stream：逐行 NDJSON 流（前端用 fetch 读取，可随时中断）
抛 HTTPError(code, message) 返回 {"error": message}。
"""
import json
import mimetypes
import os
import re
import socket
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import paths


class HTTPError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class Response:
    def __init__(self, body, content_type="application/octet-stream", headers=None, status=200):
        self.body = body if isinstance(body, bytes) else str(body).encode("utf-8")
        self.content_type = content_type
        self.headers = headers or {}
        self.status = status


class Stream:
    """包装一个产出 dict 的生成器，每个 dict 写成一行 JSON。"""

    def __init__(self, gen):
        self.gen = gen


class Request:
    def __init__(self, handler, method, path, query, body):
        self.handler = handler
        self.method = method
        self.path = path
        self.query = query
        self.body = body
        self.headers = handler.headers

    def json(self):
        if not self.body:
            return {}
        try:
            return json.loads(self.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise HTTPError(400, "请求格式不对") from None

    def header(self, name, default=""):
        v = self.headers.get(name)
        return urllib.parse.unquote(v) if v else default

    def arg(self, name, default=""):
        return self.query.get(name, [default])[0]


class Router:
    def __init__(self):
        self.routes = []

    def route(self, method, pattern):
        rx = re.compile("^" + pattern + "$")

        def deco(fn):
            self.routes.append((method, rx, fn))
            return fn
        return deco

    def match(self, method, path):
        allowed = False
        for m, rx, fn in self.routes:
            mm = rx.match(path)
            if mm:
                if m == method:
                    return fn, mm.groups()
                allowed = True
        return None, allowed


def make_handler(router):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"
        server_version = "XCL"

        def log_message(self, fmt, *args):  # 安静一点
            pass

        # 防 DNS 重绑定和跨站请求：只认本机地址
        def _host_ok(self):
            port = self.server.server_address[1]
            host = (self.headers.get("Host") or "").lower()
            ok_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
            if host not in ok_hosts:
                return False
            origin = self.headers.get("Origin")
            if origin and self.command not in ("GET", "HEAD"):
                if origin.lower() not in {"http://" + h for h in ok_hosts}:
                    return False
            return True

        def _send(self, status, body, ctype, headers=None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status, obj):
            self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def _static(self, path):
            rel = "index.html" if path in ("/", "") else path[len("/static/"):]
            base = os.path.realpath(paths.static_dir())
            full = os.path.realpath(os.path.join(base, rel))
            if not full.startswith(base + os.sep) or not os.path.isfile(full):
                return self._json(404, {"error": "找不到页面"})
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript",):
                ctype += "; charset=utf-8"
            with open(full, "rb") as f:
                self._send(200, f.read(), ctype)

        def _dispatch(self, method):
            if not self._host_ok():
                return self._json(403, {"error": "只允许本机访问"})
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            if method in ("GET", "HEAD") and (path == "/" or path.startswith("/static/")):
                return self._static(path)
            fn, groups = router.match(method, path)
            if fn is None:
                return self._json(405 if groups else 404, {"error": "没有这个功能"})
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            req = Request(self, method, path, urllib.parse.parse_qs(parsed.query), body)
            try:
                result = fn(req, *groups)
            except HTTPError as e:
                return self._json(e.code, {"error": e.message})
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                return self._json(500, {"error": "程序出错：" + str(e)})
            if isinstance(result, Response):
                return self._send(result.status, result.body, result.content_type, result.headers)
            if isinstance(result, Stream):
                return self._stream(result)
            return self._json(200, result if result is not None else {"ok": True})

        def _stream(self, s):
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            try:
                for item in s.gen:
                    self.wfile.write(json.dumps(item, ensure_ascii=False).encode("utf-8") + b"\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                # 用户点了“停止”或关了页面：关闭生成器，它会停止读取模型输出
                pass
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                try:
                    self.wfile.write(json.dumps({"error": "程序出错：" + str(e)},
                                                ensure_ascii=False).encode("utf-8") + b"\n")
                except OSError:
                    pass
            finally:
                close = getattr(s.gen, "close", None)
                if close:
                    close()

        def do_GET(self):
            self._dispatch("GET")

        def do_HEAD(self):
            self._dispatch("HEAD")

        def do_POST(self):
            self._dispatch("POST")

        def do_DELETE(self):
            self._dispatch("DELETE")

    return Handler


def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name != "nt":
            # POSIX 上 SO_REUSEADDR 不会抢占正在监听的端口，只是允许 TIME_WAIT 状态的端口复用
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def make_server(router, preferred_port=8765):
    """端口被占用时自动换：先试 preferred 往后 20 个，再让系统分配。"""
    handler = make_handler(router)

    class Server(ThreadingHTTPServer):
        # Windows 上 SO_REUSEADDR 会允许抢占已占用端口，所以关掉
        allow_reuse_address = os.name != "nt"
        daemon_threads = True
    for p in list(range(preferred_port, preferred_port + 20)) + [0]:
        if p == 0 or port_free(p):
            try:
                return Server(("127.0.0.1", p), handler)
            except OSError:
                continue
    raise RuntimeError("找不到可用端口")
