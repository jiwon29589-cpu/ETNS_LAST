"""모듈 4. 계약 관리 및 운영 인수인계."""
import json

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from ..auth import EDIT_ROLES, LEAD_ROLES, OPS_ROLES, SALES_ROLES, has_role, require_client_write, roles_required
from ..constants import CONTRACT_STATUS
from ..db import audit, commit, ex, insert, jdump, now_str, q, q1, today, update
from ..services import care as care_svc
from ..services import docgen, jobs, workflow
from ._util import back, csv_response, file_response, get_or_404, module_map, paginate, to_int, user_map, users

bp = Blueprint("contracts", __name__)


def _filters():
    f = {k: request.args.get(k, "").strip() for k in ("q", "status", "owner")}
    sql = ("SELECT ct.*, c.name AS client_name, c.client_code, us.name AS sales_name, uo.name AS ops_name, "
           "(SELECT COUNT(*) FROM handover h WHERE h.contract_id = ct.id AND h.confirmed = 1) AS handed "
           "FROM contract ct JOIN client c ON c.id = ct.client_id LEFT JOIN user us ON us.id = ct.sales_owner_id "
           "LEFT JOIN user uo ON uo.id = ct.ops_owner_id WHERE ct.is_deleted = 0")
    args = []
    if f["q"]:
        sql += " AND (c.name LIKE ? OR ct.contract_code LIKE ?)"
        args += [f"%{f['q']}%"] * 2
    if f["status"]:
        sql += " AND ct.status = ?"
        args.append(f["status"])
    if f["owner"]:
        sql += " AND (ct.sales_owner_id = ? OR ct.ops_owner_id = ?)"
        args += [to_int(f["owner"])] * 2
    return sql + " ORDER BY CASE ct.status WHEN 'EXPIRING' THEN 0 WHEN 'DRAFT' THEN 1 WHEN 'ACTIVE' THEN 2 ELSE 3 END, ct.end_date", args, f


@bp.route("/contracts")
def index():
    sql, args, f = _filters()
    rows, pg = paginate(sql, args)
    return render_template("pages/contracts.html", rows=rows, pg=pg, f=f, users=users(["SALES", "SALES_LEAD", "OPS"]))


@bp.route("/contracts/export.csv")
def export():
    sql, args, _f = _filters()
    return csv_response(f"계약_{today()}.csv",
                        ["계약ID", "고객사ID", "고객사", "시작일", "종료일", "계약금액", "지원인원", "상태", "영업담당", "운영담당"],
                        [[r["contract_code"], r["client_code"], r["client_name"], r["start_date"], r["end_date"], r["amount"],
                          r["headcount"], CONTRACT_STATUS.get(r["status"]), r["sales_name"] or "", r["ops_name"] or ""]
                         for r in q(sql, args)])


@bp.route("/contracts/<int:ctid>")
def detail(ctid):
    ct = get_or_404("contract", ctid, "AND is_deleted = 0")
    c = q1("SELECT * FROM client WHERE id = ?", (ct["client_id"],))
    scopes = q("SELECT cs.*, sm.name AS module_name FROM contract_scope cs LEFT JOIN service_module sm "
               "ON sm.code = cs.module_code WHERE cs.contract_id = ? ORDER BY cs.in_scope DESC, cs.id", (ctid,))
    handovers = q("SELECT h.*, d.title, d.version FROM handover h JOIN document d ON d.id = h.document_id "
                  "WHERE h.contract_id = ? ORDER BY h.id DESC", (ctid,))
    hist = q("SELECT * FROM contract_history WHERE contract_id = ? ORDER BY id DESC", (ctid,))
    logs = q("SELECT * FROM sync_log WHERE kind = 'ESRM_EXPORT' AND payload LIKE ? ORDER BY id DESC LIMIT 10",
             (f'%"{ct["contract_code"]}"%',))
    usage = care_svc.usage(ctid)
    return render_template("pages/contract_detail.html", ct=ct, c=c, scopes=scopes, handovers=handovers, hist=hist,
                           logs=logs, usage=usage, um=user_map(), users=users(), modules=module_map(),
                           payload=json.dumps(jobs.esrm_payload(ctid), ensure_ascii=False, indent=2))


