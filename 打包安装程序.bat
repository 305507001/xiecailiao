@echo off
chcp 936 >nul
cd /d "%~dp0"
title 打包安装程序 写材料助手
if not exist "dist\写材料助手\写材料助手.exe" (
  echo 请先运行“打包exe.bat”生成程序文件夹，再运行本文件。
  pause
  exit /b 1
)
set "ISCC="
for %%P in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe") do if exist %%P set "ISCC=%%~P"
if "%ISCC%"=="" for /f "delims=" %%I in ('where iscc 2^>nul') do set "ISCC=%%I"
if "%ISCC%"=="" goto noinno

rem 安装界面的中文语言文件：优先用 Inno Setup 自带的，没有就从 Inno Setup 官方仓库下载
if not exist "installer\ChineseSimplified.isl" (
  for %%D in ("%ISCC%") do if exist "%%~dpDLanguages\ChineseSimplified.isl" copy /y "%%~dpDLanguages\ChineseSimplified.isl" "installer\" >nul
)
if not exist "installer\ChineseSimplified.isl" (
  echo 正在下载安装界面的中文语言文件……
  curl -sSfL -o "installer\ChineseSimplified.isl" https://raw.githubusercontent.com/jrsoftware/issrc/main/Files/Languages/ChineseSimplified.isl
  if errorlevel 1 curl -sSfL -o "installer\ChineseSimplified.isl" https://raw.githubusercontent.com/jrsoftware/issrc/main/Files/Languages/Unofficial/ChineseSimplified.isl
)
if exist "installer\ChineseSimplified.isl" for %%F in ("installer\ChineseSimplified.isl") do if %%~zF LSS 1000 del "installer\ChineseSimplified.isl"
if not exist "installer\ChineseSimplified.isl" echo 没有拿到中文语言文件，安装界面将显示英文。

set VER=
for /f "delims=" %%V in ('call ".venv\Scripts\python.exe" -c "from app.version import __version__ as v; print(v)"') do set VER=%%V
if "%VER%"=="" set VER=1.0.0
echo 正在生成安装程序（版本 %VER%）……
"%ISCC%" /Qp /DMyAppVersion=%VER% "installer\xiecailiao.iss"
if errorlevel 1 goto fail
echo.
echo 完成：dist-installer\xiecailiao-setup.exe
echo 发给别人时可以改名为“写材料助手-安装.exe”。
pause
exit /b 0

:noinno
echo 没有找到 Inno Setup 6。请先从官网 https://jrsoftware.org/isdl.php 下载安装，再运行本文件。
pause
exit /b 1

:fail
echo 生成安装程序失败，请查看上面的错误信息。
pause
exit /b 1
