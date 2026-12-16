"""OpenAI 兼容接口的小客户端（只用标准库 urllib）。

- 支持非流式和流式（SSE），超时，失败重试 2 次。
- 流式时忽略 delta.reasoning_content（DeepSeek 思考内容），只拼 delta.content。
- disable_thinking=True 且 base_url 含 deepseek.com 时，请求体加 thinking: disabled。
- 所有错误都翻译成人话，抛 LLMError。
- HTTPS 证书用操作系统自己的证书库校验（truststore）：Mac 钥匙串、Windows 证书存储、Linux 系统证书。
  python.org 的 Mac 版 Python 默认不带任何根证书，单位网络的安全设备也常装有自己的根证书，
  用系统证书库这两种情况都能正常连接，且不关闭证书校验。
"""
import json
import socket
import ssl
import time
import urllib.error
import urllib.request

from . import usage

RETRIES = 2
TIMEOUT = 120
USAGE_IN_STREAM_HOSTS = ("deepseek.com", "dashscope.aliyuncs.com", "127.0.0.1")   # 已知支持 stream_options 的接口

_ssl_ctx = None


def ssl_context():
    global _ssl_ctx
    if _ssl_ctx is None:
        try:
            import truststore
            _ssl_ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        except Exception:  # noqa: BLE001  没装 truststore 时退回 Python 默认
            _ssl_ctx = ssl.create_default_context()
    return _ssl_ctx


class LLMError(Exception):
    """message 是给用户看的中文；detail 是原始信息，方便排查。"""

    def __init__(self, message, detail="", status=None, retryable=False):
        super().__init__(message)
        self.message = message
        self.detail = detail
        self.status = status
        self.retryable = retryable

    def __str__(self):
        return self.message + (f"（{self.detail}）" if self.detail else "")


class StopRequested(Exception):
    pass


def _short(text, n=200):
    text = (text or "").strip().replace("\n", " ")
    return text[:n] + ("…" if len(text) > n else "")


def translate_http_error(status, body):
    low = (body or "").lower()
    detail = _short(body)
    if status == 401 or "invalid api key" in low or "authentication" in low:
        return LLMError("密钥不对或已失效，请到“设置”页检查密钥", detail, status)
    if status == 402 or "insufficient" in low or "balance" in low or "余额" in body or "arrearage" in low:
        return LLMError("账户余额不足，请充值后再试", detail, status)
    if status == 429:
        return LLMError("请求太频繁，稍后再试", detail, status, retryable=True)
    if status == 403:
        return LLMError("没有权限使用该接口或模型，请检查账户权限", detail, status)
    if status == 404 or "model not exist" in low or "model_not_found" in low or "does not exist" in low:
        return LLMError("接口地址或模型名称不对，请到“设置”页检查", detail, status)
    if status == 400:
        return LLMError("请求被接口拒绝（参数不被支持），请检查模型名称等设置", detail, status)
    if status in (500, 502, 503, 504):
        return LLMError("模型服务器暂时出错，请稍后再试", detail, status, retryable=True)
    return LLMError(f"接口返回错误（代码 {status}）", detail, status, retryable=status >= 500)


def translate_exception(exc):
    if isinstance(exc, LLMError):
        return exc
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return LLMError("网络超时，请检查网络", str(exc), retryable=True)
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (socket.timeout, TimeoutError)):
            return LLMError("网络超时，请检查网络", str(reason), retryable=True)
        if isinstance(reason, ssl.SSLCertVerificationError):
            return LLMError("接口服务器的安全证书校验失败。可能是本机证书库缺失，或单位网络/代理软件替换了证书，"
                            "请联系信息中心", str(reason))
        if isinstance(reason, socket.gaierror):
            return LLMError("找不到接口服务器，请检查接口地址和网络", str(reason), retryable=True)
        if isinstance(reason, ConnectionRefusedError):
            return LLMError("连不上接口服务器，请检查接口地址（本地模型请确认已启动）", str(reason), retryable=True)
        return LLMError("连不上接口服务器，请检查网络和接口地址", str(reason), retryable=True)
    if isinstance(exc, (ConnectionError, OSError)):
        return LLMError("网络连接中断，请检查网络", str(exc), retryable=True)
    return LLMError("调用模型时出现未知错误", repr(exc))


