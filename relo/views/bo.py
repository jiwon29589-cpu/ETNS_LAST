"""영업기회 발굴·관리 (PRD v2 1·8-2·8-4): 목록, 등록(직접·공고문 텍스트·CSV), 영업기회 워크스페이스, 비교."""
import base64
import json

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from ..auth import LEAD_ROLES, can_edit_bo, has_role, require_bo_write, roles_required, SALES_ROLES
from ..constants import (FAIL_REASONS, NEW_DAYS, BO_TYPES, CHANNELS, COST_CATEGORIES, CROSS_STATUS, DIVISIONS, GRADES, INTERNAL_DOC_TYPES,
                         EXTERNAL_DOC_TYPES, OFFLINE_CHANNELS, RANK_STATUS, REC_LEVELS, REQ_CATEGORIES, SCENARIOS,
                         STAGES, TERMINAL_STAGES)
from ..db import audit, commit, ex, insert, jload, now_str, parse_date, q, q1, today, update
from ..si import analysis, biz, curation, estimate, intake, predict, scoring
from ..si import bo as bo_svc
from ..si import docs as doc_svc
from ..si.common import create_task
from ..si.nba import actions as next_actions
from ._util import csv_response, find_pii, to_int, users

bp = Blueprint("bo", __name__, url_prefix="/bo")

SORTS = {"score": "점수 높은 순", "new": "최신 발굴 순", "deadline": "마감·종료 임박 순", "revenue": "예상 매출 순"}
FORM_FIELDS = ("title", "source_channel", "source_url", "source_event", "discovered_at", "purpose", "headcount",
               "headcount_conf", "entry_period", "period_months", "period_conf", "budget", "budget_conf",
               "requirements_text", "evidence", "consult_summary", "follow_up_date", "owner_id", "due_date",
               "notice_no", "deadline", "task_summary", "eval_criteria", "submit_docs", "contract_method",
               "notice_status", "prep_days", "contract_id", "followup_kind")
INT_FIELDS = {"headcount", "period_months", "budget", "owner_id", "prep_days", "contract_id"}
DATE_FIELDS = {"discovered_at", "follow_up_date", "due_date", "deadline"}


def _load(bo_id):
    b = bo_svc.get(bo_id)
    if not b:
        abort(404)
    return b


def _opt_int(v):
    if v in (None, ""):
        return None
    try:
        return int(str(v).replace(",", "").strip())
    except ValueError:
        return None


def list_rows(f):
    sql = ("SELECT b.*, c.name AS client_name, u.name AS owner_name, ct.end_date AS ct_end FROM bo b "
           "LEFT JOIN client c ON c.id = b.client_id LEFT JOIN user u ON u.id = b.owner_id "
           "LEFT JOIN contract ct ON ct.id = b.contract_id WHERE b.is_deleted = 0")
    args = []
    if f["type"] in BO_TYPES:
        sql += " AND b.bo_type = ?"
        args.append(f["type"])
    if f["q"]:
        sql += " AND (c.name LIKE ? OR b.title LIKE ? OR b.bo_code LIKE ? OR b.notice_no LIKE ? OR b.keywords LIKE ?)"
        args += [f"%{f['q']}%"] * 5
    for key, col in (("grade", "b.grade"), ("rank", "b.rank_status"), ("stage", "b.stage"),
                     ("channel", "b.source_channel")):
        if f[key]:
            sql += f" AND {col} = ?"
            args.append(f[key])
    if f["owner"]:
        sql += " AND b.owner_id = ?"
        args.append(_opt_int(f["owner"]))
    if not f["closed"]:
        sql += " AND b.status != 'CLOSED'"
    new_from = str(today() - __import__("datetime").timedelta(days=NEW_DAYS))
    if f.get("new"):
        sql += " AND b.discovered_at >= ?"
        args.append(new_from)
    rows = q(sql, tuple(args))
    for r in rows:
        ref = r["deadline"] if r["bo_type"] == "BTG" else r["ct_end"] if r["bo_type"] == "FOLLOWUP" else None
        d = parse_date(ref)
        r["d_day"] = (d - today()).days if d else None
        r["rev"] = r["proposal_amount"] if r["bo_type"] == "BTG" else r["expected_revenue"]
        r["stage_label"] = dict(STAGES[r["bo_type"]]).get(r["stage"], r["stage"])
        r["sd"] = jload(r["score_detail"], {})
        r["is_new"] = bool(r["discovered_at"] and r["discovered_at"] >= new_from)
    rank_order = {"RANKED": 0, "HOLD": 1, "EXCLUDED": 2, "CLOSED": 3}
    if f["sort"] == "deadline":
        rows.sort(key=lambda r: (r["d_day"] is None or r["d_day"] < 0, r["d_day"] if r["d_day"] is not None else 9999))
    elif f["sort"] == "revenue":
        rows.sort(key=lambda r: (r["rev"] is None, -(r["rev"] or 0)))
    elif f["sort"] == "new":
        rows.sort(key=lambda r: (r["discovered_at"] or "", r["id"]), reverse=True)
    else:
        rows.sort(key=lambda r: (rank_order.get(r["rank_status"], 9), -(r["score"] or 0)))
    return rows


