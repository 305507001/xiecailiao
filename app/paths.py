"""程序目录、数据目录、静态文件目录的定位。

- 源码运行：程序目录 = 项目根目录（app/ 的上一级）。
- PyInstaller 打包后：程序目录 = exe 所在目录；静态文件在 sys._MEIPASS 里。
- 测试时可用环境变量 XCL_DATA_DIR 指定数据目录。
"""
import os
import sys


def program_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_dir():
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", program_dir())
    return program_dir()


def _mac_app_bundle():
    """打包成 Mac .app 时，可执行文件在 xxx.app/Contents/MacOS 里。"""
    exe = os.path.abspath(sys.executable)
    return getattr(sys, "frozen", False) and sys.platform == "darwin" and ".app/Contents/MacOS" in exe


def data_dir():
    if os.environ.get("XCL_DATA_DIR"):
        d = os.environ["XCL_DATA_DIR"]
    elif _mac_app_bundle():
        # .app 可能放在“应用程序”里，不可写也不便备份，数据放到“文稿/写材料助手数据”
        d = os.path.join(os.path.expanduser("~"), "Documents", "写材料助手数据")
    else:
        d = os.path.join(program_dir(), "data")
    os.makedirs(d, exist_ok=True)
    return d


def static_dir():
    return os.path.join(resource_dir(), "static")
