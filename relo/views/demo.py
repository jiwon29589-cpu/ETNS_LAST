"""시연 시나리오 A/B 안내·자동 진행·초기화."""
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from ..auth import LEAD_ROLES, roles_required
from ..db import audit, commit
from ..services import demo as demo_svc
from ..services.jobs import SyncFailed

bp = Blueprint("demo", __name__, url_prefix="/demo")


@bp.route("/")
def index():
    a = demo_svc.steps_a()
    b = demo_svc.steps_b()
    return render_template("pages/demo.html", a=a[0] if a else [], ad=a[1] if a else {},
                           b=b[0] if b else [], bb=b[1] if b else None)


@bp.route("/<which>/advance", methods=["POST"])
@roles_required(*LEAD_ROLES)
def advance(which):
    if which not in ("a", "b"):
        abort(404)
    if not (demo_svc.steps_a() if which == "a" else demo_svc.steps_b()):
        flash("시나리오 데이터가 없습니다. '데모 초기화'를 먼저 실행하세요.", "warning")
        return redirect(url_for("demo.index"))
    try:
        msg = (demo_svc.advance_a if which == "a" else demo_svc.advance_b)(session["uid"])
    except SyncFailed as e:
        flash(str(e), "danger")
        return redirect(url_for("demo.index"))
    audit("DEMO_ADVANCE", "demo", which.upper(), msg)
    commit()
    flash(msg, "success")
    return redirect(url_for("demo.index") + f"#scn-{which}")


@bp.route("/reset", methods=["POST"])
@roles_required(*LEAD_ROLES)
def reset():
    which = request.form.get("which", "AB")
    demo_svc.reset(tuple(which))
    audit("DEMO_RESET", "demo", which)
    commit()
    flash(f"시나리오 {'·'.join(which)} 데이터를 처음 상태로 되돌렸습니다. 다른 가상 데이터는 그대로입니다.", "success")
    return redirect(url_for("demo.index"))