@bp.route("/")
def index():
    f = _filters()
    rows = list_rows(f)
    new_n = sum(1 for r in rows if r["is_new"])
    counts = {t: q1("SELECT COUNT(*) AS n FROM bo WHERE is_deleted = 0 AND status != 'CLOSED' AND bo_type = ?", (t,))["n"]
              for t in BO_TYPES}
    seg = {"BTB": "BTB", "BTG": "BTG"}.get(f["type"], "ALL")
    links = q("SELECT * FROM source_link WHERE is_active = 1 AND (segment = ? OR segment = 'ALL') ORDER BY sort, id", (seg,))
    return render_template("pages/bo_list.html", rows=rows, f=f, counts=counts, sorts=SORTS, links=links,
                           users=users(SALES_ROLES), new_n=new_n, new_days=NEW_DAYS)


def _filters():
    f = {k: request.args.get(k, "") for k in ("type", "q", "grade", "rank", "stage", "channel", "owner", "sort", "closed",
                                               "new")}
    f["type"] = f["type"] or "BTB"
    f["sort"] = f["sort"] if f["sort"] in SORTS else ("deadline" if f["type"] == "BTG" else "score")
    return f


@bp.route("/export.csv")
def export():
    rows = list_rows(_filters())
    out = [[r["bo_code"], BO_TYPES[r["bo_type"]], r["client_name"], r["title"], "NEW" if r["is_new"] else "",
            r["grade"] or "", r["score"] if r["score"] is not None else "", RANK_STATUS.get(r["rank_status"], ""),
            r["stage_label"], r["rev"] if r["rev"] is not None else "확인 필요", r["deadline"] or r["ct_end"] or "",
            r["d_day"] if r["d_day"] is not None else "", CHANNELS.get(r["source_channel"], ""), r["discovered_at"] or "",
            r["owner_name"] or "미배정", r["next_action"] or ""] for r in rows]
    audit("EXPORT_CSV", "bo", None, {"rows": len(out)})
    commit()
    return csv_response(f"영업기회_{today()}.csv", ["코드", "유형", "고객사·기관", "사업명", "신규", "등급", "점수", "상태",
                                                  "단계", "예상 매출(원)", "마감·종료일", "D-day", "발굴 경로", "최초 발굴일",
                                                  "담당", "다음 업무"], out)


# ---------------------------------------------------------------- 등록
def _form_data(fm):
    data = {}
    for k in FORM_FIELDS:
        v = (fm.get(k) or "").strip()
        if k in INT_FIELDS:
            data[k] = _opt_int(v)
        elif k in DATE_FIELDS:
            data[k] = v or None
        else:
            data[k] = v or None
    data["target_groups"] = fm.getlist("target_groups")
    data["keywords"] = intake.split_list(fm.get("keywords", ""))
    data["required_services"] = fm.getlist("required_services")
    for f, conf in (("headcount", "headcount_conf"), ("period_months", "period_conf"), ("budget", "budget_conf")):
        if data.get(f) is None:
            data[conf] = "UNVERIFIED"
        elif data.get(conf) not in ("CONFIRMED", "ESTIMATED"):
            data[conf] = "ESTIMATED"
    return data


def _validate(data, bo_type, client_name, draft):
    errs = []
    if not client_name:
        errs.append("고객사·기관명을 입력하세요.")
    if not data.get("title"):
        errs.append("사업명(영업기회 제목)을 입력하세요.")
    if draft:
        return errs
    if data.get("source_channel") in OFFLINE_CHANNELS and not (data.get("source_event") or data.get("evidence")):
        errs.append("오프라인 발굴은 행사명 또는 발굴 근거를 입력해야 합니다.")
    if data.get("source_url") and not data["source_url"].startswith(("http://", "https://")):
        errs.append("출처 URL은 http(s):// 로 시작해야 합니다.")
    if bo_type == "BTG" and not data.get("deadline"):
        errs.append("BTG는 입찰 마감일이 필요합니다. 모르면 '임시 저장'을 사용하세요.")
    pii = find_pii(client_name, *[data.get(k) for k in ("title", "purpose", "requirements_text", "evidence",
                                                          "consult_summary", "task_summary")])
    if pii:
        errs.append(f"개인정보({pii})로 의심되는 값이 있습니다. 기업 단위 정보만 입력하세요.")
    return errs


def _form_ctx(**kw):
    ctx = {"channels": CHANNELS, "users": users(SALES_ROLES), "mods": curation.modules(),
           "contracts": q("SELECT ct.id, ct.contract_code, ct.title, c.name AS client_name FROM contract ct "
                          "JOIN client c ON c.id = ct.client_id WHERE ct.is_deleted = 0 ORDER BY ct.end_date")}
    ctx.update(kw)
    return ctx


