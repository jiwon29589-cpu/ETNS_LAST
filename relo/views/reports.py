"""모듈 6. 고객사 성과 및 결과 리포트."""
from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from ..auth import EDIT_ROLES, roles_required
from ..constants import APPROVAL
from ..db import audit, commit, insert, jdump, jload, now_str, parse_date, q, q1, update
from ..services import pdf as pdf_svc
from ..services import report as report_svc
from ._util import file_response, get_or_404, user_map

bp = Blueprint("reports", __name__, url_prefix="/reports")


@bp.route("/")
def index():
    cid = request.args.get("client_id", type=int)
    sql = ("SELECT r.*, c.name AS client_name, ct.contract_code FROM report r JOIN client c ON c.id = r.client_id "
           "JOIN contract ct ON ct.id = r.contract_id WHERE 1=1")
    args = []
    if cid:
        sql += " AND r.client_id = ?"
        args.append(cid)
    pt = request.args.get("period_type")
    if pt:
        sql += " AND r.period_type = ?"
        args.append(pt)
    rows = q(sql + " ORDER BY r.created_at DESC LIMIT 300", tuple(args))
    contracts = q("SELECT ct.id, ct.contract_code, ct.status, c.name AS client_name FROM contract ct JOIN client c "
                  "ON c.id = ct.client_id WHERE ct.status NOT IN ('DRAFT') AND ct.is_deleted = 0 ORDER BY c.name")
    return render_template("pages/reports.html", rows=rows, contracts=contracts, cid=cid, pt=pt)


@bp.route("/generate", methods=["POST"])
@roles_required(*EDIT_ROLES)
def generate():
    ctid = request.form.get("contract_id", type=int)
    ct = get_or_404("contract", ctid)
    pt = request.form.get("period_type", "MONTHLY")
    start, end = request.form.get("start"), request.form.get("end")
    if not start or not end:
        ds, de = report_svc.default_period(pt, ct)
        start, end = start or str(ds), end or str(de)
    if parse_date(end) < parse_date(start):
        flash("종료일이 시작일보다 빠릅니다.", "danger")
        return redirect(url_for("reports.index"))
    rid = report_svc.generate(ctid, pt, start, end, session["uid"])
    audit("GENERATE", "report", rid)
    commit()
    flash("결과 리포트를 생성했습니다. 인사이트를 검토·수정한 뒤 승인을 요청하세요.", "success")
    return redirect(url_for("reports.view", rid=rid))


@bp.route("/<int:rid>")
def view(rid):
    r = get_or_404("report", rid)
    r["kpi"] = jload(r["kpi_json"])
    r["insight"] = jload(r["insight_json"])
    c = q1("SELECT * FROM client WHERE id = ?", (r["client_id"],))
    ct = q1("SELECT * FROM contract WHERE id = ?", (r["contract_id"],))
    opps = q("SELECT * FROM opportunity WHERE contract_id = ? AND status IN ('OPEN','IN_PROGRESS') "
             "ORDER BY expected_amount DESC", (r["contract_id"],))
    return render_template("pages/report.html", r=r, c=c, ct=ct, um=user_map(), approval=APPROVAL, opps=opps)


