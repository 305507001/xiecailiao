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


def data_dir():
    d = os.environ.get("XCL_DATA_DIR") or os.path.join(program_dir(), "data")
    os.makedirs(d, exist_ok=True)
    return d


def static_dir():
    return os.path.join(resource_dir(), "static")
