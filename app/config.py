"""配置读写：data/config.json。密钥只存在这里，代码里绝不硬编码。"""
import json
import os
import threading

from . import paths

DEFAULT_DOC_TYPES = ["讲话稿", "工作总结", "工作汇报", "通报", "心得体会", "工作方案", "调研报告", "其他"]

DEFAULTS = {
    "base_url": "https://api.deepseek.com",
    "api_key": "",
    "model_write": "deepseek-v4-pro",
    "model_fast": "deepseek-flash",
    "disable_thinking": True,
    "temperature": 0.7,
    "font_scheme": "gb2312",       # gb2312 | windows
    "line_spacing_pt": 28,
    "recent_years": 0,
    "heading3_bold": True,          # 三级标题"1."是否加粗
    "margin_top_cm": 3.4,           # 页边距（厘米），按单位公文格式
    "margin_bottom_cm": 2.9,
    "margin_left_cm": 2.5,
    "margin_right_cm": 2.5,
    "ui_theme": "kmt",              # 界面风格：kmt 国民党风格（蓝白，默认）/ red 党政红
    "doc_types": list(DEFAULT_DOC_TYPES),
}

PRESETS = {
    "DeepSeek": {"base_url": "https://api.deepseek.com", "model_write": "deepseek-v4-pro",
                 "model_fast": "deepseek-flash", "disable_thinking": True},
    "阿里云百炼": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "model_write": "qwen-plus", "model_fast": "qwen-turbo", "disable_thinking": True},
    "本地 Ollama": {"base_url": "http://localhost:11434/v1", "api_key": "ollama",
                  "model_write": "qwen2.5:14b", "model_fast": "qwen2.5:7b", "disable_thinking": True},
}

_lock = threading.Lock()


def config_path():
    return os.path.join(paths.data_dir(), "config.json")


def _coerce(cfg):
    """把从前端或文件来的值规整成正确类型，坏值回退默认。"""
    out = dict(DEFAULTS)
    for k, default in DEFAULTS.items():
        if k not in cfg:
            continue
        v = cfg[k]
        try:
            if isinstance(default, bool):
                v = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
            elif isinstance(default, int):
                v = int(float(v))
            elif isinstance(default, float):
                v = float(v)
            elif isinstance(default, list):
                v = [str(x).strip() for x in v if str(x).strip()] or list(default)
            else:
                v = str(v).strip()
        except (TypeError, ValueError):
            v = default
        out[k] = v
    for k in ("margin_top_cm", "margin_bottom_cm", "margin_left_cm", "margin_right_cm"):
        out[k] = min(max(out[k], 0.5), 6.0)
    if out["ui_theme"] not in ("kmt", "red"):
        out["ui_theme"] = "kmt"
    if out["font_scheme"] not in ("gb2312", "windows"):
        out["font_scheme"] = "gb2312"
    out["temperature"] = min(max(out["temperature"], 0.0), 2.0)
    out["line_spacing_pt"] = min(max(out["line_spacing_pt"], 12), 60)
    out["recent_years"] = max(out["recent_years"], 0)
    if not out["base_url"]:
        out["base_url"] = DEFAULTS["base_url"]
    if "其他" not in out["doc_types"]:
        out["doc_types"].append("其他")
    return out


def load():
    with _lock:
        p = config_path()
        if not os.path.exists(p):
            return dict(DEFAULTS, doc_types=list(DEFAULT_DOC_TYPES))
        try:
            with open(p, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            raw = {}
        return _coerce(raw)


def save(new_values):
    """合并保存，返回保存后的完整配置。"""
    cur = load()
    cur.update(new_values or {})
    cfg = _coerce(cur)
    with _lock:
        p = config_path()
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
    return cfg


def has_key(cfg=None):
    cfg = cfg or load()
    return bool(cfg.get("api_key"))
