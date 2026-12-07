"""BTG 공공기관: 공고 검토(BO Radar BTG 탭), 과업 큐레이션, 제안 지원, 수행·검수, 후속 BO."""
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for

from ..adapters import bid_source
from ..auth import EDIT_ROLES, LEAD_ROLES, SALES_ROLES, roles_required
from ..constants import BTG_TASK_ITEMS, QUAL_STATUS
from ..db import audit, commit, now_str, q, q1, today, update
from ..services import btg as btg_svc
from ._util import find_pii, get_or_404, to_int, user_map, users

bp = Blueprint("btg", __name__, url_prefix="/btg")


def _bid(bid_id):
    b = btg_svc.bid(bid_id)
    if not b or b["is_deleted"]:
        abort(404)
    return b


@bp.route("/collect", methods=["POST"])
@roles_required(*SALES_ROLES)
def collect():
    adapter = bid_source.get_adapter(current_app.config.get("BO_SOURCE_ADAPTER", "mock"))
    n = 0
    for raw in adapter.fetch(today()):
        if btg_svc.ingest_notice(raw):
            n += 1
    from ..services.jobs import log
    log("BID_COLLECT", "OK", n, f"가상 공고 {n}건 수집", user_id=session["uid"])
    audit("COLLECT", "bid_notice", None, f"{n}건")
    commit()
    flash(f"가상 공고 {n}건을 검토 목록에 추가했습니다. 공고 원문 확인 후 참여 여부를 검토하세요.", "success")
    return redirect(url_for("bo.index", seg="BTG"))


@bp.route("/<int:bid_id>")
def detail(bid_id):
    b = _bid(bid_id)
    agency = q1("SELECT * FROM client WHERE id = ?", (b["client_id"],))
    doc = None
    if b["proposal"].get("document_id"):
        doc = q1("SELECT * FROM document WHERE id = ? AND is_deleted = 0", (b["proposal"]["document_id"],))
    parent = btg_svc.bid(b["parent_id"]) if b["parent_id"] else None
    ct = q1("SELECT * FROM contract WHERE id = ?", (b["contract_id"],)) if b["contract_id"] else None
    return render_template("pages/btg_detail.html", b=b, agency=agency, warns=btg_svc.warnings(b),
                           qs=btg_svc.qual_summary(b["quals"]), items=BTG_TASK_ITEMS, doc=doc, parent=parent, ct=ct,
                           um=user_map(), users=users(["SALES", "SALES_LEAD"]))


@bp.route("/<int:bid_id>/verify", methods=["POST"])
@roles_required(*SALES_ROLES)
def verify(bid_id):
    b = _bid(bid_id)
    update("bid_notice", bid_id, {"verified_at": str(today()), "updated_at": now_str()})
    audit("VERIFY", "bid_notice", bid_id)
    commit()
    flash(f"공고 원문 확인일을 {today()}로 기록했습니다.", "success")
    return redirect(url_for("btg.detail", bid_id=b["id"]))


@bp.route("/<int:bid_id>/review", methods=["POST"])
@roles_required(*SALES_ROLES)
def review(bid_id):
    b = _bid(bid_id)
    if b["status"] in ("WON", "LOST"):
        flash("결과가 기록된 공고는 수정할 수 없습니다.", "warning")
        return redirect(url_for("btg.detail", bid_id=bid_id))
    fm = request.form
    if find_pii(*fm.values()):
        flash("개인정보로 의심되는 값이 있습니다. 과업·자격 정보만 입력하세요.", "danger")
        return redirect(url_for("btg.detail", bid_id=bid_id))
    quals = []
    for i, x in enumerate(b["quals"]):
        st = fm.get(f"qual_{i}", x["status"])
        quals.append({"name": x["name"], "status": st if st in QUAL_STATUS else "UNKNOWN",
                      "note": fm.get(f"qnote_{i}", x.get("note", "")).strip()})
    tasks = []
    for i, t in enumerate(b["tasks"]):
        item = fm.get(f"item_{i}", t.get("item") or "")
        tasks.append({"req": t["req"], "item": item if item in BTG_TASK_ITEMS else None,
                      "method": fm.get(f"method_{i}", t.get("method", "")).strip()})
    if fm.get("new_req", "").strip():
        r = fm["new_req"].strip()
        tasks.append({"req": r, "item": btg_svc.auto_map(r), "method": ""})
    if fm.get("owner_id") is not None and session.get("role") in LEAD_ROLES:
        update("bid_notice", bid_id, {"owner_id": to_int(fm.get("owner_id")) or None})
    score = btg_svc.save_review(bid_id, quals, tasks)
    audit("UPDATE", "bid_notice", bid_id, {"quals": quals, "tasks": tasks})
    commit()
    flash(f"참여 검토 내용을 저장하고 적합도를 다시 계산했습니다 ({score}점).", "success")
    return redirect(url_for("btg.detail", bid_id=bid_id))