@bp.route("/<int:rid>/rebo", methods=["POST"])
@roles_required(*EDIT_ROLES)
def rebo(rid):
    """Report & Growth: 리포트 근거(범위 외 요청·추가 영업 기회)로 기존 고객 후속 BO를 BO Radar에 재등록한다."""
    from ..services import bo as bo_svc
    r = get_or_404("report", rid)
    k = jload(r["kpi_json"]).get("kpi", {})
    c = q1("SELECT * FROM client WHERE id = ?", (r["client_id"],))
    opps = q("SELECT * FROM opportunity WHERE contract_id = ? AND status IN ('OPEN','IN_PROGRESS') "
             "ORDER BY expected_amount DESC", (r["contract_id"],))
    picked = [o for o in opps if str(o["id"]) in request.form.getlist("opp_ids")] or opps[:1]
    basis = (f"{r['period_start']}~{r['period_end']} 완료율 {k.get('completion_rate', '-')}%, "
             f"범위 외 요청 {k.get('oos', 0)}건 ({k.get('oos_ratio', 0)}%)")
    title = picked[0]["title"] if picked else "추가 서비스 검토"
    note = f"{title} — 근거: {basis}"
    insert("bo_signal", {"client_id": c["id"], "signal_type": "EXISTING_DEMAND", "title": f"[후속 BO] {title}",
                         "background": "; ".join(o["rationale"] for o in picked) or basis,
                         "expected_headcount": 0, "source_name": f"결과 리포트 #{rid}", "source_url": f"/reports/{rid}",
                         "collected_at": now_str(), "verified_at": now_str()[:10], "verified_by": session["uid"]})
    update("client", c["id"], {"rebo_at": now_str(), "rebo_note": note[:200], "bo_status": "REVIEWING",
                               "updated_at": now_str()})
    bo_svc.add_history(c["id"], "REBO", f"리포트 기반 후속 BO 재등록: {note[:80]}")
    bo_svc.rescore_client(c["id"])
    audit("REBO", "client", c["id"], {"report": rid, "opps": [o["id"] for o in picked]})
    commit()
    flash("BO Radar의 '기존 고객 후속 BO'에 재등록했습니다. 고객사 발송은 담당자 검토 후 진행하세요.", "success")
    return redirect(url_for("bo.detail", cid=c["id"]))


@bp.route("/<int:rid>/insights", methods=["POST"])
@roles_required(*EDIT_ROLES)
def insights(rid):
    r = get_or_404("report", rid)
    if r["approval_status"] == "APPROVED":
        flash("승인된 리포트는 수정할 수 없습니다.", "warning")
        return redirect(url_for("reports.view", rid=rid))
    ins = {k: [x.strip() for x in request.form.get(k, "").splitlines() if x.strip()]
           for k in ("top_requests", "improvements", "directions")}
    ins["comment"] = request.form.get("comment", "").strip()
    data = {"insight_json": jdump(ins)}
    if r["approval_status"] == "REJECTED":
        data["approval_status"] = "DRAFT"
    update("report", rid, data)
    audit("UPDATE", "report", rid)
    commit()
    flash("인사이트를 저장했습니다.", "success")
    return redirect(url_for("reports.view", rid=rid))


@bp.route("/<int:rid>/submit", methods=["POST"])
@roles_required(*EDIT_ROLES)
def submit(rid):
    r = get_or_404("report", rid)
    if r["approval_status"] != "APPROVED":
        flash("승인된 리포트만 고객사 제출 처리할 수 있습니다.", "warning")
        return redirect(url_for("reports.view", rid=rid))
    update("report", rid, {"submitted_at": now_str()})
    from ..db import ex
    ex("UPDATE task SET status = 'DONE', done_at = ? WHERE contract_id = ? AND rule_code = 'FIRST_REPORT' AND status = 'OPEN'",
       (now_str(), r["contract_id"]))
    audit("SUBMIT", "report", rid)
    commit()
    flash("고객사 제출 완료로 처리했습니다.", "success")
    return redirect(url_for("reports.view", rid=rid))


@bp.route("/<int:rid>/pdf")
def pdf(rid):
    r = get_or_404("report", rid)
    r["kpi"] = jload(r["kpi_json"])
    r["insight"] = jload(r["insight_json"])
    c = q1("SELECT * FROM client WHERE id = ?", (r["client_id"],))
    ct = q1("SELECT * FROM contract WHERE id = ?", (r["contract_id"],))
    approved = r["approval_status"] == "APPROVED"
    data = pdf_svc.report_pdf(r, c, ct, watermark=not approved)
    audit("DOWNLOAD", "report", rid, {"final": approved})
    commit()
    return file_response(data, f"{r['title']}{'' if approved else '_DRAFT'}.pdf", "application/pdf")
