"""SQLite 存储（data/xcl.db）。每次调用新开连接，适合多线程的 http.server。"""
import os
import sqlite3
import threading
from contextlib import contextmanager

from . import paths

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT, doc_type TEXT, year INTEGER, occasion TEXT, topic TEXT, summary TEXT,
    is_final INTEGER DEFAULT 0, is_good INTEGER DEFAULT 0,
    source_file TEXT, file_hash TEXT UNIQUE, full_text TEXT, added_at TEXT
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id INTEGER REFERENCES documents(id) ON DELETE CASCADE,
    level INTEGER, heading TEXT, section_path TEXT, text TEXT, tokens TEXT
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
CREATE TABLE IF NOT EXISTS style_cards (
    doc_type TEXT PRIMARY KEY, content TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS terms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    term TEXT UNIQUE, status TEXT, replacement TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS writings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT, created_at TEXT, updated_at TEXT, state_json TEXT
);
CREATE TABLE IF NOT EXISTS generations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT, inputs_json TEXT, outline TEXT, final_text TEXT, doc_id INTEGER
);
"""

_init_lock = threading.Lock()
_inited = set()


def db_path():
    return os.path.join(paths.data_dir(), "xcl.db")


@contextmanager
def connect():
    p = db_path()
    with _init_lock:
        if p not in _inited or not os.path.exists(p):
            c = sqlite3.connect(p)
            c.executescript(SCHEMA)
            c.close()
            _inited.add(p)
    conn = sqlite3.connect(p, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def rows(sql, params=()):
    with connect() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def one(sql, params=()):
    with connect() as c:
        r = c.execute(sql, params).fetchone()
        return dict(r) if r else None


def execute(sql, params=()):
    with connect() as c:
        cur = c.execute(sql, params)
        return cur.lastrowid, cur.rowcount
