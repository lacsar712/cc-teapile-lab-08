#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""race_tp_seal_08 · teapile-08 双请求抢封存脚本（BL-景迈03 收口 / 同批现行档一套）。

两种形态：

  1) 自包含进程内争用（默认，无需起服务、仅用标准库 + 后端服务层）：
       python3 race_tp_seal_08.py --mode inproc
     造一条链证齐套的拼配样 BL-RACE-08 / PILE-RACE-08，两名联读员经屏障同时抬封。
     优先打正式闸口 blend_svc.seal_blend（压指纹、条件流转、拒回刷）；
     若快照尚无该闸口（红档基线），回退既有 blend_svc.update_status 写口复现脏抬双成功。

  2) 真实 HTTP 双请求（对在跑的 Bottle/Waitress 服务）：
       python3 race_tp_seal_08.py --mode http --base-url http://127.0.0.1:13507 --setup
     --setup 会用 dispatcher 登录并经既有 /api/* 写口铺齐主链与草稿 BL-RACE-08，
     然后两线程屏障齐发 POST /api/blends/<id>/seal（若 404 则回退 /status）。

判定与退出码：
  0 = 收口达成：恰一成功、一当场拒回刷，同批已封存现行档仅一套、指纹唯一；
  2 = 复现红档：两端同时抬封都成功（或出现两套现行档）；
  3 = 脚本/环境异常或结果无法判定。
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

RACE_BLEND = "BL-RACE-08"
RACE_PILE = "PILE-RACE-08"
RACE_JUDGE = "JG-RACE-08"
RACE_INTAKE = "IN-RACE-08"
TS = "2026-12-03T11:00:00+08:00"


def _print_report(title: str, lines: list[str], verdict: str) -> None:
    print("=" * 68)
    print(f"race_tp_seal_08 · {title}")
    print("-" * 68)
    for line in lines:
        print(line)
    print("-" * 68)
    print(f"判定: {verdict}")
    print("=" * 68)


def _build_ready_db(data_dir: str) -> str:
    """在独立数据目录建库并铺一条链证齐套的主链 + 草稿，返回 sqlite 路径。"""
    os.environ["TEAPILE_DATA"] = data_dir
    import db  # noqa: E402

    db.DATA = Path(data_dir)
    db.DB_PATH = Path(data_dir) / "teapile.sqlite3"
    db.ensure_db()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO leaf_intake(intake_no,garden,wet_kg,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (RACE_INTAKE, "竞用测试园", 500.0, "已验收", "race", "race", TS, TS),
        )
        conn.execute(
            "INSERT INTO pile_batch(pile_no,intake_no,target_moisture,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (RACE_PILE, RACE_INTAKE, 17.5, "正式渥堆", "race", "race", TS, TS),
        )
        conn.execute(
            "INSERT INTO turn_log(turn_no,pile_no,gap_hours,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            ("TR-RACE-08", RACE_PILE, 52.0, "已翻", "race", "race", TS, TS),
        )
        conn.execute(
            "INSERT INTO climate_patrol(patrol_no,pile_no,temp_c,rh_pct,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            ("CL-RACE-08", RACE_PILE, 55.0, 80.0, "已巡", "race", "race", TS, TS),
        )
        conn.execute(
            "INSERT INTO moisture_test(test_no,pile_no,moisture_pct,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            ("MS-RACE-08", RACE_PILE, 17.5, "达标", "race", "race", TS, TS),
        )
        conn.execute(
            "INSERT INTO ferment_judge(judge_no,pile_no,score,rank,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (RACE_JUDGE, RACE_PILE, 88.0, "达标出堆", "已达终点", "race", "race", TS, TS),
        )
        conn.execute(
            "INSERT INTO dry_store(store_no,pile_no,days,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            ("DS-RACE-08", RACE_PILE, 14.0, "已干仓", "race", "race", TS, TS),
        )
        cur = conn.execute(
            "INSERT INTO blend_seal(blend_no,pile_no,judge_no,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (RACE_BLEND, RACE_PILE, RACE_JUDGE, "草稿拼配", "race draft", "race", TS, TS),
        )
        draft_id = int(cur.lastrowid)
        conn.commit()
    return str(db.DB_PATH), draft_id


def _db_invariants(db_path: str) -> dict:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(blend_seal)").fetchall()}
        has_fp = "fingerprint" in cols
        fp_col = "fingerprint" if has_fp else "NULL"
        blend_rows = [dict(r) for r in conn.execute(
            f"SELECT id,status,{fp_col} AS fingerprint FROM blend_seal WHERE blend_no=?", (RACE_BLEND,))]
        sealed_pile = conn.execute(
            "SELECT COUNT(*) c FROM blend_seal WHERE pile_no=? AND status='已封存'", (RACE_PILE,)
        ).fetchone()["c"]
        dup_pile = conn.execute(
            "SELECT COUNT(*) c FROM (SELECT pile_no FROM blend_seal WHERE status='已封存' "
            "GROUP BY pile_no HAVING COUNT(*)>1)").fetchone()["c"]
        if has_fp:
            fps = [r[0] for r in conn.execute(
                "SELECT DISTINCT fingerprint FROM blend_seal WHERE blend_no=? AND fingerprint IS NOT NULL",
                (RACE_BLEND,))]
        else:
            fps = []
    finally:
        conn.close()
    return {"blend_rows": blend_rows, "sealed_pile": int(sealed_pile),
            "dup_pile": int(dup_pile), "fingerprints": fps, "has_fingerprint_column": has_fp}


def run_inproc(data_dir: str | None) -> int:
    data_dir = data_dir or tempfile.mkdtemp(prefix="race_tp_seal_08_")
    db_path, draft_id = _build_ready_db(data_dir)
    from services import blend_svc

    has_formal = hasattr(blend_svc, "seal_blend")
    entry = blend_svc.seal_blend if has_formal else lambda i, actor: blend_svc.update_status(i, "已封存", actor)
    entry_name = "blend_svc.seal_blend（正式指纹闸口）" if has_formal else \
        "blend_svc.update_status（红档基线回退写口）"

    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, str]] = []
    lock = threading.Lock()

    def worker(actor: str) -> None:
        barrier.wait()
        try:
            item = entry(item_id=draft_id, actor=actor) if has_formal else entry(draft_id, actor)
            with lock:
                outcomes.append(("ok", f"{actor} 成功 -> status={item.get('status')} fp={item.get('fingerprint')}"))
        except Exception as e:  # noqa: BLE001
            with lock:
                outcomes.append(("err", f"{actor} 被拒: {type(e).__name__}: {e}"))

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(worker, ("联读员甲", "联读员乙")))

    inv = _db_invariants(db_path)
    oks = [o for o in outcomes if o[0] == "ok"]
    errs = [o for o in outcomes if o[0] == "err"]
    lines = [f"数据目录: {data_dir}", f"抢封入口: {entry_name}", f"草稿 id={draft_id} / {RACE_BLEND} @ {RACE_PILE}"]
    lines += [f"  [{kind}] {text}" for kind, text in outcomes]
    lines.append(f"同拼配号行数: {len(inv['blend_rows'])}；同批已封存套数: {inv['sealed_pile']}；"
                 f"重复现行批: {inv['dup_pile']}；指纹列: {inv['has_fingerprint_column']}；指纹数: {len(inv['fingerprints'])}")
    for r in inv["blend_rows"]:
        lines.append(f"  row id={r['id']} status={r['status']} fingerprint={r.get('fingerprint')}")

    # 红档复现：两端都成功，或库里出现多套现行档
    if len(oks) == 2 or inv["sealed_pile"] > 1 or inv["dup_pile"] > 1 or len(inv["blend_rows"]) > 1:
        _print_report("进程内双抬封（复现红档）", lines, "RED：两端同时抬封都成功 / 现行档变多")
        return 2
    if len(oks) == 1 and len(errs) == 1 and inv["sealed_pile"] == 1 and \
            inv["dup_pile"] == 0 and len(inv["blend_rows"]) == 1 and \
            inv["blend_rows"][0]["status"] == "已封存":
        if has_formal and len(inv["fingerprints"]) == 1:
            _print_report("进程内双抬封（收口验证）", lines,
                          "GREEN：恰一成功一拒回刷，同批现行档只留一套、指纹唯一")
            return 0
        if not has_formal:
            _print_report("进程内双抬封（基线写口）", lines,
                          "RED：无正式闸口 seal_blend，既有写口未拦争用（红档基线）")
            return 2
    _print_report("进程内双抬封（结果异常）", lines, "UNKNOWN：未满足任一判定，请检查")
    return 3


def _http(method: str, url: str, token: str | None = None, body: dict | None = None):
    data = json.dumps(body or {}).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    if token:
        headers["X-Teapile-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw or "{}")
        except Exception:
            return e.code, {"error": raw}


def _http_login(base: str) -> str:
    status, data = _http("POST", base + "/api/login",
                         body={"username": "dispatcher", "password": "teapile"})
    if status != 200:
        raise RuntimeError(f"登录失败 {status}: {data}")
    return data["token"]


def _http_setup(base: str, token: str) -> int:
    """经既有 API 铺齐主链与草稿，返回草稿 blend id。"""
    chain = [
        ("POST", "/api/leaves", {"intake_no": RACE_INTAKE, "garden": "竞用测试园", "wet_kg": 500, "status": "已验收"}),
        ("POST", "/api/piles", {"pile_no": RACE_PILE, "intake_no": RACE_INTAKE, "target_moisture": 17.5, "status": "正式渥堆"}),
        ("POST", "/api/turns", {"turn_no": "TR-RACE-08", "pile_no": RACE_PILE, "gap_hours": 52, "status": "已翻"}),
        ("POST", "/api/climates", {"patrol_no": "CL-RACE-08", "pile_no": RACE_PILE, "temp_c": 55, "rh_pct": 80, "status": "已巡"}),
        ("POST", "/api/moistures", {"test_no": "MS-RACE-08", "pile_no": RACE_PILE, "moisture_pct": 17.5, "status": "达标"}),
        ("POST", "/api/judges", {"judge_no": RACE_JUDGE, "pile_no": RACE_PILE, "score": 88, "rank": "达标出堆", "status": "已达终点"}),
        ("POST", "/api/drystores", {"store_no": "DS-RACE-08", "pile_no": RACE_PILE, "days": 14, "status": "已干仓"}),
        ("POST", "/api/blends", {"blend_no": RACE_BLEND, "pile_no": RACE_PILE, "judge_no": RACE_JUDGE, "status": "草稿拼配"}),
    ]
    for method, path, body in chain:
        status, data = _http(method, base + path, token=token, body=body)
        if status not in (200, 201):
            # 重复跑 setup 时唯一约束/已存在不算致命：继续靠查询定位
            print(f"[setup] {path} -> {status} {str(data)[:120]}")
    status, data = _http("GET", base + "/api/blends", token=token)
    assert status == 200, data
    candidates = [it for it in data["items"] if it.get("blend_no") == RACE_BLEND]
    if not candidates:
        raise RuntimeError("setup 后未找到竞用拼配样")
    # 若已被前次跑封过，提示需要干净库
    draft = [it for it in candidates if it.get("status") == "草稿拼配"]
    if not draft:
        raise RuntimeError(f"{RACE_BLEND} 已非草稿（{[it.get('status') for it in candidates]}）；请用干净数据目录/卷重跑")
    return int(draft[0]["id"])


def run_http(base_url: str, setup: bool, blend_id: int | None) -> int:
    base = base_url.rstrip("/")
    token = _http_login(base)
    if setup or blend_id is None:
        blend_id = _http_setup(base, token)
    assert blend_id is not None

    barrier = threading.Barrier(2)
    results: list[tuple[int, dict, str]] = []
    lock = threading.Lock()

    def fire(actor: str) -> None:
        barrier.wait()
        status, data = _http("POST", f"{base}/api/blends/{blend_id}/seal", token=token, body={})
        if status == 404:
            status, data = _http("POST", f"{base}/api/blends/{blend_id}/status", token=token,
                                 body={"status": "已封存"})
        with lock:
            results.append((status, data, actor))

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(fire, ("联读员甲", "联读员乙")))

    status, listed = _http("GET", base + "/api/blends", token=token)
    rows = [it for it in listed.get("items", []) if it.get("blend_no") == RACE_BLEND]
    sealed_rows = [it for it in rows if it.get("status") == "已封存"]
    fps = {it.get("fingerprint") for it in sealed_rows if it.get("fingerprint")}

    lines = [f"服务: {base}", f"拼配 id={blend_id} / {RACE_BLEND}"]
    for code, data, actor in results:
        lines.append(f"  [{actor}] HTTP {code} keys={sorted(data.keys())} "
                     f"error={data.get('error')} status={(data.get('item') or {}).get('status')}")
    lines.append(f"读口拼配行数: {len(rows)}；已封存行: {len(sealed_rows)}；指纹集合: {sorted(fps)}")

    codes = sorted(c for c, _, _ in results)
    if codes == [200, 200] or len(sealed_rows) >= 2:
        _print_report("HTTP 双请求抢封（复现红档）", lines, "RED：两个抢封请求都成功 / 现行档变多")
        return 2
    if codes == [200, 400] and len(sealed_rows) == 1 and len(rows) == 1 and len(fps) == 1:
        _print_report("HTTP 双请求抢封（收口验证）", lines, "GREEN：一胜一拒回刷，同批现行档只留一套")
        return 0
    _print_report("HTTP 双请求抢封（结果异常）", lines, f"UNKNOWN：codes={codes}")
    return 3


def main() -> int:
    ap = argparse.ArgumentParser(description="teapile-08 双请求抢封存竞用脚本")
    ap.add_argument("--mode", choices=["inproc", "http"], default="inproc")
    ap.add_argument("--base-url", default=os.environ.get("TEAPILE_RACE_BASE", "http://127.0.0.1:13507"))
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--setup", action="store_true", help="http 模式下经 API 铺齐竞用主链")
    ap.add_argument("--blend-id", type=int, default=None)
    args = ap.parse_args()
    try:
        if args.mode == "inproc":
            return run_inproc(args.data_dir)
        return run_http(args.base_url, args.setup, args.blend_id)
    except Exception as e:  # noqa: BLE001
        _print_report("脚本异常", [f"{type(e).__name__}: {e}"], "ERROR")
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
