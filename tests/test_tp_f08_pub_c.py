# -*- coding: utf-8 -*-
"""红档 test_tp_f08_pub_c · 争用失败测（同一拼配样两端同时抬封）。

修复前：两名联读员对同一条草稿同时打状态写口，两个请求都成功，blend_seal 里留下
两套现行档（或两次成功返回）。修复后工程形态（定边方案 A）：
  正式封存指纹压进茶仓物化包（blend_seal.fingerprint + 条件流转 + 同批唯一索引），
  后到者当场拒回刷；同 blend_no / pile_no 的已封存现行档只留一套、指纹唯一。

本文件含：
  c0 走既有 update_status 写口的线程争用（在未改源码上会双双成功 -> 先红）；
  c1 走正式 seal_blend 闸口的线程争用（恰一成功一拒）；
  c2 真实多线程 WSGI + 双 HTTP 请求屏障齐发（race_tp_seal_08 的 pytest 版）。
"""
from __future__ import annotations

import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "backend"))

import _f08_support as fx  # noqa: E402
from db import connect  # noqa: E402
from services import blend_svc, pile_gate  # noqa: E402

RACE_BLEND = "BL-RACE-08"
RACE_PILE = "PILE-RACE-08"


@pytest.fixture()
def race_db(tmp_path, monkeypatch):
    fx.use_temp_db(tmp_path, monkeypatch)
    draft_id = fx.build_ready_chain(pile_no=RACE_PILE, blend_no=RACE_BLEND,
                                     judge_no="JG-RACE-08", intake_no="IN-RACE-08")
    return draft_id


def _race_call(entry, draft_id, workers=("clerk-A", "clerk-B")):
    barrier = threading.Barrier(len(workers))
    outcomes: list[tuple[str, str, str]] = []
    lock = threading.Lock()

    def worker(actor: str):
        barrier.wait()
        try:
            item = entry(draft_id, actor)
            with lock:
                outcomes.append(("ok", actor, str(item.get("status") or item)))
        except Exception as e:  # noqa: BLE001
            with lock:
                outcomes.append(("err", actor, f"{type(e).__name__}:{e}"))

    with ThreadPoolExecutor(max_workers=len(workers)) as pool:
        list(pool.map(worker, workers))
    return outcomes


def test_c0_existing_status_write_race_must_not_double_succeed(race_db):
    """既有写口争用契约：并发脏抬不得双双成功（红档代码下此处会双成功）。"""
    outcomes = _race_call(lambda i, a: blend_svc.update_status(i, "已封存", a), race_db)
    oks = [o for o in outcomes if o[0] == "ok"]
    errs = [o for o in outcomes if o[0] == "err"]
    assert len(oks) == 1, f"同一拼配样双抬封不应都成功: {outcomes}"
    assert len(errs) == 1
    assert any(("回刷" in o[2]) or ("已封存" in o[2]) or ("一套" in o[2]) or ("争用" in o[2])
               or ("指纹" in o[2]) for o in errs), outcomes


def test_c1_formal_seal_race_single_winner_single_current_set(race_db):
    """正式闸口争用：恰一成功；败者当场拒回刷；库里只留一套现行档与一个指纹。"""
    outcomes = _race_call(lambda i, a: blend_svc.seal_blend(item_id=i, actor=a), race_db)
    oks = [o for o in outcomes if o[0] == "ok"]
    errs = [o for o in outcomes if o[0] == "err"]
    assert len(oks) == 1, outcomes
    assert len(errs) == 1, outcomes
    assert any(k in errs[0][2] for k in ("回刷", "已封存", "一套", "指纹", "争用")), outcomes

    row = fx.blend_by_no(RACE_BLEND)
    assert row["status"] == "已封存"
    assert row.get("fingerprint"), "胜方必须压入正式封存指纹"

    with connect() as conn:
        n_blend = conn.execute(
            "SELECT COUNT(*) c FROM blend_seal WHERE blend_no=?", (RACE_BLEND,)
        ).fetchone()["c"]
        n_sealed_pile = conn.execute(
            "SELECT COUNT(*) c FROM blend_seal WHERE pile_no=? AND status='已封存'",
            (RACE_PILE,),
        ).fetchone()["c"]
        fps = [r["f"] for r in conn.execute(
            "SELECT DISTINCT fingerprint f FROM blend_seal WHERE blend_no=? AND fingerprint IS NOT NULL",
            (RACE_BLEND,),
        ).fetchall()]
    assert n_blend == 1, "同一拼配号不得留下两行现行档"
    assert n_sealed_pile == 1, "同批已封存现行档只留一套"
    assert len(fps) == 1, f"指纹必须唯一: {fps}"

    snap = pile_gate.snapshot(RACE_PILE)
    assert snap["blend"] is not None
    assert snap["blend"]["status"] == "已封存"
    assert snap["blend"]["fingerprint"] == row["fingerprint"]
    rec = pile_gate.seal_reconcile(pile_no=RACE_PILE)
    assert rec["lamp"] == "green" and rec["reconciled"] is True


def test_c2_http_dual_request_race(race_db):
    """双 HTTP 请求屏障齐发抢封：一个 200、一个 400；读口只剩一套正式档。"""
    base, token, stop = fx.start_server()
    try:
        barrier = threading.Barrier(2)
        results: list[tuple[int, dict]] = []
        lock = threading.Lock()

        def fire():
            barrier.wait()
            status, data = fx.http_json(
                "POST", f"{base}/api/blends/{race_db}/seal", token=token, body={}
            )
            with lock:
                results.append((status, data))

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: fire(), range(2)))

        codes = sorted(s for s, _ in results)
        assert codes == [200, 400], results
        ok = [d for s, d in results if s == 200][0]
        bad = [d for s, d in results if s == 400][0]
        assert ok["item"]["status"] == "已封存" and ok["item"].get("fingerprint")
        assert bad.get("error"), "败方拒因必须经 HTTP 回到封存态条"

        status, listed = fx.http_json("GET", f"{base}/api/blends", token=token)
        assert status == 200
        rows = [it for it in listed["items"] if it["blend_no"] == RACE_BLEND]
        assert len(rows) == 1 and rows[0]["status"] == "已封存"
        status2, rec = fx.http_json(
            "GET", f"{base}/api/gate/seal-reconcile?blend_no={RACE_BLEND}", token=token
        )
        assert status2 == 200 and rec["lamp"] == "green", rec
    finally:
        stop()
