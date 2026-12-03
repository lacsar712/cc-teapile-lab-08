# -*- coding: utf-8 -*-
"""teapile-08 红档共享夹具：每个用例独立临时库，绝不碰 .testdata2。

仅被 tests/test_tp_f08_pub_{a,b,c}.py 引用；文件名不以 test_ 开头，pytest 不收集。
"""
from __future__ import annotations

import json
import os
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from db import connect, ensure_db  # noqa: E402
from seed import seed_data  # noqa: E402

JINGMAI_BLEND = "BL-景迈03"
JINGMAI_PILE = "PILE-景迈03"
JINGMAI_JUDGE = "JG-02"


def use_temp_db(tmp_path, monkeypatch, name: str = "teapile.sqlite3") -> Path:
    """把 db 模块的库路径重定向到 tmp_path，并建表 + 播标准种子（含 BL-景迈03 草稿）。"""
    path = Path(tmp_path) / name
    monkeypatch.setattr(db, "DATA", Path(tmp_path))
    monkeypatch.setattr(db, "DB_PATH", path)
    os.environ["TEAPILE_DATA"] = str(tmp_path)
    ensure_db()
    seed_data()
    return path


def row(table: str, where: str, args: tuple = ()) -> dict | None:
    with connect() as conn:
        r = conn.execute(f"SELECT * FROM {table} WHERE {where}", args).fetchone()
    return dict(r) if r else None


def blend_by_no(blend_no: str) -> dict:
    return row("blend_seal", "blend_no=? ORDER BY id DESC LIMIT 1", (blend_no,))


def blend_counts() -> dict:
    with connect() as conn:
        total = conn.execute("SELECT COUNT(*) c FROM blend_seal").fetchone()["c"]
        sealed = conn.execute("SELECT COUNT(*) c FROM blend_seal WHERE status='已封存'").fetchone()["c"]
        draft = conn.execute("SELECT COUNT(*) c FROM blend_seal WHERE status='草稿拼配'").fetchone()["c"]
        dup = conn.execute(
            "SELECT COUNT(*) c FROM (SELECT pile_no FROM blend_seal WHERE status='已封存' "
            "GROUP BY pile_no HAVING COUNT(*)>1)"
        ).fetchone()["c"]
        dup_no = conn.execute(
            "SELECT COUNT(*) c FROM (SELECT blend_no FROM blend_seal WHERE status='已封存' "
            "GROUP BY blend_no HAVING COUNT(*)>1)"
        ).fetchone()["c"]
    return {"total": total, "sealed": sealed, "draft": draft, "dup_pile": dup, "dup_blend_no": dup_no}


def build_ready_chain(pile_no: str = "PILE-RDY-08", blend_no: str = "BL-RDY-08",
                      judge_no: str = "JG-RDY-08", intake_no: str = "IN-RDY-08") -> int:
    """铺一条链证全齐的主链，并立一条草稿拼配；返回草稿 blend_seal.id。"""
    ts = "2026-12-03T10:00:00+08:00"
    with connect() as conn:
        conn.execute(
            "INSERT INTO leaf_intake(intake_no,garden,wet_kg,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (intake_no, "联读测试园", 500.0, "已验收", "ready", "fixture", ts, ts),
        )
        conn.execute(
            "INSERT INTO pile_batch(pile_no,intake_no,target_moisture,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (pile_no, intake_no, 17.5, "正式渥堆", "ready", "fixture", ts, ts),
        )
        conn.execute(
            "INSERT INTO turn_log(turn_no,pile_no,gap_hours,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            ("TR-RDY-08", pile_no, 52.0, "已翻", "ready", "fixture", ts, ts),
        )
        conn.execute(
            "INSERT INTO climate_patrol(patrol_no,pile_no,temp_c,rh_pct,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            ("CL-RDY-08", pile_no, 55.0, 80.0, "已巡", "ready", "fixture", ts, ts),
        )
        conn.execute(
            "INSERT INTO moisture_test(test_no,pile_no,moisture_pct,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            ("MS-RDY-08", pile_no, 17.5, "达标", "ready", "fixture", ts, ts),
        )
        conn.execute(
            "INSERT INTO ferment_judge(judge_no,pile_no,score,rank,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (judge_no, pile_no, 88.0, "达标出堆", "已达终点", "ready", "fixture", ts, ts),
        )
        conn.execute(
            "INSERT INTO dry_store(store_no,pile_no,days,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            ("DS-RDY-08", pile_no, 14.0, "已干仓", "ready", "fixture", ts, ts),
        )
        cur = conn.execute(
            "INSERT INTO blend_seal(blend_no,pile_no,judge_no,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (blend_no, pile_no, judge_no, "草稿拼配", "ready draft", "fixture", ts, ts),
        )
        draft_id = int(cur.lastrowid)
        conn.commit()
    return draft_id


def start_server():
    """在后台线程起真实 WSGI（多线程），返回 (base_url, token, stop)。"""
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

    from app_factory import create_app

    class _ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
        daemon_threads = True

    app = create_app()
    httpd = make_server("127.0.0.1", 0, app,
                        server_class=_ThreadingWSGIServer,
                        handler_class=WSGIRequestHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, name="f08-http", daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    token = http_login(base, "dispatcher", "teapile")

    def stop():
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:
            pass
        thread.join(timeout=5)

    return base, token, stop


def http_json(method: str, url: str, token: str | None = None, body: dict | None = None):
    data = json.dumps(body or {}).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    if token:
        headers["X-Teapile-Token"] = token
    # 允许查询串里带中文（如 blend_no=BL-景迈03）：只编码非 ASCII，保留 URL 结构字符
    safe_url = urllib.parse.quote(url, safe=":/?=&%+")
    req = urllib.request.Request(safe_url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw or "{}")
    except urllib.error.HTTPError as e:  # noqa: F821
        raw = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw or "{}")
        except Exception:
            return e.code, {"error": raw}


def http_login(base: str, username: str, password: str) -> str:
    status, data = http_json("POST", base + "/api/login", body={"username": username, "password": password})
    assert status == 200, (status, data)
    return data["token"]
