# -*- coding: utf-8 -*-
"""红档 test_tp_f08_pub_b · 失败测乙（judge_svc 终点旁证 / pile_gate 联读对账灯）。

修复前的假绿：封存对账灯只看上游宽松状态或直接吃最新一条 blend_seal（草稿也在内），
把草稿 BL-景迈03 涂成「可封绿」；对外封存读口会吃进未封档。

收口契约：
  * judge_svc.endpoint_evidence 必须按 blend.judge_no 绑定到 JG-02，旁证其为「退堆」；
  * judge_svc.seal_lamp 对 BL-景迈03 必须亮红（lamp=red / light=红 / sealable=False /
    reconciled=False），绝不能把草稿涂成可封绿；
  * pile_gate.snapshot 的封存栏 blend 只读正式集合（已封存），草稿拆到 draft_blend；
  * pile_gate.seal_reconcile 与 judge_svc 灯同色；
  * 对照：链证齐套的草稿最多亮「黄（待正式抬封）」，正式封存并压指纹后才亮绿、对账平。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "backend"))

import _f08_support as fx  # noqa: E402
from services import blend_svc, judge_svc, pile_gate  # noqa: E402


@pytest.fixture()
def db(tmp_path, monkeypatch):
    fx.use_temp_db(tmp_path, monkeypatch)
    return tmp_path


def test_b1_endpoint_evidence_binds_tuidui_judge(db):
    """终点旁证：BL-景迈03 绑定的 JG-02 是退堆判定，不得旁证为已达终点。"""
    ev = judge_svc.endpoint_evidence(pile_no=fx.JINGMAI_PILE, judge_no=fx.JINGMAI_JUDGE)
    assert ev is not None
    assert ev["judge"] is not None
    assert ev["judge"]["judge_no"] == "JG-02"
    assert ev["judge"]["status"] == "退堆"
    assert ev["bound_match"] is True
    assert ev["endpoint_reached"] is False
    assert ev["returned"] is True
    assert any("退堆" in r for r in ev["reasons"])


def test_b2_seal_lamp_jingmai_draft_is_red(db):
    """对账灯对种子草稿必须红：可封绿是本测要抓的假绿。"""
    lamp = judge_svc.seal_lamp(blend_no=fx.JINGMAI_BLEND)
    assert lamp["blend_status"] == "草稿拼配"
    assert lamp["lamp"] == "red", lamp
    assert lamp.get("light") in ("红", None)
    assert lamp["sealable"] is False
    assert lamp["reconciled"] is False
    assert "退堆" in lamp["reason"] or any(
        c["ok"] is False and "退堆" in c["detail"] for c in lamp["checks"]
    ), lamp

    rec = pile_gate.seal_reconcile(pile_no=fx.JINGMAI_PILE)
    assert rec["lamp"] == "red", rec
    assert rec["reconciled"] is False


def test_b3_gate_seal_column_reads_formal_set_excluding_draft(db):
    """联读拆边：封存栏=正式集合（草稿外）；草稿详情走 draft_blend。"""
    snap = pile_gate.snapshot(fx.JINGMAI_PILE)
    # 修复前 blend 是 ORDER BY id DESC 的任意状态行（草稿）-> 这里必须落空或为正式档
    assert snap["blend"] is None or snap["blend"]["status"] == "已封存"
    assert snap["draft_blend"] is not None
    assert snap["draft_blend"]["blend_no"] == fx.JINGMAI_BLEND
    assert snap["draft_blend"]["status"] == "草稿拼配"

    formal = blend_svc.list_sealed()
    assert formal and all(r["status"] == "已封存" for r in formal)
    assert all(r["blend_no"] != fx.JINGMAI_BLEND for r in formal)
    drafts = blend_svc.list_drafts()
    assert any(r["blend_no"] == fx.JINGMAI_BLEND for r in drafts)

    sealed_read = pile_gate.sealed_collection()
    assert all(r["status"] == "已封存" for r in sealed_read["items"])
    assert all(r["blend_no"] != fx.JINGMAI_BLEND for r in sealed_read["items"])


def test_b4_http_lamp_endpoint_never_greens_poisoned_draft(db):
    """HTTP 对账灯接口对 BL-景迈03 返回红灯与中文拒因。"""
    base, token, stop = fx.start_server()
    try:
        status, data = fx.http_json(
            "GET",
            f"{base}/api/judges/seal-lamp?blend_no={fx.JINGMAI_BLEND}",
            token=token,
        )
        assert status == 200, (status, data)
        assert data["lamp"] == "red", data
        assert data["sealable"] is False
        assert data["reconciled"] is False
        # 中文 query 必须按 UTF-8 解到 BL-景迈03 本体（Bottle 0.13 默认 latin1 解码
        # 百分号会把「景迈」解成乱码而落入「未找到拼配档」的假红），且拒因含退堆
        assert data["blend_no"] == fx.JINGMAI_BLEND, data
        assert data["blend_status"] == "草稿拼配", data
        assert "退堆" in data["reason"], data
        status2, rec = fx.http_json(
            "GET",
            f"{base}/api/gate/seal-reconcile?pile_no={fx.JINGMAI_PILE}",
            token=token,
        )
        assert status2 == 200 and rec["lamp"] == "red", (status2, rec)
        assert rec["pile_no"] == fx.JINGMAI_PILE, rec
        assert "退堆" in rec["reason"], rec
    finally:
        stop()


def test_b5_ready_draft_amber_then_formal_seal_greens(db):
    """对照路径：齐套草稿只能亮黄待封；走正式闸口压指纹后才亮绿对账平。"""
    draft_id = fx.build_ready_chain()
    lamp_draft = judge_svc.seal_lamp(blend_no="BL-RDY-08")
    assert lamp_draft["blend_status"] == "草稿拼配"
    assert lamp_draft["lamp"] in ("amber", "yellow"), lamp_draft
    assert lamp_draft["sealable"] is True
    assert lamp_draft["reconciled"] is False

    item = blend_svc.seal_blend(item_id=draft_id, actor="dispatcher")
    assert item["status"] == "已封存"
    assert item.get("fingerprint"), "正式封存必须压指纹"

    lamp_sealed = judge_svc.seal_lamp(blend_no="BL-RDY-08")
    assert lamp_sealed["lamp"] == "green", lamp_sealed
    assert lamp_sealed["reconciled"] is True
    assert lamp_sealed["fingerprint"] == item["fingerprint"]

    rec = pile_gate.seal_reconcile(pile_no="PILE-RDY-08")
    assert rec["lamp"] == "green" and rec["reconciled"] is True
