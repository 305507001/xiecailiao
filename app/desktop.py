"""启动方式：
- app（默认）：独立程序窗口（pywebview：Mac 用系统 WebKit，Windows 用 Edge WebView2）。
  关闭窗口即退出。缺少窗口组件时自动退回 browser。
- browser：用默认浏览器打开（信创 Linux 源码运行默认就是这种）。页面上有“退出程序”按钮。
- server：只启动服务，不开窗口也不开浏览器（测试、自动打包检查用）。
"""
import base64
import os
import threading
import traceback
import webbrowser

from . import server, updater

stop_event = threading.Event()


class JsApi:
    """暴露给窗口里网页调用的接口（window.pywebview.api.xxx）。"""

    def __init__(self):
        self.window = None

    def save_file(self, filename, b64data):
        """弹出“存储为”对话框保存文件，返回保存路径；用户取消返回空字符串。"""
        import webview
        kind = webview.FileDialog.SAVE if hasattr(webview, "FileDialog") else webview.SAVE_DIALOG
        downloads = os.path.join(os.path.expanduser("~"), "Downloads")
        result = self.window.create_file_dialog(kind, directory=downloads if os.path.isdir(downloads) else "",
                                                save_filename=filename)
        if not result:
            return ""
        path = result if isinstance(result, str) else result[0]
        with open(path, "wb") as f:
            f.write(base64.b64decode(b64data))
        return path


def _open_window(url):
    import webview
    api = JsApi()
    win = webview.create_window("写材料助手", url, js_api=api, width=1320, height=900, min_size=(980, 640),
                                text_select=True, confirm_close=False)
    api.window = win
    gui = {"nt": "edgechromium"}.get(os.name)
    webview.start(gui=gui, private_mode=False)


def run(port=8765, mode="app"):
    httpd = server.create_server(port)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    print("写材料助手已启动：" + url, flush=True)

    if mode == "app":
        def close_windows():
            import webview
            for w in list(webview.windows):
                w.destroy()
        updater.request_exit = close_windows
        try:
            server.RUN_MODE = "app"
            _open_window(url)          # 阻塞到窗口关闭
            httpd.shutdown()
            return
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            print("无法打开程序窗口，改用浏览器打开。", flush=True)
            mode = "browser"

    server.RUN_MODE = mode
    server.on_quit = stop_event.set
    updater.request_exit = stop_event.set
    if mode == "browser":
        print("请不要关闭这个窗口；关闭窗口或点页面右上角“退出程序”即退出。", flush=True)
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        stop_event.wait()
    except KeyboardInterrupt:
        pass
    httpd.shutdown()