@bp.route("/new", methods=["GET", "POST"])
@roles_required(*SALES_ROLES)
def new():
    bo_type = request.values.get("bo_type", "BTB")
    if bo_type not in BO_TYPES:
        abort(400)
    if request.method == "GET":
        pre = {"bo_type": bo_type, "discovered_at": str(today()), "owner_id": session["uid"],
               "client_name": request.args.get("client_name"), "title": request.args.get("title"),
               "evidence": request.args.get("evidence"),
               "source_channel": "G2B" if bo_type == "BTG" else "CONTRACT" if bo_type == "FOLLOWUP" else "",
               "target_groups": [], "keywords": [], "required_services": [], "requirements": []}
        return render_template("pages/bo_form.html", **_form_ctx(b=pre, bo_type=bo_type, mode="new"))
    fm = request.form
    draft = fm.get("action") == "draft"
    data = _form_data(fm)
    client_name = (fm.get("client_name") or "").strip()
    if bo_type == "FOLLOWUP" and data.get("contract_id"):
        ct = q1("SELECT ct.*, c.name AS client_name FROM contract ct JOIN client c ON c.id = ct.client_id WHERE ct.id = ?",
                (data["contract_id"],))
        if ct:
            data["client_id"] = ct["client_id"]
            client_name = ct["client_name"]
    reqs = intake.req_lines_from_form(fm.getlist("req_name"), fm.getlist("req_category"), fm.getlist("req_required"),
                                      fm.getlist("req_status"), fm.getlist("req_evidence"))
    errs = _validate(data, bo_type, client_name, draft)
    dups = [] if errs else bo_svc.find_duplicates(client_name, data.get("title"), bo_type, notice_no=data.get("notice_no"))
    if errs or (dups and not fm.get("confirm_dup")):
        for e in errs:
            flash(e, "danger")
        b = dict(data, bo_type=bo_type, client_name=client_name, requirements=reqs)
        return render_template("pages/bo_form.html", **_form_ctx(b=b, bo_type=bo_type, mode="new", dups=dups)), 400 if errs else 200
    data.update({"bo_type": bo_type, "client_name": client_name, "status": "DRAFT" if draft else "ACTIVE",
                 "industry": fm.get("industry") or None, "size": fm.get("size") or None,
                 "country": fm.get("country") or None, "is_virtual": 1})
    bid = bo_svc.create(data, session["uid"])
    for r in reqs:
        insert("bo_requirement", dict(r, bo_id=bid, checked_by=session["uid"] if r["status"] != "UNKNOWN" else None,
                                      checked_at=now_str() if r["status"] != "UNKNOWN" else None))
    if dups:
        audit("DUP_CONFIRM", "bo", bid, {"duplicates": [d["bo_code"] for d in dups]})
    analysis.run(bid, session["uid"], "신규 등록")
    if not draft:
        create_task(f"{client_name} 영업기회 분석 확인 및 다음 업무 진행", data.get("owner_id") or session["uid"], bid,
                    "BO_NEW", days=3)
    commit()
    flash(("임시 저장했습니다. 누락 정보를 보완한 뒤 등록을 완료하세요." if draft else "BO를 등록하고 분석을 실행했습니다."), "success")
    return redirect(url_for("bo.detail", bo_id=bid))


@bp.route("/parse", methods=["GET", "POST"])
@roles_required(*SALES_ROLES)
def parse():
    """공고문·게시글 텍스트 붙여넣기 → 규칙 기반 추출 → 등록 폼 미리 채우기."""
    bo_type = request.values.get("bo_type", "BTG")
    if request.method == "GET":
        return render_template("pages/bo_parse.html", bo_type=bo_type, text="")
    text = request.form.get("text", "")
    if request.form.get("action") == "fetch":
        from ..si import discover
        try:
            final_url, text = discover.fetch((request.form.get("source_url") or "").strip())
        except discover.FetchError as e:
            flash(str(e), "danger")
            return render_template("pages/bo_parse.html", bo_type=bo_type, text=text), 400
        audit("URL_FETCH", "bo", None, {"url": final_url})
        commit()
        flash(f"URL 본문을 가져와 분석했습니다: {final_url} — 원문과 대조해 확인하세요.", "info")
    if len(text.strip()) < 20:
        flash("분석할 공고문·게시글 텍스트를 20자 이상 붙여넣으세요.", "warning")
        return render_template("pages/bo_parse.html", bo_type=bo_type, text=text), 400
    pii = find_pii(text)
    out, found, negated = intake.parse_notice_text(text)
    b = {"bo_type": bo_type, "discovered_at": str(today()), "owner_id": session["uid"],
         "source_channel": request.form.get("source_channel") or ("G2B" if bo_type == "BTG" else "JOB"),
         "source_url": request.form.get("source_url") or None, "requirements": out.pop("requirements", []),
         "required_services": []}
    b.update(out)
    for f, conf in (("headcount", "headcount_conf"), ("period_months", "period_conf"), ("budget", "budget_conf")):
        b[conf] = "ESTIMATED" if b.get(f) is not None else "UNVERIFIED"
    if pii:
        flash(f"붙여넣은 텍스트에 개인정보({pii})로 의심되는 값이 있습니다. 저장 전에 해당 내용을 지우세요.", "danger")
    return render_template("pages/bo_form.html", **_form_ctx(b=b, bo_type=bo_type, mode="new", parsed=found,
                                                             negated=negated))


