"""启动方式：
- app（默认）：独立程序窗口（pywebview：Mac 用系统 WebKit，Windows 用 Edge WebView2）。
  关闭窗口即退出。缺少窗口组件时自动退回 browser；窗口 45 秒还没加载出来，也会再用浏览器打开一份。
- browser：用默认浏览器打开（信创 Linux 源码运行默认就是这种）。页面上有“退出程序”按钮。
- server：只启动服务，不开窗口也不开浏览器（测试、自动打包检查用）。

启动过程写到 data/startup.log（每次启动覆盖），出问题时看它就知道卡在哪一步。
"""
import base64
import datetime
import os
import platform
import sys
import threading
import time
import traceback
import webbrowser

from . import paths, server, updater
from .version import __version__

stop_event = threading.Event()
WINDOW_TIMEOUT = 45
_t0 = time.time()


def log(msg):
    line = f"{datetime.datetime.now():%H:%M:%S} +{time.time() - _t0:5.1f}s  {msg}"
    try:
        print(line, flush=True)
    except Exception:  # noqa: BLE001
        pass
    try:
        with open(os.path.join(paths.data_dir(), "startup.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def _reset_log():
    try:
        with open(os.path.join(paths.data_dir(), "startup.log"), "w", encoding="utf-8") as f:
            f.write(f"写材料助手 {__version__}  {platform.platform()}  Python {platform.python_version()}"
                    f"  frozen={getattr(sys, 'frozen', False)}\n")
    except OSError:
        pass


class JsApi:
    """暴露给窗口里网页调用的接口（window.pywebview.api.xxx）。

    注意：pywebview 会把这个对象上所有“不以下划线开头”的属性逐层展开给网页。
    窗口对象必须放在下划线开头的属性里，否则在 Windows 上会展开整个系统组件对象树，程序卡死（未响应）。
    """

    def __init__(self):
        self._window = None

    def save_file(self, filename, b64data):
        """弹出“存储为”对话框保存文件，返回保存路径；用户取消返回空字符串。"""
        import webview
        kind = webview.FileDialog.SAVE if hasattr(webview, "FileDialog") else webview.SAVE_DIALOG
        downloads = os.path.join(os.path.expanduser("~"), "Downloads")
        result = self._window.create_file_dialog(kind, directory=downloads if os.path.isdir(downloads) else "",
                                                 save_filename=filename)
        if not result:
            return ""
        path = result if isinstance(result, str) else result[0]
        with open(path, "wb") as f:
            f.write(base64.b64decode(b64data))
        return path


def _gui():
    return {"nt": "edgechromium"}.get(os.name)


def _create_window(url, title="写材料助手", **kw):
    import webview
    api = JsApi()
    opts = dict(js_api=api, width=1320, height=900, min_size=(980, 640), text_select=True, confirm_close=False)
    opts.update(kw)
    win = webview.create_window(title, url, **opts)
    api._window = win
    win.events.loaded += lambda: log("窗口页面加载完成")
    return win


def run(port=8765, mode="app"):
    _reset_log()
    log(f"启动，方式：{mode}")
    httpd = server.create_server(port)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    log("本地服务已启动：" + url)

    fallback = threading.Event()
    if mode == "app":
        def close_windows():
            import webview
            for w in list(webview.windows):
                w.destroy()
        updater.request_exit = close_windows
        try:
            server.RUN_MODE = "app"
            import webview
            log("窗口组件已载入，正在打开窗口")
            win = _create_window(url)

            def watchdog():
                if not win.events.loaded.wait(WINDOW_TIMEOUT):
                    log(f"窗口 {WINDOW_TIMEOUT} 秒还没加载出来，改用浏览器打开")
                    fallback.set()
                    server.RUN_MODE = "browser"
                    server.on_quit = stop_event.set
                    webbrowser.open(url)
            threading.Thread(target=watchdog, daemon=True).start()
            webview.start(gui=_gui(), private_mode=False)   # 阻塞到窗口关闭
            log("窗口已关闭")
            if not fallback.is_set():
                httpd.shutdown()
                return
            mode = "browser"     # 已改用浏览器：窗口关掉后继续服务浏览器页面
        except Exception:  # noqa: BLE001
            log("无法打开程序窗口，改用浏览器打开：\n" + traceback.format_exc())
            mode = "browser"
            webbrowser.open(url)

    server.RUN_MODE = mode
    server.on_quit = stop_event.set
    updater.request_exit = stop_event.set
    if mode == "browser" and not fallback.is_set():
        log("用浏览器打开")
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        stop_event.wait()
    except KeyboardInterrupt:
        pass
    log("退出")
    httpd.shutdown()


def selftest():
    """按真实启动流程自检：起本地服务 → 打开带接口的窗口 → 加载真实页面 → 确认网页能调用接口。
    退出码 0 表示独立窗口可用。"""
    _reset_log()
    log("自检开始")
    try:
        import webview
        if os.name == "nt":
            import clr  # noqa: F401  (pythonnet，Windows 窗口组件需要)
        httpd = server.create_server(0)
        url = f"http://127.0.0.1:{httpd.server_address[1]}/"
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        win = _create_window(url, title="写材料助手自检", width=1000, height=700)
        result = {"ok": False, "detail": ""}

        def check():
            if not win.events.loaded.wait(40):
                result["detail"] = "页面 40 秒没加载出来"
            else:
                js = ("!!(window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_file"
                      " === 'function') && !!document.querySelector('#hero-input')")
                for _ in range(40):
                    try:
                        if win.evaluate_js(js):
                            result["ok"] = True
                            break
                    except Exception as e:  # noqa: BLE001
                        result["detail"] = repr(e)
                    time.sleep(0.5)
                if not result["ok"]:
                    result["detail"] = result["detail"] or "网页里拿不到程序接口"
            win.destroy()

        webview.start(check, gui=_gui(), private_mode=False)
        httpd.shutdown()
        log(f"自检结果：{'通过' if result['ok'] else '失败 ' + result['detail']}")
        print("selftest loaded:", result["ok"], result["detail"], flush=True)
        return 0 if result["ok"] else 2
    except Exception:  # noqa: BLE001
        log("自检出错：\n" + traceback.format_exc())
        return 1
