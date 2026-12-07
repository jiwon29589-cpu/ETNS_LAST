"""고객사 통합 조회(360°), 고객사 분석(프로필), 서비스 큐레이션."""
from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from ..auth import LEAD_ROLES, SALES_ROLES, require_client_edit, roles_required
from ..constants import (CLIENT_STATUS, CONTRACT_STATUS, DEAL_STAGE_LABEL, JOURNEY_LABEL, NEEDS)
from ..db import audit, commit, insert, jdump, jload, now_str, q, q1, today, update
from ..services import bo as bo_svc
from ..services import care as care_svc
from ..services import curation as cur_svc
from ..services import workflow
from ._util import (back, csv_response, find_pii, get_or_404, industries, module_map, paginate,
                    to_int, user_map, users)

bp = Blueprint("clients", __name__, url_prefix="/clients")


def _filters():
    keys = ("q", "industry", "stage", "contract", "module", "owner", "grade", "status", "journey", "sort")
    f = {k: request.args.get(k, "").strip() for k in keys}
    sql = ("SELECT c.*, u.name AS owner_name, "
           "(SELECT stage FROM deal d WHERE d.client_id = c.id AND d.is_deleted = 0 ORDER BY d.updated_at DESC LIMIT 1) AS deal_stage, "
           "(SELECT status FROM contract ct WHERE ct.client_id = c.id AND ct.is_deleted = 0 ORDER BY ct.end_date DESC LIMIT 1) AS contract_status, "
           "(SELECT SUM(amount) FROM contract ct WHERE ct.client_id = c.id AND ct.is_deleted = 0 AND ct.status IN ('ACTIVE','EXPIRING')) AS contract_amt, "
           "(SELECT COUNT(*) FROM anomaly a WHERE a.client_id = c.id AND a.status = 'OPEN') AS anomaly_n, "
           "(SELECT COUNT(*) FROM opportunity o WHERE o.client_id = c.id AND o.status IN ('OPEN','IN_PROGRESS')) AS opp_n "
           "FROM client c LEFT JOIN user u ON u.id = c.owner_id WHERE c.is_deleted = 0 AND c.merged_into_id IS NULL")
    args = []
    if f["q"]:
        sql += " AND (c.name LIKE ? OR c.client_code LIKE ? OR EXISTS (SELECT 1 FROM contract ct WHERE ct.client_id = c.id AND ct.contract_code LIKE ?))"
        args += [f"%{f['q']}%"] * 3
    if f["industry"]:
        sql += " AND c.industry = ?"
        args.append(f["industry"])
    if f["stage"]:
        sql += " AND EXISTS (SELECT 1 FROM deal d WHERE d.client_id = c.id AND d.is_deleted = 0 AND d.stage = ?)"
        args.append(f["stage"])
    if f["contract"]:
        sql += " AND EXISTS (SELECT 1 FROM contract ct WHERE ct.client_id = c.id AND ct.is_deleted = 0 AND ct.status = ?)"
        args.append(f["contract"])
    if f["module"]:
        sql += (" AND (EXISTS (SELECT 1 FROM contract_scope cs JOIN contract ct ON ct.id = cs.contract_id "
                "WHERE ct.client_id = c.id AND cs.module_code = ? AND cs.in_scope = 1) OR EXISTS (SELECT 1 FROM curation_item ci "
                "JOIN curation cu ON cu.id = ci.curation_id WHERE cu.client_id = c.id AND ci.module_code = ? AND ci.is_selected = 1))")
        args += [f["module"], f["module"]]
    if f["owner"]:
        sql += " AND (c.owner_id = ? OR EXISTS (SELECT 1 FROM contract ct WHERE ct.client_id = c.id AND ct.ops_owner_id = ?))"
        args += [to_int(f["owner"])] * 2
    if f["grade"]:
        sql += " AND c.bo_grade = ?"
        args.append(f["grade"])
    if f["status"]:
        sql += " AND c.status = ?"
        args.append(f["status"])
    if f["journey"]:
        sql += " AND c.journey = ? AND c.bo_status != 'DROPPED'"
        args.append(f["journey"])
    order = {"name": "c.name", "score": "c.bo_score DESC", "amount": "contract_amt DESC"}.get(f["sort"], "c.updated_at DESC")
    return sql + f" ORDER BY {order}", args, f


