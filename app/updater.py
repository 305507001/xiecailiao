"""在线更新（GitHub Releases）。

流程：检查 → 下载本平台的安装包 → 用 SHA256SUMS.txt 校验 → 生成替换脚本 → 程序退出 → 脚本替换文件并重新打开。
- 发布包：xiecailiao-mac.zip（里面是 写材料助手.app）、xiecailiao-windows.zip（里面是 写材料助手 文件夹）、
  xiecailiao-setup.exe（Windows 安装程序；安装版用它静默升级，解压版用 zip 替换）。
- 数据不受影响：Mac 数据在“文稿/写材料助手数据”，Windows 数据在 exe 旁的 data（安装包里没有 data）。
- 只有打包好的程序能自动替换；源码运行请用 git pull。
- 走系统代理（urllib 自动读取系统代理设置）。
- 仓库私有时需要只读令牌：环境变量 XCL_GITHUB_TOKEN，或打包时生成的 app/_update_token.py（不进仓库）。
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import paths
from .llm import ssl_context
from .version import GITHUB_REPO, __version__

API = os.environ.get("XCL_UPDATE_API") or "https://api.github.com"
ASSETS = {"darwin": "xiecailiao-mac.zip", "win32": "xiecailiao-windows.zip"}
SETUP_ASSET = "xiecailiao-setup.exe"   # Windows 安装版用安装程序静默升级
SUMS = "SHA256SUMS.txt"

_lock = threading.Lock()
state = {"phase": "idle", "done": 0, "total": 0, "message": "", "release": None, "file": ""}
request_exit = None   # 由 desktop.run 设置：让程序退出


def _token():
    t = os.environ.get("XCL_GITHUB_TOKEN")
    if t:
        return t.strip()
    try:
        from . import _update_token  # noqa: PLC0415  打包时可选生成
        return getattr(_update_token, "TOKEN", "").strip()
    except ImportError:
        return ""


class _StripAuthRedirect(urllib.request.HTTPRedirectHandler):
    """GitHub 下载会跳转到存储服务器，跳转后不能再带令牌，否则会被拒。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            new.headers.pop("Authorization", None)
            new.unredirected_hdrs.pop("Authorization", None)
        return new


_opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl_context()), _StripAuthRedirect())


def _open(url, accept="application/vnd.github+json", timeout=20):
    headers = {"Accept": accept, "User-Agent": "xiecailiao-updater", "X-GitHub-Api-Version": "2022-11-28"}
    if _token():
        headers["Authorization"] = "Bearer " + _token()
    return _opener.open(urllib.request.Request(url, headers=headers), timeout=timeout)


def _net_error(e):
    if isinstance(e, urllib.error.HTTPError):
        if e.code == 404:
            return "GitHub 上还没有发布版本（如果仓库是私有的，需要访问令牌）"
        if e.code in (401, 403):
            return f"GitHub 拒绝访问（代码 {e.code}），可能是访问令牌无效或请求太频繁，稍后再试"
        return f"GitHub 返回错误（代码 {e.code}）"
    return "连不上 GitHub（国内访问 GitHub 不稳定），请稍后重试，或打开代理软件后再试"


def parse_version(v):
    nums = re.findall(r"\d+", v or "")
    return tuple(int(x) for x in nums[:3]) + (0,) * (3 - len(nums[:3]))


def can_apply():
    return getattr(sys, "frozen", False) and sys.platform in ASSETS


def current_app_path():
    """Mac：xxx.app 的路径；Windows：exe 所在文件夹。"""
    exe = os.path.abspath(sys.executable)
    if sys.platform == "darwin":
        i = exe.find(".app/Contents/MacOS")
        return exe[:i + 4] if i > 0 else ""
    return os.path.dirname(exe)


def installed_windows():
    """用安装程序装的（目录里有卸载程序 unins000.exe）。"""
    return sys.platform == "win32" and getattr(sys, "frozen", False) and \
        os.path.exists(os.path.join(current_app_path(), "unins000.exe"))


def wanted_asset(assets):
    if installed_windows() and SETUP_ASSET in assets:
        return assets[SETUP_ASSET]
    return assets.get(ASSETS.get(sys.platform, ""))


