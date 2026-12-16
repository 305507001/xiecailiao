#!/bin/sh
# 信创 Linux（麒麟、统信 UOS）源码启动脚本
cd "$(dirname "$0")" || exit 1

if [ ! -f .venv/installed.ok ]; then
  echo "首次运行：正在准备运行环境（需要联网，约 1 到 3 分钟）……"
  if ! command -v python3 >/dev/null 2>&1; then
    echo "没有找到 python3，请先安装 Python 3.10 或更高版本。"; exit 1
  fi
  if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
    echo "Python 版本太低，需要 3.10 或更高版本。"; exit 1
  fi
  rm -rf .venv
  if ! python3 -m venv .venv; then
    echo "创建运行环境失败。请先安装 python3-venv（例如：sudo apt install python3-venv）。"; exit 1
  fi
  if ! .venv/bin/python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt; then
    echo "安装依赖失败，请检查网络后重新运行。"; exit 1
  fi
  touch .venv/installed.ok
fi

exec .venv/bin/python main.py "$@"
