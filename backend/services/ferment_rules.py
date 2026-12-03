# -*- coding: utf-8 -*-
"""渥堆工序 readiness：把联读快照翻成中文可点结论，供页面与写口预检共用。"""
from __future__ import annotations
from typing import Any
from services.policy import (
    MIN_TURN_GAP_HOURS,
    can_draw_moisture,
    can_dry_store,
    can_judge_endpoint,
    can_open_turn,
    can_seal_blend,
)


def _st(row: dict[str, Any] | None, key: str = "status") -> str | None:
    if not row:
        return None
    return str(row.get(key) or "") or None


def readiness_from_snapshot(snap: dict[str, Any]) -> dict[str, Any]:
    pile = snap.get("pile") or {}
    intake = snap.get("intake") or {}
    turn = snap.get("turn") or {}
    climate = snap.get("climate") or {}
    moisture = snap.get("moisture") or {}
    judge = snap.get("judge") or {}
    store = snap.get("store") or {}
    blend = snap.get("blend") or {}

    checks: list[dict[str, Any]] = []
    intake_ok = _st(intake) == "已验收"
    checks.append({
        "code": "leaf_accepted",
        "title": "鲜叶已验收",
        "ok": intake_ok,
        "detail": "已验收" if intake_ok else "待验收鲜叶不得立正式渥堆批、不得开温湿巡检",
    })

    pile_st = _st(pile) or ""
    turn_ok, turn_msg = can_open_turn(pile_st) if pile_st else (False, "无渥堆批")
    checks.append({"code": "open_turn", "title": "可否开翻堆", "ok": turn_ok, "detail": turn_msg})

    moist_ok, moist_msg = can_draw_moisture(_st(climate))
    checks.append({"code": "draw_moisture", "title": "可否抽水分", "ok": moist_ok, "detail": moist_msg})

    judge_ok, judge_msg = can_judge_endpoint(_st(moisture), _st(turn), _st(climate))
    checks.append({"code": "judge_endpoint", "title": "可否判终点", "ok": judge_ok, "detail": judge_msg})

    dry_ok, dry_msg = can_dry_store(_st(judge), _st(judge, "rank"))
    checks.append({"code": "dry_store", "title": "可否出堆干仓", "ok": dry_ok, "detail": dry_msg})

    seal_ok, seal_msg = can_seal_blend(_st(store), _st(judge), _st(blend))
    checks.append({"code": "seal_blend", "title": "可否封存拼配", "ok": seal_ok, "detail": seal_msg})

    gap = float(turn.get("gap_hours") or 0) if turn else 0.0
    gap_ok = (not turn) or gap >= MIN_TURN_GAP_HOURS or _st(turn) != "已翻"
    checks.append({
        "code": "turn_gap",
        "title": "翻堆间隔",
        "ok": gap_ok if turn else True,
        "detail": f"最近间隔 {gap}h，下限 {MIN_TURN_GAP_HOURS}h" if turn else "尚无翻堆记录",
    })

    blocked = [c for c in checks if not c["ok"]]
    return {
        "pile_no": snap.get("pile_no"),
        "ready_count": sum(1 for c in checks if c["ok"]),
        "blocked_count": len(blocked),
        "checks": checks,
        "blocked": blocked,
        "summary_zh": ("主链可继续" if not blocked else "；".join(c["detail"] for c in blocked[:4])),
    }


