"""모듈 3. 영업 파이프라인, 활동 이력, 견적."""
import json

from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from ..auth import LEAD_ROLES, SALES_ROLES, has_role, require_client_edit, require_client_write, roles_required
from ..constants import ACTIVITY_TYPES, DEAL_STAGES, EMAIL_TYPES, PACKAGES
from ..db import audit, commit, insert, now_str, q, q1, today, update
from ..services import curation as cur_svc
from ..services import quote as quote_svc
from ..services import workflow
from ._util import back, csv_response, find_pii, get_or_404, module_map, to_int, users

bp = Blueprint("deals", __name__, url_prefix="/deals")


def _deal_filters():
    f = {k: request.args.get(k, "").strip() for k in ("q", "owner", "view")}
    sql = ("SELECT d.*, c.name AS client_name, c.industry, c.bo_grade, u.name AS owner_name, "
           "(SELECT MAX(occurred_at) FROM activity a WHERE a.deal_id = d.id) AS last_act "
           "FROM deal d JOIN client c ON c.id = d.client_id LEFT JOIN user u ON u.id = d.owner_id WHERE d.is_deleted = 0")
    args = []
    if f["q"]:
        sql += " AND (c.name LIKE ? OR d.deal_code LIKE ? OR d.title LIKE ?)"
        args += [f"%{f['q']}%"] * 3
    if f["owner"] == "me":
        sql += " AND d.owner_id = ?"
        args.append(session["uid"])
    elif f["owner"]:
        sql += " AND d.owner_id = ?"
        args.append(to_int(f["owner"]))
    return sql + " ORDER BY d.updated_at DESC", args, f


@bp.route("/")
def index():
    sql, args, f = _deal_filters()
    rows = q(sql, args)
    cols = {code: [] for code, _ in DEAL_STAGES}
    for r in rows:
        cols.setdefault(r["stage"], []).append(r)
    sums = {code: sum(r["expected_amount"] or 0 for r in cols[code]) for code in cols}
    clients = q("SELECT id, name FROM client WHERE is_deleted = 0 AND merged_into_id IS NULL ORDER BY name")
    return render_template("pages/deals.html", cols=cols, sums=sums, rows=rows, f=f,
                           users=users(["SALES", "SALES_LEAD"]), clients=clients)


@bp.route("/export.csv")
def export():
    sql, args, _f = _deal_filters()
    from ..constants import DEAL_STAGE_LABEL
    return csv_response(f"영업딜_{today()}.csv", ["딜코드", "고객사", "제목", "단계", "예상금액", "확률", "담당자", "최근활동"],
                        [[r["deal_code"], r["client_name"], r["title"], DEAL_STAGE_LABEL.get(r["stage"]),
                          r["expected_amount"], r["probability"], r["owner_name"] or "", (r["last_act"] or "")[:10]]
                         for r in q(sql, args)])


@bp.route("/new", methods=["POST"])
@roles_required(*SALES_ROLES)
def new():
    cid = to_int(request.form.get("client_id"))
    c = get_or_404("client", cid)
    require_client_edit(c)
    owner = c["owner_id"] or session["uid"]
    did = workflow.create_deal(cid, request.form.get("title") or f"{c['name']} 릴로케이션 영업", owner,
                               to_int(request.form.get("expected_amount")))
    if c["journey"] == "BO":
        workflow.set_journey(cid, "ANALYSIS")
    audit("CREATE", "deal", did)
    commit()
    flash("영업 딜을 생성했습니다.", "success")
    return redirect(url_for("deals.detail", did=did))


