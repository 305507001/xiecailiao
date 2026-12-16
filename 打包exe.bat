@echo off
chcp 936 >nul
cd /d "%~dp0"
title 打包 写材料助手
if not exist ".venv\installed.ok" (
  echo 请先双击“启动.bat”完成首次安装，再运行本文件。
  pause
  exit /b 1
)
echo 正在安装打包工具……
".venv\Scripts\python.exe" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller
if errorlevel 1 goto fail

echo 正在打包，大约需要几分钟……
rem 说明：--onedir 启动快、杀毒软件误报少；--noconsole 不出黑窗口，双击直接打开程序窗口
rem data 目录（含密钥 config.json）绝不打进去
rem docx\parts 那一行：python-docx 通过 docx\parts\..\templates 找页脚模板，这个文件夹必须存在
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onedir --noconsole ^
  --name 写材料助手 ^
  --icon "assets\icon.ico" ^
  --collect-data jieba ^
  --collect-data docx ^
  --add-data ".venv\Lib\site-packages\docx\parts\__init__.py;docx\parts" ^
  --add-data "static;static" ^
  --exclude-module tkinter ^
  main.py
if errorlevel 1 goto fail

rem 双保险：确保产物里没有 data 目录
if exist "dist\写材料助手\data" rmdir /s /q "dist\写材料助手\data"
if exist "dist\写材料助手\_internal\data" rmdir /s /q "dist\写材料助手\_internal\data"
copy /y "README.md" "dist\写材料助手\使用说明.md" >nul

echo.
echo 打包完成！产物在 dist\写材料助手 文件夹，
echo 把整个文件夹拷给使用者，双击里面的“写材料助手.exe”即可打开程序窗口。
pause
exit /b 0

:fail
echo.
echo 打包失败，请查看上面的错误信息。
pause
exit /b 1
