"""통합 대시보드, 알림, 할 일, 승인 대기함."""
from datetime import timedelta

from flask import Blueprint, flash, jsonify, redirect, render_template, request, session, url_for

from ..auth import LEAD_ROLES, has_role
from ..constants import DEAL_STAGES, JOURNEY
from ..db import audit, commit, ex, insert, now_str, q, q1, qv, today, update
from ._util import back, get_or_404, users

bp = Blueprint("dashboard", __name__)


def month_keys(n=12):
    t = today()
    y, m = t.year, t.month
    out = []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def metrics():
    t = today()
    ym = t.strftime("%Y-%m")
    pm = (t.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    new_bo = qv("SELECT COUNT(*) FROM client WHERE substr(created_at,1,7) = ? AND merged_into_id IS NULL", (ym,))
    new_bo_prev = qv("SELECT COUNT(*) FROM client WHERE substr(created_at,1,7) = ? AND merged_into_id IS NULL", (pm,))
    active_deals = qv("SELECT COUNT(*) FROM deal WHERE stage IN ('LEAD','CONTACT','NEEDS','PROPOSAL','NEGOTIATION') "
                      "AND is_deleted = 0")
    pipeline_amt = qv("SELECT SUM(expected_amount * probability / 100.0) FROM deal WHERE stage IN "
                      "('LEAD','CONTACT','NEEDS','PROPOSAL','NEGOTIATION') AND is_deleted = 0")
    won = qv("SELECT COUNT(*) FROM deal WHERE stage = 'WON' AND is_deleted = 0")
    lost = qv("SELECT COUNT(*) FROM deal WHERE stage = 'LOST' AND is_deleted = 0")
    conv = round(won / (won + lost) * 100, 1) if won + lost else 0
    bo_total = qv("SELECT COUNT(*) FROM client WHERE merged_into_id IS NULL AND is_deleted = 0")
    bo_contracted = qv("SELECT COUNT(DISTINCT client_id) FROM contract WHERE is_deleted = 0 AND status != 'DRAFT'")
    year = str(t.year)
    qstart = t.replace(month=(t.month - 1) // 3 * 3 + 1, day=1)
    amt_year = qv("SELECT SUM(amount) FROM contract WHERE is_deleted = 0 AND status != 'DRAFT' AND substr(start_date,1,4) = ?", (year,))
    amt_q = qv("SELECT SUM(amount) FROM contract WHERE is_deleted = 0 AND status != 'DRAFT' AND start_date >= ?", (str(qstart),))
    amt_active = qv("SELECT SUM(amount) FROM contract WHERE is_deleted = 0 AND status IN ('ACTIVE','EXPIRING')")
    opp_n = qv("SELECT COUNT(*) FROM opportunity WHERE status IN ('OPEN','IN_PROGRESS')")
    opp_amt = qv("SELECT SUM(expected_amount) FROM opportunity WHERE status IN ('OPEN','IN_PROGRESS')")
    expiring = qv("SELECT COUNT(*) FROM contract WHERE status = 'EXPIRING' AND is_deleted = 0")
    active_ct = qv("SELECT COUNT(*) FROM contract WHERE status IN ('ACTIVE','EXPIRING') AND is_deleted = 0")
    anomalies = qv("SELECT COUNT(*) FROM anomaly WHERE status = 'OPEN'")
    return {"new_bo": new_bo, "new_bo_prev": new_bo_prev, "active_deals": active_deals,
            "pipeline_amt": pipeline_amt, "conv": conv, "won": won, "lost": lost,
            "bo_conv": round(bo_contracted / bo_total * 100, 1) if bo_total else 0,
            "amt_year": amt_year, "amt_q": amt_q, "amt_active": amt_active, "opp_n": opp_n, "opp_amt": opp_amt,
            "expiring": expiring, "active_ct": active_ct, "anomalies": anomalies}


def charts():
    keys = month_keys(12)
    bo = {r["ym"]: r["n"] for r in q("SELECT substr(created_at,1,7) AS ym, COUNT(*) AS n FROM client "
                                      "WHERE merged_into_id IS NULL GROUP BY ym")}
    ct = {r["ym"]: r["n"] for r in q("SELECT substr(start_date,1,7) AS ym, COUNT(*) AS n FROM contract "
                                      "WHERE is_deleted = 0 AND status != 'DRAFT' GROUP BY ym")}
    funnel = {r["stage"]: r["n"] for r in q("SELECT stage, COUNT(*) AS n FROM deal WHERE is_deleted = 0 GROUP BY stage")}
    ind = q("SELECT c.industry, SUM(ct.amount) AS amt FROM contract ct JOIN client c ON c.id = ct.client_id "
            "WHERE ct.is_deleted = 0 AND ct.status != 'DRAFT' GROUP BY c.industry ORDER BY amt DESC")
    since = (today() - timedelta(days=90)).strftime("%Y-%m-%d")
    mods = q("SELECT sm.name, COUNT(*) AS n FROM esrm_case e JOIN service_module sm ON sm.code = e.module_code "
             "WHERE e.requested_at >= ? GROUP BY sm.name ORDER BY n DESC", (since,))
    return {
        "months": keys, "bo": [bo.get(k, 0) for k in keys], "contracts": [ct.get(k, 0) for k in keys],
        "funnel_labels": [l for c, l in DEAL_STAGES if c != "LOST"],
        "funnel": [funnel.get(c, 0) for c, _ in DEAL_STAGES if c != "LOST"],
        "ind_labels": [r["industry"] or "기타" for r in ind], "ind": [r["amt"] or 0 for r in ind],
        "mod_labels": [r["name"] for r in mods], "mod": [r["n"] for r in mods],
    }


@bp.route("/")
def index():
    uid = session["uid"]
    journey = {r["journey"]: r["n"] for r in q("SELECT journey, COUNT(*) AS n FROM client WHERE is_deleted = 0 "
                                                "AND merged_into_id IS NULL AND bo_status != 'DROPPED' GROUP BY journey")}
    pipeline = [(c, l, journey.get(c, 0)) for c, l in JOURNEY]
    my_tasks = q("SELECT t.*, c.name AS client_name FROM task t LEFT JOIN client c ON c.id = t.client_id "
                 "WHERE t.assignee_id = ? AND t.status = 'OPEN' AND t.due_date <= ? ORDER BY t.due_date LIMIT 12",
                 (uid, str(today() + timedelta(days=7))))
    if has_role(*LEAD_ROLES):
        approvals = pending_approvals()
    else:
        approvals = [a for a in pending_approvals(mine=uid)]
    owner_filter = "AND c.owner_id = ?" if session.get("role") == "SALES" else ""
    args = (uid,) if owner_filter else ()
    top_bo = q("SELECT c.*, u.name AS owner_name FROM client c LEFT JOIN user u ON u.id = c.owner_id "
               f"WHERE c.status = 'PROSPECT' AND c.bo_status IN ('NEW','REVIEWING','QUALIFIED') AND c.is_deleted = 0 {owner_filter} "
               "ORDER BY c.bo_priority DESC LIMIT 10", args)
    team = []
    if has_role(*LEAD_ROLES):
        for u in users(["SALES", "SALES_LEAD", "OPS"]):
            team.append({
                "name": u["name"], "role": u["role"],
                "open_tasks": qv("SELECT COUNT(*) FROM task WHERE assignee_id = ? AND status = 'OPEN'", (u["id"],)),
                "overdue": qv("SELECT COUNT(*) FROM task WHERE assignee_id = ? AND status = 'OPEN' AND due_date < ?",
                              (u["id"], str(today()))),
                "deals": qv("SELECT COUNT(*) FROM deal WHERE owner_id = ? AND stage NOT IN ('WON','LOST') AND is_deleted = 0", (u["id"],)),
                "pipeline": qv("SELECT SUM(expected_amount) FROM deal WHERE owner_id = ? AND stage NOT IN ('WON','LOST') AND is_deleted = 0", (u["id"],)),
                "contracts": qv("SELECT COUNT(*) FROM contract WHERE (sales_owner_id = ? OR ops_owner_id = ?) AND status IN ('ACTIVE','EXPIRING')", (u["id"], u["id"])),
            })
    recent_anoms = q("SELECT a.*, c.name AS client_name FROM anomaly a JOIN client c ON c.id = a.client_id "
                     "WHERE a.status = 'OPEN' ORDER BY CASE a.severity WHEN 'HIGH' THEN 0 WHEN 'MEDIUM' THEN 1 ELSE 2 END, "
                     "a.detected_at DESC LIMIT 6")
    expiring = q("SELECT ct.*, c.name AS client_name FROM contract ct JOIN client c ON c.id = ct.client_id "
                 "WHERE ct.status IN ('ACTIVE','EXPIRING') AND ct.end_date <= ? AND ct.is_deleted = 0 ORDER BY ct.end_date LIMIT 6",
                 (str(today() + timedelta(days=120)),))
    return render_template("pages/dashboard.html", m=metrics(), ch=charts(), pipeline=pipeline, my_tasks=my_tasks,
                           approvals=approvals, top_bo=top_bo, team=team, anomalies=recent_anoms, expiring=expiring)


def pending_approvals(mine=None):
    out = []
    cond = "approval_status = 'REVIEW_REQUESTED'" if not mine else "approval_status IN ('DRAFT','REVIEW_REQUESTED','REJECTED') AND created_by = ?"
    args = (mine,) if mine else ()
    for d in q(f"SELECT d.*, c.name AS client_name FROM document d JOIN client c ON c.id = d.client_id WHERE d.is_deleted = 0 AND d.{cond} ORDER BY d.updated_at DESC LIMIT 30", args):
        out.append({"kind": "document", "id": d["id"], "title": d["title"], "client": d["client_name"],
                    "status": d["approval_status"], "at": d["updated_at"], "url": f"/documents/{d['id']}"})
    for x in q(f"SELECT qt.*, c.name AS client_name FROM quote qt JOIN client c ON c.id = qt.client_id WHERE qt.{cond} ORDER BY qt.created_at DESC LIMIT 30", args):
        out.append({"kind": "quote", "id": x["id"], "title": f"견적 v{x['version']} ({x['total']:,}원)",
                    "client": x["client_name"], "status": x["approval_status"], "at": x["created_at"],
                    "url": f"/deals/{x['deal_id']}/quotes/{x['id']}"})
    for r in q(f"SELECT r.*, c.name AS client_name FROM report r JOIN client c ON c.id = r.client_id WHERE r.{cond} ORDER BY r.created_at DESC LIMIT 30", args):
        out.append({"kind": "report", "id": r["id"], "title": r["title"], "client": r["client_name"],
                    "status": r["approval_status"], "at": r["created_at"], "url": f"/reports/{r['id']}"})
    out.sort(key=lambda a: a["at"] or "", reverse=True)
    return out


@bp.route("/approvals")
def approvals():
    lead = has_role(*LEAD_ROLES)
    items = pending_approvals() if lead else pending_approvals(mine=session["uid"])
    return render_template("pages/approvals.html", items=items, lead=lead)


@bp.route("/notifications")
def notifications():
    rows = q("SELECT * FROM notification WHERE user_id = ? ORDER BY id DESC LIMIT 300", (session["uid"],))
    return render_template("pages/notifications.html", rows=rows)


@bp.route("/notifications/<int:nid>/read", methods=["POST"])
def notification_read(nid):
    n = get_or_404("notification", nid)
    if n["user_id"] != session["uid"]:
        return redirect(url_for("dashboard.notifications"))
    update("notification", nid, {"is_read": 1})
    commit()
    if request.form.get("go") and n["link"]:
        return redirect(n["link"])
    return redirect(back("/notifications"))


@bp.route("/notifications/read-all", methods=["POST"])
def notification_read_all():
    ex("UPDATE notification SET is_read = 1 WHERE user_id = ?", (session["uid"],))
    commit()
    flash("모든 알림을 읽음 처리했습니다.", "success")
    return redirect(back("/notifications"))


@bp.route("/tasks")
def tasks():
    status = request.args.get("status", "OPEN")
    who = request.args.get("who", "me")
    sql = ("SELECT t.*, c.name AS client_name, u.name AS assignee_name FROM task t LEFT JOIN client c ON c.id = t.client_id "
           "LEFT JOIN user u ON u.id = t.assignee_id WHERE t.status = ?")
    args = [status]
    if who == "me" or not has_role(*LEAD_ROLES):
        sql += " AND t.assignee_id = ?"
        args.append(session["uid"])
    rows = q(sql + " ORDER BY t.due_date LIMIT 300", tuple(args))
    clients = q("SELECT id, name FROM client WHERE is_deleted = 0 AND status != 'PROSPECT' ORDER BY name")
    return render_template("pages/tasks.html", rows=rows, status=status, who=who, users=users(), clients=clients)


@bp.route("/tasks/new", methods=["POST"])
def task_new():
    title = request.form.get("title", "").strip()
    if not title:
        flash("할 일 제목을 입력하세요.", "warning")
        return redirect(back("/tasks"))
    tid = insert("task", {"title": title, "due_date": request.form.get("due_date") or str(today()),
                          "assignee_id": int(request.form.get("assignee_id") or session["uid"]),
                          "client_id": request.form.get("client_id") or None,
                          "deal_id": request.form.get("deal_id") or None,
                          "contract_id": request.form.get("contract_id") or None,
                          "source": "MANUAL", "status": "OPEN", "created_at": now_str()})
    audit("CREATE", "task", tid)
    commit()
    flash("할 일을 등록했습니다.", "success")
    return redirect(back("/tasks"))


@bp.route("/tasks/<int:tid>/toggle", methods=["POST"])
def task_toggle(tid):
    t = get_or_404("task", tid)
    if t["status"] == "OPEN":
        update("task", tid, {"status": "DONE", "done_at": now_str()})
        msg = "할 일을 완료 처리했습니다."
    else:
        update("task", tid, {"status": "OPEN", "done_at": None})
        msg = "할 일을 다시 열었습니다."
    audit("UPDATE", "task", tid, {"status": "DONE" if t["status"] == "OPEN" else "OPEN"})
    commit()
    flash(msg, "success")
    return redirect(back("/tasks"))


@bp.route("/search")
def search():
    kw = request.args.get("q", "").strip()
    return redirect(url_for("clients.index", q=kw))
