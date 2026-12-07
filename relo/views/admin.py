"""관리자: 사용자, 서비스 모듈·단가, 규칙, 코드, 배치 작업, 감사 로그, 휴지통, 백업."""
import os
import sqlite3
from datetime import datetime

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from werkzeug.security import generate_password_hash

from ..auth import LEAD_ROLES, roles_required
from ..constants import ROLES
from ..db import audit, cfg, commit, ex, get_db, insert, is_pg, now_str, q, q1, update
from ..services import bo as bo_svc
from ..services.jobs import JOBS, run_job
from ._util import back, paginate, to_int

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/")
@roles_required("ADMIN", "SALES_LEAD")
def index():
    return redirect(url_for("admin.jobs"))


@bp.route("/users", methods=["GET", "POST"])
@roles_required("ADMIN")
def users():
    if request.method == "POST":
        fm = request.form
        uid = to_int(fm.get("id"))
        if fm.get("role") not in ROLES:
            flash("역할을 선택하세요.", "warning")
            return redirect(url_for("admin.users"))
        if uid:
            data = {"name": fm.get("name"), "role": fm.get("role"), "team": fm.get("team"),
                    "is_active": 1 if fm.get("is_active") else 0}
            if fm.get("password"):
                if len(fm.get("password")) < 8:
                    flash("비밀번호는 8자 이상이어야 합니다.", "warning")
                    return redirect(url_for("admin.users"))
                data["password_hash"] = generate_password_hash(fm.get("password"))
                data["failed_count"] = 0
                data["locked_until"] = None
            if uid == session["uid"] and (data["role"] != "ADMIN" or not data["is_active"]):
                flash("본인 계정의 관리자 권한은 해제할 수 없습니다.", "warning")
                return redirect(url_for("admin.users"))
            update("user", uid, data)
            audit("UPDATE", "user", uid, {k: v for k, v in data.items() if k != "password_hash"})
            flash("사용자 정보를 저장했습니다.", "success")
        else:
            username = (fm.get("username") or "").strip()
            if not username or len(fm.get("password") or "") < 8:
                flash("아이디와 8자 이상의 비밀번호를 입력하세요.", "warning")
                return redirect(url_for("admin.users"))
            if q1("SELECT id FROM user WHERE username = ?", (username,)):
                flash("이미 사용 중인 아이디입니다.", "danger")
                return redirect(url_for("admin.users"))
            nid = insert("user", {"username": username, "password_hash": generate_password_hash(fm.get("password")),
                                  "name": fm.get("name") or username, "role": fm.get("role"), "team": fm.get("team"),
                                  "is_active": 1})
            audit("CREATE", "user", nid)
            flash("사용자를 추가했습니다.", "success")
        commit()
        return redirect(url_for("admin.users"))
    rows = q("SELECT * FROM user ORDER BY role, name")
    return render_template("pages/admin_users.html", rows=rows)


@bp.route("/modules", methods=["GET", "POST"])
@roles_required("ADMIN")
def modules():
    if request.method == "POST":
        for m in q("SELECT * FROM service_module"):
            c = m["code"]
            data = {"name": request.form.get(f"name_{c}", m["name"]),
                    "unit_price": to_int(request.form.get(f"price_{c}"), m["unit_price"]),
                    "unit_type": request.form.get(f"unit_{c}", m["unit_type"]),
                    "sla_days": to_int(request.form.get(f"sla_{c}"), m["sla_days"]),
                    "description": request.form.get(f"desc_{c}", m["description"]),
                    "is_active": 1 if request.form.get(f"active_{c}") else 0}
            changed = {k: v for k, v in data.items() if m[k] != v}
            if changed:
                update("service_module", c, data, pk="code")
                audit("UPDATE", "service_module", c, changed)
        commit()
        flash("서비스 모듈·단가를 저장했습니다. 이후 생성하는 견적부터 적용됩니다.", "success")
        return redirect(url_for("admin.modules"))
    return render_template("pages/admin_modules.html", rows=q("SELECT * FROM service_module ORDER BY sort"))


@bp.route("/rules", methods=["GET", "POST"])
@roles_required("ADMIN", "SALES_LEAD")
def rules():
    if request.method == "POST":
        changed = {}
        for r in q("SELECT * FROM rule_config WHERE grp != 'SYSTEM'"):
            v = request.form.get(r["key"])
            if v is not None and v.strip() != (r["value"] or ""):
                try:
                    float(v)
                except ValueError:
                    flash(f"'{r['description']}' 값은 숫자여야 합니다.", "danger")
                    return redirect(url_for("admin.rules"))
                update("rule_config", r["key"], {"value": v.strip()}, pk="key")
                changed[r["key"]] = v.strip()
        if changed:
            audit("UPDATE", "rule_config", None, changed)
            n = bo_svc.rescore_all() if any(k.startswith(("w_", "grade_", "verify_")) for k in changed) else 0
            if any(k.startswith(("g_", "grade_")) for k in changed):
                from ..services import btg as btg_svc
                n += btg_svc.rescore_all()
            commit()
            flash("규칙 값을 저장했습니다." + (f" BO 점수 {n}건을 다시 계산했습니다." if n else ""), "success")
        else:
            flash("변경된 값이 없습니다.", "info")
        return redirect(url_for("admin.rules"))
    rows = q("SELECT * FROM rule_config WHERE grp != 'SYSTEM' ORDER BY grp, key")
    groups = {}
    for r in rows:
        groups.setdefault(r["grp"], []).append(r)
    return render_template("pages/admin_rules.html", groups=groups)