@bp.route("/upload", methods=["GET", "POST"])
@roles_required(*SALES_ROLES)
def upload():
    if request.method == "GET":
        return render_template("pages/bo_upload.html", rows=None)
    action = request.form.get("action", "preview")
    if action == "preview":
        f = request.files.get("file")
        if not f or not f.filename.lower().endswith(".csv"):
            flash("CSV 파일을 선택하세요.", "warning")
            return redirect(url_for("bo.upload"))
        raw = f.read()
        if len(raw) > 2_000_000:
            flash("파일이 너무 큽니다 (최대 2MB).", "warning")
            return redirect(url_for("bo.upload"))
    else:
        try:
            raw = base64.b64decode(request.form.get("raw", ""))
        except ValueError:
            abort(400)
    try:
        rows, unknown = intake.parse_csv(raw)
    except ValueError as e:
        flash(str(e), "danger")
        return redirect(url_for("bo.upload"))
    if action == "preview":
        return render_template("pages/bo_upload.html", rows=rows, unknown=unknown,
                               raw=base64.b64encode(raw).decode())
    pick = set(request.form.getlist("rows"))
    made = skipped = 0
    for r in rows:
        if r["errors"] or str(r["row"]) not in pick:
            skipped += 1
            continue
        d = r["data"]
        d.setdefault("owner_id", session["uid"])
        d["is_virtual"] = 1
        bid = bo_svc.create(d, session["uid"])
        analysis.run(bid, session["uid"], "CSV 일괄 등록")
        made += 1
    audit("CSV_IMPORT", "bo", None, {"created": made, "skipped": skipped})
    commit()
    flash(f"{made}건을 등록했습니다. (제외 {skipped}건 — 오류 행 또는 선택하지 않은 행)", "success")
    return redirect(url_for("bo.index", type="ALL", sort="recent"))


@bp.route("/template.csv")
def csv_template():
    sample = [["BTB", "(가상) 한빛바이오 주식회사", "외국인 연구원 채용 정착 지원", "채용 플랫폼", "https://example.com/job/1", "",
               str(today()), "바이오", "중견기업", "한국", "연구원,동반 가족", "12", "12", "", "외국인 채용,비자,숙소",
               "연구원 입국 전 숙소·비자 지원 필요", "", "", "", "", "채용 공고 본문에 외국인 연구원 채용 명시"]]
    return csv_response("BO_업로드_양식.csv", intake.CSV_TEMPLATE_HEADER, sample)


# ---------------------------------------------------------------- 워크스페이스
TABS = [("overview", "요약·평가"), ("prepare", "제안 준비"), ("sales", "영업 활동"), ("docs", "문서"),
        ("history", "이력")]
TAB_ALIAS = {"fit": "overview", "curation": "prepare", "biz": "prepare", "cross": "prepare", "docs_in": "docs",
             "docs_ex": "docs"}


@bp.route("/<int:bo_id>")
def detail(bo_id):
    b = _load(bo_id)
    tab = request.args.get("tab", "overview")
    tab = TAB_ALIAS.get(tab, tab)
    if tab not in dict(TABS):
        tab = "overview"
    recs = curation.items(bo_id)
    est = estimate.latest(bo_id)
    ctx = {
        "b": b, "tab": tab, "tabs": TABS, "acts": next_actions(b), "recs": recs, "est": est,
        "a": biz.analyze(b), "editable": can_edit_bo(b),
        "reqs": q("SELECT r.*, u.name AS checker FROM bo_requirement r LEFT JOIN user u ON u.id = r.checked_by "
                  "WHERE r.bo_id = ? ORDER BY r.id", (bo_id,)),
        "sources": q("SELECT * FROM bo_source WHERE bo_id = ? ORDER BY id", (bo_id,)),
        "docs": q("SELECT d.*, u.name AS author_name FROM sales_doc d LEFT JOIN user u ON u.id = d.author_id "
                  "WHERE d.bo_id = ? AND d.is_deleted = 0 ORDER BY d.id", (bo_id,)),
        "contract": q1("SELECT * FROM contract WHERE id = ?", (b["contract_id"],)) if b.get("contract_id") else None,
    }
    ctx["fail_reasons"] = FAIL_REASONS
    if tab == "overview":
        ctx["est_pred"] = predict.estimate(b)
        ctx["likely"] = predict.win_likelihood(b)
        ctx["nxt"] = predict.next_notice(b["client_name"]) if b["bo_type"] == "BTG" else None
        ctx["hist"] = q("SELECT h.*, u.name AS user_name FROM score_history h LEFT JOIN user u ON u.id = h.user_id "
                        "WHERE h.bo_id = ? ORDER BY h.id DESC LIMIT 20", (bo_id,))
        ctx["caps"] = q("SELECT * FROM company_capability WHERE is_active = 1 ORDER BY category, id")
        ctx["tm"] = curation.task_matrix(b) if b["bo_type"] == "BTG" else []
    if tab == "prepare":
        ctx["cases"] = predict.case_curation(b)
        ctx["cross"] = q("SELECT * FROM cross_sell WHERE bo_id = ? ORDER BY id", (bo_id,))
        ctx["mods"] = curation.modules()
        ctx["packages"] = curation.packages(b, recs)
        ctx["tm"] = curation.task_matrix(b) if b["bo_type"] == "BTG" else []
    if tab == "prepare":
        ctx["costs"] = biz.costs(bo_id) or biz.default_costs(b)
        ctx["costs_saved"] = bool(biz.costs(bo_id))
        ctx["scen"] = biz.scenarios(b)
        ctx["est_versions"] = q("SELECT id, version, total, supply_amount, unconfirmed_count, valid_until, created_at "
                                "FROM bo_estimate WHERE bo_id = ? ORDER BY version DESC", (bo_id,))
        ctx["lines"] = est["lines"] if est else estimate.calculate(estimate.default_lines(bo_id))["lines"]
    if tab == "sales":
        ctx["activities"] = q("SELECT a.*, u.name AS user_name FROM sales_activity a LEFT JOIN user u ON u.id = a.created_by "
                              "WHERE a.bo_id = ? ORDER BY a.occurred_at DESC, a.id DESC", (bo_id,))
        ctx["tasks"] = q("SELECT t.*, u.name AS assignee_name FROM task t LEFT JOIN user u ON u.id = t.assignee_id "
                         "WHERE t.bo_id = ? ORDER BY t.status DESC, t.due_date", (bo_id,))
    if tab == "docs":
        ctx["others"] = q("SELECT id, bo_code, title FROM bo WHERE is_deleted = 0 AND status != 'CLOSED' AND id != ? "
                          "ORDER BY score DESC", (bo_id,))
    if tab == "history":
        ctx["logs"] = q("SELECT * FROM audit_log WHERE entity = 'bo' AND entity_id = ? ORDER BY id DESC LIMIT 100",
                        (str(bo_id),))
        ctx["hist"] = q("SELECT h.*, u.name AS user_name FROM score_history h LEFT JOIN user u ON u.id = h.user_id "
                        "WHERE h.bo_id = ? ORDER BY h.id DESC", (bo_id,))
    return render_template("pages/bo_detail.html", **ctx)


