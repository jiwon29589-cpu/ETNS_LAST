"""자동 생성 문서(제안서·메일·인수인계서) 편집, 검토·승인 워크플로, PDF/EML 다운로드."""
from email.message import EmailMessage

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from ..auth import EDIT_ROLES, LEAD_ROLES, has_role, require_client_write, roles_required
from ..constants import APPROVAL
from ..db import audit, commit, insert, jdump, jload, now_str, q, q1, update
from ..services import pdf as pdf_svc
from ..services import quote as quote_svc
from ..services import workflow
from ._util import back, file_response, find_pii, get_or_404

bp = Blueprint("documents", __name__)

KIND_TABLE = {"document": "document", "quote": "quote", "report": "report"}


def _doc(doc_id):
    d = get_or_404("document", doc_id, "AND is_deleted = 0")
    d["sections"] = jload(d["content_json"], [])
    d["status_label"] = APPROVAL.get(d["approval_status"])
    return d


@bp.route("/documents")
def index():
    typ = request.args.get("type", "")
    st = request.args.get("status", "")
    sql = ("SELECT d.*, c.name AS client_name, u.name AS creator FROM document d JOIN client c ON c.id = d.client_id "
           "LEFT JOIN user u ON u.id = d.created_by WHERE d.is_deleted = 0")
    args = []
    if typ:
        sql += " AND d.doc_type = ?"
        args.append(typ)
    if st:
        sql += " AND d.approval_status = ?"
        args.append(st)
    rows = q(sql + " ORDER BY d.updated_at DESC LIMIT 300", tuple(args))
    return render_template("pages/documents.html", rows=rows, typ=typ, st=st)


@bp.route("/documents/<int:doc_id>")
def view(doc_id):
    d = _doc(doc_id)
    c = q1("SELECT * FROM client WHERE id = ?", (d["client_id"],))
    qt = quote_svc.quote_with_items(d["quote_id"]) if d["quote_id"] else None
    um = {u["id"]: u["name"] for u in q("SELECT id, name FROM user")}
    versions = q("SELECT id, version, approval_status, updated_at FROM document WHERE client_id = ? AND doc_type = ? "
                 "AND IFNULL(sub_type,'') = ? AND is_deleted = 0 ORDER BY version DESC",
                 (d["client_id"], d["doc_type"], d["sub_type"] or ""))
    handover = q1("SELECT * FROM handover WHERE document_id = ?", (doc_id,)) if d["doc_type"] == "HANDOVER" else None
    return render_template("pages/document.html", d=d, c=c, qt=qt, um=um, versions=versions, handover=handover)


@bp.route("/documents/<int:doc_id>/save", methods=["POST"])
@roles_required(*EDIT_ROLES)
def save(doc_id):
    d = _doc(doc_id)
    require_client_write(d["client_id"])
    if d["approval_status"] == "APPROVED":
        flash("승인된 문서는 수정할 수 없습니다. '새 버전으로 복사' 후 수정하세요.", "warning")
        return redirect(url_for("documents.view", doc_id=doc_id))
    if d["approval_status"] == "REVIEW_REQUESTED":
        flash("검토 요청 중인 문서는 수정할 수 없습니다. 팀장의 승인·반려 후 수정하세요.", "warning")
        return redirect(url_for("documents.view", doc_id=doc_id))
    titles = request.form.getlist("sec_title")
    bodies = request.form.getlist("sec_body")
    sections = [{"title": t.strip(), "body": b} for t, b in zip(titles, bodies) if t.strip() or b.strip()]
    pii = find_pii(*bodies) if d["doc_type"] != "EMAIL" else None
    if pii:
        flash(f"문서에 개인정보({pii})로 의심되는 값이 있습니다. 제거 후 저장하세요.", "danger")
        return redirect(url_for("documents.view", doc_id=doc_id))
    data = {"content_json": jdump(sections), "title": request.form.get("title") or d["title"], "updated_at": now_str()}
    if d["approval_status"] == "REJECTED":
        data["approval_status"] = "DRAFT"
    update("document", doc_id, data)
    audit("UPDATE", "document", doc_id)
    commit()
    flash("문서를 저장했습니다.", "success")
    return redirect(url_for("documents.view", doc_id=doc_id))


