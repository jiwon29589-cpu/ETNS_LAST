"""홈 대시보드 (PRD v2 8-3 Today's Action), 알림, 할 일, 검색."""
from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from ..auth import LEAD_ROLES, has_role
from ..constants import BO_TYPES, GRADES
from ..db import audit, commit, ex, insert, now_str, q, qv, today, update
from ..si import bo as bo_svc
from ..si import nba
from ._util import back, get_or_404, users

bp = Blueprint("dashboard", __name__)


def open_bos(owner_id=None):
    sql = "SELECT id FROM bo WHERE is_deleted = 0 AND status != 'CLOSED'"
    args = ()
    if owner_id:
        sql += " AND owner_id = ?"
        args = (owner_id,)
    return [bo_svc.get(r["id"]) for r in q(sql + " ORDER BY id", args)]


def metrics(rows):
    m = {"by_type": {t: 0 for t in BO_TYPES}, "grades": {g: 0 for g in GRADES}, "hold": 0, "excluded": 0,
         "revenue": 0, "revenue_unconfirmed": 0, "weighted": 0, "weighted_n": 0}
    for b in rows:
        m["by_type"][b["bo_type"]] += 1
        if b["rank_status"] == "RANKED" and b.get("grade") in m["grades"]:
            m["grades"][b["grade"]] += 1
        if b["rank_status"] == "HOLD":
            m["hold"] += 1
        if b["rank_status"] == "EXCLUDED":
            m["excluded"] += 1
        rev = b["proposal_amount"] if b["bo_type"] == "BTG" else b["expected_revenue"]
        if rev:
            m["revenue"] += rev
            if b.get("win_prob") is not None:
                m["weighted"] += int(rev * b["win_prob"] / 100)
                m["weighted_n"] += 1
        else:
            m["revenue_unconfirmed"] += 1
    m["cross"] = qv("SELECT SUM(expected_revenue) FROM cross_sell WHERE status != 'LOST'") or 0
    m["review_wait"] = qv("SELECT COUNT(*) FROM sales_doc WHERE is_deleted = 0 AND status IN ('REVIEW_REQUESTED','IN_REVIEW')")
    m["approval_wait"] = qv("SELECT COUNT(*) FROM sales_doc WHERE is_deleted = 0 AND status = 'PENDING_APPROVAL'")
    m["revision"] = qv("SELECT COUNT(*) FROM sales_doc WHERE is_deleted = 0 AND status = 'REVISION_REQUESTED'")
    m["outdated"] = qv("SELECT COUNT(*) FROM sales_doc WHERE is_deleted = 0 AND needs_update = 1 AND status != 'SENT'")
    m["ready"] = qv("SELECT COUNT(*) FROM sales_doc WHERE is_deleted = 0 AND status IN ('APPROVED','READY_TO_SEND') AND audience = 'EXTERNAL'")
    m["expiring"] = qv("SELECT COUNT(*) FROM contract WHERE is_deleted = 0 AND status = 'EXPIRING'")
    return m


@bp.route("/")
def index():
    mine = request.args.get("who", "all" if has_role(*LEAD_ROLES, "APPROVER", "VIEWER") else "me")
    rows = open_bos(session["uid"] if mine == "me" else None)
    acts = nba.todays_actions(rows, limit=15)
    m = metrics(rows)
    deadlines = sorted([b for b in rows if b["bo_type"] == "BTG" and b["d_day"] is not None and 0 <= b["d_day"] <= 14],
                       key=lambda b: b["d_day"])
    expiring = sorted([b for b in rows if b["bo_type"] == "FOLLOWUP" and b["d_day"] is not None and b["d_day"] <= 90],
                      key=lambda b: b["d_day"])
    top = sorted([b for b in rows if b["rank_status"] == "RANKED"], key=lambda b: -(b["score"] or 0))[:8]
    holds = [b for b in rows if b["rank_status"] in ("HOLD", "EXCLUDED")][:10]
    my_docs = q("SELECT d.id, d.doc_no, d.doc_type, d.status, d.needs_update, b.title AS bo_title FROM sales_doc d "
                "JOIN bo b ON b.id = d.bo_id WHERE d.is_deleted = 0 AND d.author_id = ? AND d.status != 'SENT' "
                "ORDER BY d.updated_at DESC LIMIT 8", (session["uid"],))
    from datetime import timedelta
    from ..constants import NEW_DAYS
    from .insight import events
    from ..si import predict
    new_from = str(today() - timedelta(days=NEW_DAYS))
    new_bos = sorted([b for b in rows if (b.get("discovered_at") or "") >= new_from],
                     key=lambda b: b.get("discovered_at") or "", reverse=True)[:8]
    week = events(today(), today() + timedelta(days=7), mine == "me")
    prep = [f for f in predict.forecasts(horizon_days=120) if f["prep_from"] <= today() + timedelta(days=14)][:5]
    return render_template("pages/home.html", acts=acts, m=m, deadlines=deadlines, expiring=expiring, top=top,
                           holds=holds, my_docs=my_docs, who=mine, new_bos=new_bos, week=week, prep=prep,
                           new_days=NEW_DAYS)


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
    sql = ("SELECT t.*, b.bo_code, b.title AS bo_title, u.name AS assignee_name FROM task t "
           "LEFT JOIN bo b ON b.id = t.bo_id LEFT JOIN user u ON u.id = t.assignee_id WHERE t.status = ?")
    args = [status]
    if who == "me" or not has_role(*LEAD_ROLES):
        sql += " AND t.assignee_id = ?"
        args.append(session["uid"])
    rows = q(sql + " ORDER BY t.due_date LIMIT 300", tuple(args))
    bos = q("SELECT id, bo_code, title FROM bo WHERE is_deleted = 0 AND status != 'CLOSED' ORDER BY id DESC")
    return render_template("pages/tasks.html", rows=rows, status=status, who=who, users=users(), bos=bos)


@bp.route("/tasks/new", methods=["POST"])
def task_new():
    title = request.form.get("title", "").strip()
    if not title:
        flash("할 일 제목을 입력하세요.", "warning")
        return redirect(back("/tasks"))
    tid = insert("task", {"title": title, "due_date": request.form.get("due_date") or str(today()),
                          "assignee_id": int(request.form.get("assignee_id") or session["uid"]),
                          "bo_id": request.form.get("bo_id") or None,
                          "source": "MANUAL", "status": "OPEN", "created_at": now_str()})
    audit("CREATE", "task", tid)
    commit()
    flash("할 일을 등록했습니다.", "success")
    return redirect(back("/tasks"))


@bp.route("/tasks/<int:tid>/toggle", methods=["POST"])
def task_toggle(tid):
    t = get_or_404("task", tid)
    if t["assignee_id"] != session["uid"] and not has_role(*LEAD_ROLES):
        flash("본인 업무만 처리할 수 있습니다.", "warning")
        return redirect(back("/tasks"))
    done = t["status"] == "OPEN"
    update("task", tid, {"status": "DONE" if done else "OPEN", "done_at": now_str() if done else None})
    audit("UPDATE", "task", tid, {"status": "DONE" if done else "OPEN"})
    commit()
    flash("할 일을 완료 처리했습니다." if done else "할 일을 다시 열었습니다.", "success")
    return redirect(back("/tasks"))


@bp.route("/search")
def search():
    return redirect(url_for("bo.index", q=request.args.get("q", "").strip(), type="ALL"))
