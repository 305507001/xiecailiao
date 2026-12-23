# 写材料助手 开发说明

## 架构

```
main.py              启动入口（--port / --no-browser / --data-dir）
app/
  paths.py           程序目录、data 目录、静态文件目录（兼容 PyInstaller）
  config.py          data/config.json 读写，默认值、预设
  llm.py             OpenAI 兼容客户端（urllib）：流式/非流式、超时、重试 2 次、错误翻译成人话
  web.py             极简 Web 框架（标准库 http.server）：路由、JSON、NDJSON 流、本机校验
  server.py          全部接口路由
  db.py              SQLite（data/xcl.db），表结构见 SCHEMA
  tokenizer.py       jieba 分词 + 公文停用词
  splitter.py        按公文层级标题切块（一、/（一）/1./（1）），开头、结尾识别
  library.py         导入（docx/pdf/txt）、自动打标签（模型 JSON + 规则兜底）、去重、增删改
  search.py          BM25（篇级 + 段级），时间权重 × 质量权重，Retriever 接口
  writer.py          提示词（硬规则）、提纲、分段写
  chat.py            对话式写作：一句话理解需求、判断每句话的意图、改提纲、问答（都有规则兜底）
  checker.py         核对：过时提法、数字日期、占位符、模型列出需核实表述
  stylecard.py       风格卡
  terms.py           提法库，txt/csv/xlsx 导入（xlsx 用 zipfile 直接解析）
  generations.py     定稿回库、训练数据 JSONL
  docx_export.py     公文格式 Word（GB/T 9704-2012）
static/              前端：index.html + app.js + style.css（无任何 CDN）
tests/               单元/流程测试，mock_llm.py 是模拟接口
```

依赖：`python-docx`、`pypdf`、`jieba`、`truststore`，Windows/Mac 另有 `pywebview`（见 requirements.txt），运行时不下载任何模型。

### 启动方式（app/desktop.py）

- **app（默认，Windows/Mac）**：本地服务在后台线程运行，pywebview 打开独立窗口加载 `http://127.0.0.1:端口/`（Mac 用系统 WebKit，Windows 用 Edge WebView2），关窗口即退出。窗口里导出文件走 `window.pywebview.api.save_file` 弹“存储为”对话框。
- **browser**（`--browser`；Linux 默认；窗口打不开时自动退回）：默认浏览器打开，页面右上角“退出程序”调用 `/api/quit`。
- **server**（`--no-browser`）：只启动服务，测试和自动打包检查用。
- `--selftest`：真的打开一个小窗口，网页加载成功后关闭，退出码 0 表示独立窗口可用（GitHub 打包时会跑）。
- 打包成无控制台程序时输出写到 `data/log.txt`。Mac .app 的数据目录是 `~/Documents/写材料助手数据`（.app 可能在“应用程序”里，不可写）。

### 接口一览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | /api/config | 读/存配置 |
| POST | /api/test_connection | 用页面当前填写值测试两个模型 |
| POST | /api/import | 请求体为文件原始字节；X-Filename / X-Doc-Type / X-Good / X-Final 请求头（URL 编码） |
| GET | /api/docs, /api/docs/{id} | 列表（doc_type/year/flag/q 筛选）、详情 |
| POST/DELETE | /api/docs/{id} | 改标签 / 删除 |
| POST | /api/search | 篇级检索 |
| POST | /api/outline, /api/section | 流式（NDJSON：{stage}/{t}/{done}/{error}）；section 可带 instruction + current_text 按意见重写 |
| POST | /api/parse_outline | 提纲拆成写作部分 |
| POST | /api/chat/start | 一句话 → 写作要求（类型、标题、场合、字数） |
| POST | /api/chat/route | 判断用户这句话要做什么：revise_outline / rewrite_part / rewrite_all / add_material / chat |
| POST | /api/outline/revise, /api/chat/reply | 流式：按意见改提纲、问答 |
| POST | /api/extract_text | 添加素材：从 docx/pdf/txt 取文字（不入库） |
| POST | /api/revise_selection | 流式：批注修改，只改写选中的文字（前端算选区在段落中的位置，“采用”后原位替换） |
| POST | /api/check | 核对 |
| POST | /api/export_docx | 导出 Word |
| GET/POST | /api/stylecards, /api/stylecards/save, /api/stylecards/generate | 风格卡 |
| GET/POST/DELETE | /api/terms, /api/terms/import | 提法库 |
| POST | /api/finalize | 定稿回库 |
| GET | /api/export_jsonl | 训练数据 |