@bp.route("/<int:bo_id>/edit", methods=["GET", "POST"])
def edit(bo_id):
    b = _load(bo_id)
    require_bo_write(b)
    if request.method == "GET":
        b["requirements"] = []
        return render_template("pages/bo_form.html", **_form_ctx(b=b, bo_type=b["bo_type"], mode="edit"))
    fm = request.form
    data = _form_data(fm)
    draft = fm.get("action") == "draft"
    errs = _validate(data, b["bo_type"], b["client_name"], draft)
    if not (fm.get("reason") or "").strip():
        errs.append("수정 사유를 입력하세요.")
    if errs:
        for e in errs:
            flash(e, "danger")
        return render_template("pages/bo_form.html", **_form_ctx(b=dict(b, **data, requirements=[]), bo_type=b["bo_type"],
                                                                 mode="edit")), 400
    if b["status"] == "DRAFT" and not draft:
        data["status"] = "ACTIVE"
    diff = bo_svc.save(bo_id, data, session["uid"], fm.get("reason"))
    if diff:
        analysis.run(bo_id, session["uid"], f"영업기회 정보 수정: {fm.get('reason')}")
    commit()
    flash(f"저장했습니다. 변경 {len(diff)}개 항목" + (" — 평가·추천을 다시 계산했습니다." if diff else ""), "success")
    return redirect(url_for("bo.detail", bo_id=bo_id))


def _post_guard(bo_id):
    b = _load(bo_id)
    require_bo_write(b)
    return b


@bp.route("/<int:bo_id>/stage", methods=["POST"])
def stage(bo_id):
    b = _post_guard(bo_id)
    st = request.form.get("stage")
    reason = (request.form.get("reason") or "").strip()
    fail = request.form.get("fail_reason") or None
    if st in TERMINAL_STAGES and not reason:
        flash("종료·성사·실패 처리에는 사유를 입력해야 합니다.", "warning")
        return redirect(url_for("bo.detail", bo_id=bo_id))
    if st in ("LOST", "CLOSED") and fail not in FAIL_REASONS:
        flash("실패·종료 처리에는 표준 실패 사유를 선택해야 합니다 (예측 이력으로 쓰입니다).", "warning")
        return redirect(url_for("bo.detail", bo_id=bo_id))
    if b["bo_type"] == "BTG" and st in ("GO", "PREPARING", "SUBMITTED") and b["rank_status"] == "EXCLUDED":
        flash("필수 자격 미충족(참여 불가) 영업기회는 참가 결정 단계로 진행할 수 없습니다.", "danger")
        return redirect(url_for("bo.detail", bo_id=bo_id, tab="fit"))
    try:
        bo_svc.change_stage(bo_id, st, session["uid"], reason, fail if st != "WON" else None,
                            (request.form.get("winner") or "").strip() or None, _opt_int(request.form.get("win_amount")))
    except ValueError as e:
        flash(str(e), "danger")
        return redirect(url_for("bo.detail", bo_id=bo_id))
    analysis.run(bo_id, session["uid"], f"단계 변경 → {st}", recurate=False, mark_docs=False)
    commit()
    flash("영업 단계를 변경했습니다.", "success")
    return redirect(url_for("bo.detail", bo_id=bo_id))


