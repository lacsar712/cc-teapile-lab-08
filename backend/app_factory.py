# -*- coding: utf-8 -*-
from __future__ import annotations
import os
from pathlib import Path
from bottle import Bottle, request, response, static_file, redirect
from auth import ensure_users, login
from session_util import current_user, require_login, require_write
from seed import seed_data
from services import pile_gate
from services.policy import policy_bundle

FRONTEND = Path(os.environ.get("TEAPILE_FRONTEND") or str(Path(__file__).resolve().parents[1] / "frontend"))
PAGE_SLUGS = ['leaves', 'piles', 'turns', 'climates', 'moistures', 'judges', 'drystores', 'blends']


def _qget(name: str, default: str | None = None) -> str | None:
    """从原始 QUERY_STRING 按 UTF-8 取查询参数。

    Bottle 0.13 的 ``_parse_qsl`` 把 ``urllib.parse.unquote`` 固定成
    ``encoding='latin1'``（bottle.py 中 ``urlunquote = partial(unquote, encoding='latin1')``），
    浏览器/urllib 按标准发出的 UTF-8 百分号编码中文（如 ``pile_no=PILE-景迈03``）
    会被还原成 latin-1 乱码，导致按中文拼配号/批号的联读查不到档。
    本仓页面与数据一律 UTF-8，这里绕过 Bottle 的 latin1 解析，直接重解原始查询串。
    """
    from urllib.parse import parse_qsl

    raw = request.environ.get("QUERY_STRING", "") or ""
    for key, value in parse_qsl(raw, encoding="utf-8", errors="replace", keep_blank_values=True):
        if key == name:
            return value
    return default


