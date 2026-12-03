/* 渥堆发酵仓 · 拼配封存
 * teapile-08：只堵「草稿拼配冒充已封存」。
 * - 草稿行显式标出并给「抬封封存」按钮，走 POST /api/blends/<id>/seal 正式闸口；
 * - 服务端拒因（code/reasons）常驻 #seal-state-bar，刷新不抹掉；
 * - 每次动作后重拉表格 + 联读对账，核对草稿态不变、封存条数零增、同批一套。
 */
(function () {
  "use strict";

  const api = "/api/blends";
  const title = "拼配封存";
  const JINGMAI_NO = "BL-景迈03";

  let rows = [];
  let canWrite = true;

  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, (s) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[s]));
  }

  function statusChip(st) {
    if (st === "已封存") return '<span class="chip ok">已封存</span>';
    if (st === "草稿拼配") return '<span class="chip warn">草稿拼配</span>';
    if (st === "作废") return '<span class="chip">作废</span>';
    return '<span class="chip">' + esc(st || "未知") + "</span>";
  }

  function fpCell(r) {
    if (!r.fingerprint) return '<span class="muted">—</span>';
    const fp = String(r.fingerprint);
    return '<span class="fp-short" title="' + esc(fp) + '">' + esc(fp.slice(0, 18)) + "…</span>";
  }

  function checksHtml(checks) {
    if (!checks || !checks.length) return "";
    return '<div class="readiness-grid" style="margin-top:8px">' + checks.map((c) =>
      '<div class="readiness-card ' + (c.ok ? "" : "blocked") + '">' +
      '<div class="status-pill">' + esc(c.title) + "</div>" +
      '<div class="chip ' + (c.ok ? "ok" : "warn") + '">' + (c.ok ? "通过" : "阻断") + "</div>" +
      '<p class="muted">' + esc(c.detail) + "</p></div>"
    ).join("") + "</div>";
  }

  /* ---- 封存态条：拒因停在这里，任何 refresh 都不清空 ---- */
  function showSealBar(kind, pill, html) {
    const bar = document.getElementById("seal-state-bar");
    bar.classList.remove("hidden", "ok", "err", "info");
    bar.classList.add(kind);
    document.getElementById("seal-pill").textContent = pill;
    document.getElementById("seal-state-text").innerHTML = html;
  }

  /* ---- 在仓表格 ---- */
  function renderTable() {
    const el = document.getElementById("data-table");
    if (!rows.length) {
      el.innerHTML = '<p class="muted">暂无拼配档</p>';
      return;
    }
    let html = "<table><thead><tr>" +
      "<th>ID</th><th>拼配号</th><th>渥堆批</th><th>判定号</th><th>状态</th>" +
      "<th>正式指纹</th><th>更新时间</th><th>操作</th>" +
      "</tr></thead><tbody>";
    html += rows.map((r) => {
      const cls = r.status === "已封存" ? "row-sealed"
        : r.status === "草稿拼配" ? "row-draft" : "row-void";
      const isDraft = r.status === "草稿拼配";
      let actions;
      if (canWrite && isDraft) {
        actions = '<div class="blend-actions">' +
          '<button type="button" class="js-seal" data-id="' + r.id + '">抬封封存</button>' +
          '<button type="button" class="ghost js-detail" data-id="' + r.id + '">详情</button></div>';
      } else {
        const right = isDraft
          ? '<button type="button" disabled title="当前席位为只读，无抬封写权">抬封封存</button>'
          : '<button type="button" class="ghost" disabled title="已封存档重复抬封会被闸口当场拒回刷">已封存</button>';
        actions = '<div class="blend-actions">' +
          '<button type="button" class="ghost js-detail" data-id="' + r.id + '">对账详情</button>' +
          right + "</div>";
      }
      const targetTag = r.blend_no === JINGMAI_NO
        ? ' <span class="chip warn">联读席目标</span>' : "";
      return '<tr class="' + cls + '" data-id="' + r.id + '">' +
        "<td>" + esc(r.id) + "</td>" +
        "<td><b>" + esc(r.blend_no) + "</b>" + targetTag + "</td>" +
        "<td>" + esc(r.pile_no) + "</td>" +
        "<td>" + esc(r.judge_no) + "</td>" +
        "<td>" + statusChip(r.status) + "</td>" +
        "<td>" + fpCell(r) + "</td>" +
        '<td class="muted">' + esc(r.updated_at || r.created_at || "") + "</td>" +
        "<td>" + actions + "</td>" +
        "</tr>";
    }).join("");
    el.innerHTML = html + "</tbody></table>";
    el.querySelectorAll(".js-seal").forEach((b) => {
      b.onclick = () => onSeal(Number(b.dataset.id));
    });
    el.querySelectorAll(".js-detail").forEach((b) => {
      b.onclick = () => showDetail(Number(b.dataset.id));
    });
  }

  /* ---- 正式封存集合读口 ---- */
  async function refreshSealedCollection() {
    const box = document.getElementById("sealed-box");
    try {
      const d = await TP.get(api + "/sealed");
      const items = d.items || [];
      const dups = d.duplicate_current_piles || [];
      let head = '<p>正式集合 <b>' + esc(d.total != null ? d.total : items.length) +
        '</b> 套；读边界 <code>' + esc(d.read_boundary || "formal_sealed_only") + "</code>。";
      if (dups.length) {
        head += ' <span class="chip warn">同批现行档多套：' +
          dups.map((x) => esc(x.pile_no) + "×" + esc(x.c)).join("，") + "</span>";
      } else {
        head += ' <span class="chip ok">同批现行档只留一套</span>';
      }
      head += "</p>";
      if (!items.length) {
        box.innerHTML = head + '<p class="muted">正式集合为空：尚无带指纹的已封存档，草稿不在此读口。</p>';
        return;
      }
      const tbl = "<table><thead><tr><th>拼配号</th><th>渥堆批</th><th>判定号</th>" +
        "<th>正式指纹</th><th>封存时间</th></tr></thead><tbody>" +
        items.map((r) => '<tr class="row-sealed"><td><b>' + esc(r.blend_no) + "</b></td>" +
          "<td>" + esc(r.pile_no) + "</td><td>" + esc(r.judge_no) + "</td>" +
          "<td>" + fpCell(r) + '</td><td class="muted">' + esc(r.sealed_at || "") + "</td></tr>").join("") +
        "</tbody></table>";
      box.innerHTML = head + tbl;
    } catch (e) {
      box.innerHTML = '<div class="flash err">' + esc(e.message) + "</div>";
    }
  }

  async function refresh() {
    const data = await TP.get(api);
    rows = data.items || [];
    renderTable();
    try {
      const sum = await TP.get(api + "/summary");
      document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
    } catch (_) { /* 汇总非关键 */ }
    await refreshSealedCollection();
  }

  /* ---- 封存对账灯（judge_svc） ---- */
  function targetQuery(t) {
    t = (t || "").trim();
    if (/^\d+$/.test(t)) return "item_id=" + encodeURIComponent(t);
    if (t.indexOf("PILE-") === 0) return "pile_no=" + encodeURIComponent(t);
    return "blend_no=" + encodeURIComponent(t);
  }

  function lampHtml(d) {
    const lamp = d.lamp || "red";
    const dot = lamp === "green" ? "green" : (lamp === "amber" || lamp === "yellow") ? "amber" : "red";
    const light = d.light || ({ red: "红", amber: "黄", green: "绿" }[lamp] || "红");
    const chipCls = lamp === "green" ? "ok" : "warn";
    let html = '<div class="lamp-head"><span class="lamp-dot ' + dot + '"></span>' +
      '<span class="chip ' + chipCls + '">对账灯 · ' + esc(light) + "</span>" +
      "<b>" + esc(d.blend_no || "未定位拼配") + '</b>' +
      '<span class="muted">' + esc(d.pile_no || "") + " · 拼配态：" + esc(d.blend_status || "无") + "</span></div>";
    html += '<div class="lamp-reason">' + esc(d.reason || "") + "</div>";
    if (d.fingerprint) {
      html += '<p class="fp-short" style="margin:6px 0 0">正式指纹 ' + esc(d.fingerprint) + "</p>";
    }
    html += checksHtml(d.checks);
    return html;
  }

  async function loadLamp(target) {
    const out = document.getElementById("lamp-out");
    out.innerHTML = '<p class="muted">对账中…</p>';
    try {
      const d = await TP.get("/api/judges/seal-lamp?" + targetQuery(target));
      out.innerHTML = lampHtml(d);
      return d;
    } catch (e) {
      out.innerHTML = '<div class="flash err">' + esc(e.message) + "</div>";
      return null;
    }
  }

  /* ---- 详情核对（pile_gate.seal_reconcile：灯语 + 正式集合 + 多套复核） ---- */
  async function showDetail(id) {
    const r = rows.find((x) => x.id === id) || null;
    const box = document.getElementById("detail-out");
    box.innerHTML = '<p class="muted">核对中…</p>';
    try {
      const d = await TP.get("/api/gate/seal-reconcile?item_id=" + encodeURIComponent(id));
      const fields = r ? [
        ["ID", r.id], ["拼配号", r.blend_no], ["渥堆批号", r.pile_no], ["判定号", r.judge_no],
        ["当前状态", r.status], ["正式指纹", r.fingerprint || "（未压印）"],
        ["创建时间", r.created_at || ""], ["更新时间", r.updated_at || ""], ["备注", r.note || ""]
      ] : [];
      const rowHtml = '<div class="detail-grid">' + fields.map(([k, v]) =>
        "<div><b>" + esc(k) + "：</b>" + esc(v) + "</div>").join("") + "</div>";
      const formal = d.formal_set || {};
      const dups = d.duplicate_current_piles || [];
      let reconcileLine;
      if (dups.length) {
        reconcileLine = '<div class="flash err">同批现行档多套：' +
          dups.map((x) => esc(x.pile_no) + " 有 " + esc(x.c) + " 套已封存").join("；") + "</div>";
      } else {
        reconcileLine = '<p><span class="chip ok">同批现行档只留一套</span> ' +
          '<span class="muted">正式集合共 ' + esc(formal.total != null ? formal.total : "?") +
          " 套，本批 " + esc(formal.for_pile_count != null ? formal.for_pile_count : "?") + " 套</span></p>";
      }
      box.innerHTML = rowHtml +
        '<div class="lamp-head" style="margin-top:4px">' +
        '<span class="lamp-dot ' + (d.lamp === "green" ? "green" : d.lamp === "amber" ? "amber" : "red") + '"></span>' +
        '<span class="chip ' + (d.reconciled ? "ok" : "warn") + '">联读对账：' + (d.reconciled ? "平" : "未平") + "</span></div>" +
        '<p>' + esc(d.reason || "") + "</p>" +
        reconcileLine +
        checksHtml(d.checks);
    } catch (e) {
      box.innerHTML = '<div class="flash err">' + esc(e.message) + "</div>";
    }
  }

  /* ---- 行内抬封：成功/拒回都落封存态条 ---- */
  async function onSeal(id) {
    const r = rows.find((x) => x.id === id);
    if (!r) return;
    document.querySelectorAll(".js-seal").forEach((b) => { b.disabled = true; });
    showSealBar(
      "info", "抬封中",
      "正在对 <b>" + esc(r.blend_no) + "</b>（渥堆批 " + esc(r.pile_no) +
      "）执行七道联读账实核对并压入正式封存指纹…"
    );
    try {
      const res = await TP.post(api + "/" + id + "/seal", {});
      const item = res.item || {};
      const lamp = res.lamp || {};
      showSealBar(
        "ok", "已封存",
        "抬封成功：<b>" + esc(item.blend_no || r.blend_no) + "</b> 已由「草稿拼配」转为<b>「已封存」</b>，" +
        "正式指纹 <span class=\"fp-short\">" + esc(item.fingerprint || "") + "</span>；" +
        "封存栏改读正式集合、草稿在外，同批现行档只留一套。" +
        (lamp.reason ? "<br>" + esc(lamp.reason) : "")
      );
      TP.flash(r.blend_no + " 已正式抬封封存", false);
      await refresh();
      await showDetail(id);
      const no = item.blend_no || r.blend_no;
      document.getElementById("lamp-target").value = no;
      await loadLamp(no);
    } catch (e) {
      const data = e.data || {};
      const reasons = Array.isArray(data.reasons) ? data.reasons : [];
      const reasonList = reasons.length
        ? '<ul class="hint-list" style="margin:6px 0 0">' +
          reasons.map((x) => "<li>" + esc(x) + "</li>").join("") + "</ul>"
        : "";
      // 关键收口：拒因停在封存态条；随后重拉表格/详情，证明草稿态不变、封存零增
      showSealBar(
        "err", "拒封 · 原因停此条",
        esc(e.message || "抬封被闸口拒绝") + reasonList +
        '<p class="muted" style="margin:6px 0 0">本次抬封未产生封存档：该拼配详情仍为「草稿拼配」，封存条数零增。</p>'
      );
      TP.flash(e.message || "抬封被拒", true);
      await refresh();
      await showDetail(id);
      document.getElementById("lamp-target").value = r.blend_no;
      await loadLamp(r.blend_no);
    } finally {
      document.querySelectorAll(".js-seal").forEach((b) => { b.disabled = false; });
    }
  }

  function bind() {
    TP.wireChrome();
    document.getElementById("btn-refresh").onclick = () => {
      refresh().catch((e) => TP.flash(e.message || String(e), true));
    };

    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {};
      fd.forEach((v, k) => { body[k] = v; });
      // 双保险：页面表单永远只能创建草稿，偷封在 blend_svc.create_item 同样拒
      body.status = "草稿拼配";
      try {
        const res = await TP.post(api, body);
        TP.flash("草稿拼配 " + body.blend_no + " 已建（未封存，不对封存读口生效）", false);
        e.target.reset();
        await refresh();
        const no = (res.item && res.item.blend_no) || body.blend_no;
        document.getElementById("lamp-target").value = no;
        await loadLamp(no);
      } catch (ex) {
        TP.flash(ex.message || String(ex), true);
      }
    };

    document.getElementById("btn-lamp").onclick = () => {
      const t = document.getElementById("lamp-target").value;
      loadLamp(t).catch((e) => TP.flash(e.message || String(e), true));
    };
    document.querySelectorAll("[data-lamp-target]").forEach((b) => {
      b.onclick = () => {
        const t = b.getAttribute("data-lamp-target");
        document.getElementById("lamp-target").value = t;
        loadLamp(t).catch((e) => TP.flash(e.message || String(e), true));
      };
    });

    document.getElementById("btn-cross").onclick = async () => {
      try {
        const pile = document.getElementById("cross-pile").value.trim();
        const out = await TP.get("/api/gate/snapshot?pile_no=" + encodeURIComponent(pile));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        TP.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) {
        TP.flash(ex.message || String(ex), true);
      }
    };
  }

  async function start() {
    bind();
    showSealBar(
      "info", "封存态",
      "本页只堵一件事：<b>草稿拼配禁止冒充已封存</b>。对黄底草稿行点「抬封封存」，闸口核验" +
      "鲜叶验收 → 渥堆成批 → 翻堆已翻 → 温湿已巡 → 水分达标 → 终点旁证 → 干仓已干仓 七道账实，" +
      "通过才压正式指纹转已封存；<b>拒因会常驻本封存态条</b>，草稿态与封存条数不变。"
    );
    try {
      await TP.boot(title);
    } catch (e) {
      TP.flash(e.message || String(e), true);
    }
    try {
      const me = await TP.get("/api/me");
      canWrite = !!(me && me.user && me.user.role === "dispatcher");
    } catch (_) {
      canWrite = false;
    }
    try {
      await refresh();
      await loadLamp(JINGMAI_NO);
      const jm = rows.find((r) => r.blend_no === JINGMAI_NO);
      if (jm) await showDetail(jm.id);
    } catch (e) {
      TP.flash(e.message || String(e), true);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
