"""영업 캘린더 · 차기 공고 예측 · 팀장 현황판 · 관심 키워드 (과거 이력 기반 영업 인텔리전스)."""
import calendar as _cal
from datetime import date, timedelta
from urllib.parse import urlencode

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from ..auth import LEAD_ROLES, has_role
from ..constants import BO_TYPES, RANK_STATUS, STAGES
from ..db import audit, commit, ex, insert, parse_date, q, q1, today
from ..si import predict
from ._util import csv_response

bp = Blueprint("insight", __name__)

EV_KIND = {"DEADLINE": ("입찰 마감", "danger"), "SUBMIT": ("제안서 제출", "primary"), "EXPIRE": ("계약 종료", "warning"),
           "FOLLOW": ("후속 일정", "success"), "TASK": ("할 일", "secondary"), "FORECAST": ("공고 예상", "info"),
           "PREP": ("선제 준비 시작", "info")}


def events(start, end, mine=False, kinds=None):
    s, e = str(start), str(end)
    uid = session.get("uid")
    own = " AND b.owner_id = ?" if mine else ""
    oargs = (uid,) if mine else ()
    ev = []

    def add(d, kind, title, url, sub=""):
        dd = parse_date(d)
        if dd and start <= dd <= end and (not kinds or kind in kinds):
            ev.append({"date": dd, "kind": kind, "label": EV_KIND[kind][0], "color": EV_KIND[kind][1], "title": title,
                       "url": url, "sub": sub})

    for b in q("SELECT b.id, cl0.name AS client_name, b.title, b.deadline FROM bo b LEFT JOIN client cl0 ON cl0.id = b.client_id WHERE b.is_deleted = 0 AND b.bo_type = 'BTG' "
               "AND b.status != 'CLOSED' AND b.deadline BETWEEN ? AND ?" + own, (s, e + " 99") + oargs):
        add(b["deadline"], "DEADLINE", b["client_name"], f"/bo/{b['id']}", b["title"])
    for d in q("SELECT d.id, d.doc_no, d.planned_send_at, d.sent_at, cl0.name AS client_name, b.id AS bo_id FROM sales_doc d "
               "JOIN bo b ON b.id = d.bo_id LEFT JOIN client cl0 ON cl0.id = b.client_id WHERE d.is_deleted = 0 AND d.audience = 'EXTERNAL'" + own, oargs):
        add(d["sent_at"] or d["planned_send_at"], "SUBMIT", d["client_name"], f"/docs/{d['id']}",
            d["doc_no"] + (" (발송 완료)" if d["sent_at"] else " (발송 예정)"))
    cown = " AND ct.owner_id = ?" if mine else ""
    for c in q("SELECT ct.id, ct.title, ct.end_date, cl.name FROM contract ct LEFT JOIN client cl ON cl.id = ct.client_id "
               "WHERE ct.is_deleted = 0 AND ct.status IN ('ACTIVE','EXPIRING') AND ct.end_date BETWEEN ? AND ?" + cown,
               (s, e) + oargs):
        add(c["end_date"], "EXPIRE", c["name"] or "-", f"/followup/?q={c['name'] or ''}", c["title"])
    for b in q("SELECT b.id, cl0.name AS client_name, b.title, b.follow_up_date FROM bo b LEFT JOIN client cl0 ON cl0.id = b.client_id WHERE b.is_deleted = 0 "
               "AND b.status != 'CLOSED' AND b.follow_up_date BETWEEN ? AND ?" + own, (s, e) + oargs):
        add(b["follow_up_date"], "FOLLOW", b["client_name"], f"/bo/{b['id']}?tab=sales", b["title"])
    for a in q("SELECT a.next_due, a.next_action, b.id, cl0.name AS client_name FROM sales_activity a JOIN bo b ON b.id = a.bo_id LEFT JOIN client cl0 ON cl0.id = b.client_id "
               "WHERE b.is_deleted = 0 AND a.next_due BETWEEN ? AND ?" + own, (s, e) + oargs):
        add(a["next_due"], "FOLLOW", a["client_name"], f"/bo/{a['id']}?tab=sales", a["next_action"] or "후속 연락")
    tsql = "SELECT id, title, due_date, bo_id FROM task WHERE status = 'OPEN' AND due_date BETWEEN ? AND ?"
    targs = (s, e)
    if mine:
        tsql += " AND assignee_id = ?"
        targs += (uid,)
    for t in q(tsql, targs):
        add(t["due_date"], "TASK", t["title"], f"/bo/{t['bo_id']}" if t["bo_id"] else "/tasks")
    if not mine:
        for f in predict.forecasts(horizon_days=400):
            url = "/forecast"
            add(f["predicted"], "FORECAST", f["client_name"], url, f"신뢰도 {f['confidence']}% · {f['basis']}")
            add(f["prep_from"], "PREP", f["client_name"], url, f"{f['predicted']} 공고 예상 대비")
    return sorted(ev, key=lambda x: (x["date"], x["kind"]))


