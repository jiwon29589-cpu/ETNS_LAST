"""로그인, 세션, 권한, CSRF."""
import secrets
from datetime import datetime, timedelta
from functools import wraps

from flask import (Blueprint, abort, flash, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash

from .db import audit, commit, q1, update

bp = Blueprint("auth", __name__)

LEAD_ROLES = ("ADMIN", "SALES_LEAD")
SALES_ROLES = ("ADMIN", "SALES_LEAD", "SALES")
OPS_ROLES = ("ADMIN", "SALES_LEAD", "OPS")
EDIT_ROLES = ("ADMIN", "SALES_LEAD", "SALES", "OPS")


def current_user():
    uid = session.get("uid")
    if not uid:
        return None
    return q1("SELECT id, username, name, role, team FROM user WHERE id = ? AND is_active = 1", (uid,))


def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not session.get("uid"):
            return redirect(url_for("auth.login", next=request.path))
        return f(*a, **kw)
    return wrapper


def roles_required(*roles):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **kw):
            if not session.get("uid"):
                return redirect(url_for("auth.login", next=request.path))
            if session.get("role") not in roles:
                abort(403)
            return f(*a, **kw)
        return wrapper
    return deco


def has_role(*roles):
    return session.get("role") in roles


def can_edit_client(client):
    """영업 담당자는 본인 담당 또는 미배정 고객사만 수정할 수 있다."""
    role = session.get("role")
    if role in LEAD_ROLES:
        return True
    if role == "SALES":
        return client.get("owner_id") in (None, session.get("uid"))
    return False


def require_client_write(client_id):
    """고객사 단위 쓰기 권한 (PRD 4장): 팀장·관리자 전체, 영업은 담당·미배정 고객사,
    운영은 본인이 운영 담당인 계약이 있는 고객사만."""
    role = session.get("role")
    if role in LEAD_ROLES:
        return
    client = q1("SELECT id, owner_id FROM client WHERE id = ?", (client_id,)) if client_id else None
    if not client:
        abort(403)
    if role == "SALES" and client["owner_id"] in (None, session.get("uid")):
        return
    if role == "OPS" and q1("SELECT 1 FROM contract WHERE client_id = ? AND ops_owner_id = ? AND is_deleted = 0",
                            (client_id, session.get("uid"))):
        return
    abort(403)


def require_client_edit(client):
    if not client or not can_edit_client(client):
        abort(403)


def csrf_token():
    tok = session.get("_csrf")
    if not tok:
        tok = secrets.token_hex(16)
        session["_csrf"] = tok
    return tok


def check_csrf():
    if request.method != "POST":
        return
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
    if not sent or sent != session.get("_csrf"):
        abort(400, description="보안 토큰이 유효하지 않습니다. 페이지를 새로고침한 뒤 다시 시도하세요.")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = q1("SELECT * FROM user WHERE username = ?", (username,))
        now = datetime.now()
        if user and user["locked_until"]:
            locked = datetime.strptime(user["locked_until"], "%Y-%m-%d %H:%M:%S")
            if locked > now:
                mins = int((locked - now).total_seconds() // 60) + 1
                flash(f"로그인 5회 실패로 계정이 잠겼습니다. {mins}분 후 다시 시도하세요.", "danger")
                return render_template("pages/login.html")
        if user and user["is_active"] and check_password_hash(user["password_hash"], password):
            update("user", user["id"], {"failed_count": 0, "locked_until": None})
            session.clear()
            session.permanent = True
            session["uid"] = user["id"]
            session["username"] = user["username"]
            session["name"] = user["name"]
            session["role"] = user["role"]
            audit("LOGIN", "user", user["id"])
            commit()
            nxt = request.args.get("next")
            if nxt and nxt.startswith("/") and not nxt.startswith("//"):
                return redirect(nxt)
            return redirect(url_for("dashboard.index"))
        if user:
            cnt = (user["failed_count"] or 0) + 1
            data = {"failed_count": cnt}
            if cnt >= 5:
                data["locked_until"] = (now + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
                data["failed_count"] = 0
            update("user", user["id"], data)
            commit()
        flash("아이디 또는 비밀번호가 올바르지 않습니다.", "danger")
    return render_template("pages/login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    if session.get("uid"):
        audit("LOGOUT", "user", session.get("uid"))
        commit()
    session.clear()
    return redirect(url_for("auth.login"))