class LLMClient:
    def __init__(self, cfg, timeout=TIMEOUT, retries=RETRIES, retry_wait=1.0):
        self.base_url = (cfg.get("base_url") or "").strip().rstrip("/")
        self.api_key = (cfg.get("api_key") or "").strip()
        self.model_write = cfg.get("model_write")
        self.model_fast = cfg.get("model_fast")
        self.disable_thinking = bool(cfg.get("disable_thinking", True))
        self.temperature = float(cfg.get("temperature", 0.7))
        self.timeout = timeout
        self.retries = retries
        self.retry_wait = retry_wait

    # ---------- 组装请求 ----------
    @property
    def url(self):
        return self.base_url + "/chat/completions"

    def build_body(self, messages, model=None, stream=False, max_tokens=4096,
                   json_mode=False, temperature=None):
        body = {
            "model": model or self.model_write,
            "messages": messages,
            "stream": bool(stream),
            "max_tokens": int(max_tokens),
            "temperature": self.temperature if temperature is None else float(temperature),
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if self.disable_thinking and "deepseek.com" in self.base_url:
            body["thinking"] = {"type": "disabled"}
        if stream and any(h in self.base_url for h in USAGE_IN_STREAM_HOSTS):
            body["stream_options"] = {"include_usage": True}   # 流式最后一块带用量，用于统计
        return body

    def _open(self, body):
        if not self.base_url.startswith(("http://", "https://")):
            raise LLMError("接口地址格式不对，应以 http:// 或 https:// 开头")
        if not self.api_key:
            raise LLMError("还没有填写密钥，请到“设置”页填写")
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.url, data=data, method="POST", headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + self.api_key,
            "Accept": "text/event-stream" if body.get("stream") else "application/json",
        })
        try:
            ctx = ssl_context() if self.url.startswith("https://") else None
            return urllib.request.urlopen(req, timeout=self.timeout, context=ctx)
        except urllib.error.HTTPError as e:
            try:
                text = e.read().decode("utf-8", "replace")
            except Exception:
                text = ""
            raise translate_http_error(e.code, text) from None
        except Exception as e:  # noqa: BLE001
            raise translate_exception(e) from None

    def _with_retry(self, fn):
        last = None
        for attempt in range(self.retries + 1):
            try:
                return fn()
            except LLMError as e:
                last = e
                if not e.retryable or attempt == self.retries:
                    raise
                time.sleep(self.retry_wait * (attempt + 1))
        raise last  # pragma: no cover

    # ---------- 非流式 ----------
    def chat(self, messages, model=None, max_tokens=4096, json_mode=False, temperature=None, task=""):
        body = self.build_body(messages, model, False, max_tokens, json_mode, temperature)

        def once():
            resp = self._open(body)
            try:
                raw = resp.read().decode("utf-8", "replace")
            except Exception as e:  # noqa: BLE001
                raise translate_exception(e) from None
            finally:
                resp.close()
            try:
                obj = json.loads(raw)
                content = obj["choices"][0]["message"].get("content") or ""
                usage.record(task, body["model"], obj.get("usage"))
                return content
            except (ValueError, KeyError, IndexError, TypeError):
                raise LLMError("接口返回的内容看不懂，可能接口地址不对", _short(raw)) from None

        return self._with_retry(once)

    def chat_json(self, messages, model=None, max_tokens=2048, task=""):
        """要求返回 JSON 对象。提示词里必须写明“输出 JSON”。解析失败抛 LLMError。"""
        text = self.chat(messages, model=model or self.model_fast, max_tokens=max_tokens,
                         json_mode=True, temperature=0.2, task=task)
        return parse_json_loose(text)

    # ---------- 流式 ----------
    def stream(self, messages, model=None, max_tokens=4096, temperature=None, should_stop=None, task=""):
        """逐块产出正文文本。开始出字之前的失败会重试；出字之后的失败直接抛出。"""
        body = self.build_body(messages, model, True, max_tokens, False, temperature)
        resp = self._with_retry(lambda: self._open(body))
        box = {}
        try:
            for piece in iter_sse_content(resp, box):
                if should_stop and should_stop():
                    raise StopRequested()
                yield piece
        except (LLMError, StopRequested):
            raise
        except Exception as e:  # noqa: BLE001
            raise translate_exception(e) from None
        finally:
            resp.close()
            if box.get("usage"):
                usage.record(task, body["model"], box["usage"])

    # ---------- 测试连接 ----------
    def test_connection(self):
        """对写作模型和轻活模型各发一条极短请求。返回 [(模型, 是否成功, 说明)]。"""
        results = []
        seen = set()
        for label, model in (("写作模型", self.model_write), ("轻活模型", self.model_fast)):
            if not model or model in seen:
                continue
            seen.add(model)
            t0 = time.time()
            try:
                old = self.retries
                self.retries = 0
                try:
                    self.chat([{"role": "user", "content": "回复“好”即可"}], model=model, max_tokens=8, task="测试连接")
                finally:
                    self.retries = old
                results.append({"label": label, "model": model, "ok": True,
                                "message": f"连接成功（{time.time() - t0:.1f} 秒）"})
            except LLMError as e:
                results.append({"label": label, "model": model, "ok": False,
                                "message": e.message, "detail": e.detail})
        return results


def iter_sse_content(resp, box=None):
    """解析 SSE：data: {...} 行，忽略 reasoning_content，遇到 [DONE] 结束。用量放进 box["usage"]。"""
    buf = b""
    while True:
        chunk = resp.readline()
        if not chunk:
            break
        buf = chunk.strip()
        if not buf or buf.startswith(b":"):
            continue
        if not buf.startswith(b"data:"):
            continue
        payload = buf[5:].strip()
        if payload == b"[DONE]":
            break
        try:
            obj = json.loads(payload.decode("utf-8", "replace"))
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("usage") and box is not None:
            box["usage"] = obj["usage"]
        if isinstance(obj, dict) and obj.get("error"):
            err = obj["error"]
            msg = err.get("message") if isinstance(err, dict) else str(err)
            raise LLMError("模型服务返回错误", _short(msg))
        for ch in obj.get("choices") or []:
            delta = ch.get("delta") or {}
            text = delta.get("content")
            if text:
                yield text


def parse_json_loose(text):
    """容忍 ```json 包裹或前后多余文字。"""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    try:
        return json.loads(text)
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except ValueError:
            pass
    raise LLMError("模型没有按要求返回 JSON", _short(text))
