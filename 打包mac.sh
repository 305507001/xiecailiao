#!/bin/sh
# 在 Mac 上打包成“写材料助手.app”（产物只能在 Mac 上运行；Windows 版用 打包exe.bat 或 GitHub 自动打包）
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "请先双击“启动.command”（或运行 ./启动.sh）完成首次安装，再运行本脚本。"; exit 1
fi
echo "正在安装打包工具……"
.venv/bin/python -c "import PyInstaller" 2>/dev/null || \
  .venv/bin/python -m pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller || exit 1

DOCX_DIR=$(.venv/bin/python -c 'import docx, os; print(os.path.dirname(docx.__file__))')
echo "正在打包，大约需要一两分钟……"
# --windowed：生成 .app，没有终端窗口；数据放在“文稿/写材料助手数据”（见 app/paths.py）
# docx/parts 那一行：python-docx 通过 docx/parts/../templates 找页脚模板，这个文件夹必须存在
rm -rf dist-mac build-mac
.venv/bin/python -m PyInstaller --noconfirm --clean --onedir --windowed \
  --name 写材料助手 \
  --icon "$(pwd)/assets/icon.icns" \
  --osx-bundle-identifier cn.local.xiecailiao \
  --distpath dist-mac --workpath build-mac --specpath build-mac \
  --collect-data jieba \
  --collect-data docx \
  --add-data "$DOCX_DIR/parts/__init__.py:docx/parts" \
  --add-data "$(pwd)/static:static" \
  --exclude-module tkinter \
  main.py || { echo "打包失败"; exit 1; }

rm -rf "dist-mac/写材料助手"          # onedir 的中间文件夹，.app 里已有一份
echo "打包完成：dist-mac/写材料助手.app ，双击即可，也可以拖进“应用程序”文件夹。"