@bp.route("/<int:bid_id>/decide", methods=["POST"])
@roles_required(*SALES_ROLES)
def decide(bid_id):
    b = _bid(bid_id)
    decision = request.form.get("decision")
    note = request.form.get("note", "").strip()
    qs = btg_svc.qual_summary(b["quals"])
    if decision not in ("GO", "NO_GO", "REVIEWING"):
        abort(400)
    if b["status"] in ("WON", "LOST", "SUBMITTED"):
        flash("이미 제출·결과가 기록된 공고입니다.", "warning")
        return redirect(url_for("btg.detail", bid_id=bid_id))
    if decision == "GO":
        if qs["UNMET"]:
            flash("필수 자격 미충족 항목이 있어 참여 확정할 수 없습니다. 자격을 다시 확인하거나 검토 보류하세요.", "danger")
            return redirect(url_for("btg.detail", bid_id=bid_id))
        if qs["UNKNOWN"] and request.form.get("ack_unknown") != "1":
            flash("자격 미확인 항목이 있습니다. 확인 요청 여부를 체크한 뒤 참여 확정하세요.", "warning")
            return redirect(url_for("btg.detail", bid_id=bid_id))
    if decision == "NO_GO" and not note:
        flash("검토 보류 사유를 입력하세요.", "warning")
        return redirect(url_for("btg.detail", bid_id=bid_id))
    btg_svc.decide(bid_id, decision, note, session["uid"])
    commit()
    flash({"GO": "참여 확정했습니다. 제출 서류 준비 업무가 생성되었습니다.", "NO_GO": "검토 보류로 처리했습니다.",
           "REVIEWING": "참여 검토 상태로 되돌렸습니다."}[decision], "success")
    return redirect(url_for("btg.detail", bid_id=bid_id))


@bp.route("/<int:bid_id>/proposal", methods=["POST"])
@roles_required(*SALES_ROLES)
def proposal(bid_id):
    b = _bid(bid_id)
    unmapped = [t for t in b["tasks"] if not t.get("item")]
    did = btg_svc.generate_proposal(bid_id, session["uid"])
    commit()
    flash("제안 지원 초안(요구사항 대응표·목차·일정·예산 검토·체크리스트)을 만들었습니다."
          + (f" 미매핑 과업 {len(unmapped)}건이 '확인 필요'로 표시됩니다." if unmapped else ""),
          "warning" if unmapped else "success")
    return redirect(url_for("documents.view", doc_id=did))


@bp.route("/<int:bid_id>/submitted", methods=["POST"])
@roles_required(*SALES_ROLES)
def submitted(bid_id):
    b = _bid(bid_id)
    if b["status"] != "GO":
        flash("참여 확정된 공고만 제출 기록을 남길 수 있습니다.", "warning")
        return redirect(url_for("btg.detail", bid_id=bid_id))
    update("bid_notice", bid_id, {"status": "SUBMITTED", "updated_at": now_str()})
    audit("BID_SUBMITTED", "bid_notice", bid_id)
    commit()
    flash("제출 완료로 기록했습니다. (실제 제출은 담당자가 조달 시스템에서 직접 진행)", "success")
    return redirect(url_for("btg.detail", bid_id=bid_id))


@bp.route("/<int:bid_id>/result", methods=["POST"])
@roles_required(*SALES_ROLES)
def result(bid_id):
    b = _bid(bid_id)
    res = request.form.get("result")
    if b["status"] not in ("GO", "SUBMITTED"):
        flash("참여 확정 또는 제출 기록된 공고만 결과를 기록할 수 있습니다.", "warning")
        return redirect(url_for("btg.detail", bid_id=bid_id))
    if res == "WON":
        amount = to_int(request.form.get("amount")) or b["budget"]
        ctid = btg_svc.award(bid_id, amount, session["uid"])
        commit()
        flash("가상 낙찰을 기록하고 계약과 산출물·검수 일정을 만들었습니다.", "success")
        return redirect(url_for("btg.contract", ctid=ctid))
    if res == "LOST":
        update("bid_notice", bid_id, {"status": "LOST", "decision_note": request.form.get("note", ""),
                                      "updated_at": now_str()})
        audit("BID_LOST", "bid_notice", bid_id)
        commit()
        flash("미선정으로 기록했습니다.", "info")
        return redirect(url_for("btg.detail", bid_id=bid_id))
    abort(400)