@bp.route("/contracts/<int:ctid>/edit", methods=["POST"])
@roles_required(*SALES_ROLES)
def edit(ctid):
    ct = get_or_404("contract", ctid)
    require_client_write(ct["client_id"])
    fm = request.form
    data = {"title": fm.get("title") or ct["title"], "start_date": fm.get("start_date") or ct["start_date"],
            "end_date": fm.get("end_date") or ct["end_date"], "amount": to_int(fm.get("amount"), ct["amount"]),
            "headcount": to_int(fm.get("headcount"), ct["headcount"]),
            "sales_owner_id": to_int(fm.get("sales_owner_id")) or ct["sales_owner_id"],
            "ops_owner_id": to_int(fm.get("ops_owner_id")) or ct["ops_owner_id"],
            "client_dept": fm.get("client_dept"), "payment_terms": fm.get("payment_terms")}
    data["vat"] = int(round(data["amount"] * 0.1))
    if data["end_date"] < data["start_date"]:
        flash("종료일이 시작일보다 빠릅니다.", "danger")
        return redirect(url_for("contracts.detail", ctid=ctid))
    diff = {k: {"before": ct[k], "after": v} for k, v in data.items() if ct.get(k) != v}
    if diff:
        data["updated_at"] = now_str()
        update("contract", ctid, data)
        insert("contract_history", {"contract_id": ctid, "changed_by": session["uid"], "changed_at": now_str(),
                                    "diff_json": jdump(diff)})
        audit("UPDATE", "contract", ctid, diff)
        commit()
        flash("계약 정보를 저장하고 변경 이력을 남겼습니다.", "success")
    else:
        flash("변경된 내용이 없습니다.", "info")
    return redirect(url_for("contracts.detail", ctid=ctid))


@bp.route("/contracts/<int:ctid>/scope", methods=["POST"])
@roles_required(*SALES_ROLES)
def scope(ctid):
    ct = get_or_404("contract", ctid)
    require_client_write(ct["client_id"])
    fm = request.form
    ids = fm.getlist("scope_id")
    before = {s["id"]: s for s in q("SELECT * FROM contract_scope WHERE contract_id = ?", (ctid,))}
    changes = []
    for i, sid in enumerate(ids):
        sid = to_int(sid)
        if sid not in before:
            continue
        if fm.get(f"del_{sid}"):
            ex("DELETE FROM contract_scope WHERE id = ?", (sid,))
            changes.append(f"{before[sid]['module_code']} 삭제")
            continue
        data = {"in_scope": 1 if fm.get(f"in_{sid}") else 0, "contracted_qty": to_int(fm.get(f"qty_{sid}")),
                "extra_unit_price": to_int(fm.get(f"price_{sid}")), "extra_condition": fm.get(f"cond_{sid}")}
        if any(before[sid][k] != v for k, v in data.items()):
            changes.append(f"{before[sid]['module_code']} 수정")
            update("contract_scope", sid, data)
    if fm.get("new_module"):
        mm = module_map()
        m = mm.get(fm.get("new_module"))
        if m:
            insert("contract_scope", {"contract_id": ctid, "module_code": m["code"],
                                      "in_scope": 1 if fm.get("new_in") else 0,
                                      "contracted_qty": to_int(fm.get("new_qty")), "unit": m["unit_type"],
                                      "extra_unit_price": to_int(fm.get("new_price"), m["unit_price"]),
                                      "extra_condition": fm.get("new_cond") or ""})
            changes.append(f"{m['code']} 추가")
    if changes:
        insert("contract_history", {"contract_id": ctid, "changed_by": session["uid"], "changed_at": now_str(),
                                    "diff_json": jdump({"scope": changes})})
        audit("UPDATE", "contract_scope", ctid, changes)
    commit()
    flash("서비스 범위를 저장했습니다." if changes else "변경된 범위가 없습니다.", "success" if changes else "info")
    return redirect(url_for("contracts.detail", ctid=ctid) + "#scope")


