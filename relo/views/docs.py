"""문서 센터 (PRD v2 6·7·8-5): 내부·외부 문서 목록, 편집, 버전, 모의 결재, 발송 준비 검증, PDF."""
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from ..auth import APPROVER_ROLES, LEAD_ROLES, SALES_ROLES, can_edit_bo, has_role
from ..constants import DOC_STATUS, DOC_TYPES
from ..db import audit, commit, jload, now_str, q, q1, update
from ..si import docs as doc_svc
from ..si.common import create_task
from ._util import file_response

bp = Blueprint("docs", __name__)


def _load(doc_id):
    d = doc_svc.get(doc_id)
    if not d:
        abort(404)
    return d


def is_author(d):
    """작성자 그룹: 문서 작성자 본인 또는 영업기회 쓰기 권한자."""
    if not has_role(*SALES_ROLES):
        return False
    return d["author_id"] == session["uid"] or can_edit_bo({"owner_id": d["bo_owner_id"]})


def allowed_actions(d):
    out = []
    for act, (states, _nxt, who, label) in doc_svc.TRANSITIONS.items():
        if d["status"] not in states:
            continue
        if act in ("prepare_send", "record_sent") and d["audience"] != "EXTERNAL":
            continue
        ok = {"author": is_author(d),
              "reviewer": has_role(*LEAD_ROLES) and (d["author_id"] != session["uid"] or has_role("ADMIN")),
              "approver": has_role(*APPROVER_ROLES),
              "reviewer_or_approver": has_role(*LEAD_ROLES, *APPROVER_ROLES)}[who]
        if act == "request_revision" and d["status"] == "PENDING_APPROVAL":
            ok = has_role(*APPROVER_ROLES)
        if ok:
            out.append((act, label))
    return out


@bp.route("/docs/")
def index():
    f = {k: request.args.get(k, "") for k in ("audience", "doc_type", "status", "q", "flag", "mine")}
    sql = ("SELECT d.*, b.bo_code, b.title AS bo_title, b.bo_type, c.name AS client_name, u.name AS author_name "
           "FROM sales_doc d JOIN bo b ON b.id = d.bo_id LEFT JOIN client c ON c.id = b.client_id "
           "LEFT JOIN user u ON u.id = d.author_id WHERE d.is_deleted = 0")
    args = []
    for k in ("audience", "doc_type", "status"):
        if f[k]:
            sql += f" AND d.{k} = ?"
            args.append(f[k])
    if f["q"]:
        sql += " AND (c.name LIKE ? OR d.title LIKE ? OR d.doc_no LIKE ? OR b.bo_code LIKE ?)"
        args += [f"%{f['q']}%"] * 4
    if f["flag"] == "outdated":
        sql += " AND d.needs_update = 1 AND d.status != 'SENT'"
    if f["mine"]:
        sql += " AND d.author_id = ?"
        args.append(session["uid"])
    rows = q(sql + " ORDER BY d.updated_at DESC LIMIT 300", tuple(args))
    if request.args.get("export"):
        from ..constants import DOC_STATUS, DOC_TYPES
        from ._util import csv_response
        return csv_response("문서함.csv", ["문서번호", "구분", "문서 유형", "제목", "고객사·기관", "영업기회", "상태", "작성자",
                                         "최신화 필요", "수정일"],
                            [[d["doc_no"], "외부" if d["audience"] == "EXTERNAL" else "내부", DOC_TYPES.get(d["doc_type"], ""),
                              d["title"], d["client_name"] or "", d["bo_code"], DOC_STATUS.get(d["status"], d["status"]),
                              d["author_name"] or "", "Y" if d["needs_update"] else "", d["updated_at"]] for d in rows])
    return render_template("pages/docs_list.html", rows=rows, f=f)


