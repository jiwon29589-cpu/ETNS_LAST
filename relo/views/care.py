"""모듈 5. 고객사 사후 케어 (ESRM 연동, 이용량, 특이사항)."""
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from ..auth import EDIT_ROLES, roles_required
from ..constants import ANOMALY_RULES
from ..db import audit, commit, now_str, q, q1, update
from ..services import care as care_svc
from ..services import jobs
from ._util import back, get_or_404, module_map, paginate, user_map

bp = Blueprint("care", __name__, url_prefix="/care")


@bp.route("/")
def index():
    rows = q("SELECT ct.*, c.name AS client_name, c.industry, uo.name AS ops_name FROM contract ct "
             "JOIN client c ON c.id = ct.client_id LEFT JOIN user uo ON uo.id = ct.ops_owner_id "
             "WHERE ct.status IN ('ACTIVE','EXPIRING') AND ct.is_deleted = 0 AND ct.bid_id IS NULL ORDER BY c.name")
    for r in rows:
        r["kpi"] = care_svc.kpis(care_svc.contract_cases(r["id"]))
        r["anom"] = q1("SELECT COUNT(*) AS n, SUM(CASE WHEN severity = 'HIGH' THEN 1 ELSE 0 END) AS h FROM anomaly "
                       "WHERE contract_id = ? AND status = 'OPEN'", (r["id"],))
    for r in rows:
        r["progress"] = care_svc.contract_progress(r)
    last = q1("SELECT * FROM sync_log WHERE kind = 'ESRM_SYNC' ORDER BY id DESC LIMIT 1")
    return render_template("pages/care_list.html", rows=rows, last=last)


@bp.route("/anomalies")
def anomalies():
    f = {k: request.args.get(k, "") for k in ("rule", "severity", "status")}
    sql = ("SELECT a.*, c.name AS client_name, ct.contract_code, u.name AS resolver FROM anomaly a "
           "JOIN client c ON c.id = a.client_id LEFT JOIN contract ct ON ct.id = a.contract_id "
           "LEFT JOIN user u ON u.id = a.resolved_by WHERE 1=1")
    args = []
    for k, col in (("rule", "a.rule_code"), ("severity", "a.severity")):
        if f[k]:
            sql += f" AND {col} = ?"
            args.append(f[k])
    st = f["status"] or "OPEN"
    if st != "ALL":
        sql += " AND a.status = ?"
        args.append(st)
    rows, pg = paginate(sql + " ORDER BY a.detected_at DESC", args)
    return render_template("pages/anomalies.html", rows=rows, pg=pg, f=f, st=st)


@bp.route("/sync", methods=["POST"])
@roles_required(*EDIT_ROLES)
def sync():
    ctid = request.form.get("contract_id")
    try:
        msg = jobs.esrm_sync(session["uid"], int(ctid) if ctid else None,
                             simulate_fail=request.form.get("simulate_fail") == "1")
    except jobs.SyncFailed as e:
        flash(str(e), "danger")
        return redirect(back(url_for("care.index")))
    flash(f"ESRM 모의 동기화 완료 — {msg}", "success")
    return redirect(back(url_for("care.index")))


@bp.route("/<int:cid>")
def client(cid):
    c = get_or_404("client", cid)
    contracts = q("SELECT * FROM contract WHERE client_id = ? AND is_deleted = 0 AND status != 'DRAFT' "
                  "ORDER BY CASE WHEN status IN ('ACTIVE','EXPIRING') THEN 0 ELSE 1 END, end_date DESC", (cid,))
    if not contracts:
        flash("케어 대상 계약(활성화된 계약)이 없습니다.", "info")
        return redirect(url_for("clients.detail", cid=cid))
    ctid = request.args.get("contract_id", type=int) or contracts[0]["id"]
    ct = next((x for x in contracts if x["id"] == ctid), contracts[0])
    if ct.get("bid_id"):
        return redirect(url_for("btg.contract", ctid=ct["id"]))
    cases = care_svc.contract_cases(ct["id"])
    kpi = care_svc.kpis(cases)
    from datetime import timedelta
    from ..db import today
    recent = [x for x in cases if x["requested_at"][:10] >= str(today() - timedelta(days=30))]
    kpi30 = care_svc.kpis(recent)
    usage = care_svc.usage(ct["id"])
    anoms = q("SELECT a.*, u.name AS resolver FROM anomaly a LEFT JOIN user u ON u.id = a.resolved_by "
              "WHERE a.contract_id = ? ORDER BY CASE a.status WHEN 'OPEN' THEN 0 ELSE 1 END, a.detected_at DESC LIMIT 60",
              (ct["id"],))
    keys, trend = care_svc.module_monthly([ct["id"]], 12)
    mm = module_map()
    st = request.args.get("st", "")
    shown = [x for x in cases if not st or x["status"] == st or (st == "OOS" and not x["in_scope"])][:100]
    opps = q("SELECT * FROM opportunity WHERE contract_id = ? AND status IN ('OPEN','IN_PROGRESS')", (ct["id"],))
    return render_template("pages/care_client.html", c=c, ct=ct, contracts=contracts, kpi=kpi, kpi30=kpi30, usage=usage,
                           anoms=anoms, cases=shown, st=st, keys=keys, trend=trend, mm=mm, um=user_map(), opps=opps,
                           rules=ANOMALY_RULES, progress=care_svc.contract_progress(ct),
                           last=q1("SELECT * FROM sync_log WHERE kind = 'ESRM_SYNC' ORDER BY id DESC LIMIT 1"))


@bp.route("/anomalies/<int:aid>/resolve", methods=["POST"])
@roles_required(*EDIT_ROLES)
def resolve(aid):
    a = get_or_404("anomaly", aid)
    note = request.form.get("note", "").strip()
    if not note:
        flash("조치 내용을 입력하세요.", "warning")
        return redirect(back(url_for("care.client", cid=a["client_id"])))
    update("anomaly", aid, {"status": "RESOLVED", "resolved_note": note, "resolved_at": now_str(),
                            "resolved_by": session["uid"]})
    audit("RESOLVE", "anomaly", aid, {"note": note})
    commit()
    flash("특이사항을 조치 완료로 처리했습니다.", "success")
    return redirect(back(url_for("care.client", cid=a["client_id"])))


@bp.route("/detect", methods=["POST"])
@roles_required(*EDIT_ROLES)
def detect():
    msg = jobs.anomaly_scan(session["uid"])
    flash(msg, "success")
    return redirect(back(url_for("care.anomalies")))