@bp.route("/calendar")
def calendar_view():
    t = today()
    ym = request.args.get("ym") or f"{t.year}-{t.month:02d}"
    try:
        y, m = (int(x) for x in ym.split("-"))
        first = date(y, m, 1)
    except ValueError:
        first = date(t.year, t.month, 1)
    last = date(first.year, first.month, _cal.monthrange(first.year, first.month)[1])
    mine = request.args.get("mine") == "1"
    kinds = [k for k in request.args.getlist("kind") if k in EV_KIND] or None
    view = request.args.get("view", "month")
    grid_start = first - timedelta(days=first.weekday())
    grid_end = last + timedelta(days=6 - last.weekday())
    if view == "list":
        ev = events(t, t + timedelta(days=90), mine, kinds)
    else:
        ev = events(grid_start, grid_end, mine, kinds)
    by_day = {}
    for x in ev:
        by_day.setdefault(x["date"], []).append(x)
    weeks, d = [], grid_start
    while d <= grid_end:
        weeks.append([d + timedelta(days=i) for i in range(7)])
        d += timedelta(days=7)
    prev_m = (first - timedelta(days=1)).strftime("%Y-%m")
    next_m = (last + timedelta(days=1)).strftime("%Y-%m")
    return render_template("pages/calendar.html", weeks=weeks, by_day=by_day, first=first, ev=ev, prev_m=prev_m,
                           next_m=next_m, mine=mine, kinds=kinds or [], kind_meta=EV_KIND, view=view, t=t)


@bp.route("/forecast")
def forecast():
    rows = predict.forecasts(horizon_days=int(request.args.get("days") or 365))
    open_bo = {}
    for b in q("SELECT b.id, cl0.name AS client_name, b.title, b.discovered_at FROM bo b LEFT JOIN client cl0 ON cl0.id = b.client_id WHERE b.is_deleted = 0 "
               "AND b.bo_type = 'BTG' AND b.status != 'CLOSED'"):
        open_bo.setdefault(predict.normalize_name(b["client_name"]), b)
    t = today()
    for f in rows:
        f["open_bo"] = open_bo.get(predict.normalize_name(f["client_name"]))
        f["d_pred"] = (f["predicted"] - t).days
        f["in_prep"] = f["prep_from"] <= t
        f["new_url"] = "/bo/new?" + urlencode({"bo_type": "BTG", "client_name": f["client_name"],
                                               "title": f"[예상] {f['last_title']}",
                                               "evidence": f"차기 공고 예측: {f['predicted']} ({f['basis']})"})
    hist = predict.history()
    return render_template("pages/forecast.html", rows=rows, n_hist=len(hist), t=t)