@bp.route("/")
def index():
    sql, args, f = _filters()
    rows, pg = paginate(sql, args)
    return render_template("pages/clients.html", rows=rows, pg=pg, f=f, industries=industries(),
                           users=users(["SALES", "SALES_LEAD", "OPS"]), modules=module_map())


@bp.route("/export.csv")
def export():
    sql, args, _f = _filters()
    rows = q(sql, args)
    return csv_response(f"고객사_{today()}.csv",
                        ["고객사ID", "고객사명", "산업군", "규모", "상태", "진행단계", "영업단계", "계약상태", "진행계약금액",
                         "BO점수", "등급", "담당자", "특이사항", "추가영업기회"],
                        [[r["client_code"], r["name"], r["industry"], r["size"], CLIENT_STATUS.get(r["status"]),
                          JOURNEY_LABEL.get(r["journey"]), DEAL_STAGE_LABEL.get(r["deal_stage"], ""),
                          CONTRACT_STATUS.get(r["contract_status"], ""), r["contract_amt"] or 0, r["bo_score"],
                          r["bo_grade"], r["owner_name"] or "", r["anomaly_n"], r["opp_n"]] for r in rows])


@bp.route("/<int:cid>")
def detail(cid):
    c = get_or_404("client", cid)
    if c["merged_into_id"]:
        return redirect(url_for("clients.detail", cid=c["merged_into_id"]))
    um = user_map()
    data = {
        "signals": q("SELECT * FROM bo_signal WHERE client_id = ? ORDER BY collected_at DESC", (cid,)),
        "history": q("SELECT * FROM client_history WHERE client_id = ? ORDER BY at DESC", (cid,)),
        "profile": q1("SELECT * FROM client_profile WHERE client_id = ? ORDER BY id DESC LIMIT 1", (cid,)),
        "curation": cur_svc.latest_curation(cid),
        "deals": q("SELECT * FROM deal WHERE client_id = ? AND is_deleted = 0 ORDER BY created_at DESC", (cid,)),
        "activities": q("SELECT a.*, d.deal_code FROM activity a LEFT JOIN deal d ON d.id = a.deal_id WHERE a.client_id = ? "
                        "ORDER BY a.occurred_at DESC LIMIT 100", (cid,)),
        "quotes": q("SELECT * FROM quote WHERE client_id = ? ORDER BY created_at DESC", (cid,)),
        "documents": q("SELECT * FROM document WHERE client_id = ? AND is_deleted = 0 ORDER BY updated_at DESC", (cid,)),
        "contracts": q("SELECT * FROM contract WHERE client_id = ? AND is_deleted = 0 ORDER BY start_date DESC", (cid,)),
        "anomalies": q("SELECT * FROM anomaly WHERE client_id = ? ORDER BY status DESC, detected_at DESC LIMIT 50", (cid,)),
        "reports": q("SELECT * FROM report WHERE client_id = ? ORDER BY period_end DESC", (cid,)),
        "opps": q("SELECT * FROM opportunity WHERE client_id = ? ORDER BY created_at DESC", (cid,)),
        "tasks": q("SELECT t.*, u.name AS assignee_name FROM task t LEFT JOIN user u ON u.id = t.assignee_id "
                   "WHERE t.client_id = ? ORDER BY t.status, t.due_date", (cid,)),
    }
    cur_items = []
    if data["curation"]:
        cur_items = q("SELECT ci.*, sm.name AS module_name FROM curation_item ci LEFT JOIN service_module sm "
                      "ON sm.code = ci.module_code WHERE ci.curation_id = ? ORDER BY ci.is_cross_sell, ci.score DESC",
                      (data["curation"]["id"],))
    active = [ct for ct in data["contracts"] if ct["status"] in ("ACTIVE", "EXPIRING")]
    kpi = care_svc.kpis(care_svc.contract_cases(active[0]["id"])) if active else None
    timeline = []
    for h in data["history"]:
        timeline.append((h["at"], "bi-flag", "발굴·이력", h["detail"]))
    for a in data["activities"]:
        timeline.append((a["occurred_at"], "bi-chat-dots", "영업 활동", a["summary"]))
    for ct in data["contracts"]:
        timeline.append((ct["created_at"], "bi-file-earmark-check", "계약", f"{ct['contract_code']} 등록 ({CONTRACT_STATUS.get(ct['status'])})"))
    for r in data["reports"]:
        timeline.append((r["created_at"], "bi-graph-up", "리포트", r["title"]))
    for o in data["opps"]:
        timeline.append((o["created_at"], "bi-lightbulb", "추가 영업", o["title"]))
    timeline.sort(key=lambda x: x[0] or "", reverse=True)
    return render_template("pages/client_360.html", c=c, um=um, cur_items=cur_items, kpi=kpi, active=active,
                           timeline=timeline[:60], sd=bo_svc.score_detail(c), users=users(), **data)