@bp.route("/<int:bo_id>/analyze", methods=["POST"])
def analyze(bo_id):
    _post_guard(bo_id)
    score, rank = analysis.run(bo_id, session["uid"], "수동 재분석")
    commit()
    flash(f"재분석했습니다: {score}점 · {RANK_STATUS[rank]}", "success")
    return redirect(url_for("bo.detail", bo_id=bo_id, tab=request.form.get("tab", "fit")))


@bp.route("/<int:bo_id>/adjust", methods=["POST"])
def adjust(bo_id):
    _post_guard(bo_id)
    try:
        delta = float(request.form.get("delta") or 0)
    except ValueError:
        delta = None
    reason = (request.form.get("reason") or "").strip()
    if delta is None or not -20 <= delta <= 20 or not reason:
        flash("조정 점수(-20~+20)와 조정 사유를 입력하세요.", "warning")
    else:
        scoring.adjust(bo_id, delta, reason, session["uid"])
        analysis.run(bo_id, session["uid"], f"수동 조정 {delta:+g}", recurate=False)
        commit()
        flash("점수를 수동 조정했습니다. 원래 점수와 조정 사유가 함께 기록됩니다.", "success")
    return redirect(url_for("bo.detail", bo_id=bo_id, tab="fit"))


@bp.route("/<int:bo_id>/requirements", methods=["POST"])
def requirements(bo_id):
    _post_guard(bo_id)
    fm = request.form
    old = {r["id"]: r for r in q("SELECT * FROM bo_requirement WHERE bo_id = ?", (bo_id,))}
    ids = fm.getlist("req_id")
    lines = intake.req_lines_from_form(fm.getlist("req_name"), fm.getlist("req_category"), fm.getlist("req_required"),
                                       fm.getlist("req_status"), fm.getlist("req_evidence"))
    names = fm.getlist("req_name")
    kept = set()
    li = 0
    for i, n in enumerate(names):
        if not (n or "").strip():
            continue
        ln = lines[li]
        li += 1
        rid = _opt_int(ids[i]) if i < len(ids) else None
        if ln["status"] == "MET" and not (ln.get("evidence") or "").strip():
            flash(f"'{ln['name']}' 충족 처리에는 증빙(근거)을 입력해야 합니다. 확인 필요로 유지합니다.", "warning")
            ln["status"] = "UNKNOWN"
        if rid in old:
            kept.add(rid)
            data = dict(ln)
            if old[rid]["status"] != ln["status"]:
                data.update(checked_by=session["uid"], checked_at=now_str())
                audit("REQ_CHECK", "bo", bo_id, {"req": ln["name"], "from": old[rid]["status"], "to": ln["status"]})
            update("bo_requirement", rid, data)
        else:
            insert("bo_requirement", dict(ln, bo_id=bo_id, checked_by=session["uid"] if ln["status"] != "UNKNOWN" else None,
                                          checked_at=now_str() if ln["status"] != "UNKNOWN" else None))
    for rid in set(old) - kept:
        ex("DELETE FROM bo_requirement WHERE id = ?", (rid,))
    analysis.run(bo_id, session["uid"], "참가 자격 확인 결과 변경", recurate=False)
    commit()
    flash("참가 자격 확인 결과를 저장하고 다시 평가했습니다.", "success")
    return redirect(url_for("bo.detail", bo_id=bo_id, tab="fit"))


@bp.route("/<int:bo_id>/requirements/match", methods=["POST"])
def requirements_match(bo_id):
    _post_guard(bo_id)
    out = scoring.match_capabilities(bo_id)
    commit()
    flash(f"자사 역량 DB에서 증빙 후보 {len(out)}건을 찾았습니다. 충족 여부는 담당자가 확인해 확정하세요.", "info")
    return redirect(url_for("bo.detail", bo_id=bo_id, tab="fit"))


@bp.route("/<int:bo_id>/curation", methods=["POST"])
def curation_set(bo_id):
    _post_guard(bo_id)
    fm = request.form
    if fm.get("action") == "recompute":
        curation.recommend(bo_id)
        analysis.run(bo_id, session["uid"], "큐레이션 재계산", recurate=False)
        commit()
        flash("추천을 다시 계산했습니다. 담당자가 수동 조정한 모듈은 유지됩니다.", "success")
        return redirect(url_for("bo.detail", bo_id=bo_id, tab="curation"))
    code, level = fm.get("module_code"), fm.get("level")
    reason = (fm.get("reason") or "").strip()
    if code not in curation.modules() or level not in REC_LEVELS:
        abort(400)
    if not reason:
        flash("추천 수준을 바꾸려면 변경 사유를 입력하세요.", "warning")
        return redirect(url_for("bo.detail", bo_id=bo_id, tab="curation"))
    curation.set_level(bo_id, code, level, reason, session["uid"], _opt_int(fm.get("headcount")),
                       _opt_int(fm.get("months")), _opt_int(fm.get("qty")), fm.get("scope_note") or None)
    analysis.run(bo_id, session["uid"], f"큐레이션 조정: {code} → {REC_LEVELS[level]}", recurate=False)
    commit()
    flash("추천을 조정했습니다. 관련 문서는 '수정 필요'로 표시됩니다.", "success")
    return redirect(url_for("bo.detail", bo_id=bo_id, tab="curation"))