@bp.route("/codes", methods=["GET", "POST"])
@roles_required("ADMIN")
def codes():
    if request.method == "POST":
        fm = request.form
        if fm.get("action") == "add":
            if not fm.get("name"):
                flash("코드명을 입력하세요.", "warning")
                return redirect(url_for("admin.codes"))
            insert("code_table", {"grp": fm.get("grp"), "code": fm.get("code") or fm.get("name"),
                                  "name": fm.get("name"), "extra": fm.get("extra"), "sort": to_int(fm.get("sort"), 99)})
            audit("CREATE", "code_table", fm.get("name"))
        else:
            for r in q("SELECT * FROM code_table"):
                data = {"name": fm.get(f"name_{r['id']}", r["name"]), "extra": fm.get(f"extra_{r['id']}", r["extra"]),
                        "is_active": 1 if fm.get(f"active_{r['id']}") else 0}
                if any(r[k] != v for k, v in data.items()):
                    update("code_table", r["id"], data)
                    audit("UPDATE", "code_table", r["id"], data)
            bo_svc.rescore_all()
        commit()
        flash("코드를 저장했습니다.", "success")
        return redirect(url_for("admin.codes"))
    rows = q("SELECT * FROM code_table ORDER BY grp, sort")
    return render_template("pages/admin_codes.html", rows=rows)


@bp.route("/jobs", methods=["GET", "POST"])
@roles_required("ADMIN", "SALES_LEAD")
def jobs():
    if request.method == "POST":
        job = request.form.get("job")
        if job == "SIM_DATE":
            v = request.form.get("sim_date", "").strip()
            if v:
                try:
                    datetime.strptime(v, "%Y-%m-%d")
                except ValueError:
                    flash("날짜 형식(YYYY-MM-DD)이 올바르지 않습니다.", "danger")
                    return redirect(url_for("admin.jobs"))
            if q1("SELECT key FROM rule_config WHERE key = 'sim_date'"):
                update("rule_config", "sim_date", {"value": v}, pk="key")
            else:
                insert("rule_config", {"key": "sim_date", "value": v, "grp": "SYSTEM", "description": "기준일 시뮬레이션"})
            audit("SIM_DATE", "rule_config", "sim_date", v or "해제")
            commit()
            flash(f"기준일을 {v}로 설정했습니다. 알림 점검을 실행하면 해당 날짜 기준으로 알림이 생성됩니다." if v
                  else "기준일 시뮬레이션을 해제했습니다.", "success")
            return redirect(url_for("admin.jobs"))
        if job in JOBS:
            res = run_job(job, session["uid"])
            flash(f"{JOBS[job][0]} 실행 — {res}", "success")
        return redirect(url_for("admin.jobs"))
    state = {r["job"]: r for r in q("SELECT * FROM job_state")}
    logs = q("SELECT s.*, u.name AS user_name FROM sync_log s LEFT JOIN user u ON u.id = s.user_id ORDER BY s.id DESC LIMIT 40")
    return render_template("pages/admin_jobs.html", jobs=JOBS, state=state, logs=logs, sim=cfg("sim_date"))


@bp.route("/audit")
@roles_required("ADMIN", "SALES_LEAD")
def audit_log():
    f = {k: request.args.get(k, "") for k in ("user", "action", "entity")}
    sql = "SELECT * FROM audit_log WHERE 1=1"
    args = []
    if f["user"]:
        sql += " AND username LIKE ?"
        args.append(f"%{f['user']}%")
    if f["action"]:
        sql += " AND action = ?"
        args.append(f["action"])
    if f["entity"]:
        sql += " AND entity = ?"
        args.append(f["entity"])
    rows, pg = paginate(sql + " ORDER BY id DESC", args, 50)
    actions = [r["action"] for r in q("SELECT DISTINCT action FROM audit_log ORDER BY action")]
    entities = [r["entity"] for r in q("SELECT DISTINCT entity FROM audit_log ORDER BY entity")]
    return render_template("pages/admin_audit.html", rows=rows, pg=pg, f=f, actions=actions, entities=entities)


@bp.route("/trash", methods=["GET", "POST"])
@roles_required("ADMIN")
def trash():
    if request.method == "POST":
        table = request.form.get("table")
        rid = to_int(request.form.get("id"))
        if table in ("client", "deal", "document", "contract"):
            update(table, rid, {"is_deleted": 0})
            audit("RESTORE", table, rid)
            commit()
            flash("복구했습니다.", "success")
        return redirect(url_for("admin.trash"))
    data = {
        "client": q("SELECT id, client_code AS code, name AS title, updated_at FROM client WHERE is_deleted = 1 AND merged_into_id IS NULL"),
        "deal": q("SELECT id, deal_code AS code, title, updated_at FROM deal WHERE is_deleted = 1"),
        "document": q("SELECT id, doc_type AS code, title, updated_at FROM document WHERE is_deleted = 1"),
        "contract": q("SELECT id, contract_code AS code, title, updated_at FROM contract WHERE is_deleted = 1"),
    }
    return render_template("pages/admin_trash.html", data=data)


@bp.route("/backup", methods=["POST"])
@roles_required("ADMIN")
def backup():
    if is_pg():
        flash("Supabase(PostgreSQL)를 사용 중입니다. 백업은 Supabase 대시보드의 Database > Backups에서 관리합니다.", "info")
        return redirect(back(url_for("admin.jobs")))
    name = f"relo_{datetime.now():%Y%m%d_%H%M%S}.db"
    path = os.path.join(current_app.config["BACKUP_DIR"], name)
    dst = sqlite3.connect(path)
    get_db().backup(dst)
    dst.close()
    audit("BACKUP", "database", name)
    commit()
    flash(f"DB를 백업했습니다: backups/{name}", "success")
    return redirect(back(url_for("admin.jobs")))