@bp.route("/<int:cid>/owner", methods=["POST"])
@roles_required(*LEAD_ROLES)
def set_owner(cid):
    c = get_or_404("client", cid)
    owner = to_int(request.form.get("owner_id")) or None
    update("client", cid, {"owner_id": owner, "updated_at": now_str()})
    bo_svc.add_history(cid, "ASSIGN", f"담당자 변경: {user_map().get(owner, '미배정')}")
    if owner:
        workflow.notify(owner, "ASSIGN", f"[담당 배정] {c['name']} 고객사가 배정되었습니다.", f"/clients/{cid}")
    audit("ASSIGN", "client", cid, {"owner": owner})
    commit()
    flash("담당자를 변경했습니다.", "success")
    return redirect(back(url_for("clients.detail", cid=cid)))


@bp.route("/<int:cid>/delete", methods=["POST"])
@roles_required(*LEAD_ROLES)
def delete(cid):
    get_or_404("client", cid)
    update("client", cid, {"is_deleted": 1, "updated_at": now_str()})
    audit("SOFT_DELETE", "client", cid)
    commit()
    flash("고객사를 삭제(휴지통 이동)했습니다. 관리자 화면에서 복구할 수 있습니다.", "info")
    return redirect(url_for("clients.index"))


# ------------------------------------------------------------------ 프로필·분석
@bp.route("/<int:cid>/profile", methods=["GET", "POST"])
def profile(cid):
    c = get_or_404("client", cid)
    prof = q1("SELECT * FROM client_profile WHERE client_id = ? ORDER BY id DESC LIMIT 1", (cid,))
    if request.method == "POST":
        if session.get("role") not in SALES_ROLES:
            return redirect(url_for("clients.profile", cid=cid))
        require_client_edit(c)
        fm = request.form
        if find_pii(fm.get("note")):
            flash("메모에 개인정보로 의심되는 값이 있습니다. 집계 정보만 입력하세요.", "danger")
            return redirect(url_for("clients.profile", cid=cid))
        data = {"client_id": cid, "direction": fm.get("direction", "INBOUND"),
                "foreign_headcount": to_int(fm.get("foreign_headcount")),
                "new_entry_count": to_int(fm.get("new_entry_count")),
                "departing_count": to_int(fm.get("departing_count")),
                "outbound_count": to_int(fm.get("outbound_count")),
                "avg_stay_months": to_int(fm.get("avg_stay_months"), 12),
                "long_stay_ratio": min(to_int(fm.get("long_stay_ratio")), 100),
                "family_ratio": min(to_int(fm.get("family_ratio")), 100),
                "work_ratio": min(to_int(fm.get("work_ratio")), 100),
                "region_count": max(to_int(fm.get("region_count"), 1), 1),
                "budget_band": fm.get("budget_band", "MID"),
                "planned_months": to_int(fm.get("planned_months"), 12),
                "needs": jdump([n for n in fm.getlist("needs") if n in NEEDS]),
                "note": fm.get("note"), "created_by": session["uid"], "created_at": now_str()}
        if data["foreign_headcount"] <= 0 and data["outbound_count"] <= 0:
            flash("외국인 임직원 규모 또는 해외 파견 인원을 입력하세요.", "warning")
            return redirect(url_for("clients.profile", cid=cid))
        if data["foreign_headcount"] <= 0:
            data["foreign_headcount"] = data["outbound_count"]
        pid = insert("client_profile", data)
        if data["direction"] != c["direction"]:
            update("client", cid, {"direction": data["direction"]})
        cur_id = cur_svc.run_curation(cid, pid, session["uid"])
        workflow.set_journey(cid, "CURATION")
        bo_svc.add_history(cid, "PROFILE", "고객사 프로필 입력 → 서비스 큐레이션 자동 실행")
        audit("CREATE", "client_profile", pid)
        commit()
        flash("고객사 분석을 저장하고 서비스 큐레이션을 실행했습니다.", "success")
        return redirect(url_for("clients.curation", cid=cid, cur_id=cur_id))
    return render_template("pages/client_profile.html", c=c, p=prof, needs=jload(prof["needs"], []) if prof else [],
                           analysis=cur_svc.analyze(prof) if prof else None)