@bp.route("/documents/<int:doc_id>/copy", methods=["POST"])
@roles_required(*EDIT_ROLES)
def copy(doc_id):
    d = _doc(doc_id)
    require_client_write(d["client_id"])
    from ..services.docgen import create_document
    new_id = create_document(d["doc_type"], d["sub_type"], d["client_id"], d["sections"], d["title"], session["uid"],
                             deal_id=d["deal_id"], contract_id=d["contract_id"], quote_id=d["quote_id"],
                             opportunity_id=d["opportunity_id"])
    audit("COPY", "document", new_id, {"from": doc_id})
    commit()
    flash("새 버전으로 복사했습니다.", "success")
    return redirect(url_for("documents.view", doc_id=new_id))


@bp.route("/documents/<int:doc_id>/delete", methods=["POST"])
@roles_required(*EDIT_ROLES)
def delete(doc_id):
    d = _doc(doc_id)
    require_client_write(d["client_id"])
    if d["approval_status"] == "APPROVED" and not has_role(*LEAD_ROLES):
        abort(403)
    update("document", doc_id, {"is_deleted": 1, "updated_at": now_str()})
    audit("SOFT_DELETE", "document", doc_id)
    commit()
    flash("문서를 삭제했습니다.", "info")
    return redirect(url_for("clients.detail", cid=d["client_id"]) + "#tab-docs")


@bp.route("/documents/<int:doc_id>/submit", methods=["POST"])
@roles_required(*EDIT_ROLES)
def submit(doc_id):
    d = _doc(doc_id)
    require_client_write(d["client_id"])
    if d["doc_type"] in ("BID_PROPOSAL", "BID_REPORT"):
        flash("BTG 초안은 시스템에서 제출하지 않습니다. 조달 시스템에서 담당자가 직접 제출하세요.", "warning")
        return redirect(url_for("documents.view", doc_id=doc_id))
    if d["approval_status"] != "APPROVED":
        flash("승인된 문서만 제출 완료 처리할 수 있습니다.", "warning")
        return redirect(url_for("documents.view", doc_id=doc_id))
    update("document", doc_id, {"submitted_at": now_str()})
    if d["deal_id"] and d["doc_type"] in ("PROPOSAL", "UPSELL_PROPOSAL"):
        insert("activity", {"deal_id": d["deal_id"], "client_id": d["client_id"], "type": "PROPOSAL_SUBMIT",
                            "occurred_at": now_str(), "summary": f"제안서 제출: {d['title']} (v{d['version']})",
                            "created_by": session["uid"], "created_at": now_str()})
        deal = q1("SELECT owner_id FROM deal WHERE id = ?", (d["deal_id"],))
        workflow.create_task("PROPOSAL_SUBMIT", deal["owner_id"] or session["uid"], client_id=d["client_id"],
                             deal_id=d["deal_id"])
    elif d["deal_id"] and d["doc_type"] == "EMAIL":
        sections = {s["title"]: s["body"] for s in d["sections"]}
        insert("activity", {"deal_id": d["deal_id"], "client_id": d["client_id"], "type": "EMAIL",
                            "occurred_at": now_str(), "summary": f"메일 발송: {sections.get('제목', d['title'])}",
                            "created_by": session["uid"], "created_at": now_str()})
    audit("SUBMIT", "document", doc_id)
    commit()
    flash("제출 완료로 처리하고 영업 활동 이력에 기록했습니다.", "success")
    return redirect(url_for("documents.view", doc_id=doc_id))


@bp.route("/documents/<int:doc_id>/pdf")
def pdf(doc_id):
    d = _doc(doc_id)
    qt = quote_svc.quote_with_items(d["quote_id"]) if d["quote_id"] else None
    approved = d["approval_status"] == "APPROVED"
    data = pdf_svc.document_pdf(d, qt, watermark=not approved)
    audit("DOWNLOAD", "document", doc_id, {"final": approved})
    commit()
    suffix = "" if approved else "_DRAFT"
    return file_response(data, f"{d['title']}_v{d['version']}{suffix}.pdf", "application/pdf")


