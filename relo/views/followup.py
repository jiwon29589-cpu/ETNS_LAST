"""재계약·추가 영업 (PRD v2 5장): 계약 종료 예정, 후속 영업기회 추천, 타 사업부 연계."""
from flask import Blueprint, flash, redirect, render_template, session, url_for

from ..auth import LEAD_ROLES, roles_required
from ..db import commit, q
from ..si import followup as fu
from ..si.jobs import run_job

bp = Blueprint("followup", __name__, url_prefix="/followup")


@bp.route("/")
def index():
    cross = q("SELECT x.*, b.bo_code, b.title, c.name AS client_name FROM cross_sell x JOIN bo b ON b.id = x.bo_id "
              "LEFT JOIN client c ON c.id = b.client_id WHERE b.is_deleted = 0 ORDER BY x.id DESC")
    return render_template("pages/followup.html", rows=fu.contract_rows(), cross=cross)


@bp.route("/scan", methods=["POST"])
@roles_required(*LEAD_ROLES)
def scan():
    flash("계약 종료 점검 실행 — " + run_job("FOLLOWUP_SCAN", session["uid"]), "success")
    commit()
    return redirect(url_for("followup.index"))
