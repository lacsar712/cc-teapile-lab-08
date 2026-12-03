# -*- coding: utf-8 -*-
from __future__ import annotations
import hashlib
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("TEAPILE_DATA") or "/data")
DB_PATH = DATA / "teapile.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS leaf_intake(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  intake_no TEXT NOT NULL, garden TEXT NOT NULL, wet_kg REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS pile_batch(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pile_no TEXT NOT NULL, intake_no TEXT NOT NULL, target_moisture REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at
);
CREATE TABLE IF NOT EXISTS turn_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  turn_no TEXT NOT NULL, pile_no TEXT NOT NULL, gap_hours REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS climate_patrol(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  patrol_no TEXT NOT NULL, pile_no TEXT NOT NULL, temp_c REAL NOT NULL, rh_pct REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS moisture_test(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  test_no TEXT NOT NULL, pile_no TEXT NOT NULL, moisture_pct REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS ferment_judge(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  judge_no TEXT NOT NULL, pile_no TEXT NOT NULL, score REAL NOT NULL, rank TEXT NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS dry_store(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  store_no TEXT NOT NULL, pile_no TEXT NOT NULL, days REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS blend_seal(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  blend_no TEXT NOT NULL, pile_no TEXT NOT NULL, judge_no TEXT NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT,
  fingerprint TEXT, sealed_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _backfill_fingerprint(conn: sqlite3.Connection, row: sqlite3.Row) -> str:
    """为快照里既有的正式封存档补一枚确定性指纹（旧档同样纳入正式集合）。"""
    raw = "teapile08|backfill|{id}|{blend_no}|{pile_no}|{judge_no}".format(**dict(row))
    return "TPF08-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def migrate(conn: sqlite3.Connection) -> None:
    """teapile-08 定边迁移：正式封存指纹列 + 同批/同拼配号现行档唯一。

    部分唯一索引只约束 status='已封存' 的正式集合：草稿可多行演进，
    但同一拼配号 / 同一渥堆批的正式现行档只允许一套（争用抢封的库级兜底）。
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(blend_seal)").fetchall()}
    if "fingerprint" not in cols:
        conn.execute("ALTER TABLE blend_seal ADD COLUMN fingerprint TEXT")
    if "sealed_at" not in cols:
        conn.execute("ALTER TABLE blend_seal ADD COLUMN sealed_at TEXT")
    for r in conn.execute(
        "SELECT id, blend_no, pile_no, judge_no, fingerprint FROM blend_seal "
        "WHERE status='已封存' AND (fingerprint IS NULL OR fingerprint='')"
    ).fetchall():
        conn.execute(
            "UPDATE blend_seal SET fingerprint=?, sealed_at=COALESCE(sealed_at, updated_at) WHERE id=?",
            (_backfill_fingerprint(conn, r), r["id"]),
        )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_blend_seal_no_sealed "
        "ON blend_seal(blend_no) WHERE status='已封存'"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_blend_seal_pile_sealed "
        "ON blend_seal(pile_no) WHERE status='已封存'"
    )
    conn.commit()


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        migrate(conn)


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()