@bp.route("/team")
def team():
    if not has_role(*LEAD_ROLES):
        abort(403)
    from .dashboard import open_bos
    rows = open_bos()
    users = q("SELECT id, name, role FROM user WHERE is_active = 1 AND role IN ('ADMIN','SALES_LEAD','SALES') ORDER BY id")
    board = {u["id"]: {"u": u, "n": 0, "a": 0, "hold": 0, "urgent": 0, "rev": 0, "weighted": 0, "no_action": 0,
                       "stages": {}} for u in users}
    board[None] = {"u": {"id": None, "name": "미배정", "role": ""}, "n": 0, "a": 0, "hold": 0, "urgent": 0, "rev": 0,
                   "weighted": 0, "no_action": 0, "stages": {}}
    for b in rows:
        r = board.get(b["owner_id"]) or board[None]
        r["n"] += 1
        r["a"] += b.get("grade") == "A" and b["rank_status"] == "RANKED"
        r["hold"] += b["rank_status"] in ("HOLD", "EXCLUDED")
        r["urgent"] += b["d_day"] is not None and 0 <= b["d_day"] <= 7
        rev = b["proposal_amount"] if b["bo_type"] == "BTG" else b["expected_revenue"]
        r["rev"] += rev or 0
        if rev and b.get("win_prob") is not None:
            r["weighted"] += int(rev * b["win_prob"] / 100)
        r["no_action"] += not b.get("next_action")
        r["stages"][b["stage"]] = r["stages"].get(b["stage"], 0) + 1
    wins = {r["owner_id"]: r for r in q(
        "SELECT owner_id, SUM(CASE WHEN result = 'WON' THEN 1 ELSE 0 END) AS won, "
        "SUM(CASE WHEN result = 'LOST' THEN 1 ELSE 0 END) AS lost FROM bo WHERE is_deleted = 0 AND result IS NOT NULL "
        "GROUP BY owner_id")}
    docs = {r["author_id"]: r["n"] for r in q(
        "SELECT author_id, COUNT(*) AS n FROM sales_doc WHERE is_deleted = 0 AND status IN "
        "('REVIEW_REQUESTED','IN_REVIEW','PENDING_APPROVAL','REVISION_REQUESTED') GROUP BY author_id")}
    stuck = sorted([b for b in rows if not b.get("next_action") or (b["d_day"] is not None and 0 <= b["d_day"] <= 7)],
                   key=lambda b: (b["d_day"] if b["d_day"] is not None else 999))[:15]
    return render_template("pages/team.html", board=[v for v in board.values() if v["n"] or v["u"]["id"]],
                           wins=wins, docs=docs, stuck=stuck,
                           stage_label={k: v for lst in STAGES.values() for k, v in lst})


@bp.route("/watch", methods=["GET", "POST"])
def watch():
    uid = session["uid"]
    if request.method == "POST":
        kw = (request.form.get("keyword") or "").strip()
        if kw and len(kw) <= 40:
            if not q1("SELECT id FROM keyword_watch WHERE user_id = ? AND keyword = ?", (uid, kw)):
                insert("keyword_watch", {"user_id": uid, "keyword": kw})
                audit("WATCH_ADD", "keyword_watch", None, {"keyword": kw})
                commit()
                flash(f"'{kw}' 키워드를 구독했습니다. 이 단어가 들어간 신규 영업기회가 등록되면 알림을 보냅니다.", "success")
        else:
            flash("키워드를 1~40자로 입력하세요.", "warning")
        return redirect(url_for("insight.watch"))
    rows = q("SELECT * FROM keyword_watch WHERE user_id = ? ORDER BY id DESC", (uid,))
    for w in rows:
        like = f"%{w['keyword']}%"
        w["hits"] = q("SELECT b.id, cl0.name AS client_name, b.title, b.bo_type, b.discovered_at FROM bo b LEFT JOIN client cl0 ON cl0.id = b.client_id "
                      "WHERE b.is_deleted = 0 AND b.status != 'CLOSED' AND (cl0.name LIKE ? OR b.title LIKE ? OR "
                      "b.keywords LIKE ?) ORDER BY b.discovered_at DESC LIMIT 5", (like, like, like))
    return render_template("pages/watch.html", rows=rows)


@bp.route("/watch/<int:wid>/delete", methods=["POST"])
def watch_delete(wid):
    ex("DELETE FROM keyword_watch WHERE id = ? AND user_id = ?", (wid, session["uid"]))
    commit()
    return redirect(url_for("insight.watch"))


@bp.route("/calendar/export.csv")
def calendar_export():
    t = today()
    ev = events(t, t + timedelta(days=180), request.args.get("mine") == "1")
    return csv_response(f"영업일정_{t}.csv", ["일자", "구분", "대상", "내용"],
                        [[str(x["date"]), x["label"], x["title"], x["sub"]] for x in ev])