@bp.route("/approvals")
def approvals():
    """검토·승인 관리: 역할별 처리 대기 문서."""
    base = ("SELECT d.*, b.bo_code, b.bo_type, c.name AS client_name, u.name AS author_name FROM sales_doc d "
            "JOIN bo b ON b.id = d.bo_id LEFT JOIN client c ON c.id = b.client_id LEFT JOIN user u ON u.id = d.author_id "
            "WHERE d.is_deleted = 0 AND ")
    boxes = []
    if has_role(*LEAD_ROLES):
        boxes.append(("검토 대기 (검토자)", q(base + "d.status IN ('REVIEW_REQUESTED','IN_REVIEW') ORDER BY d.requested_at")))
    if has_role(*APPROVER_ROLES):
        boxes.append(("승인 대기 (승인권자 · 모의 결재)", q(base + "d.status = 'PENDING_APPROVAL' ORDER BY d.submitted_at")))
    boxes.append(("내 문서 — 수정 요청", q(base + "d.status = 'REVISION_REQUESTED' AND d.author_id = ? ORDER BY d.updated_at DESC",
                                      (session["uid"],))))
    boxes.append(("내 문서 — 상신 필요", q(base + "d.status = 'SUBMIT_NEEDED' AND d.author_id = ?", (session["uid"],))))
    boxes.append(("내 문서 — 승인 완료·발송 준비", q(base + "d.status IN ('APPROVED','READY_TO_SEND') AND d.author_id = ? "
                                              "ORDER BY d.approved_at DESC", (session["uid"],))))
    recent = q("SELECT e.*, d.doc_no, d.doc_type, u.name AS user_name FROM approval_event e JOIN sales_doc d ON d.id = e.doc_id "
               "LEFT JOIN user u ON u.id = e.user_id ORDER BY e.id DESC LIMIT 30")
    return render_template("pages/approvals.html", boxes=boxes, recent=recent)


@bp.route("/docs/<int:doc_id>")
def detail(doc_id):
    d = _load(doc_id)
    ver = request.args.get("v", type=int)
    vrow = q1("SELECT * FROM sales_doc_version WHERE doc_id = ? AND version = ?", (doc_id, ver)) if ver else None
    sections = jload(vrow["content_json"], []) if vrow else d["sections"]
    editable = d["status"] in doc_svc.DOC_EDITABLE_STATES | {"APPROVED", "READY_TO_SEND"} and is_author(d) and not vrow
    checks = doc_svc.send_checks(d) if d["audience"] == "EXTERNAL" else []
    return render_template("pages/doc_detail.html", d=d, sections=sections, vrow=vrow, editable=editable,
                           actions=allowed_actions(d), checks=checks, history=doc_svc.history(doc_id),
                           versions=doc_svc.versions(doc_id),
                           conf_hits=doc_svc.confidential_hits(sections) if d["audience"] == "EXTERNAL" else [])


@bp.route("/docs/<int:doc_id>/save", methods=["POST"])
def save(doc_id):
    d = _load(doc_id)
    if not is_author(d):
        abort(403)
    fm = request.form
    titles, bodies = fm.getlist("sec_title"), fm.getlist("sec_body")
    secs = [{"title": t.strip(), "body": bodies[i] if i < len(bodies) else ""} for i, t in enumerate(titles) if t.strip()]
    if fm.get("new_sec_title"):
        secs.append({"title": fm["new_sec_title"].strip(), "body": fm.get("new_sec_body", "")})
    try:
        ver, new = doc_svc.save_content(d, (fm.get("title") or d["title"]).strip(), secs, session["uid"])
    except ValueError as e:
        flash(str(e), "danger")
        return redirect(url_for("docs.detail", doc_id=doc_id))
    commit()
    if new:
        flash(f"승인된 버전 이후 수정이므로 새 버전 v{ver}을 만들었습니다. 승인본은 보존되며 재검토·재승인이 필요합니다.", "warning")
    else:
        flash("문서를 저장했습니다.", "success")
    if d["audience"] == "EXTERNAL":
        hits = doc_svc.confidential_hits(secs)
        if hits:
            flash("외부 문서에 내부 기밀 표현이 있습니다: " + ", ".join(hits) + " — 발송 전 삭제하세요.", "danger")
    return redirect(url_for("docs.detail", doc_id=doc_id))


@bp.route("/docs/<int:doc_id>/refresh", methods=["POST"])
def refresh(doc_id):
    d = _load(doc_id)
    if not is_author(d):
        abort(403)
    if d["status"] in ("REVIEW_REQUESTED", "IN_REVIEW", "SUBMIT_NEEDED", "PENDING_APPROVAL", "SENT"):
        flash(f"'{d['status_label']}' 상태에서는 최신화할 수 없습니다. 수정 요청을 받은 뒤 진행하세요.", "warning")
        return redirect(url_for("docs.detail", doc_id=doc_id))
    nv = doc_svc.refresh(d, session["uid"], session.get("name", ""))
    commit()
    flash(f"최신 영업기회 분석으로 다시 채웠습니다 (v{nv}). 직접 수정한 내용이 있었다면 다시 확인하세요.", "success")
    return redirect(url_for("docs.detail", doc_id=doc_id))