“停止”：前端中断 fetch，服务端写流时遇到断开，关闭生成器，随之关闭对模型的连接。

## 跑测试

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows：.venv\Scripts\pip
.venv/bin/python -W ignore -m unittest discover -s tests -t .
```

- 所有测试都用 `tests/mock_llm.py` 模拟接口，不消耗真实额度。模拟接口按密钥模拟错误（bad-key→401、no-money→402、too-fast→429、slow→超时、flaky→首次 500），按提示词里的“任务：xxx”返回固定内容；流式时会先发 reasoning_content，用来验证被忽略。
- 测试数据目录是临时目录（环境变量 `XCL_DATA_DIR`），不会碰 `data/`。
- 样例稿子在 `tests/samples/`（虚构）。
- `test_4_docx` 会在 `tests/output/` 留两份示例 docx（两种字体方案），供人工打开检查排版。

手动点界面时，可以先启动模拟接口，再在设置页把接口地址填成它：

```
.venv/bin/python tests/mock_llm.py 18080                    # 接口地址填 http://127.0.0.1:18080/v1，密钥随便填
.venv/bin/python main.py --data-dir /tmp/xcl-demo           # 用独立数据目录，不污染 data/
```

## 换模型 / 换平台

在设置页改“接口地址”“写作模型”“轻活模型”即可，任何 OpenAI 兼容的 `/chat/completions` 接口都能用。

- `thinking: {"type": "disabled"}` 只在接口地址包含 `deepseek.com` 时发送（`llm.py` 的 `build_body`）。
- 预设里阿里云百炼、Ollama 的模型名只是示例（qwen-plus、qwen2.5:14b 等），按实际开通/拉取的模型修改。
- 打标签、核对用 `response_format: json_object`，提示词里都写明了“输出 JSON”；不支持 JSON 模式的平台若报错，可在 `llm.py` 的 `chat_json` 里去掉 `json_mode`（`parse_json_loose` 能容忍前后多余文字）。

### 以后加向量检索

`search.py` 里 `Retriever` 是接口，`BM25Retriever` 是现有实现。加混合检索时，新写一个实现（调用兼容 OpenAI 的 `/embeddings`），把向量存进新表，`search_docs` / `search_chunks` 里把两路得分归一化后加权合并，再把模块末尾的 `retriever = ...` 换掉即可。

## 打包

- Windows：先双击 `启动.bat` 完成安装，再双击 `打包exe.bat`。产物在 `dist\写材料助手\`，整个文件夹交付，双击 exe 使用。
- 用 `--onedir`（不用 `--onefile`）；`--collect-data jieba`、`--collect-data docx`、`static` 打进去；`data/` 不打进去（脚本最后还会再检查删除一次）。
- python-docx 通过 `docx/parts/../templates/` 找页脚模板，所以脚本额外把 `docx/parts/__init__.py` 加进去以保证该文件夹存在（在 macOS 上实测：缺了它导出 Word 会报 FileNotFoundError）。
- 打包后的程序把 `data/` 建在 exe 同目录。
- Windows 安装程序：先 `打包exe.bat`，再 `打包安装程序.bat`（需要装 Inno Setup 6；中文界面语言文件优先用 Inno Setup 自带的，没有就从 Inno Setup 官方仓库 jrsoftware/issrc 下载），产物 `dist-installer\xiecailiao-setup.exe`。脚本 `installer/xiecailiao.iss`：装到 `%LOCALAPPDATA%\Programs\写材料助手`，不需要管理员权限；升级时先删 `_internal`；卸载保留 `data`。GitHub 打包时会实际静默安装、窗口自检、再卸载一遍。安装版的在线更新是下载新的安装程序静默安装（目录里有 `unins000.exe` 即视为安装版）。
- Mac：运行 `./打包mac.sh`，产物是 `dist-mac/写材料助手.app`（带图标，无终端窗口）。源码方式可双击 `启动.command`。图标源文件在 `assets/`（icon.svg → icon.png → icon.icns / icon.ico）。Mac 版只用于测试；Mac 上没有“仿宋_GB2312”等字体，Word 里会显示替代字体，导出的文件拿到 Windows 上打开即正常。
- GitHub 自动打包：推送到 main 后，`.github/workflows/build-windows.yml` 在 Windows 上跑测试、运行 `打包exe.bat`、试运行 exe，成品在 Actions 页面的 `xiecailiao-windows` 里下载。

## 省 token 的做法

- 提示词顺序：系统提示（含风格卡）→ 写作要求与素材 → 完整提纲 → 本步任务。前面几块在一次写作的各步请求里完全相同，DeepSeek 自动按缓存价计费。
- 素材 5000 字以内整份放在固定开头；超过时每步只挑相关段落（`writer.pick_materials`，按分词重合度）。问答不带素材，批注修改只带相关的 1200 字以内。
- 范文相似段落每段最多 600 字。
- 局部修改（改一段、批注、继续写）后只做本地核对，“需人工核实”沿用上次结果；写完全文和点“重新核对”才请模型核对。
- 用量记录在 `data/usage.jsonl`，设置页“用量统计”按用途汇总；流式请求通过 `stream_options.include_usage` 取用量（只对已知支持的接口发送）。
- 估算一次典型写作的用量：`python -m tests.bench_tokens`（模拟接口会模拟缓存命中）。

## 在线更新与发版

- 程序在“设置 → 版本与更新”里检查 GitHub Releases（`app/updater.py`），默认每次打开时自动检查（可关），有新版弹窗，下载和安装都在弹窗里完成。
- 有新版时下载本平台的包（`xiecailiao-mac.zip` / `xiecailiao-windows.zip`），用 `SHA256SUMS.txt` 校验，然后生成替换脚本、程序退出，脚本替换文件后重新打开。Mac 数据在“文稿/写材料助手数据”，Windows 数据在 exe 旁的 `data`，安装包里都没有数据，所以更新不动数据。
- 走系统代理（国内访问 GitHub 不稳定时，开代理软件即可）。
- **必须更新**：标签说明里单独写一行 `[必须更新]`，弹窗就没有“稍后再说”（标记本身不会显示给用户）。从用户当前版本到最新版之间只要有一个版本带这个标记就算。下载失败时会出现“先继续使用”，避免因为网络问题用不了。只对 1.0.7 及以后的程序有效。
- **发版**：
  1. 改 `app/version.py` 里的 `__version__`（如 1.0.1），提交并推到 main；
  2. `git tag -a v1.0.1 -m "这次更新了什么（会显示在程序的更新提示里）"`；
  3. `git push origin v1.0.1`。
  `.github/workflows/release.yml` 会在 Mac、Windows 服务器上跑测试、打包、自检，然后创建 Release。标签和版本号不一致会直接失败。
- **私有仓库**：在 GitHub 仓库 Settings → Secrets → Actions 里加 `XCL_UPDATE_TOKEN`（只读 Contents 权限的细粒度令牌），打包时会写进 `app/_update_token.py`（不进仓库）。公开仓库不需要。
- Mac 包由 GitHub 的 Apple 芯片服务器打出，只能在 Apple 芯片（M1 及以后）的 Mac 上运行。
- 本地测试：`tests/mock_github.py` 模拟 GitHub；设置环境变量 `XCL_UPDATE_API` 指向它即可（`test_9_update` 用的就是它）。

## 规格里没写、由我决定的细节

| 事项 | 决定 | 理由 |
|---|---|---|
| Web 框架 | 标准库 `http.server`，不用 Flask | 少一个依赖，打包更小；流式输出用 NDJSON |
| 本机安全 | 只监听 127.0.0.1，且校验 Host / Origin 必须是本机地址 | 防止网页通过 DNS 重绑定或跨站请求读取密钥、操作数据 |
| 去重 | 按“去掉空白后的正文”算 SHA-256（存在 file_hash 字段） | 同一篇稿子换个文件名、重新保存也能识别为重复 |
| 文件上传 | 每个文件单独 POST 原始字节，文件名等放请求头 | Python 3.13 移除了 cgi 模块，避免手写 multipart 解析 |
| 类型识别 | 标题里明确含“讲话/通报/总结/方案”等关键词时，以标题为准，不让模型改 | 标题是最可靠的信号，避免模型误判 |
| 年份未知 | 时间权重按 0.6 计 | 介于新稿和老稿之间 |
| 同类不足 3 篇 | 补其他类型到总数 3 篇，标“非同类” | 规格“补其他类型”的最小实现 |
| 同类但关键词零命中 | 仍列出（给极小基础分） | 让用户总能看到同类范文可选 |
| 段级检索加权 | 用户勾选的范文 ×1.2，同类 ×1.0，非同类 ×0.8（再乘时间、质量权重） | 写某部分时优先参考选定范文 |
| 三级标题加粗 | 设置项 `heading3_bold`，默认开 | 规格要求做成可选项 |
| 称呼行 | 讲话稿正文第一行“同志们：”这类短称呼顶格 | 公文习惯 |
| 页脚距离 | 25mm | 使页码大致位于版心下边缘以下约 7mm |
| 每段 max_tokens | max(4096, 目标字数×2)，上限 8000 | 规格建议 4096 左右 |
| 风格卡样本少 | 少于 5 篇时页面提示“仅供参考”，提示文字不写进风格卡本身 | 避免提示语混入系统提示词 |
| 在线更新 | 用 GitHub Releases（规格要求不依赖 GitHub；按使用者要求改为 GitHub，供个人使用） | 发版简单；国内访问不稳定时走系统代理 |
| 独立窗口 | 用 pywebview（规格说依赖控制在 3 个、做本地网页；按使用者要求改为独立窗口，网页界面不变，缺组件自动退回浏览器） | 不懂技术的使用者更习惯“双击出窗口”的软件，不用管黑色窗口 |
| HTTPS 证书 | 用 `truststore` 走操作系统证书库（比规格多一个依赖，纯 Python、很小） | python.org 的 Mac 版 Python 默认没有根证书，所有 HTTPS 都报“self-signed certificate”；单位网络的安全设备也常装自己的根证书。用系统证书库两种情况都能连，且不关闭校验 |
| xlsx 导入 | 用 zipfile 直接读 XML，不引入 openpyxl | 控制依赖 |
| 定稿入库年份 | 取当前年份 | |
| 训练数据 system | 导出时按材料类型重新生成系统提示词（含当时的风格卡） | |

## 尚未完成的验证

- **LibreOffice 转 PDF 目检**：开发机上没有安装 LibreOffice，这一项没有做。字体、字号、页边距、奇偶页页码已在 `test_4_docx` 中按 XML 逐项断言。建议用 WPS / Word / LibreOffice 打开 `tests/output/示例_gb2312.docx` 看一眼。
- **真实 DeepSeek 密钥全流程**：需由使用者在设置页填写密钥后手动跑一篇。
- **Windows 打包**：已在 GitHub 的 Windows 服务器上实际运行 `打包exe.bat`，并试运行 exe（打开页面、导入、导出 Word、独立窗口自检）。`启动.bat` 的源码运行方式还没在真实 Windows 电脑上试过。