@bp.route("/<int:did>")
def detail(did):
    d = get_or_404("deal", did, "AND is_deleted = 0")
    c = q1("SELECT * FROM client WHERE id = ?", (d["client_id"],))
    acts = q("SELECT a.*, u.name AS user_name FROM activity a LEFT JOIN user u ON u.id = a.created_by "
             "WHERE a.deal_id = ? ORDER BY a.occurred_at DESC", (did,))
    quotes = q("SELECT * FROM quote WHERE deal_id = ? ORDER BY version DESC", (did,))
    docs = q("SELECT * FROM document WHERE deal_id = ? AND is_deleted = 0 ORDER BY updated_at DESC", (did,))
    tasks = q("SELECT t.*, u.name AS assignee_name FROM task t LEFT JOIN user u ON u.id = t.assignee_id "
              "WHERE t.deal_id = ? ORDER BY t.status, t.due_date", (did,))
    contract = q1("SELECT * FROM contract WHERE deal_id = ? AND is_deleted = 0 ORDER BY id DESC LIMIT 1", (did,))
    cur = cur_svc.latest_curation(d["client_id"], confirmed_only=True)
    owner = q1("SELECT name FROM user WHERE id = ?", (d["owner_id"],)) if d["owner_id"] else None
    return render_template("pages/deal_detail.html", d=d, c=c, acts=acts, quotes=quotes, docs=docs, tasks=tasks,
                           contract=contract, cur=cur, owner=owner, users=users(["SALES", "SALES_LEAD"]))


@bp.route("/<int:did>/edit", methods=["POST"])
@roles_required(*SALES_ROLES)
def edit(did):
    d = get_or_404("deal", did)
    c = q1("SELECT * FROM client WHERE id = ?", (d["client_id"],))
    require_client_edit(c)
    data = {"title": request.form.get("title") or d["title"],
            "expected_amount": to_int(request.form.get("expected_amount"), d["expected_amount"]),
            "probability": min(max(to_int(request.form.get("probability"), d["probability"]), 0), 100),
            "updated_at": now_str()}
    if has_role(*LEAD_ROLES) and request.form.get("owner_id"):
        data["owner_id"] = to_int(request.form.get("owner_id"))
    update("deal", did, data)
    audit("UPDATE", "deal", did, data)
    commit()
    flash("딜 정보를 저장했습니다.", "success")
    return redirect(url_for("deals.detail", did=did))


@bp.route("/<int:did>/stage", methods=["POST"])
@roles_required(*SALES_ROLES)
def stage(did):
    d = get_or_404("deal", did)
    c = q1("SELECT * FROM client WHERE id = ?", (d["client_id"],))
    require_client_edit(c)
    st = request.form.get("stage")
    if st not in dict(DEAL_STAGES):
        flash("올바르지 않은 단계입니다.", "danger")
        return redirect(url_for("deals.detail", did=did))
    if st == "LOST" and not request.form.get("lost_reason"):
        flash("실주 사유를 입력하세요.", "warning")
        return redirect(url_for("deals.detail", did=did))
    ctid = workflow.change_stage(did, st, session["uid"], request.form.get("lost_reason"))
    commit()
    if ctid:
        flash("수주 처리했습니다. 승인된 최종 견적으로 계약 초안을 생성했습니다.", "success")
        return redirect(url_for("contracts.detail", ctid=ctid))
    flash("영업 단계를 변경하고 후속 업무를 자동 생성했습니다.", "success")
    return redirect(back(url_for("deals.detail", did=did)))


@bp.route("/<int:did>/delete", methods=["POST"])
@roles_required(*LEAD_ROLES)
def delete(did):
    get_or_404("deal", did)
    update("deal", did, {"is_deleted": 1, "updated_at": now_str()})
    audit("SOFT_DELETE", "deal", did)
    commit()
    flash("딜을 삭제(휴지통 이동)했습니다.", "info")
    return redirect(url_for("deals.index"))


