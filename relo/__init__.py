"""RELO Sales Intelligence — BTB·BTG BO 발굴 및 영업 의사결정 지원 통합 플랫폼."""
import logging
import os
from datetime import timedelta
from logging.handlers import TimedRotatingFileHandler

from flask import Flask, abort, flash, redirect, render_template, request, session

from . import constants as C
from .auth import can_edit_bo, check_csrf, csrf_token, has_role
from .db import close_db, cfg, q, qv, today


def create_app(config_object="config.Config", start_scheduler=None):
    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(config_object)
    app.permanent_session_lifetime = timedelta(hours=8)
    if not app.config.get("DATABASE_URL"):
        os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
    os.makedirs(app.config["LOG_DIR"], exist_ok=True)
    os.makedirs(app.config["BACKUP_DIR"], exist_ok=True)

    handler = TimedRotatingFileHandler(os.path.join(app.config["LOG_DIR"], "app.log"), when="midnight",
                                       backupCount=14, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    handler.setLevel(logging.INFO)
    app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)

    app.teardown_appcontext(close_db)
    if not app.config.get("DATABASE_URL") and os.path.exists(app.config["DATABASE"]):
        from .db import migrate
        with app.app_context():
            migrate()

    from .auth import bp as auth_bp
    from .views import admin, bo, dashboard, docs, followup, insight, pipeline
    for b in (auth_bp, dashboard.bp, bo.bp, pipeline.bp, docs.bp, followup.bp, insight.bp, admin.bp):
        app.register_blueprint(b)

    PUBLIC = {"auth.login", "static"}
    VIEWER_POST_OK = {"auth.logout", "dashboard.notification_read", "dashboard.notification_read_all"}

    @app.before_request
    def guard():
        if request.endpoint in PUBLIC or request.endpoint is None:
            if request.method == "POST":
                check_csrf()
            return None
        if not session.get("uid"):
            return redirect("/login?next=" + request.path)
        if request.method == "POST":
            check_csrf()
            # 조회자는 읽기 전용 (서버 측 강제)
            if session.get("role") == "VIEWER" and request.endpoint not in VIEWER_POST_OK:
                abort(403)
        return None

    @app.context_processor
    def inject():
        unread = []
        unread_n = 0
        if session.get("uid"):
            unread = q("SELECT * FROM notification WHERE user_id = ? AND is_read = 0 ORDER BY id DESC LIMIT 8",
                       (session["uid"],))
            unread_n = qv("SELECT COUNT(*) FROM notification WHERE user_id = ? AND is_read = 0", (session["uid"],))
        return {"C": C, "csrf_token": csrf_token, "has_role": has_role, "can_edit_bo": can_edit_bo,
                "unread_notis": unread, "unread_n": unread_n, "today": today(),
                "sim_date": cfg("sim_date"), "me": session, "logo_url": LOGO_URL}

    # 공식 로고 파일(relo/static/logo.svg 또는 logo.png)이 있으면 사용, 없으면 ETNERS 텍스트 로고
    LOGO_URL = next((f"/static/{n}" for n in ("logo.svg", "logo.png")
                     if os.path.exists(os.path.join(app.static_folder, n))), None)

    @app.template_filter("won")
    def won(v):
        try:
            return f"{int(v or 0):,}원"
        except (TypeError, ValueError):
            return "-"

    @app.template_filter("num")
    def num(v):
        try:
            return f"{int(v or 0):,}"
        except (TypeError, ValueError):
            return "-"

    @app.template_filter("eok")
    def eok(v):
        v = int(v or 0)
        if v >= 100_000_000:
            return f"{v / 100_000_000:.1f}억원"
        if v >= 10_000:
            return f"{v / 10_000:,.0f}만원"
        return f"{v:,}원"

    @app.template_filter("pct")
    def pct(v):
        return f"{(v or 0) * 100:.0f}%"

    @app.template_filter("merge_page")
    def merge_page(args, page):
        from urllib.parse import urlencode
        a = dict(args)
        a["page"] = page
        return urlencode(a)

    @app.template_filter("money")
    def money(v):
        """금액 표시: 값이 없으면 0원이 아니라 '확인 필요'."""
        if v is None or v == "":
            return "확인 필요"
        try:
            return f"{int(v):,}원"
        except (TypeError, ValueError):
            return "확인 필요"

    @app.template_filter("d")
    def d(v):
        return (v or "")[:10] or "-"

    @app.errorhandler(403)
    def e403(e):
        return render_template("pages/error.html", code=403, msg="이 작업을 수행할 권한이 없습니다."), 403

    @app.errorhandler(404)
    def e404(e):
        return render_template("pages/error.html", code=404, msg="요청한 페이지나 데이터를 찾을 수 없습니다."), 404

    @app.errorhandler(400)
    def e400(e):
        return render_template("pages/error.html", code=400, msg=getattr(e, "description", "잘못된 요청입니다.")), 400

    @app.errorhandler(500)
    def e500(e):
        app.logger.exception("server error")
        return render_template("pages/error.html", code=500, msg="처리 중 오류가 발생했습니다. 관리자에게 문의하세요."), 500

    if start_scheduler is None:
        start_scheduler = app.config.get("SCHEDULER_ENABLED", True)
    if start_scheduler and (not app.debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true"):
        from .si.jobs import start_scheduler as _start
        _start(app)
    return app