@bp.route("/<int:bo_id>/estimate", methods=["POST"])
def estimate_save(bo_id):
    b = _post_guard(bo_id)
    fm = request.form
    lines = []
    for i, code in enumerate(fm.getlist("module_code")):
        if not code or str(i) in fm.getlist("remove"):
            continue
        g = lambda k: (fm.getlist(k)[i] if i < len(fm.getlist(k)) else "")  # noqa: E731
        lines.append({"module_code": code, "unit_price": g("unit_price"), "headcount": g("headcount"),
                      "months": g("months"), "qty": g("qty")})
    if fm.get("add_module"):
        lines.append({"module_code": fm.get("add_module"), "headcount": b.get("headcount"),
                      "months": b.get("period_months"), "qty": 1})
    try:
        rate = float(fm.get("discount_rate") or 0) / 100
    except ValueError:
        rate = 0
    eid, calc = estimate.save(bo_id, lines, rate, bool(fm.get("vat_applied")), fm.get("terms") or None,
                              fm.get("note") or None, session["uid"])
    analysis.run(bo_id, session["uid"], "견적 변경", recurate=False)
    commit()
    msg = f"견적 v{q1('SELECT version FROM bo_estimate WHERE id = ?', (eid,))['version']}을 저장했습니다."
    if calc["unconfirmed_count"]:
        msg += f" 확인 필요 항목 {calc['unconfirmed_count']}건이 있어 예상 매출은 확정하지 않았습니다."
    flash(msg, "success" if not calc["unconfirmed_count"] else "warning")
    return redirect(url_for("bo.detail", bo_id=bo_id, tab="biz"))


@bp.route("/<int:bo_id>/biz", methods=["POST"])
def biz_save(bo_id):
    b = _post_guard(bo_id)
    fm = request.form
    rows = []
    names = fm.getlist("cost_name")
    for i, n in enumerate(names):
        g = lambda k: (fm.getlist(k)[i] if i < len(fm.getlist(k)) else "")  # noqa: E731
        hrs = g("cost_hours")
        rows.append({"category": g("cost_category"), "name": n, "amount": _opt_int(g("cost_amount")),
                     "hours": float(hrs) if hrs.replace(".", "", 1).isdigit() else None})
    biz.save_costs(bo_id, rows)
    data = {}
    wp = fm.get("win_prob", "").strip()
    if wp:
        v = _opt_int(wp)
        if v is None or not 0 <= v <= 100:
            flash("성사 확률은 0~100 사이 숫자로 입력하세요.", "warning")
        else:
            data["win_prob"] = v
    else:
        data["win_prob"] = None
    if b["bo_type"] == "BTG":
        data["proposal_amount"] = _opt_int(fm.get("proposal_amount"))
    bo_svc.save(bo_id, data, session["uid"], "사업성 입력")
    analysis.run(bo_id, session["uid"], "사업성 변경", recurate=False)
    commit()
    flash("원가·성사 확률을 저장했습니다.", "success")
    return redirect(url_for("bo.detail", bo_id=bo_id, tab="biz"))


@bp.route("/<int:bo_id>/scenario", methods=["POST"])
def scenario_save(bo_id):
    _post_guard(bo_id)
    fm = request.form
    for key in SCENARIOS:
        hrs = fm.get(f"{key}_hours", "")
        biz.save_scenario(bo_id, key, _opt_int(fm.get(f"{key}_headcount")), _opt_int(fm.get(f"{key}_months")),
                          _opt_int(fm.get(f"{key}_revenue")), _opt_int(fm.get(f"{key}_cost")),
                          float(hrs) if hrs.replace(".", "", 1).isdigit() else None)
    audit("SCENARIO", "bo", bo_id)
    commit()
    flash("시나리오를 저장했습니다.", "success")
    return redirect(url_for("bo.detail", bo_id=bo_id, tab="biz"))


