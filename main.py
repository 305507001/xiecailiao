"""写材料助手 启动入口。双击“启动.bat”或运行 python main.py。"""
import argparse
import sys

if __name__ == "__main__":
    # Windows 控制台中文输出
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    parser = argparse.ArgumentParser(description="写材料助手")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="启动时不自动打开浏览器")
    parser.add_argument("--data-dir", help="数据目录（默认是程序目录下的 data）")
    args = parser.parse_args()
    if args.data_dir:
        import os
        os.environ["XCL_DATA_DIR"] = os.path.abspath(args.data_dir)
    from app.server import main
    main(open_browser=not args.no_browser, port=args.port)
