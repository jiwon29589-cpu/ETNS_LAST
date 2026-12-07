"""모듈 7. 추가 영업 및 재계약 기회."""
from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from ..auth import SALES_ROLES, require_client_write, roles_required
from ..constants import OPP_STATUS, OPP_TYPES
from ..db import audit, commit, now_str, q, q1, today, update
from ..services import docgen, jobs, workflow
from ..services import quote as quote_svc
from ..services.opportunity import performance_score
from ._util import back, csv_response, get_or_404, module_map, to_int, user_map, users

bp = Blueprint("opps", __name__, url_prefix="/opportunities")


def _filters():
    f = {k: request.args.get(k, "") for k in ("type", "status", "owner", "q")}
    sql = ("SELECT o.*, c.name AS client_name, ct.contract_code, ct.end_date, u.name AS owner_name FROM opportunity o "
           "JOIN client c ON c.id = o.client_id LEFT JOIN contract ct ON ct.id = o.contract_id "
           "LEFT JOIN user u ON u.id = o.owner_id WHERE 1=1")
    args = []
    if f["type"]:
        sql += " AND o.opp_type = ?"
        args.append(f["type"])
    st = f["status"] or "ACTIVE"
    if st == "ACTIVE":
        sql += " AND o.status IN ('OPEN','IN_PROGRESS')"
    elif st != "ALL":
        sql += " AND o.status = ?"
        args.append(st)
    if f["owner"]:
        sql += " AND o.owner_id = ?"
        args.append(to_int(f["owner"]))
    if f["q"]:
        sql += " AND (c.name LIKE ? OR o.title LIKE ?)"
        args += [f"%{f['q']}%"] * 2
    return sql + " ORDER BY o.expected_amount DESC", args, f, st


@bp.route("/")
def index():
    sql, args, f, st = _filters()
    rows = q(sql, args)
    summary = q("SELECT opp_type, COUNT(*) AS n, SUM(expected_amount) AS amt FROM opportunity "
                "WHERE status IN ('OPEN','IN_PROGRESS') GROUP BY opp_type")
    last = q1("SELECT * FROM sync_log WHERE kind = 'OPP_SCAN' ORDER BY id DESC LIMIT 1")
    return render_template("pages/opps.html", rows=rows, f=f, st=st, summary={s["opp_type"]: s for s in summary},
                           users=users(["SALES", "SALES_LEAD"]), last=last)


@bp.route("/export.csv")
def export():
    sql, args, _f, _st = _filters()
    return csv_response(f"추가영업기회_{today()}.csv", ["유형", "고객사", "계약", "기회", "근거", "예상금액", "상태", "담당자"],
                        [[OPP_TYPES.get(r["opp_type"]), r["client_name"], r["contract_code"] or "", r["title"],
                          r["rationale"], r["expected_amount"], OPP_STATUS.get(r["status"]), r["owner_name"] or ""]
                         for r in q(sql, args)])


@bp.route("/scan", methods=["POST"])
@roles_required(*SALES_ROLES)
def scan():
    msg = jobs.opp_scan(session["uid"])
    flash(msg, "success")
    return redirect(url_for("opps.index"))


@bp.route("/<int:oid>")
def detail(oid):
    o = get_or_404("opportunity", oid)
    c = q1("SELECT * FROM client WHERE id = ?", (o["client_id"],))
    ct = q1("SELECT * FROM contract WHERE id = ?", (o["contract_id"],)) if o["contract_id"] else None
    perf = performance_score(ct["id"]) if ct else None
    deal = q1("SELECT * FROM deal WHERE id = ?", (o["deal_id"],)) if o["deal_id"] else None
    docs = q("SELECT * FROM document WHERE opportunity_id = ? AND is_deleted = 0 ORDER BY id DESC", (oid,))
    return render_template("pages/opp_detail.html", o=o, c=c, ct=ct, perf=perf, deal=deal, docs=docs, um=user_map(),
                           users=users(["SALES", "SALES_LEAD"]))