@bp.route("/<int:cid>/curation")
@bp.route("/<int:cid>/curation/<int:cur_id>")
def curation(cid, cur_id=None):
    c = get_or_404("client", cid)
    cur = q1("SELECT * FROM curation WHERE id = ? AND client_id = ?", (cur_id, cid)) if cur_id else cur_svc.latest_curation(cid)
    if not cur:
        flash("큐레이션 결과가 없습니다. 먼저 고객사 프로필을 입력하세요.", "info")
        return redirect(url_for("clients.profile", cid=cid))
    items = q("SELECT ci.*, sm.name AS module_name, sm.division, sm.description FROM curation_item ci "
              "LEFT JOIN service_module sm ON sm.code = ci.module_code WHERE ci.curation_id = ? "
              "ORDER BY ci.is_cross_sell, ci.score DESC", (cur["id"],))
    prof = q1("SELECT * FROM client_profile WHERE id = ?", (cur["profile_id"],))
    history = q("SELECT cu.*, u.name AS user_name FROM curation cu LEFT JOIN user u ON u.id = cu.created_by "
                "WHERE cu.client_id = ? ORDER BY cu.id DESC", (cid,))
    deal = q1("SELECT * FROM deal WHERE client_id = ? AND stage NOT IN ('WON','LOST') AND is_deleted = 0 "
              "ORDER BY updated_at DESC LIMIT 1", (cid,))
    return render_template("pages/curation.html", c=c, cur=cur, items=items, p=prof,
                           analysis=jload(cur["analysis_json"]), packages=jload(cur["packages_json"], []),
                           history=history, deal=deal)


@bp.route("/<int:cid>/curation/<int:cur_id>/save", methods=["POST"])
@roles_required(*SALES_ROLES)
def curation_save(cid, cur_id):
    c = get_or_404("client", cid)
    require_client_edit(c)
    cur = get_or_404("curation", cur_id)
    selected = set(request.form.getlist("selected"))
    before = {i["module_code"]: i["is_selected"] for i in q("SELECT * FROM curation_item WHERE curation_id = ?", (cur_id,))}
    changes = []
    for code, was in before.items():
        now = 1 if code in selected else 0
        if now != was:
            changes.append(f"{code} {'추가' if now else '제외'}")
        from ..db import ex
        ex("UPDATE curation_item SET is_selected = ? WHERE curation_id = ? AND module_code = ?", (now, cur_id, code))
    note = request.form.get("adjust_note", "").strip()
    pkg = request.form.get("package") or cur["recommended_package"]
    log = (cur["adjust_note"] or "")
    if changes or note:
        log += f"\n[{now_str()[:16]} {session.get('name')}] " + (", ".join(changes) or "") + (f" — {note}" if note else "")
    data = {"adjust_note": log.strip(), "recommended_package": pkg}
    action = request.form.get("action")
    if action == "confirm":
        data.update({"status": "CONFIRMED", "confirmed_at": now_str()})
        workflow.set_journey(cid, "CURATION")
        bo_svc.add_history(cid, "CURATION", "서비스 큐레이션 확정")
    update("curation", cur_id, data)
    audit("UPDATE", "curation", cur_id, {"changes": changes, "action": action})
    commit()
    flash("큐레이션을 확정했습니다. 견적·제안서 생성에 사용됩니다." if action == "confirm" else "큐레이션 조정 내용을 저장했습니다.",
          "success")
    return redirect(url_for("clients.curation", cid=cid, cur_id=cur_id))


@bp.route("/<int:cid>/curation/rerun", methods=["POST"])
@roles_required(*SALES_ROLES)
def curation_rerun(cid):
    c = get_or_404("client", cid)
    require_client_edit(c)
    prof = q1("SELECT * FROM client_profile WHERE client_id = ? ORDER BY id DESC LIMIT 1", (cid,))
    if not prof:
        flash("고객사 프로필이 없습니다.", "warning")
        return redirect(url_for("clients.profile", cid=cid))
    cur_id = cur_svc.run_curation(cid, prof["id"], session["uid"])
    audit("CREATE", "curation", cur_id)
    commit()
    flash("현재 규칙으로 큐레이션을 다시 실행했습니다.", "success")
    return redirect(url_for("clients.curation", cid=cid, cur_id=cur_id))
