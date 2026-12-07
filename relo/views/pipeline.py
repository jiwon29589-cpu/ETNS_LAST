"""파이프라인·고객사 영업 관리 (PRD v2 8-1)."""
from flask import Blueprint, abort, render_template, request

from ..constants import BO_TYPES, STAGES
from ..db import q, q1
from ..si import bo as bo_svc

bp = Blueprint("pipeline", __name__)


@bp.route("/pipeline")
def board():
    t = request.args.get("type", "BTB")
    if t not in BO_TYPES:
        t = "BTB"
    rows = [bo_svc.get(r["id"]) for r in q("SELECT id FROM bo WHERE is_deleted = 0 AND bo_type = ? ORDER BY score DESC", (t,))]
    cols = [(code, label, [b for b in rows if b["stage"] == code]) for code, label in STAGES[t]]
    return render_template("pages/pipeline.html", cols=cols, t=t)


@bp.route("/clients/")
def clients():
    kw = request.args.get("q", "").strip()
    sql = ("SELECT c.*, (SELECT COUNT(*) FROM bo b WHERE b.client_id = c.id AND b.is_deleted = 0) AS bo_n, "
           "(SELECT COUNT(*) FROM contract ct WHERE ct.client_id = c.id AND ct.is_deleted = 0) AS ct_n "
           "FROM client c WHERE c.is_deleted = 0")
    args = ()
    if kw:
        sql += " AND c.name LIKE ?"
        args = (f"%{kw}%",)
    return render_template("pages/clients.html", rows=q(sql + " ORDER BY c.name", args), kw=kw)


@bp.route("/clients/<int:cid>")
def client(cid):
    c = q1("SELECT * FROM client WHERE id = ? AND is_deleted = 0", (cid,))
    if not c:
        abort(404)
    bos = [bo_svc.get(r["id"]) for r in q("SELECT id FROM bo WHERE client_id = ? AND is_deleted = 0 ORDER BY id DESC", (cid,))]
    cts = q("SELECT * FROM contract WHERE client_id = ? AND is_deleted = 0 ORDER BY end_date DESC", (cid,))
    acts = q("SELECT a.*, b.bo_code FROM sales_activity a JOIN bo b ON b.id = a.bo_id WHERE b.client_id = ? "
             "ORDER BY a.occurred_at DESC LIMIT 30", (cid,))
    return render_template("pages/client.html", c=c, bos=bos, cts=cts, acts=acts)
