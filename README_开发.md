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
  checker.py         核对：过时提法、数字日期、占位符、模型列出需核实表述
  stylecard.py       风格卡
  terms.py           提法库，txt/csv/xlsx 导入（xlsx 用 zipfile 直接解析）
  generations.py     定稿回库、训练数据 JSONL
  docx_export.py     公文格式 Word（GB/T 9704-2012）
static/              前端：index.html + app.js + style.css（无任何 CDN）
tests/               单元/流程测试，mock_llm.py 是模拟接口
```

依赖只有 `python-docx`、`pypdf`、`jieba`（见 requirements.txt），运行时不下载任何模型。

### 接口一览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | /api/config | 读/存配置 |
| POST | /api/test_connection | 用页面当前填写值测试两个模型 |
| POST | /api/import | 请求体为文件原始字节；X-Filename / X-Doc-Type / X-Good / X-Final 请求头（URL 编码） |
| GET | /api/docs, /api/docs/{id} | 列表（doc_type/year/flag/q 筛选）、详情 |
| POST/DELETE | /api/docs/{id} | 改标签 / 删除 |
| POST | /api/search | 篇级检索 |
| POST | /api/outline, /api/section | 流式（NDJSON：{stage}/{t}/{done}/{error}） |
| POST | /api/parse_outline | 提纲拆成写作部分 |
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
- Mac：运行 `./打包mac.sh`，产物在 `dist-mac/写材料助手/`，双击里面的 `双击启动.command`（打开终端窗口运行程序）。源码方式可双击 `启动.command`。Mac 版只用于测试；Mac 上没有“仿宋_GB2312”等字体，Word 里会显示替代字体，导出的文件拿到 Windows 上打开即正常。
- GitHub 自动打包：推送到 main 后，`.github/workflows/build-windows.yml` 在 Windows 上跑测试、运行 `打包exe.bat`、试运行 exe，成品在 Actions 页面的 `xiecailiao-windows` 里下载。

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
| xlsx 导入 | 用 zipfile 直接读 XML，不引入 openpyxl | 控制依赖 |
| 定稿入库年份 | 取当前年份 | |
| 训练数据 system | 导出时按材料类型重新生成系统提示词（含当时的风格卡） | |

## 尚未完成的验证

- **LibreOffice 转 PDF 目检**：开发机上没有安装 LibreOffice，这一项没有做。字体、字号、页边距、奇偶页页码已在 `test_4_docx` 中按 XML 逐项断言。建议用 WPS / Word / LibreOffice 打开 `tests/output/示例_gb2312.docx` 看一眼。
- **真实 DeepSeek 密钥全流程**：需由使用者在设置页填写密钥后手动跑一篇。
- **Windows 上实际运行 `启动.bat` / `打包exe.bat`**：脚本已按 GBK + CRLF 保存；在 macOS 上用相同 PyInstaller 参数打包，打包后的程序能正常运行（打开页面、导入、导出 Word）。Windows 上还需要实际验证一次。
