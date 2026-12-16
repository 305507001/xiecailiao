@echo off
chcp 936 >nul
cd /d "%~dp0"
title 写材料助手
if exist ".venv\installed.ok" goto run

echo ============================================
echo   首次运行：正在准备运行环境
echo   需要联网，大约 1 到 3 分钟，请耐心等待……
echo ============================================
set PY=
where py >nul 2>nul
if not errorlevel 1 set PY=py -3
if "%PY%"=="" (
  where python >nul 2>nul
  if not errorlevel 1 set PY=python
)
if "%PY%"=="" goto nopython
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 goto nopython

if exist ".venv" rmdir /s /q ".venv"
%PY% -m venv .venv
if not exist ".venv\Scripts\python.exe" goto nopython
".venv\Scripts\python.exe" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
if errorlevel 1 goto pipfail
echo ok> ".venv\installed.ok"

:run
rem 源码方式运行：打开程序窗口；这个黑窗口用来显示运行信息，关闭程序窗口后自动结束
".venv\Scripts\python.exe" main.py
echo.
echo 程序已退出。
pause
exit /b 0

:nopython
echo.
echo 没有找到 Python 3.10 或更高版本。
echo 请先安装 Python：安装时务必勾选“Add Python to PATH”，装好后重新双击本文件。
echo 也可以请信息中心同事安装，或直接使用打包好的 exe 版本。
pause
exit /b 1

:pipfail
echo.
echo 安装依赖失败，请检查网络连接后重新双击本文件。
pause
exit /b 1
