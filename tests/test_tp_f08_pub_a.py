# -*- coding: utf-8 -*-
"""红档 test_tp_f08_pub_a · 失败测甲（blend_svc 写口）。

场景：联读席对种子样 BL-景迈03（PILE-景迈03 / JG-02 退堆、水分未测、干仓待办）
做“草稿脏抬封存”。修复前既有写口会把草稿直接写成「已封存」，甚至偷插一条已封存影子，
导致封存条数与同批现行档变多。

收口四条（本文件逐条钉死）：
  1. 封存条数零增（blend_seal 总行数 / 已封存数均不变）；
  2. 拒因非空且落在封存态条语义上（服务层 ValueError 文案 / HTTP 400 error）；
  3. BL-景迈03 详情核对仍为「草稿拼配」、无封存指纹；
  4. 同批现行档只留一套（按 blend_no / pile_no 的已封存计数）。

流程要求：本文件在未改源码前必须先红（pytest 失败/报错），见红后才允许改实现。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "backend"))

import _f08_support as fx  # noqa: E402
from services import blend_svc  # noqa: E402


@pytest.fixture()
def db(tmp_path, monkeypatch):
    fx.use_temp_db(tmp_path, monkeypatch)
    return tmp_path


def test_a0_fixture_starts_as_draft_jingmai(db):
    """夹具自检：BL-景迈03 必须是草稿，且种子里只有 BL-勐海01 一套已封存。"""
    row = fx.blend_by_no(fx.JINGMAI_BLEND)
    assert row is not None
    assert row["status"] == "草稿拼配"
    assert row["pile_no"] == fx.JINGMAI_PILE
    assert row["judge_no"] == fx.JINGMAI_JUDGE
    c = fx.blend_counts()
    assert c["sealed"] == 1
    assert c["total"] == 2


def test_a1_generic_status_dirty_raise_is_refused(db):
    """既有状态写口 POST /api/blends/<id>/status 不得把草稿脏抬成已封存。"""
    row = fx.blend_by_no(fx.JINGMAI_BLEND)
    before = fx.blend_counts()
    with pytest.raises(ValueError) as excinfo:
        blend_svc.update_status(row["id"], "已封存", "dispatcher")
    msg = str(excinfo.value)
    assert msg, "拒因不能为空（须能停在封存态条）"
    # 拒因必须说清是封存闸口/链证阻断，而不是裸的状态非法
    assert any(k in msg for k in ("封存", "草稿", "退堆", "干仓", "水分", "联读", "指纹"))
    after = fx.blend_counts()
    assert after == before, f"脏抬后账实变化: before={before} after={after}"
    fresh = fx.blend_by_no(fx.JINGMAI_BLEND)
    assert fresh["status"] == "草稿拼配"
    assert not fresh.get("fingerprint")


def test_a2_create_sealed_shadow_smuggle_is_refused(db):
    """草稿偷封存：create_item 直接带 status=已封存 偷插影子行，必须当场拒回。"""
    before = fx.blend_counts()
    with pytest.raises(ValueError) as excinfo:
        blend_svc.create_item(
            {
                "blend_no": fx.JINGMAI_BLEND,
                "pile_no": fx.JINGMAI_PILE,
                "judge_no": fx.JINGMAI_JUDGE,
                "status": "已封存",
                "note": "草稿偷封存影子",
            },
            "dispatcher",
        )
    assert any(k in str(excinfo.value) for k in ("草稿", "封存", "闸口", "指纹"))
    after = fx.blend_counts()
    assert after["total"] == before["total"], "偷封影子不得新增拼配行"
    assert after["sealed"] == before["sealed"], "封存条数零增"
    rows = [r for r in blend_svc.list_items(500) if r["blend_no"] == fx.JINGMAI_BLEND]
    assert len(rows) == 1
    assert rows[0]["status"] == "草稿拼配"


def test_a3_formal_seal_gate_rejects_poisoned_jingmai(db):
    """正式抬封闸口对链证不全的 BL-景迈03 同样拒封，且不压指纹、不改态。"""
    row = fx.blend_by_no(fx.JINGMAI_BLEND)
    with pytest.raises(ValueError) as excinfo:
        blend_svc.seal_blend(item_id=row["id"], actor="dispatcher")
    msg = str(excinfo.value)
    # 景迈样的跨表事实：终点 JG-02 退堆、水分 MS-02 未测、干仓 DS-02 待干仓
    assert ("退堆" in msg) or ("不得封存" in msg) or ("终点" in msg)
    fresh = fx.blend_by_no(fx.JINGMAI_BLEND)
    assert fresh["status"] == "草稿拼配"
    assert not fresh.get("fingerprint")
    assert fx.blend_counts()["sealed"] == 1


def test_a4_http_status_endpoint_returns_seal_rejection(db):
    """HTTP 写口同款拒因：400 + error 文案停在封存态条语义；读口仍见草稿。"""
    base, token, stop = fx.start_server()
    try:
        row = fx.blend_by_no(fx.JINGMAI_BLEND)
        status, data = fx.http_json(
            "POST", f"{base}/api/blends/{row['id']}/status", token=token,
            body={"status": "已封存"},
        )
        assert status == 400, (status, data)
        assert data.get("error"), "拒因 error 文案缺失"
        assert any(k in data["error"] for k in ("封存", "草稿", "退堆", "干仓", "水分"))
        status2, listed = fx.http_json("GET", f"{base}/api/blends", token=token)
        assert status2 == 200
        jm = [it for it in listed["items"] if it["blend_no"] == fx.JINGMAI_BLEND]
        assert len(jm) == 1 and jm[0]["status"] == "草稿拼配"
        sealed = [it for it in listed["items"] if it["status"] == "已封存"]
        assert len(sealed) == 1 and sealed[0]["blend_no"] == "BL-勐海01"
    finally:
        stop()