def work_dir():
    d = os.path.join(paths.data_dir(), "update")
    os.makedirs(d, exist_ok=True)
    return d


# ---------------- 检查 ----------------
FORCE_MARK = "[必须更新]"     # 发版说明（标签说明）里写上这个标记，弹窗就不给“稍后再说”


def _forced(rel):
    """从当前版本到最新版之间，只要有一个版本标了“必须更新”就算。"""
    if FORCE_MARK in (rel.get("body") or ""):
        return True
    try:
        with _open(f"{API}/repos/{GITHUB_REPO}/releases?per_page=30") as r:
            rels = json.loads(r.read().decode("utf-8"))
        return any(FORCE_MARK in (x.get("body") or "") and parse_version(x.get("tag_name")) > parse_version(__version__)
                   for x in rels)
    except Exception:  # noqa: BLE001  查不到就按普通更新处理
        return False


def check():
    info = {"current": __version__, "can_apply": can_apply(), "repo": GITHUB_REPO}
    try:
        with _open(f"{API}/repos/{GITHUB_REPO}/releases/latest") as r:
            rel = json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        return dict(info, ok=False, message=_net_error(e))
    tag = rel.get("tag_name") or ""
    assets = {a.get("name"): a for a in rel.get("assets") or []}
    asset = wanted_asset(assets)
    has = parse_version(tag) > parse_version(__version__)
    release = {"tag": tag, "name": rel.get("name") or tag, "notes": (rel.get("body") or "").replace(FORCE_MARK, "").strip(),
               "published_at": rel.get("published_at") or "",
               "asset": {"name": asset["name"], "size": asset.get("size") or 0, "url": asset["url"]} if asset else None,
               "sums_url": assets[SUMS]["url"] if SUMS in assets else ""}
    with _lock:
        if state["phase"] in ("idle", "error"):
            state["release"] = release
    msg = ("发现新版本 " + tag) if has else ("已经是最新版本（" + __version__ + "）")
    if has and not asset:
        msg += "，但还没有本系统的安装包"
    has_update = has and bool(asset)
    return dict(info, ok=True, has_update=has_update, forced=has_update and _forced(rel), latest=tag,
                release=release, message=msg)


# ---------------- 下载 ----------------
def start_download():
    with _lock:
        if state["phase"] == "downloading":
            return status()
        rel = state.get("release")
        if not rel or not rel.get("asset"):
            raise ValueError("请先检查更新")
        state.update(phase="downloading", done=0, total=rel["asset"]["size"], message="正在下载……", file="")
    threading.Thread(target=_download, args=(rel,), daemon=True).start()
    return status()


def _download(rel):
    target = os.path.join(work_dir(), rel["asset"]["name"])
    try:
        expected = ""
        if rel.get("sums_url"):
            with _open(rel["sums_url"], accept="application/octet-stream") as r:
                for line in r.read().decode("utf-8", "replace").splitlines():
                    parts = line.split()
                    if len(parts) == 2 and parts[1].lstrip("*") == rel["asset"]["name"]:
                        expected = parts[0].lower()
        if not expected:
            raise ValueError("发布里缺少校验文件，为安全起见不安装")
        h = hashlib.sha256()
        with _open(rel["asset"]["url"], accept="application/octet-stream", timeout=60) as r, open(target + ".part", "wb") as f:
            total = int(r.headers.get("Content-Length") or 0) or state["total"]
            with _lock:
                state["total"] = total
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                with _lock:
                    state["done"] += len(chunk)
        if h.hexdigest() != expected:
            os.remove(target + ".part")
            raise ValueError("下载的文件校验不一致（可能网络中断），请重试")
        os.replace(target + ".part", target)
        with _lock:
            state.update(phase="ready", file=target, message="下载完成，可以安装")
    except ValueError as e:
        with _lock:
            state.update(phase="error", message=str(e))
    except Exception as e:  # noqa: BLE001
        with _lock:
            state.update(phase="error", message=_net_error(e))


def status():
    with _lock:
        s = dict(state)
    s["current"] = __version__
    return s


