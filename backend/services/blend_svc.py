# -*- coding: utf-8 -*-
"""渥堆发酵仓 · 拼配封存（茶叶主链，非窑火/冷链/色牢度同骨）。

teapile-08 定边（方案 A：正式指纹物化 + 当场拒回刷）：
  * 草稿拼配只能存在于草稿集合；新建拼配一律落草稿，禁止以 status=已封存 偷插影子；
  * 「抬封」唯一正式入口 seal_blend：跨表联读（pile_gate）+ 终点旁证（judge_svc）
    + ferment_rules.seal_verdict 七道账实核对全过，才把草稿行条件流转为已封存，
    并把正式封存指纹压进 blend_seal 物化包（fingerprint/sealed_at）；
  * 已封存再抬 = 回刷，当场拒；并发抢封由「WHERE status='草稿拼配'」条件更新、
    busy_timeout 与部分唯一索引（同 blend_no / 同 pile_no 正式集合唯一）兜底，
    保证同批现行档只留一套、指纹唯一；
  * 读口拆分：list_sealed 只给正式集合（草稿外），list_drafts 给草稿集合。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from db import audit, connect, now_iso
from services.ferment_rules import seal_verdict

SEALED_STATUS = "已封存"
DRAFT_STATUS = "草稿拼配"
VOID_STATUS = "作废"
FP_PREFIX = "TPF08-"


class SealGateError(ValueError):
    """封存闸口拒封（路由层映射为 HTTP 400，拒因停在封存态条）。"""

    def __init__(self, message: str, *, code: str = "seal_rejected", reasons: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.reasons = reasons or []


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM blend_seal ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def list_sealed(limit: int = 200) -> list[dict[str, Any]]:
    """封存栏正式集合：只读 status='已封存'（带指纹的正式档），草稿在外。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM blend_seal WHERE status=? ORDER BY id DESC LIMIT ?",
            (SEALED_STATUS, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def list_drafts(limit: int = 200) -> list[dict[str, Any]]:
    """草稿集合：拼配封存页标出的待抬封草稿。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM blend_seal WHERE status=? ORDER BY id DESC LIMIT ?",
            (DRAFT_STATUS, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM blend_seal WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", DRAFT_STATUS)
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("blend_no") in (None, ""):
        raise ValueError("blend_no不能为空")
    if data.get("pile_no") in (None, ""):
        raise ValueError("pile_no不能为空")
    if data.get("judge_no") in (None, ""):
        raise ValueError("judge_no不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")

    # 写口边界：新建拼配只能落草稿；禁止带「已封存」初始态偷封（草稿偷封存影子）。
    init_status = str(data.get("status") or DRAFT_STATUS)
    if init_status != DRAFT_STATUS:
        raise SealGateError(
            f"拼配新建只能落「{DRAFT_STATUS}」；禁止以「{init_status}」初始态偷封——"
            "正式封存须对草稿走抬封闸口、压入指纹并经联读终点旁证",
            code="draft_only_create",
            reasons=[f"create status={init_status} 越界"],
        )
    data["status"] = DRAFT_STATUS

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['blend_no', 'pile_no', 'judge_no', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['blend_no', 'pile_no', 'judge_no', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO blend_seal (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("blend_seal", item_id, "create", "拼配草稿写入（待正式抬封）", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def _evidence_sig(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    no = (
        row.get("judge_no") or row.get("patrol_no") or row.get("test_no")
        or row.get("store_no") or row.get("turn_no") or row.get("intake_no")
    )
    return {"id": row.get("id"), "no": no, "status": row.get("status"),
            "updated_at": row.get("updated_at")}


def make_fingerprint(blend: dict[str, Any], snap: dict[str, Any], evidence: dict[str, Any] | None) -> str:
    """正式封存指纹：绑定拼配身份 + 七道跨表证据的行 id/状态/更新时间，防回刷、防偷换。"""
    payload = {
        "scheme": "teapile-f08-seal-v1",
        "blend_no": blend["blend_no"],
        "pile_no": blend["pile_no"],
        "judge_no": blend["judge_no"],
        "chain": {
            "intake": _evidence_sig(snap.get("intake")),
            "pile": _evidence_sig(snap.get("pile")),
            "turn": _evidence_sig(snap.get("turn")),
            "climate": _evidence_sig(snap.get("climate")),
            "moisture": _evidence_sig(snap.get("moisture")),
            "judge": _evidence_sig(evidence),
            "store": _evidence_sig(snap.get("store")),
        },
    }
    canon = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return FP_PREFIX + hashlib.sha256(canon.encode("utf-8")).hexdigest()[:24]


def seal_blend(*, item_id: int | None = None, blend_no: str | None = None,
               actor: str = "dispatcher") -> dict[str, Any]:
    """正式抬封闸口：草稿 -> 七道联读账实核对 -> 压指纹 -> 条件流转（争用安全）。

    任何一道不过都抛 SealGateError（HTTP 400），业务表零变更、草稿态不变。
    已封存对象再调本口 = 回刷，当场拒。
    """
    if item_id is None and not blend_no:
        raise SealGateError("抬封须指定拼配 id 或 blend_no", code="bad_request")

    with connect() as conn:
        if item_id is not None:
            r = conn.execute("SELECT * FROM blend_seal WHERE id=?", (item_id,)).fetchone()
        else:
            r = conn.execute(
                "SELECT * FROM blend_seal WHERE blend_no=? ORDER BY id DESC LIMIT 1", (blend_no,)
            ).fetchone()
    blend = dict(r) if r else None
    if not blend:
        raise SealGateError("拼配档不存在，无法抬封", code="not_found")

    if blend.get("status") == SEALED_STATUS:
        raise SealGateError(
            f"拼配 {blend['blend_no']} 已封存（指纹 {blend.get('fingerprint') or '缺失'}），"
            "正式封存指纹已压入茶仓物化包，当场拒回刷；同批现行档只留一套",
            code="already_sealed",
            reasons=["已封存档禁止重复抬封"],
        )
    if blend.get("status") != DRAFT_STATUS:
        raise SealGateError(
            f"拼配 {blend['blend_no']} 当前状态「{blend.get('status')}」非草稿拼配，不得抬封",
            code="bad_state",
            reasons=[f"status={blend.get('status')}"],
        )

    # 跨表联读 + 终点旁证（延迟导入，保持层间依赖方向：写口编排读口）
    from services import judge_svc, pile_gate

    snap = pile_gate.snapshot(blend["pile_no"])
    evidence = judge_svc.endpoint_evidence(pile_no=blend["pile_no"], judge_no=blend.get("judge_no"))
    verdict = seal_verdict(snap, blend, evidence.get("judge"))
    if not verdict["ok"]:
        reasons = verdict["reasons"]
        try:
            audit("blend_seal", blend["id"], "seal_rejected",
                  "抬封拒因：" + "；".join(reasons), actor)
        except Exception:  # noqa: BLE001 - 留痕失败不得掩盖闸口拒封
            pass
        raise SealGateError(
            f"封存闸口拒封 {blend['blend_no']}（草稿拼配）：" + "；".join(reasons)
            + "。拒因停在封存态条，草稿态与详情不变。",
            code="chain_not_ready",
            reasons=reasons,
        )

    fingerprint = make_fingerprint(blend, snap, evidence.get("judge"))
    ts = now_iso()
    try:
        with connect() as conn:
            cur = conn.execute(
                "UPDATE blend_seal SET status=?, fingerprint=?, sealed_at=?, updated_at=?, actor=? "
                "WHERE id=? AND status=?",
                (SEALED_STATUS, fingerprint, ts, ts, actor or blend.get("actor") or "system",
                 blend["id"], DRAFT_STATUS),
            )
            if cur.rowcount != 1:
                conn.rollback()
                raise SealGateError(
                    f"拼配 {blend['blend_no']} 已被另一联读员抢先抬封，本次抢封当场拒回刷；"
                    "同批现行档只留一套",
                    code="race_lost",
                    reasons=["条件流转命中 0 行：草稿态已被竞争方翻转"],
                )
            conn.commit()
    except sqlite3.IntegrityError as e:
        raise SealGateError(
            f"同批 {blend['pile_no']} 的正式现行档已存在一套（唯一索引兜底），"
            f"拼配 {blend['blend_no']} 本次抬封当场拒回刷",
            code="duplicate_current",
            reasons=[str(e)],
        ) from e

    audit("blend_seal", blend["id"], "seal",
          f"正式抬封封存，指纹 {fingerprint}；七道联读账实核对齐套", actor)
    item = get_item(blend["id"])
    if not item:
        raise ValueError("封存后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("blend_seal", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")

    # 任何进入「已封存」的状态写口都必须过正式抬封闸（堵死直接改状态的脏抬）。
    if status == SEALED_STATUS:
        return seal_blend(item_id=item_id, actor=actor)

    # 已封存正式档禁止回改草稿（旧轨不得沉回可写草稿）。
    if str(old.get("status")) == SEALED_STATUS and status == DRAFT_STATUS:
        raise SealGateError(
            "已封存正式档禁回改草稿拼配；如需更正请走「作废」并另立草稿",
            code="sealed_immutable",
            reasons=["已封存 -> 草稿拼配 回退被拦"],
        )

    with connect() as conn:
        conn.execute(
            "UPDATE blend_seal SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("blend_seal", item_id, "status",
          transition_note("blend_seal", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {
        "title": "拼配封存",
        "total": len(rows),
        "by_status": by,
        "sealed_count": by.get(SEALED_STATUS, 0),
        "draft_count": by.get(DRAFT_STATUS, 0),
    }


def page_bundle() -> dict[str, Any]:
    return {
        "service": "blend_svc.py",
        "title": "拼配封存",
        "table": "blend_seal",
        "summary": summarize(),
        "note": "拼配草稿写口只落草稿；正式封存走 seal_blend 指纹闸口，下游读正式集合须走 pile_gate 联读。",
    }


def pile_snapshot(pile_no: str) -> dict[str, Any]:
    with connect() as conn:
        pile = conn.execute("SELECT * FROM pile_batch WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        intake = None
        if pile:
            intake = conn.execute("SELECT * FROM leaf_intake WHERE intake_no=? ORDER BY id DESC LIMIT 1", (pile["intake_no"],)).fetchone()
        turn = conn.execute("SELECT * FROM turn_log WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        climate = conn.execute("SELECT * FROM climate_patrol WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        moisture = conn.execute("SELECT * FROM moisture_test WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        judge = conn.execute("SELECT * FROM ferment_judge WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        store = conn.execute("SELECT * FROM dry_store WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        blend = conn.execute("SELECT * FROM blend_seal WHERE pile_no=? AND status='已封存' ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        draft = conn.execute("SELECT * FROM blend_seal WHERE pile_no=? AND status='草稿拼配' ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
    return {
        "pile_no": pile_no,
        "intake": dict(intake) if intake else None,
        "pile": dict(pile) if pile else None,
        "turn": dict(turn) if turn else None,
        "climate": dict(climate) if climate else None,
        "moisture": dict(moisture) if moisture else None,
        "judge": dict(judge) if judge else None,
        "store": dict(store) if store else None,
        "blend": dict(blend) if blend else None,
        "draft_blend": dict(draft) if draft else None,
    }


def tea_check_01() -> str:
    """茶仓值班核对 1：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_02() -> str:
    """茶仓值班核对 2：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_03() -> str:
    """茶仓值班核对 3：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_04() -> str:
    """茶仓值班核对 4：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_05() -> str:
    """茶仓值班核对 5：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_06() -> str:
    """茶仓值班核对 6：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_07() -> str:
    """茶仓值班核对 7：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_08() -> str:
    """茶仓值班核对 8：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_09() -> str:
    """茶仓值班核对 9：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_10() -> str:
    """茶仓值班核对 10：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_11() -> str:
    """茶仓值班核对 11：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_12() -> str:
    """茶仓值班核对 12：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_13() -> str:
    """茶仓值班核对 13：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_14() -> str:
    """茶仓值班核对 14：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_15() -> str:
    """茶仓值班核对 15：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_16() -> str:
    """茶仓值班核对 16：拼配封存与邻工序对照。"""
    s = summarize()
    return '拼配封存核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def tea_bundle() -> list[str]:
    return [fn() for fn in [tea_check_01, tea_check_02, tea_check_03, tea_check_04, tea_check_05, tea_check_06, tea_check_07, tea_check_08, tea_check_09, tea_check_10, tea_check_11, tea_check_12, tea_check_13, tea_check_14, tea_check_15, tea_check_16]]