@bp.route("/contracts/<int:ctid>/status", methods=["POST"])
@roles_required(*SALES_ROLES)
def status(ctid):
    ct = get_or_404("contract", ctid)
    require_client_write(ct["client_id"])
    action = request.form.get("action")
    if action == "activate":
        if ct["status"] != "DRAFT":
            flash("초안 상태의 계약만 활성화할 수 있습니다.", "warning")
        elif not q1("SELECT id FROM handover WHERE contract_id = ? AND confirmed = 1", (ctid,)):
            flash("운영 담당자의 인수인계 확인이 완료되어야 계약을 활성화할 수 있습니다.", "warning")
        else:
            workflow.activate_contract(ctid, session["uid"])
            flash("계약을 활성화했습니다. 킥오프·첫 리포트 일정이 자동 등록되었습니다.", "success")
    elif action == "terminate":
        if not has_role(*LEAD_ROLES):
            abort(403)
        update("contract", ctid, {"status": "TERMINATED", "updated_at": now_str()})
        insert("contract_history", {"contract_id": ctid, "changed_by": session["uid"], "changed_at": now_str(),
                                    "diff_json": jdump({"status": "TERMINATED", "reason": request.form.get("reason")})})
        audit("TERMINATE", "contract", ctid)
        flash("계약을 해지 처리했습니다.", "info")
    elif action == "renew":
        new_id = workflow.renew_contract(ctid, to_int(request.form.get("months"), 12), session["uid"])
        commit()
        flash("재계약 초안을 생성했습니다. 조건을 확인한 뒤 인수인계를 거쳐 활성화하세요.", "success")
        return redirect(url_for("contracts.detail", ctid=new_id))
    commit()
    return redirect(url_for("contracts.detail", ctid=ctid))


@bp.route("/contracts/<int:ctid>/handover", methods=["POST"])
@roles_required(*EDIT_ROLES)
def handover_new(ctid):
    get_or_404("contract", ctid)
    doc_id, hid = docgen.generate_handover(ctid, session["uid"])
    audit("GENERATE", "handover", hid)
    commit()
    flash("운영 인수인계서를 자동 생성하고 운영 담당자에게 알렸습니다.", "success")
    return redirect(url_for("contracts.handover", hid=hid))


@bp.route("/handovers/<int:hid>")
def handover(hid):
    h = get_or_404("handover", hid)
    return redirect(url_for("documents.view", doc_id=h["document_id"]))


@bp.route("/handovers/<int:hid>/confirm", methods=["POST"])
@roles_required(*OPS_ROLES)
def handover_confirm(hid):
    h = get_or_404("handover", hid)
    if has_role("OPS") and h["ops_owner_id"] not in (None, session["uid"]):
        abort(403)
    update("handover", hid, {"confirmed": 1, "confirmed_at": now_str(), "confirmed_by": session["uid"]})
    ct = q1("SELECT * FROM contract WHERE id = ?", (h["contract_id"],))
    workflow.notify(ct["sales_owner_id"], "HANDOVER", f"[인수인계 완료] {ct['contract_code']} 운영 담당자가 인수인계를 확인했습니다.",
                    f"/contracts/{ct['id']}")
    ex("UPDATE task SET status = 'DONE', done_at = ? WHERE contract_id = ? AND rule_code = 'STAGE_WON' AND status = 'OPEN'",
       (now_str(), ct["id"]))
    audit("CONFIRM", "handover", hid)
    commit()
    flash("인수인계 확인을 완료했습니다. 이제 계약을 활성화할 수 있습니다.", "success")
    return redirect(url_for("contracts.detail", ctid=h["contract_id"]))


@bp.route("/contracts/<int:ctid>/esrm-export", methods=["POST"])
@roles_required(*EDIT_ROLES)
def esrm_export(ctid):
    get_or_404("contract", ctid)
    payload, res = jobs.esrm_export(ctid, session["uid"])
    flash(f"ESRM(가상)으로 계약 정보를 전송했습니다 — 접수번호 {res.get('receipt_id')}", "success")
    return redirect(url_for("contracts.detail", ctid=ctid) + "#esrm")


@bp.route("/contracts/<int:ctid>/esrm.json")
def esrm_json(ctid):
    ct = get_or_404("contract", ctid)
    data = json.dumps(jobs.esrm_payload(ctid), ensure_ascii=False, indent=2).encode("utf-8")
    audit("DOWNLOAD", "contract", ctid, {"esrm_json": True})
    commit()
    return file_response(data, f"ESRM_{ct['contract_code']}.json", "application/json")