# ---------------- 安装：生成脚本，程序退出后替换 ----------------
MAC_SCRIPT = r'''#!/bin/sh
PID={pid}
ZIP="{zip}"
APP="{app}"
WORK="{work}"
exec >>"$WORK/update.log" 2>&1
echo "== $(date) 开始更新"
rm -rf "$WORK/x" && mkdir -p "$WORK/x"
ditto -x -k "$ZIP" "$WORK/x" || {{ echo "解压失败"; open "$APP"; exit 1; }}
NEWAPP=$(find "$WORK/x" -maxdepth 2 -name "*.app" -type d | head -1)
[ -d "$NEWAPP" ] || {{ echo "安装包里没有 .app"; open "$APP"; exit 1; }}
n=0; while kill -0 $PID 2>/dev/null && [ $n -lt 120 ]; do sleep 0.5; n=$((n+1)); done
rm -rf "$APP.old"
if mv "$APP" "$APP.old" && ditto "$NEWAPP" "$APP"; then
  rm -rf "$APP.old"; echo "替换成功"
else
  echo "替换失败，恢复旧版"; rm -rf "$APP"; mv "$APP.old" "$APP"
fi
xattr -dr com.apple.quarantine "$APP" 2>/dev/null
rm -rf "$WORK/x" "$ZIP"
open "$APP"
'''

# 两个脚本共用：等程序及同目录下的其他进程都退出
_WAIT_PS = '''for ($i = 0; $i -lt 120 -and (Get-Process -Id $procId -ErrorAction SilentlyContinue); $i++) {{ Start-Sleep -Milliseconds 500 }}
for ($i = 0; $i -lt 40; $i++) {{
  $left = Get-Process -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -and $_.Path.StartsWith($dir, [System.StringComparison]::OrdinalIgnoreCase) }}
  if (-not $left) {{ break }}
  "等待仍在运行的进程：$(($left | ForEach-Object {{ $_.ProcessName }}) -join ', ')"
  Start-Sleep -Milliseconds 500
}}
Start-Sleep -Seconds 2
'''

_FAIL_PS = '''function Show-Fail([string]$msg, [string]$file) {{
  "失败：$msg"
  Add-Type -AssemblyName PresentationFramework
  [System.Windows.MessageBox]::Show("写材料助手的自动更新没有完成：$msg`n`n请双击运行接下来打开的文件夹里的安装程序完成更新（范文库、设置等数据不会丢失）。", "写材料助手") | Out-Null
  if ($file -and (Test-Path $file)) {{ Start-Process explorer.exe "/select,`"$file`"" }}
}}
function Test-Complete {{ (Test-Path (Join-Path $dir '_internal\\base_library.zip')) -and (Test-Path (Join-Path $dir $exe)) }}
'''

# 解压版：新文件先解压到临时目录；旧的 _internal 先改名备份，复制失败就还原，保证旧版不被弄坏
WIN_SCRIPT = '''$procId = {pid}
$zip = '{zip}'
$dir = '{app}'
$work = '{work}'
$exe = '{exe}'
Start-Transcript -Path (Join-Path $work 'update.log') -Append | Out-Null
''' + _FAIL_PS + '''try {{
  $x = Join-Path $work 'x'
  if (Test-Path $x) {{ Remove-Item $x -Recurse -Force }}
  # 不用 Expand-Archive：部分 Windows 上它会报“找不到 ExtractToDirectory 的重载”（实测）
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  [System.IO.Compression.ZipFile]::ExtractToDirectory($zip, $x)
  $new = Get-ChildItem $x -Recurse -Filter $exe | Select-Object -First 1
  if (-not $new) {{ throw "安装包里没有 $exe" }}
''' + _WAIT_PS + '''  $internal = Join-Path $dir '_internal'
  $old = Join-Path $dir '_internal.old'
  if (Test-Path $old) {{ Remove-Item $old -Recurse -Force -ErrorAction SilentlyContinue }}
  Rename-Item $internal '_internal.old'          # 改名失败（文件被占用）就直接进 catch，旧版原封不动
  try {{
    Copy-Item (Join-Path $new.DirectoryName '*') $dir -Recurse -Force
    if (-not (Test-Complete)) {{ throw "新文件不完整" }}
  }} catch {{
    if (Test-Path $internal) {{ Remove-Item $internal -Recurse -Force -ErrorAction SilentlyContinue }}
    Rename-Item $old '_internal'
    throw
  }}
  Remove-Item $old -Recurse -Force -ErrorAction SilentlyContinue
  Remove-Item $x -Recurse -Force -ErrorAction SilentlyContinue
  Remove-Item $zip -Force -ErrorAction SilentlyContinue
  "替换成功"
}} catch {{
  "更新失败：$_"
}}
Stop-Transcript | Out-Null
Start-Process (Join-Path $dir $exe)
'''