def seal_verdict(
    snap: dict[str, Any],
    blend: dict[str, Any] | None,
    bound_judge: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """拼配抬封闸口的跨表账实核对（blend_svc 写口与 judge_svc 对账灯共用）。

    只读拼装，不写表。七道链证 + 拼配自身态，任一不过即 ok=False 并给中文拒因。
    关键边界：终点旁证必须按 blend.judge_no 精确绑定；退堆一票否决；
    候选必须是草稿拼配（已封存对象的重复抬封由调用方按回刷处理）。
    """
    intake = snap.get("intake") or {}
    pile = snap.get("pile") or {}
    turn = snap.get("turn") or {}
    climate = snap.get("climate") or {}
    moisture = snap.get("moisture") or {}
    store = snap.get("store") or {}
    checks: list[dict[str, Any]] = []

    def add(code: str, title: str, ok: bool, detail: str) -> None:
        checks.append({"code": code, "title": title, "ok": bool(ok), "detail": detail})

    intake_st = _st(intake)
    add("intake_accepted", "鲜叶已验收", intake_st == "已验收",
        "鲜叶已验收" if intake_st == "已验收" else "鲜叶未验收，不得立拼配封存")

    pile_st = _st(pile) or ""
    pile_ok = pile_st in ("正式渥堆", "已出堆")
    add("pile_formal", "渥堆批已成批", pile_ok,
        f"渥堆批状态「{pile_st}」可联读" if pile_ok else "试堆或缺失渥堆批，不得抬封拼配")

    turn_count = int(snap.get("turn_count") or 0)
    turn_st = _st(turn)
    turn_ok = turn_st == "已翻" and turn_count >= 1
    add("turn_done", "翻堆记录已翻", turn_ok,
        "已有 status=已翻 的翻堆记录" if turn_ok else "翻堆记录未齐（须有已翻记录）")

    climate_st = _st(climate)
    add("climate_patrolled", "温湿巡检已巡", climate_st == "已巡",
        "温湿巡检已巡" if climate_st == "已巡" else "温湿未巡，封存联读缺证")

    moist_st = _st(moisture)
    moist_val = moisture.get("moisture_pct") if moisture else None
    moist_ok = moist_st == "达标"
    add(
        "moisture_pass", "水分抽检达标", moist_ok,
        f"水分 {moist_val}%、状态「{moist_st}」达标" if moist_ok
        else f"水分抽检未达标（状态「{moist_st or '无'}」/ {moist_val}%），不得封存",
    )

    # 终点旁证：优先使用按 blend.judge_no 精确绑定的记录（judge_svc.endpoint_evidence）
    j = bound_judge or snap.get("judge") or {}
    j_st = _st(j)
    j_rank = str(j.get("rank") or "") if j else ""
    bound_no = (blend or {}).get("judge_no")
    bound_match = bool(j) and (not bound_no or j.get("judge_no") == bound_no)
    if j_st == "退堆" or j_rank == "退堆":
        j_ok, j_msg = False, (
            f"终点判定 {j.get('judge_no') if j else bound_no} 为「退堆」，退堆判定不得封存拼配样"
        )
    elif not j:
        j_ok, j_msg = False, f"拼配绑定判定号 {bound_no} 无发酵终点旁证"
    elif not bound_match:
        j_ok, j_msg = False, (
            f"拼配判定号 {bound_no} 与终点旁证 {j.get('judge_no')} 不绑定，跨表账实不符"
        )
    elif j_st != "已达终点":
        j_ok, j_msg = False, f"发酵终点状态为「{j_st}」，未达终点不得封存拼配"
    else:
        j_ok, j_msg = True, f"终点 {j.get('judge_no')} 已达终点（{j_rank or '达标出堆'}）"
    add("judge_endpoint", "发酵终点旁证", j_ok, j_msg)

    store_st = _st(store)
    store_ok = store_st == "已干仓"
    add(
        "store_dry", "出堆干仓已完成", store_ok,
        "干仓已完成" if store_ok else f"干仓状态「{store_st or '无'}」，未干仓禁立拼配样封存",
    )

    blend_st = _st(blend)
    if blend_st == "已封存":
        b_ok, b_msg = False, "该拼配已封存并压指纹，正式档重复抬封当场拒回刷"
    elif blend_st == "草稿拼配":
        b_ok, b_msg = True, "候选为草稿拼配，链证齐套可走正式抬封闸口"
    elif blend_st is None:
        b_ok, b_msg = False, "无拼配档可抬封"
    else:
        b_ok, b_msg = False, f"拼配状态「{blend_st}」非草稿拼配，不得抬封"
    add("blend_state", "拼配态为草稿", b_ok, b_msg)

    reasons = [c["detail"] for c in checks if not c["ok"]]
    return {
        "ok": not reasons,
        "reasons": reasons,
        "checks": checks,
        "ready_count": sum(1 for c in checks if c["ok"]),
        "chain_checks": [c for c in checks if c["code"] != "blend_state"],
    }