def create_app() -> Bottle:
    ensure_users()
    seed_data()
    app = Bottle()

    @app.get("/login")
    def login_page():
        return static_file("login.html", root=str(FRONTEND))

    @app.post("/api/login")
    def api_login():
        body = request.json or {}
        token = login(str(body.get("username") or ""), str(body.get("password") or ""))
        if not token:
            response.status = 401
            return {"error": "用户名或密码错误"}
        response.set_cookie("teapile_session", token, path="/", httponly=True)
        from auth import user_of
        return {"ok": True, "user": user_of(token), "token": token}

    @app.post("/api/logout")
    def api_logout():
        response.delete_cookie("teapile_session", path="/")
        return {"ok": True}

    @app.get("/api/me")
    def api_me():
        return {"user": require_login()}

    @app.get("/api/policy")
    def api_policy():
        require_login()
        return policy_bundle()

    @app.get("/api/gate/snapshot")
    def api_snapshot():
        require_login()
        return pile_gate.snapshot(_qget("pile_no") or "")

    @app.get("/api/gate/triage")
    def api_triage():
        require_login()
        return pile_gate.triage()

    @app.get("/api/gate/board")
    def api_board():
        require_login()
        return pile_gate.board()


    @app.get("/api/leaves")
    def api_list_leaves():
        require_login()
        from services import leaf_svc as svc
        return {"items": svc.list_items()}

    @app.get("/api/leaves/summary")
    def api_sum_leaves():
        require_login()
        from services import leaf_svc as svc
        return svc.summarize()

    @app.post("/api/leaves")
    def api_create_leaves():
        u = require_write()
        from services import leaf_svc as svc
        body = request.json or {}
        try:
            item = svc.create_item(body, u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.post("/api/leaves/<item_id:int>/status")
    def api_status_leaves(item_id):
        u = require_write()
        from services import leaf_svc as svc
        body = request.json or {}
        try:
            item = svc.update_status(item_id, str(body.get("status") or ""), u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.get("/api/piles")
    def api_list_piles():
        require_login()
        from services import pile_svc as svc
        return {"items": svc.list_items()}

    @app.get("/api/piles/summary")
    def api_sum_piles():
        require_login()
        from services import pile_svc as svc
        return svc.summarize()

    @app.post("/api/piles")
    def api_create_piles():
        u = require_write()
        from services import pile_svc as svc
        body = request.json or {}
        try:
            item = svc.create_item(body, u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.post("/api/piles/<item_id:int>/status")
    def api_status_piles(item_id):
        u = require_write()
        from services import pile_svc as svc
        body = request.json or {}
        try:
            item = svc.update_status(item_id, str(body.get("status") or ""), u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.get("/api/turns")
    def api_list_turns():
        require_login()
        from services import turn_svc as svc
        return {"items": svc.list_items()}

    @app.get("/api/turns/summary")
    def api_sum_turns():
        require_login()
        from services import turn_svc as svc
        return svc.summarize()

    @app.post("/api/turns")
    def api_create_turns():
        u = require_write()
        from services import turn_svc as svc
        body = request.json or {}
        try:
            item = svc.create_item(body, u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.post("/api/turns/<item_id:int>/status")
    def api_status_turns(item_id):
        u = require_write()
        from services import turn_svc as svc
        body = request.json or {}
        try:
            item = svc.update_status(item_id, str(body.get("status") or ""), u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.get("/api/climates")
    def api_list_climates():
        require_login()
        from services import climate_svc as svc
        return {"items": svc.list_items()}

    @app.get("/api/climates/summary")
    def api_sum_climates():
        require_login()
        from services import climate_svc as svc
        return svc.summarize()

    @app.post("/api/climates")
    def api_create_climates():
        u = require_write()
        from services import climate_svc as svc
        body = request.json or {}
        try:
            item = svc.create_item(body, u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.post("/api/climates/<item_id:int>/status")
    def api_status_climates(item_id):
        u = require_write()
        from services import climate_svc as svc
        body = request.json or {}
        try:
            item = svc.update_status(item_id, str(body.get("status") or ""), u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.get("/api/moistures")
    def api_list_moistures():
        require_login()
        from services import moisture_svc as svc
        return {"items": svc.list_items()}

    @app.get("/api/moistures/summary")
    def api_sum_moistures():
        require_login()
        from services import moisture_svc as svc
        return svc.summarize()

    @app.post("/api/moistures")
    def api_create_moistures():
        u = require_write()
        from services import moisture_svc as svc
        body = request.json or {}
        try:
            item = svc.create_item(body, u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.post("/api/moistures/<item_id:int>/status")
    def api_status_moistures(item_id):
        u = require_write()
        from services import moisture_svc as svc
        body = request.json or {}
        try:
            item = svc.update_status(item_id, str(body.get("status") or ""), u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.get("/api/judges")
    def api_list_judges():
        require_login()
        from services import judge_svc as svc
        return {"items": svc.list_items()}

    @app.get("/api/judges/summary")
    def api_sum_judges():
        require_login()
        from services import judge_svc as svc
        return svc.summarize()

    @app.post("/api/judges")
    def api_create_judges():
        u = require_write()
        from services import judge_svc as svc
        body = request.json or {}
        try:
            item = svc.create_item(body, u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.post("/api/judges/<item_id:int>/status")
    def api_status_judges(item_id):
        u = require_write()
        from services import judge_svc as svc
        body = request.json or {}
        try:
            item = svc.update_status(item_id, str(body.get("status") or ""), u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.get("/api/drystores")
    def api_list_drystores():
        require_login()
        from services import store_svc as svc
        return {"items": svc.list_items()}

    @app.get("/api/drystores/summary")
    def api_sum_drystores():
        require_login()
        from services import store_svc as svc
        return svc.summarize()

    @app.post("/api/drystores")
    def api_create_drystores():
        u = require_write()
        from services import store_svc as svc
        body = request.json or {}
        try:
            item = svc.create_item(body, u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.post("/api/drystores/<item_id:int>/status")
    def api_status_drystores(item_id):
        u = require_write()
        from services import store_svc as svc
        body = request.json or {}
        try:
            item = svc.update_status(item_id, str(body.get("status") or ""), u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.get("/api/blends")
    def api_list_blends():
        require_login()
        from services import blend_svc as svc
        return {"items": svc.list_items()}

    @app.get("/api/blends/summary")
    def api_sum_blends():
        require_login()
        from services import blend_svc as svc
        return svc.summarize()

    @app.post("/api/blends")
    def api_create_blends():
        u = require_write()
        from services import blend_svc as svc
        body = request.json or {}
        try:
            item = svc.create_item(body, u["username"])
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.post("/api/blends/<item_id:int>/status")
    def api_status_blends(item_id):
        u = require_write()
        from services import blend_svc as svc
        body = request.json or {}
        try:
            item = svc.update_status(item_id, str(body.get("status") or ""), u["username"])
        except svc.SealGateError as e:
            # 脏状态路径（直接把 status 改成已封存）同样走封存闸口，拒因结构化返回
            response.status = 400
            return {"error": str(e), "code": e.code, "reasons": e.reasons}
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        return {"item": item}

    @app.get("/api/blends/sealed")
    def api_list_sealed_blends():
        # 封存栏对外读口：只读正式集合（已封存+指纹+同批复核），草稿/影子在外
        require_login()
        return pile_gate.sealed_collection()

    @app.post("/api/blends/<item_id:int>/seal")
    def api_seal_blend_item(item_id):
        # 正式抬封闸口：草稿 -> 七道联读账实 -> 指纹物化；拒因 400 停在封存态条
        u = require_write()
        from services import blend_svc as svc
        try:
            item = svc.seal_blend(item_id=item_id, actor=u["username"])
        except svc.SealGateError as e:
            response.status = 400
            return {"error": str(e), "code": e.code, "reasons": e.reasons}
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        from services import judge_svc
        return {"item": item, "lamp": judge_svc.seal_lamp(item_id=item_id)}

    @app.post("/api/blends/seal")
    def api_seal_blend_by_no():
        u = require_write()
        from services import blend_svc as svc
        body = request.json or {}
        try:
            item = svc.seal_blend(
                item_id=body.get("item_id"),
                blend_no=str(body.get("blend_no") or "") or None,
                actor=u["username"],
            )
        except svc.SealGateError as e:
            response.status = 400
            return {"error": str(e), "code": e.code, "reasons": e.reasons}
        except ValueError as e:
            response.status = 400
            return {"error": str(e)}
        from services import judge_svc
        return {"item": item, "lamp": judge_svc.seal_lamp(item_id=item["id"])}

    @app.get("/api/judges/seal-lamp")
    def api_judge_seal_lamp():
        # 封存对账灯（judge_svc 终点旁证）：草稿永不绿
        require_login()
        from services import judge_svc as svc
        item_id_raw = _qget("item_id")
        item_id = int(item_id_raw) if item_id_raw and item_id_raw.isdigit() else None
        return svc.seal_lamp(
            blend_no=_qget("blend_no") or None,
            pile_no=_qget("pile_no") or None,
            item_id=item_id,
        )

    @app.get("/api/gate/seal-reconcile")
    def api_gate_seal_reconcile():
        # 联读席封存对账：灯语 + 正式集合 + 同批现行档套数
        require_login()
        item_id_raw = _qget("item_id")
        item_id = int(item_id_raw) if item_id_raw and item_id_raw.isdigit() else None
        return pile_gate.seal_reconcile(
            blend_no=_qget("blend_no") or None,
            pile_no=_qget("pile_no") or None,
            item_id=item_id,
        )


    @app.get("/static/<filepath:path>")
    def static_files(filepath):
        return static_file(filepath, root=str(FRONTEND))

    @app.get("/")
    def home():
        if not current_user():
            return redirect("/login")
        return redirect("/leaves.html")

    def _bind_page(slug: str):
        @app.get(f"/{slug}.html")
        def _page(slug=slug):
            if not current_user():
                return redirect("/login")
            return static_file(f"{slug}.html", root=str(FRONTEND))
        return _page

    for s in PAGE_SLUGS:
        _bind_page(s)

    return app
