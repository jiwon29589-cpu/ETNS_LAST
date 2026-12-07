"""JSON API (칸반 단계 변경, 견적 실시간 계산, 대시보드 지표, ESRM 페이로드)."""
from flask import Blueprint, jsonify, request, session

from ..auth import SALES_ROLES, can_edit_client
from ..constants import DEAL_STAGES
from ..db import commit, q1
from ..services import jobs, workflow
from ..services import quote as quote_svc
from ._util import to_int

bp = Blueprint("api", __name__, url_prefix="/api")


def ok(data=None):
    return jsonify({"ok": True, "data": data or {}})


def err(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code


@bp.route("/deals/<int:did>/stage", methods=["POST"])
def deal_stage(did):
    if session.get("role") not in SALES_ROLES:
        return err("권한이 없습니다.", 403)
    body = request.get_json(silent=True) or {}
    stage = body.get("stage")
    if stage not in dict(DEAL_STAGES):
        return err("올바르지 않은 단계입니다.")
    deal = q1("SELECT * FROM deal WHERE id = ? AND is_deleted = 0", (did,))
    if not deal:
        return err("딜을 찾을 수 없습니다.", 404)
    client = q1("SELECT * FROM client WHERE id = ?", (deal["client_id"],))
    if not can_edit_client(client):
        return err("담당 고객사가 아닙니다.", 403)
    if stage == "LOST" and not body.get("lost_reason"):
        return err("실주 사유가 필요합니다.")
    ctid = workflow.change_stage(did, stage, session["uid"], body.get("lost_reason"))
    commit()
    return ok({"stage": stage, "redirect": f"/contracts/{ctid}" if ctid else None})


@bp.route("/quotes/calc", methods=["POST"])
def quote_calc():
    body = request.get_json(silent=True) or {}
    calc = quote_svc.calculate(body.get("lines", []), to_int(body.get("headcount")), to_int(body.get("months"), 12),
                               body.get("package") or None)
    return ok(calc)


@bp.route("/dashboard/metrics")
def dashboard_metrics():
    from .dashboard import charts, metrics
    return ok({"metrics": metrics(), "charts": charts()})


@bp.route("/esrm/contracts/<int:ctid>")
def esrm_contract(ctid):
    if not q1("SELECT id FROM contract WHERE id = ? AND is_deleted = 0", (ctid,)):
        return err("계약을 찾을 수 없습니다.", 404)
    return ok(jobs.esrm_payload(ctid))