# ------------------------------------------------------------------ 수행·검수 (Contract & Care BTG)
def _ct(ctid):
    ct = get_or_404("contract", ctid)
    if not ct["bid_id"]:
        return None
    return ct


@bp.route("/contracts/<int:ctid>")
def contract(ctid):
    ct = _ct(ctid)
    if not ct:
        return redirect(url_for("care.client", cid=get_or_404("contract", ctid)["client_id"], contract_id=ctid))
    b = btg_svc.bid(ct["bid_id"])
    c = q1("SELECT * FROM client WHERE id = ?", (ct["client_id"],))
    from ..services.care import contract_progress
    nxt = q1("SELECT * FROM bid_notice WHERE parent_id = ? AND is_deleted = 0 ORDER BY id DESC LIMIT 1", (b["id"],))
    reports = q("SELECT * FROM document WHERE contract_id = ? AND doc_type = 'BID_REPORT' AND is_deleted = 0 "
                "ORDER BY id DESC", (ctid,))
    last = q1("SELECT * FROM sync_log WHERE kind = 'BTG_PERF_SYNC' ORDER BY id DESC LIMIT 1")
    return render_template("pages/btg_contract.html", ct=ct, b=b, c=c, ds=btg_svc.deliverables(ctid),
                           p=btg_svc.progress(ctid), cp=contract_progress(ct), nxt=nxt, reports=reports, last=last,
                           items=BTG_TASK_ITEMS, um=user_map())


@bp.route("/contracts/<int:ctid>/sync", methods=["POST"])
@roles_required(*EDIT_ROLES)
def sync(ctid):
    if not _ct(ctid):
        abort(404)
    ok, msg = btg_svc.mock_perf_sync(ctid, request.form.get("simulate_fail") == "1", session["uid"])
    commit()
    flash(msg, "success" if ok else "danger")
    return redirect(url_for("btg.contract", ctid=ctid))


@bp.route("/contracts/<int:ctid>/deliverables/<int:did>/inspect", methods=["POST"])
@roles_required(*EDIT_ROLES)
def inspect(ctid, did):
    d = get_or_404("deliverable", did)
    if d["contract_id"] != ctid:
        abort(404)
    if d["status"] != "DONE":
        flash("완료된 산출물만 검수 처리할 수 있습니다.", "warning")
        return redirect(url_for("btg.contract", ctid=ctid))
    update("deliverable", did, {"inspected": 0 if d["inspected"] else 1})
    audit("INSPECT", "deliverable", did, {"inspected": not d["inspected"]})
    commit()
    return redirect(url_for("btg.contract", ctid=ctid) + "#deliverables")


@bp.route("/contracts/<int:ctid>/next", methods=["POST"])
@roles_required(*SALES_ROLES)
def next_bid(ctid):
    if not _ct(ctid):
        abort(404)
    wd = request.form.get("watch_date")
    if not wd:
        flash("차기 공고 확인 예정일을 입력하세요.", "warning")
        return redirect(url_for("btg.contract", ctid=ctid))
    nid, created = btg_svc.register_next_bid(ctid, wd, session["uid"])
    commit()
    flash("차기 유사 공고 확인 일정을 BTG 검토 목록과 할 일에 등록했습니다." if created
          else "이미 등록된 차기 공고 확인 일정이 있습니다.", "success" if created else "info")
    return redirect(url_for("btg.detail", bid_id=nid))


@bp.route("/contracts/<int:ctid>/report", methods=["POST"])
@roles_required(*EDIT_ROLES)
def report(ctid):
    if not _ct(ctid):
        abort(404)
    did = btg_svc.generate_final_report(ctid, session["uid"])
    commit()
    flash("수행 실적 데이터로 결과보고 초안을 만들었습니다. 정성 성과를 보완한 뒤 승인을 요청하세요.", "success")
    return redirect(url_for("documents.view", doc_id=did))
