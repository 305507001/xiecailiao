"""所有接口路由。"""
import sqlite3
import threading
import urllib.parse
import webbrowser

from . import chat, checker, config, paths, splitter, updater, usage, writings, docx_export, generations, library, search, stylecard, terms, writer
from .llm import LLMClient, LLMError
from .web import HTTPError, Response, Router, Stream, make_server

router = Router()
RUN_MODE = "server"        # app / browser / server，由 desktop.run 设置
on_quit = None             # 浏览器模式下“退出程序”时调用


def client(cfg=None):
    return LLMClient(cfg or config.load())


def llm_error(e):
    return {"error": e.message, "detail": e.detail}


# ---------------- 配置 ----------------
@router.route("GET", "/api/config")
def get_config(req):
    cfg = config.load()
    return {"config": cfg, "has_key": config.has_key(cfg), "presets": config.PRESETS,
            "run_mode": RUN_MODE, "data_dir": paths.data_dir(), "version": updater.__version__,
            "defaults": config.DEFAULTS}


@router.route("POST", "/api/config")
def post_config(req):
    data = req.json()
    if not isinstance(data, dict):
        raise HTTPError(400, "请求格式不对")
    cfg = config.save(data)
    return {"config": cfg, "has_key": config.has_key(cfg)}


@router.route("POST", "/api/test_connection")
def test_connection(req):
    """用页面上当前填写的值测试（不必先保存）。"""
    data = req.json() or {}
    cfg = dict(config.load())
    cfg.update({k: v for k, v in data.items() if k in config.DEFAULTS})
    results = LLMClient(config._coerce(cfg), timeout=30).test_connection()
    return {"ok": all(r["ok"] for r in results), "results": results}


# ---------------- 范文库 ----------------
@router.route("POST", "/api/import")
def import_file(req):
    """前端逐个文件上传：请求体是文件原始内容，文件名等放在请求头里（已 URL 编码）。"""
    name = req.header("X-Filename", "未命名.txt")
    if not req.body:
        raise HTTPError(400, "文件是空的")
    return library.import_file(name, req.body, doc_type=req.header("X-Doc-Type", "自动识别"),
                               is_good=req.header("X-Good") == "1", is_final=req.header("X-Final") == "1")


@router.route("GET", "/api/docs")
def list_docs(req):
    return {"docs": library.list_documents(req.arg("doc_type"), req.arg("year"), req.arg("flag"), req.arg("q"))}


@router.route("GET", r"/api/docs/(\d+)")
def get_doc(req, doc_id):
    d = library.get_document(int(doc_id))
    if not d:
        raise HTTPError(404, "这篇稿子不存在")
    return d


@router.route("POST", r"/api/docs/(\d+)")
def update_doc(req, doc_id):
    library.update_document(int(doc_id), req.json())
    return library.get_document(int(doc_id))


@router.route("DELETE", r"/api/docs/(\d+)")
def delete_doc(req, doc_id):
    library.delete_document(int(doc_id))
    return {"ok": True}


# ---------------- 检索 ----------------
@router.route("POST", "/api/search")
def search_docs(req):
    form = req.json()
    cfg = config.load()
    results = search.retriever.search_docs(search.build_query(form), form.get("doc_type", ""),
                                           top_k=int(form.get("top_k") or 8),
                                           recent_years=cfg.get("recent_years", 0))
    return {"results": results}


# ---------------- 写作 ----------------
def _guard(gen):
    """把模型错误变成流里的一行 {"error": ...}。"""
    try:
        yield from gen
    except LLMError as e:
        yield llm_error(e)


def _need_key(cfg):
    if not config.has_key(cfg):
        raise HTTPError(400, "还没有填写密钥，请先到“设置”页填写并测试连接")


@router.route("POST", "/api/outline")
def outline(req):
    d = req.json()
    cfg = config.load()
    _need_key(cfg)
    return Stream(_guard(writer.stream_outline(cfg, d.get("form") or {}, d.get("doc_ids") or [])))


@router.route("POST", "/api/chat/start")
def chat_start(req):
    """一句话需求 → 写作要求（材料类型、标题、场合、字数……）。"""
    d = req.json()
    msg = (d.get("message") or "").strip()
    if not msg:
        raise HTTPError(400, "请先说说要写什么")
    cfg = config.load()
    _need_key(cfg)
    form, note = chat.parse_intent(msg, cfg)
    return {"form": form, "note": note}