@bp.route("/documents/<int:doc_id>/eml")
def eml(doc_id):
    d = _doc(doc_id)
    if d["doc_type"] != "EMAIL":
        abort(404)
    if d["approval_status"] != "APPROVED":
        flash("승인된 메일만 .eml로 내려받을 수 있습니다. 검토를 요청하세요.", "warning")
        return redirect(url_for("documents.view", doc_id=doc_id))
    sec = {s["title"]: s["body"] for s in d["sections"]}
    msg = EmailMessage()
    msg["Subject"] = sec.get("제목", d["title"])
    msg["To"] = ""
    msg.set_content(sec.get("본문", ""))
    audit("DOWNLOAD", "document", doc_id, {"eml": True})
    commit()
    return file_response(msg.as_bytes(), f"{d['title']}.eml", "message/rfc822")


# ------------------------------------------------------------------ 승인 워크플로 (문서·견적·리포트 공통)
def _target(kind, oid):
    table = KIND_TABLE.get(kind)
    if not table:
        abort(404)
    return table, get_or_404(table, oid)


def _link(kind, row):
    if kind == "document":
        return f"/documents/{row['id']}"
    if kind == "quote":
        return f"/deals/{row['deal_id']}/quotes/{row['id']}"
    return f"/reports/{row['id']}"


def _label(kind, row):
    if kind == "quote":
        return f"견적 v{row['version']}"
    return row.get("title") or kind


@bp.route("/review/<kind>/<int:oid>/request", methods=["POST"])
@roles_required(*EDIT_ROLES)
def request_review(kind, oid):
    table, row = _target(kind, oid)
    require_client_write(row.get("client_id"))
    if row["approval_status"] == "APPROVED":
        flash("이미 승인된 항목입니다.", "info")
        return redirect(back(_link(kind, row)))
    data = {"approval_status": "REVIEW_REQUESTED"}
    if "requested_by" in row:
        data["requested_by"] = session["uid"]
    update(table, oid, data)
    workflow.notify_role(["SALES_LEAD"], "APPROVAL", f"[검토 요청] {_label(kind, row)} — {session.get('name')}",
                         _link(kind, row), f"REQ:{kind}:{oid}:{now_str()}")
    audit("REQUEST_REVIEW", table, oid)
    commit()
    flash("팀장에게 검토를 요청했습니다.", "success")
    return redirect(back(_link(kind, row)))


@bp.route("/review/<kind>/<int:oid>/decide", methods=["POST"])
@roles_required(*LEAD_ROLES)
def decide(kind, oid):
    table, row = _target(kind, oid)
    action = request.form.get("action")
    comment = request.form.get("comment", "").strip()
    if action not in ("approve", "reject"):
        abort(400)
    if row.get("approval_status") != "REVIEW_REQUESTED":
        flash("검토 요청된 건만 승인·반려할 수 있습니다.", "warning")
        return redirect(back(_link(kind, row)))
    if action == "reject" and not comment:
        flash("반려 사유를 입력하세요.", "warning")
        return redirect(back(_link(kind, row)))
    status = "APPROVED" if action == "approve" else "REJECTED"
    update(table, oid, {"approval_status": status, "reviewer_id": session["uid"], "reviewed_at": now_str(),
                        "review_comment": comment})
    owner = row.get("requested_by") or row.get("created_by")
    workflow.notify(owner, "APPROVAL", f"[{'승인' if status == 'APPROVED' else '반려'}] {_label(kind, row)}"
                    + (f" — {comment}" if comment else ""), _link(kind, row))
    audit(status, table, oid, {"comment": comment})
    commit()
    flash("승인했습니다." if status == "APPROVED" else "반려했습니다.", "success")
    return redirect(back(_link(kind, row)))
