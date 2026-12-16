#!/bin/sh
# 在 Mac 上打包（产物只能在 Mac 上运行；Windows 版用 打包exe.bat 或 GitHub 自动打包）
cd "$(dirname "$0")" || exit 1
if [ ! -f .venv/installed.ok ] && [ ! -x .venv/bin/python ]; then
  echo "请先运行 ./启动.sh 完成首次安装，再运行本脚本。"; exit 1
fi
echo "正在安装打包工具……"
.venv/bin/python -c "import PyInstaller" 2>/dev/null || \
  .venv/bin/python -m pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller || exit 1

DOCX_DIR=$(.venv/bin/python -c 'import docx, os; print(os.path.dirname(docx.__file__))')
echo "正在打包，大约需要一两分钟……"
# --onedir 启动快；data 目录（含密钥 config.json）绝不打进去
# docx/parts 那一行：python-docx 通过 docx/parts/../templates 找页脚模板，这个文件夹必须存在
.venv/bin/python -m PyInstaller --noconfirm --clean --onedir --console \
  --name 写材料助手 \
  --distpath dist-mac --workpath build-mac --specpath build-mac \
  --collect-data jieba \
  --collect-data docx \
  --add-data "$DOCX_DIR/parts/__init__.py:docx/parts" \
  --add-data "$(pwd)/static:static" \
  --exclude-module tkinter \
  main.py || { echo "打包失败"; exit 1; }

rm -rf "dist-mac/写材料助手/data" "dist-mac/写材料助手/_internal/data"
cp README.md "dist-mac/写材料助手/使用说明.md"
# 双击即可启动（会打开“终端”窗口，使用期间不要关闭）
cat > "dist-mac/写材料助手/双击启动.command" <<'INNER'
#!/bin/sh
cd "$(dirname "$0")" && exec ./写材料助手
INNER
chmod +x "dist-mac/写材料助手/双击启动.command"
echo "打包完成：dist-mac/写材料助手 ，双击里面的“双击启动.command”。"