@router.route("POST", "/api/chat/route")
def chat_route(req):
    d = req.json()
    msg = (d.get("message") or "").strip()
    if not msg:
        raise HTTPError(400, "消息是空的")
    return chat.route(msg, d.get("stage") or "outline", d.get("parts") or [], config.load())


@router.route("POST", "/api/outline/revise")
def outline_revise(req):
    d = req.json()
    cfg = config.load()
    _need_key(cfg)
    return Stream(_guard(chat.stream_revise_outline(cfg, d.get("form") or {}, d.get("outline") or "",
                                                    d.get("instruction") or "", d.get("doc_ids") or [])))


@router.route("POST", "/api/revise_selection")
def revise_selection(req):
    d = req.json()
    if not (d.get("selected") or "").strip():
        raise HTTPError(400, "请先选中要修改的文字")
    cfg = config.load()
    _need_key(cfg)
    return Stream(_guard(chat.stream_revise_selection(cfg, d.get("form") or {}, d.get("part_text") or "",
                                                      d.get("selected") or "", d.get("instruction") or "")))


@router.route("POST", "/api/chat/reply")
def chat_reply(req):
    d = req.json()
    cfg = config.load()
    _need_key(cfg)
    return Stream(_guard(chat.stream_reply(cfg, d.get("form") or {}, d.get("outline") or "",
                                           d.get("message") or "")))


@router.route("POST", "/api/extract_text")
def extract_text(req):
    """添加素材：从上传的 docx/pdf/txt 里取出文字（不入库）。"""
    name = req.header("X-Filename", "素材.txt")
    try:
        text = library.extract_text(name, req.body or b"")
    except library.ImportProblem as e:
        raise HTTPError(400, f"{name}：{e}") from None
    text = "\n".join(splitter.normalize_lines(text))
    if not text:
        raise HTTPError(400, f"{name}：没有读到文字")
    return {"file": name, "text": text, "chars": len(text)}


@router.route("POST", "/api/parse_outline")
def parse_outline(req):
    d = req.json()
    return writer.parse_outline(d.get("outline", ""), (d.get("form") or {}).get("word_count") or 3000)


@router.route("POST", "/api/section")
def section(req):
    d = req.json()
    cfg = config.load()
    _need_key(cfg)
    outline_text = d.get("outline") or ""
    parts = writer.parse_outline(outline_text)["parts"]
    idx = int(d.get("part_index", 0))
    if not 0 <= idx < len(parts):
        raise HTTPError(400, "提纲里没有这一部分，请重新解析提纲")
    return Stream(_guard(writer.stream_section(cfg, d.get("form") or {}, outline_text, idx,
                                               d.get("written") or [], d.get("doc_ids") or [],
                                               d.get("instruction") or "", d.get("current_text") or "")))


@router.route("POST", "/api/check")
def check(req):
    d = req.json()
    text = d.get("text") or ""
    if not text.strip():
        raise HTTPError(400, "正文是空的")
    cfg = config.load()
    return checker.check(text, cfg, use_llm=config.has_key(cfg) and d.get("use_llm", True))


# ---------------- 风格卡 ----------------
@router.route("GET", "/api/stylecards")
def list_stylecards(req):
    return {"cards": stylecard.list_cards(config.load()["doc_types"]), "min_samples": stylecard.MIN_SAMPLES}


@router.route("POST", "/api/stylecards/save")
def save_stylecard(req):
    d = req.json()
    if not d.get("doc_type"):
        raise HTTPError(400, "缺少材料类型")
    return {"updated_at": stylecard.save(d["doc_type"], (d.get("content") or "").strip())}


@router.route("POST", "/api/stylecards/generate")
def generate_stylecard(req):
    d = req.json()
    cfg = config.load()
    _need_key(cfg)
    return Stream(_guard(stylecard.stream_generate(cfg, d.get("doc_type", ""))))


# ---------------- 提法库 ----------------
@router.route("GET", "/api/terms")
def list_terms(req):
    return {"terms": terms.list_terms(req.arg("q"))}


@router.route("POST", "/api/terms")
def save_term(req):
    d = req.json()
    try:
        if d.get("id"):
            terms.update(int(d["id"]), d.get("term"), d.get("status"), d.get("replacement"), d.get("note"))
        else:
            terms.upsert(d.get("term"), d.get("status"), d.get("replacement"), d.get("note"))
    except ValueError as e:
        raise HTTPError(400, str(e)) from None
    except sqlite3.IntegrityError:
        raise HTTPError(400, "这个提法已经存在") from None
    return {"ok": True}