@bp.route("/docs/<int:doc_id>/action", methods=["POST"])
def action(doc_id):
    d = _load(doc_id)
    act = request.form.get("action")
    if act not in dict(allowed_actions(d)):
        abort(403)
    comment = (request.form.get("comment") or "").strip() or None
    try:
        nxt = doc_svc.transition(d, act, session["uid"], comment, request.form.get("sent_at") or None)
    except ValueError as e:
        flash(str(e), "danger")
        return redirect(url_for("docs.detail", doc_id=doc_id))
    if act == "request_revision":
        create_task(f"수정 요청 반영: {d['doc_no']} {d['type_label']}", d["author_id"], d["bo_id"], f"REV_{doc_id}",
                    days=2, doc_id=doc_id)
    if act == "pass_review" and nxt == "SUBMIT_NEEDED":
        create_task(f"상신 필요: {d['doc_no']} {d['type_label']}", d["author_id"], d["bo_id"], f"SUB_{doc_id}", days=1,
                    doc_id=doc_id)
    if nxt in ("APPROVED", "SENT", "PENDING_APPROVAL"):
        from ..db import ex
        ex("UPDATE task SET status = 'DONE', done_at = ? WHERE doc_id = ? AND status = 'OPEN'", (now_str(), doc_id))
    from ..si import nba, bo as bo_svc
    nba.refresh_next_action(bo_svc.get(d["bo_id"]))
    commit()
    flash(f"{doc_svc.TRANSITIONS[act][3]} 처리했습니다 → {DOC_STATUS[nxt]}" + (" (모의 결재)" if act in ("submit", "approve") else ""),
          "success")
    return redirect(url_for("docs.detail", doc_id=doc_id))


@bp.route("/docs/<int:doc_id>/pdf")
def pdf(doc_id):
    d = _load(doc_id)
    ver = request.args.get("v", type=int)
    vrow = q1("SELECT * FROM sales_doc_version WHERE doc_id = ? AND version = ?", (doc_id, ver)) if ver else None
    data = doc_svc.pdf_bytes(d, vrow)
    audit("EXPORT_PDF", "sales_doc", doc_id, {"version": ver or d["version"]})
    commit()
    return file_response(data, f"{d['doc_no']}_v{ver or d['version']}_{d['type_label']}.pdf", "application/pdf")


@bp.route("/docs/<int:doc_id>/docx")
def docx(doc_id):
    d = _load(doc_id)
    ver = request.args.get("v", type=int)
    vrow = q1("SELECT * FROM sales_doc_version WHERE doc_id = ? AND version = ?", (doc_id, ver)) if ver else None
    data = doc_svc.docx_bytes(d, vrow)
    audit("EXPORT_DOCX", "sales_doc", doc_id, {"version": ver or d["version"]})
    commit()
    return file_response(data, f"{d['doc_no']}_v{ver or d['version']}_{d['type_label']}.docx",
                         "application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@bp.route("/docs/<int:doc_id>/compare")
def compare(doc_id):
    d = _load(doc_id)
    va = request.args.get("a", type=int) or max(d["version"] - 1, 1)
    vb = request.args.get("b", type=int) or d["version"]
    res = doc_svc.compare_versions(doc_id, va, vb)
    if not res:
        flash("비교할 버전을 찾을 수 없습니다.", "warning")
        return redirect(url_for("docs.detail", doc_id=doc_id))
    return render_template("pages/doc_compare.html", d=d, res=res, versions=doc_svc.versions(doc_id), va=va, vb=vb)


@bp.route("/docs/<int:doc_id>/text")
def text(doc_id):
    d = _load(doc_id)
    return render_template("pages/doc_text.html", d=d, text=doc_svc.as_text(d))


@bp.route("/docs/<int:doc_id>/delete", methods=["POST"])
def delete(doc_id):
    d = _load(doc_id)
    if not (is_author(d) or has_role(*LEAD_ROLES)) or d["status"] in ("APPROVED", "READY_TO_SEND", "SENT"):
        flash("승인·발송된 문서는 삭제할 수 없습니다.", "warning")
        return redirect(url_for("docs.detail", doc_id=doc_id))
    update("sales_doc", doc_id, {"is_deleted": 1, "updated_at": now_str()})
    audit("DELETE", "sales_doc", doc_id)
    commit()
    flash("문서를 휴지통으로 옮겼습니다.", "success")
    return redirect(url_for("bo.detail", bo_id=d["bo_id"], tab="docs_ex" if d["audience"] == "EXTERNAL" else "docs_in"))