@bp.route("/<int:oid>/update", methods=["POST"])
@roles_required(*SALES_ROLES)
def update_opp(oid):
    o = get_or_404("opportunity", oid)
    require_client_write(o["client_id"])
    data = {"updated_at": now_str()}
    if request.form.get("status") in OPP_STATUS:
        data["status"] = request.form.get("status")
    if request.form.get("owner_id"):
        data["owner_id"] = to_int(request.form.get("owner_id"))
    if request.form.get("expected_amount"):
        data["expected_amount"] = to_int(request.form.get("expected_amount"))
    update("opportunity", oid, data)
    audit("UPDATE", "opportunity", oid, data)
    commit()
    flash("기회 정보를 저장했습니다.", "success")
    return redirect(back(url_for("opps.detail", oid=oid)))


@bp.route("/<int:oid>/proposal", methods=["POST"])
@roles_required(*SALES_ROLES)
def proposal(oid):
    """추가 제안서 생성: 영업 딜 + 견적 + 추가 제안서 문서를 한 번에 만든다."""
    o = get_or_404("opportunity", oid)
    require_client_write(o["client_id"])
    ct = q1("SELECT * FROM contract WHERE id = ?", (o["contract_id"],)) if o["contract_id"] else None
    owner = o["owner_id"] or session["uid"]
    did = o["deal_id"]
    if not did:
        did = workflow.create_deal(o["client_id"], f"[추가영업] {o['title']}", owner, o["expected_amount"],
                                   opportunity_id=oid, stage="PROPOSAL")
        update("opportunity", oid, {"deal_id": did, "status": "IN_PROGRESS", "updated_at": now_str()})
    mm = module_map()
    hc = ct["headcount"] if ct else 10
    months = 12
    lines = []
    if o["opp_type"] == "RENEWAL" and ct:
        from ..services.care import usage
        use = {u["module_code"]: u["pct"] for u in usage(ct["id"])}
        for s in q("SELECT * FROM contract_scope WHERE contract_id = ? AND in_scope = 1", (ct["id"],)):
            m = mm.get(s["module_code"])
            if not m:
                continue
            # 재구성 제안: 이용률 30% 미만 모듈은 제외
            if o["direction"] == "RESTRUCTURE" and use.get(m["code"], 0) < 30 and m["unit_type"] != "PER_MONTH":
                continue
            if m["unit_type"] == "PER_MONTH":
                lines.append({"module_code": m["code"], "headcount": hc, "qty": 1, "months": months})
            else:
                qty = max(round(s["contracted_qty"] / max(hc, 1)), 1)
                lines.append({"module_code": m["code"], "headcount": hc, "qty": qty, "months": 1})
        if o["direction"] == "EXPAND":
            hc = int(hc * 1.2)
            for ln in lines:
                ln["headcount"] = hc
    elif o["module_code"] and o["module_code"] in mm:
        m = mm[o["module_code"]]
        units = max(int(o["expected_amount"] / max(m["unit_price"], 1)), 1)
        lines.append({"module_code": m["code"], "headcount": 1, "qty": units, "months": 12 if m["unit_type"] == "PER_MONTH" else 1})
    if lines:
        qid, _calc = quote_svc.save_quote(did, o["client_id"], lines, hc, months, None,
                                          f"추가 영업 기회 #{oid} 기반 자동 견적", session["uid"])
    sections, qt = docgen.upsell_sections(oid, did)
    c = q1("SELECT name FROM client WHERE id = ?", (o["client_id"],))
    doc_id = docgen.create_document("UPSELL_PROPOSAL", o["opp_type"], o["client_id"], sections,
                                    f"{c['name']} 추가 서비스 제안서 — {o['title']}", session["uid"], deal_id=did,
                                    contract_id=o["contract_id"], quote_id=qt["id"] if qt else None, opportunity_id=oid)
    audit("GENERATE", "document", doc_id, {"opportunity": oid})
    commit()
    flash("추가 영업 딜·견적·제안서 초안을 생성했습니다. 검토 후 승인을 요청하세요.", "success")
    return redirect(url_for("documents.view", doc_id=doc_id))