@bp.route("/<int:bo_id>/cross", methods=["POST"])
def cross_save(bo_id):
    _post_guard(bo_id)
    fm = request.form
    cid = _opt_int(fm.get("id"))
    if fm.get("division") not in DIVISIONS or fm.get("status", "PROPOSED") not in CROSS_STATUS:
        abort(400)
    data = {"division": fm.get("division"), "direction": fm.get("direction") or "OUT",
            "rationale": fm.get("rationale") or None, "expected_revenue": _opt_int(fm.get("expected_revenue")),
            "collab_needs": fm.get("collab_needs") or None, "status": fm.get("status") or "PROPOSED",
            "partner_owner": fm.get("partner_owner") or None, "result": fm.get("result") or None}
    if data["status"] == "REQUESTED":
        data["requested_at"] = now_str()
    if data["status"] in ("REPLIED", "WON", "LOST"):
        data["replied_at"] = now_str()
    if cid:
        row = q1("SELECT * FROM cross_sell WHERE id = ? AND bo_id = ?", (cid, bo_id))
        if not row:
            abort(404)
        if row.get("requested_at") and "requested_at" in data:
            data.pop("requested_at")
        update("cross_sell", cid, data)
    else:
        cid = insert("cross_sell", dict(data, bo_id=bo_id, created_at=now_str()))
    audit("CROSS_SELL", "bo", bo_id, {"id": cid, "status": data["status"]})
    analysis.run(bo_id, session["uid"], "타 사업부 연계 변경", recurate=False)
    commit()
    flash("타 사업부 연계 정보를 저장했습니다. (연계 매출은 릴로 매출과 분리해 집계합니다)", "success")
    return redirect(url_for("bo.detail", bo_id=bo_id, tab="cross"))


@bp.route("/<int:bo_id>/activity", methods=["POST"])
def activity(bo_id):
    b = _post_guard(bo_id)
    fm = request.form
    summary = (fm.get("summary") or "").strip()
    if not summary:
        flash("활동 내용을 입력하세요.", "warning")
        return redirect(url_for("bo.detail", bo_id=bo_id, tab="sales"))
    pii = find_pii(summary, fm.get("feedback"))
    if pii:
        flash(f"개인정보({pii})로 의심되는 값이 있습니다. 기업 단위 영업 정보만 기록하세요.", "danger")
        return redirect(url_for("bo.detail", bo_id=bo_id, tab="sales"))
    insert("sales_activity", {"bo_id": bo_id, "type": fm.get("type") or "CALL",
                              "occurred_at": fm.get("occurred_at") or str(today()), "summary": summary,
                              "feedback": fm.get("feedback") or None, "next_action": fm.get("next_action") or None,
                              "next_due": fm.get("next_due") or None, "created_by": session["uid"],
                              "created_at": now_str()})
    if fm.get("next_action") and fm.get("next_due"):
        create_task(fm.get("next_action"), b.get("owner_id") or session["uid"], bo_id, source="MANUAL",
                    due=fm.get("next_due"))
    if b.get("contract_id"):
        update("contract", b["contract_id"], {"last_contact_at": fm.get("occurred_at") or str(today())})
    audit("ACTIVITY", "bo", bo_id, {"type": fm.get("type")})
    commit()
    flash("영업 활동을 기록했습니다.", "success")
    return redirect(url_for("bo.detail", bo_id=bo_id, tab="sales"))


@bp.route("/<int:bo_id>/docs/new", methods=["POST"])
def doc_new(bo_id):
    b = _post_guard(bo_id)
    dt = request.form.get("doc_type")
    if dt not in INTERNAL_DOC_TYPES and dt not in EXTERNAL_DOC_TYPES:
        abort(400)
    if dt in EXTERNAL_DOC_TYPES and b["rank_status"] == "EXCLUDED":
        flash("참여 불가 영업기회는 외부 제안 문서를 만들 수 없습니다.", "danger")
        return redirect(url_for("bo.detail", bo_id=bo_id, tab="docs_ex"))
    compare = None
    if dt == "MEETING":
        compare = [bo_id] + [int(x) for x in request.form.getlist("compare_ids") if x.isdigit() and int(x) != bo_id][:4]
        compare = compare if len(compare) > 1 else None
    did = doc_svc.create(bo_id, dt, session["uid"], session.get("name", ""), compare)
    create_task(f"{doc_svc.DOC_TYPES[dt]} 작성 완료 및 검토 요청", session["uid"], bo_id, f"DOC_{did}", days=2, doc_id=did)
    commit()
    flash("영업기회 분석 결과를 자동 입력해 문서 초안을 만들었습니다. 내용을 확인하고 수정하세요.", "success")
    return redirect(url_for("docs.detail", doc_id=did))


@bp.route("/<int:bo_id>/delete", methods=["POST"])
@roles_required(*LEAD_ROLES)
def delete(bo_id):
    _load(bo_id)
    update("bo", bo_id, {"is_deleted": 1, "updated_at": now_str()})
    audit("DELETE", "bo", bo_id, request.form.get("reason"))
    commit()
    flash("BO를 휴지통으로 옮겼습니다. 관리자 > 휴지통에서 복구할 수 있습니다.", "success")
    return redirect(url_for("bo.index"))


@bp.route("/compare")
def compare():
    ids = [int(x) for x in request.args.getlist("ids") if x.isdigit()][:5]
    bos = [b for b in (bo_svc.get(i) for i in ids) if b]
    if len(bos) < 2:
        flash("비교할 영업기회를 2개 이상 선택하세요.", "warning")
        return redirect(url_for("bo.index", type=request.args.get("type", "ALL")))
    for b in bos:
        b["a"] = biz.analyze(b)
        b["recs"] = [r for r in curation.items(b["id"]) if r["level"] in ("REQUIRED", "OPTIONAL")]
    return render_template("pages/bo_compare.html", bos=bos)
