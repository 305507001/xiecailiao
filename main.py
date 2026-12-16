"""写材料助手 启动入口。

    python main.py              独立窗口（默认）
    python main.py --browser    用浏览器打开
    python main.py --no-browser 只启动服务（测试用）
    python main.py --selftest   打开一个小窗口自检，退出码 0 表示独立窗口可用
"""
import argparse
import os
import sys


def _setup_output():
    """打包成无控制台程序时 sys.stdout/stderr 为空，输出写到 data/log.txt。"""
    if sys.stdout is None or sys.stderr is None:
        from app import paths
        log = open(os.path.join(paths.data_dir(), "log.txt"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log
    else:
        try:
            sys.stdout.reconfigure(encoding="utf-8")   # Windows 控制台中文
        except Exception:  # noqa: BLE001
            pass


def selftest():
    """真的打开一个小窗口，确认网页能加载出来后关闭。退出码 0 表示独立窗口可用。"""
    try:
        import webview
        if os.name == "nt":
            import clr  # noqa: F401  (pythonnet，Windows 窗口组件需要)
        ok = {"loaded": False}
        win = webview.create_window("写材料助手自检", html="<p>ok</p>", width=320, height=200)

        def check():
            ok["loaded"] = win.events.loaded.wait(40)
            win.destroy()

        webview.start(check, gui={"nt": "edgechromium"}.get(os.name))
        print("selftest loaded:", ok["loaded"], flush=True)
        return 0 if ok["loaded"] else 2
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="写材料助手")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--browser", action="store_true", help="用浏览器打开，不用独立窗口")
    parser.add_argument("--no-browser", action="store_true", help="只启动服务，不开窗口也不开浏览器")
    parser.add_argument("--data-dir", help="数据目录（默认是程序目录下的 data）")
    parser.add_argument("--selftest", action="store_true", help="检查窗口组件是否可用")
    args = parser.parse_args()
    if args.data_dir:
        os.environ["XCL_DATA_DIR"] = os.path.abspath(args.data_dir)
    _setup_output()
    if args.selftest:
        sys.exit(selftest())
    mode = "server" if args.no_browser else ("browser" if args.browser else "app")
    if sys.platform.startswith("linux") and not args.no_browser:
        mode = "browser"   # 信创 Linux 一般没有窗口组件，直接用浏览器
    from app.desktop import run
    run(port=args.port, mode=mode)