# 安装版：安装程序直接覆盖（不先删旧文件）；装完检查文件完整，不完整就重试，最多 3 次；
# 仍不行就弹窗提示用户手动运行安装程序（安装程序保留在 data\\update 里）。
WIN_SETUP_SCRIPT = '''$procId = {pid}
$setup = '{zip}'
$dir = '{app}'
$work = '{work}'
$exe = '{exe}'
Start-Transcript -Path (Join-Path $work 'update.log') -Append | Out-Null
''' + _FAIL_PS + _WAIT_PS + '''$ok = $false
for ($try = 1; $try -le 3 -and -not $ok; $try++) {{
  $log = Join-Path $work "setup-$try.log"
  $p = Start-Process -FilePath $setup -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',('/DIR="' + $dir + '"'),('/LOG="' + $log + '"') -Wait -PassThru
  $ok = ($p.ExitCode -eq 0) -and (Test-Complete)
  "第 $try 次安装：退出码 $($p.ExitCode)，文件完整：$(Test-Complete)"
  if (-not $ok) {{ Start-Sleep -Seconds 5 }}
}}
Stop-Transcript | Out-Null
if ($ok) {{
  Remove-Item $setup -Force -ErrorAction SilentlyContinue
  Start-Process (Join-Path $dir $exe)
}} elseif (Test-Complete) {{
  Show-Fail "安装程序没有正常结束" $setup
  Start-Process (Join-Path $dir $exe)
}} else {{
  Show-Fail "程序文件没有装全" $setup
}}
'''


def apply():
    with _lock:
        if state["phase"] != "ready" or not os.path.exists(state["file"]):
            raise ValueError("还没有下载好更新")
        zip_path = state["file"]
        state.update(phase="applying", message="正在安装，程序会自动重新打开……")
    if not can_apply():
        with _lock:
            state.update(phase="ready", message="源码运行的程序不能自动替换，请用 git pull 更新")
        raise ValueError("源码运行的程序不能自动替换，请用 git pull 更新")
    work = work_dir()
    app = current_app_path()
    if sys.platform == "darwin":
        script = os.path.join(work, "apply.sh")
        with open(script, "w", encoding="utf-8") as f:
            f.write(MAC_SCRIPT.format(pid=os.getpid(), zip=zip_path, app=app, work=work))
        subprocess.Popen(["/bin/sh", script], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    else:
        script = os.path.join(work, "apply.ps1")
        q = lambda p: p.replace("'", "''")  # noqa: E731  PowerShell 单引号转义
        tpl = WIN_SETUP_SCRIPT if zip_path.lower().endswith(".exe") else WIN_SCRIPT
        with open(script, "w", encoding="utf-8-sig") as f:
            f.write(tpl.format(pid=os.getpid(), zip=q(zip_path), app=q(app), work=q(work),
                                      exe=q(os.path.basename(sys.executable))))
        # 注意：不能加 DETACHED_PROCESS（0x8），否则 PowerShell 根本不会运行（在 Windows 上实测）。
        # CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW：隐藏运行，程序退出后它继续执行。
        flags = 0x00000200 | 0x08000000
        log = open(os.path.join(work, "update-spawn.log"), "ab")
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                          "-File", script], creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    # 稍等让前端收到回应，再退出
    threading.Thread(target=_exit_soon, daemon=True).start()
    return {"ok": True, "message": "正在安装，程序会自动重新打开……"}


def _exit_soon():
    time.sleep(1.0)
    if request_exit:
        try:
            request_exit()
        except Exception:  # noqa: BLE001
            pass
    time.sleep(3.0)
    os._exit(0)