@bp.route("/<int:did>/activities", methods=["POST"])
@roles_required(*SALES_ROLES)
def activity(did):
    d = get_or_404("deal", did)
    require_client_write(d["client_id"])
    fm = request.form
    if not fm.get("summary", "").strip():
        flash("활동 내용을 입력하세요.", "warning")
        return redirect(url_for("deals.detail", did=did))
    pii = find_pii(fm.get("summary"), fm.get("next_action"))
    if pii:
        flash(f"활동 내용에 개인정보({pii})로 의심되는 값이 있습니다. 개인 연락처 등은 기록하지 마세요.", "danger")
        return redirect(url_for("deals.detail", did=did))
    typ = fm.get("type") if fm.get("type") in ACTIVITY_TYPES else "MEETING"
    occurred = (fm.get("occurred_at") or str(today())).replace("T", " ")
    if len(occurred) == 10:
        occurred += " " + now_str()[11:]
    elif len(occurred) == 16:
        occurred += ":00"
    aid = insert("activity", {"deal_id": did, "client_id": d["client_id"], "type": typ, "occurred_at": occurred,
                              "summary": fm.get("summary").strip(), "next_action": fm.get("next_action"),
                              "next_action_date": fm.get("next_action_date") or None, "created_by": session["uid"],
                              "created_at": now_str()})
    owner = d["owner_id"] or session["uid"]
    if fm.get("next_action") and fm.get("next_action_date"):
        workflow.create_task("ACT_NEXT", owner, client_id=d["client_id"], deal_id=did,
                             title=fm.get("next_action"), due=fm.get("next_action_date"), source="MANUAL")
    if typ == "PROPOSAL_SUBMIT":
        workflow.create_task("PROPOSAL_SUBMIT", owner, client_id=d["client_id"], deal_id=did)
    # 리마인드 업무는 새 활동이 생기면 완료 처리
    from ..db import ex
    ex("UPDATE task SET status = 'DONE', done_at = ? WHERE deal_id = ? AND rule_code = 'NO_REPLY' AND status = 'OPEN'",
       (now_str(), did))
    update("deal", did, {"updated_at": now_str()})
    audit("CREATE", "activity", aid)
    commit()
    flash("활동 이력을 기록했습니다." + (" 후속 업무가 자동 생성되었습니다." if typ == "PROPOSAL_SUBMIT" else ""), "success")
    return redirect(url_for("deals.detail", did=did) + "#activities")


# ------------------------------------------------------------------ 견적
@bp.route("/<int:did>/quotes/new")
@roles_required(*SALES_ROLES)
def quote_new(did):
    d = get_or_404("deal", did)
    c = q1("SELECT * FROM client WHERE id = ?", (d["client_id"],))
    src = request.args.get("from")
    base = None
    lines, hc, months, pkg = [], 10, 12, None
    if src and src.isdigit():
        base = quote_svc.quote_with_items(int(src))
        if base:
            lines = [{"module_code": i["module_code"], "unit_price": i["unit_price"], "headcount": i["headcount"],
                      "qty": i["qty"], "months": i["months"]} for i in base["items"]]
            hc, months, pkg = base["headcount"], base["months"], base["package"]
    else:
        cur = cur_svc.latest_curation(d["client_id"], confirmed_only=True) or cur_svc.latest_curation(d["client_id"])
        prof = q1("SELECT * FROM client_profile WHERE client_id = ? ORDER BY id DESC LIMIT 1", (d["client_id"],))
        if prof:
            hc = prof["foreign_headcount"] or 10
            months = prof["planned_months"] or 12
        if cur:
            pkg = request.args.get("package") or cur["recommended_package"]
            items = q("SELECT * FROM curation_item WHERE curation_id = ?", (cur["id"],))
            if pkg in ("P3M", "P1Y"):
                mods = cur_svc.package_modules(pkg, items)
                if pkg == "P3M":
                    months = 3
            else:
                mods = [(i["module_code"], 1, months if i["module_code"] == "HOT" else 1)
                        for i in items if i["is_selected"] and not i["is_cross_sell"]]
            for code, qty, mon in mods:
                h = hc
                if code == "DEP" and prof and prof["departing_count"]:
                    h = prof["departing_count"]
                if code == "OUT" and prof and prof["outbound_count"]:
                    h = prof["outbound_count"]
                lines.append({"module_code": code, "headcount": h, "qty": qty, "months": mon})
    if not lines:
        lines = [{"module_code": "IMM", "headcount": hc, "qty": 1, "months": 1}]
    mm = module_map()
    for ln in lines:
        ln.setdefault("unit_price", mm.get(ln["module_code"], {}).get("unit_price", 0))
    calc = quote_svc.calculate(lines, hc, months, pkg)
    return render_template("pages/quote_edit.html", d=d, c=c, lines=lines, hc=hc, months=months, pkg=pkg,
                           calc=calc, modules=mm, base=base, packages=PACKAGES)