@router.route("DELETE", r"/api/terms/(\d+)")
def delete_term(req, term_id):
    terms.delete(int(term_id))
    return {"ok": True}


@router.route("POST", "/api/terms/import")
def import_terms(req):
    try:
        return terms.import_file(req.header("X-Filename"), req.body)
    except ValueError as e:
        raise HTTPError(400, str(e)) from None


# ---------------- 定稿回库、训练数据 ----------------
@router.route("POST", "/api/finalize")
def finalize(req):
    d = req.json()
    try:
        return generations.finalize(d.get("form") or {}, d.get("outline", ""), d.get("title", ""), d.get("text", ""))
    except ValueError as e:
        raise HTTPError(400, str(e)) from None


@router.route("GET", "/api/export_jsonl")
def export_jsonl(req):
    lines = generations.export_jsonl()
    if not lines:
        raise HTTPError(400, "还没有“存为定稿入库”的材料，暂无训练数据可导出")
    return Response(("\n".join(lines) + "\n").encode("utf-8"), "application/x-ndjson; charset=utf-8",
                    {"Content-Disposition": "attachment; filename=\"train.jsonl\"; filename*=UTF-8''"
                     + urllib.parse.quote("训练数据.jsonl")})


@router.route("POST", "/api/open_search")
def open_search(req):
    """在用户的默认浏览器里打开搜索（只拼接百度/必应的搜索网址，不接受任意网址）。"""
    d = req.json()
    text = (d.get("text") or "").strip()
    if not text:
        raise HTTPError(400, "没有要搜索的内容")
    url = checker.search_url(text, "bing" if d.get("engine") == "bing" else "baidu")
    webbrowser.open(url)
    return {"ok": True, "url": url}


# ---------------- 导出 Word ----------------
@router.route("POST", "/api/export_docx")
def export_docx(req):
    d = req.json()
    if not (d.get("text") or "").strip():
        raise HTTPError(400, "正文是空的，没有可导出的内容")
    data = docx_export.build_docx(d.get("title", ""), d.get("text", ""), config.load(),
                                  doc_type=d.get("doc_type", ""), subtitle=d.get("subtitle", ""),
                                  speaker=d.get("speaker", ""), date=d.get("date", ""))
    fname = docx_export.safe_filename(d.get("title"))
    return Response(data, "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    {"Content-Disposition": "attachment; filename=\"export.docx\"; filename*=UTF-8''"
                     + urllib.parse.quote(fname)})


# ---------------- 启动 ----------------
def create_server(port=8765):
    return make_server(router, port)


@router.route("POST", "/api/quit")
def quit_app(req):
    if on_quit:
        threading.Timer(0.3, on_quit).start()
    return {"ok": True}


# ---------------- 在线更新 ----------------
@router.route("GET", "/api/update/check")
def update_check(req):
    return updater.check()


@router.route("POST", "/api/update/download")
def update_download(req):
    try:
        return updater.start_download()
    except ValueError as e:
        raise HTTPError(400, str(e)) from None


@router.route("GET", "/api/update/status")
def update_status(req):
    return updater.status()


@router.route("POST", "/api/update/apply")
def update_apply(req):
    try:
        return updater.apply()
    except ValueError as e:
        raise HTTPError(400, str(e)) from None


# ---------------- 用量统计 ----------------
@router.route("GET", "/api/usage")
def usage_summary(req):
    return usage.summary(int(req.arg("days") or 7))


@router.route("POST", "/api/usage/clear")
def usage_clear(req):
    usage.clear()
    return {"ok": True}


# ---------------- 写作历史 ----------------
@router.route("GET", "/api/writings")
def list_writings(req):
    return {"writings": writings.list_writings()}


@router.route("GET", r"/api/writings/(\d+)")
def get_writing(req, wid):
    w = writings.get(int(wid))
    if not w:
        raise HTTPError(404, "这条写作记录不存在")
    return w


@router.route("POST", "/api/writings/save")
def save_writing(req):
    d = req.json() or {}
    return {"id": writings.save(d.get("id"), d.get("title"), d.get("state"))}


@router.route("POST", r"/api/writings/(\d+)/rename")
def rename_writing(req, wid):
    writings.rename(int(wid), (req.json() or {}).get("title"))
    return {"ok": True}


@router.route("DELETE", r"/api/writings/(\d+)")
def delete_writing(req, wid):
    writings.delete(int(wid))
    return {"ok": True}