@bp.route("/<int:did>/quotes", methods=["POST"])
@roles_required(*SALES_ROLES)
def quote_save(did):
    d = get_or_404("deal", did)
    c = q1("SELECT * FROM client WHERE id = ?", (d["client_id"],))
    require_client_edit(c)
    try:
        lines = json.loads(request.form.get("lines_json") or "[]")
    except ValueError:
        lines = []
    lines = [ln for ln in lines if ln.get("module_code")]
    if not lines:
        flash("견적 항목을 1개 이상 입력하세요.", "warning")
        return redirect(url_for("deals.quote_new", did=did))
    hc = to_int(request.form.get("headcount"))
    months = to_int(request.form.get("months"), 12)
    pkg = request.form.get("package") or None
    qid, calc = quote_svc.save_quote(did, d["client_id"], lines, hc, months, pkg, request.form.get("note"), session["uid"])
    update("deal", did, {"expected_amount": calc["supply_amount"], "updated_at": now_str()})
    audit("CREATE", "quote", qid, {"total": calc["total"]})
    commit()
    flash(f"견적을 저장했습니다 (합계 {calc['total']:,}원). 검토 요청 후 팀장 승인을 받으세요.", "success")
    return redirect(url_for("deals.quote_view", did=did, qid=qid))


@bp.route("/<int:did>/quotes/<int:qid>")
def quote_view(did, qid):
    d = get_or_404("deal", did)
    qt = quote_svc.quote_with_items(qid)
    if not qt or qt["deal_id"] != did:
        return redirect(url_for("deals.detail", did=did))
    c = q1("SELECT * FROM client WHERE id = ?", (d["client_id"],))
    um = {u["id"]: u["name"] for u in q("SELECT id, name FROM user")}
    return render_template("pages/quote_view.html", d=d, c=c, qt=qt, um=um, packages=PACKAGES)


@bp.route("/<int:did>/emails/new", methods=["POST"])
@roles_required(*SALES_ROLES)
def email_new(did):
    from ..services import docgen
    d = get_or_404("deal", did)
    require_client_write(d["client_id"])
    sub = request.form.get("sub_type")
    if sub not in EMAIL_TYPES:
        sub = "FIRST_CONTACT"
    doc_id = docgen.generate_email(did, sub, session["uid"])
    audit("GENERATE", "document", doc_id, {"type": "EMAIL", "sub": sub})
    commit()
    flash(f"'{EMAIL_TYPES[sub]}' 메일 초안을 생성했습니다. 검토 후 승인을 받아 활용하세요.", "success")
    return redirect(url_for("documents.view", doc_id=doc_id))


@bp.route("/<int:did>/proposal/new", methods=["POST"])
@roles_required(*SALES_ROLES)
def proposal_new(did):
    from ..services import docgen
    d = get_or_404("deal", did)
    require_client_write(d["client_id"])
    doc_id = docgen.generate_proposal(did, session["uid"])
    if d["stage"] in ("LEAD", "CONTACT", "NEEDS"):
        workflow.change_stage(did, "PROPOSAL", session["uid"])
    audit("GENERATE", "document", doc_id, {"type": "PROPOSAL"})
    commit()
    flash("맞춤형 제안서 초안을 생성했습니다. 섹션별로 수정한 뒤 검토를 요청하세요.", "success")
    return redirect(url_for("documents.view", doc_id=doc_id))
