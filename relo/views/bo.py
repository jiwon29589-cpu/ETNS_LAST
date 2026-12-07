"""모듈 1. 잠재 고객사 BO 자동 발굴."""
import csv
import io
from datetime import timedelta

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from ..auth import LEAD_ROLES, SALES_ROLES, has_role, require_client_edit, roles_required
from ..constants import BO_STATUS, SIGNAL_TYPES
from ..db import audit, commit, ex, insert, jload, now_str, q, q1, qv, today, update
from ..services import bo as bo_svc
from ..services import jobs, workflow
from ._util import (back, csv_response, find_pii, get_or_404, industries, paginate, pii_headers,
                    sizes, to_int, user_map, users)

bp = Blueprint("bo", __name__, url_prefix="/bo")

CSV_HEADER = ["기업명", "사업자등록번호", "산업군", "기업규모", "신호유형", "예상지원인원", "예정일", "수요배경", "출처", "출처URL"]
TYPE_BY_LABEL = {v: k for k, v in SIGNAL_TYPES.items()}


def _filters():
    f = {k: request.args.get(k, "").strip() for k in ("q", "type", "industry", "grade", "status", "owner", "sort",
                                                       "scope", "verified")}
    sql = ("SELECT c.*, u.name AS owner_name, "
           "(SELECT COUNT(*) FROM bo_signal s WHERE s.client_id = c.id) AS signal_n, "
           "(SELECT MAX(collected_at) FROM bo_signal s WHERE s.client_id = c.id) AS last_signal, "
           "(SELECT signal_type FROM bo_signal s WHERE s.client_id = c.id ORDER BY collected_at DESC LIMIT 1) AS last_type, "
           "(SELECT COUNT(*) FROM dup_candidate d WHERE d.status = 'PENDING' AND (d.client_a = c.id OR d.client_b = c.id)) AS dup_n, "
           "(SELECT MAX(verified_at) FROM bo_signal s WHERE s.client_id = c.id) AS last_verified "
           "FROM client c LEFT JOIN user u ON u.id = c.owner_id WHERE c.is_deleted = 0 AND IFNULL(c.segment,'BTB') = 'BTB'")
    args = []
    if f["scope"] == "rebo":
        sql += " AND c.rebo_at IS NOT NULL"
    else:
        sql += " AND (c.status = 'PROSPECT' OR c.rebo_at IS NOT NULL)"
    if f["verified"] == "no":
        sql += " AND NOT EXISTS (SELECT 1 FROM bo_signal s WHERE s.client_id = c.id AND s.verified_at IS NOT NULL)"
    if f["q"]:
        sql += " AND (c.name LIKE ? OR c.client_code LIKE ?)"
        args += [f"%{f['q']}%", f"%{f['q']}%"]
    if f["type"]:
        sql += " AND EXISTS (SELECT 1 FROM bo_signal s WHERE s.client_id = c.id AND s.signal_type = ?)"
        args.append(f["type"])
    if f["industry"]:
        sql += " AND c.industry = ?"
        args.append(f["industry"])
    if f["grade"]:
        sql += " AND c.bo_grade = ?"
        args.append(f["grade"])
    if f["status"]:
        sql += " AND c.bo_status = ?"
        args.append(f["status"])
    elif f["scope"] != "rebo":
        sql += " AND (c.bo_status != 'DROPPED' OR c.rebo_at IS NOT NULL)"
    if f["owner"] == "none":
        sql += " AND c.owner_id IS NULL"
    elif f["owner"]:
        sql += " AND c.owner_id = ?"
        args.append(to_int(f["owner"]))
    order = {"score": "c.bo_score DESC", "recent": "last_signal DESC", "name": "c.name"}.get(f["sort"], "c.bo_priority DESC")
    return sql + f" ORDER BY {order}", args, f


@bp.route("/")
def index():
    if request.args.get("seg") == "BTG":
        return _btg_index()
    sql, args, f = _filters()
    rows, pg = paginate(sql, args)
    for r in rows:
        r["unverified"] = jload(r["score_detail"], {}).get("unverified", [])
        r["approach"] = bo_svc.approach(r["last_type"])
    btb = "IFNULL(segment,'BTB') = 'BTB' AND is_deleted = 0"
    stats = {
        "total": qv(f"SELECT COUNT(*) FROM client WHERE {btb} AND status = 'PROSPECT' AND bo_status != 'DROPPED'"),
        "a": qv(f"SELECT COUNT(*) FROM client WHERE {btb} AND status = 'PROSPECT' AND bo_grade = 'A' AND bo_status != 'DROPPED'"),
        "new": qv(f"SELECT COUNT(*) FROM client WHERE {btb} AND status = 'PROSPECT' AND bo_status = 'NEW'"),
        "dup": qv("SELECT COUNT(*) FROM dup_candidate WHERE status = 'PENDING'"),
        "week": qv("SELECT COUNT(*) FROM bo_signal WHERE collected_at >= ?", (str(today() - timedelta(days=7)),)),
        "rebo": qv(f"SELECT COUNT(*) FROM client WHERE {btb} AND rebo_at IS NOT NULL"),
        "btg": qv("SELECT COUNT(*) FROM bid_notice WHERE is_deleted = 0 AND status IN ('NEW','REVIEWING','GO','WATCH')"),
    }
    last = q1("SELECT * FROM sync_log WHERE kind = 'BO_COLLECT' ORDER BY id DESC LIMIT 1")
    return render_template("pages/bo_list.html", rows=rows, pg=pg, f=f, stats=stats, users=users(["SALES", "SALES_LEAD"]),
                           industries=industries(), last=last, seg="BTB")


def _btg_index():
    from ..constants import BID_STATUS
    from ..services import btg as btg_svc
    f = {k: request.args.get(k, "").strip() for k in ("q", "status", "category", "qual", "sort")}
    sql = ("SELECT b.*, c.name AS agency, u.name AS owner_name FROM bid_notice b JOIN client c ON c.id = b.client_id "
           "LEFT JOIN user u ON u.id = b.owner_id WHERE b.is_deleted = 0")
    args = []
    if f["q"]:
        sql += " AND (b.title LIKE ? OR c.name LIKE ? OR b.notice_no LIKE ?)"
        args += [f"%{f['q']}%"] * 3
    if f["status"] in BID_STATUS:
        sql += " AND b.status = ?"
        args.append(f["status"])
    elif f["status"] != "ALL":
        sql += " AND b.status NOT IN ('NO_GO','LOST')"
    if f["category"]:
        sql += " AND b.category = ?"
        args.append(f["category"])
    order = {"deadline": "CASE WHEN b.deadline IS NULL THEN 1 ELSE 0 END, b.deadline", "recent": "b.collected_at DESC"}
    rows, pg = paginate(sql + " ORDER BY " + order.get(f["sort"], "b.score DESC"), args)
    for r in rows:
        r["quals"] = jload(r["quals_json"], [])
        r["tasks"] = jload(r["tasks_json"], [])
        r["qs"] = btg_svc.qual_summary(r["quals"])
        r["unmapped"] = sum(1 for t in r["tasks"] if not t.get("item"))
        d = r["deadline"]
        r["dday"] = (bo_svc.parse_date(d) - today()).days if d else None
    if f["qual"] == "warn":
        rows = [r for r in rows if r["qs"]["UNMET"] or r["qs"]["UNKNOWN"]]
    last = q1("SELECT * FROM sync_log WHERE kind = 'BID_COLLECT' ORDER BY id DESC LIMIT 1")
    return render_template("pages/bid_list.html", rows=rows, pg=pg, f=f, stats=btg_svc.stats(), last=last, seg="BTG")


@bp.route("/export.csv")
def export():
    sql, args, _f = _filters()
    rows = q(sql, args)
    return csv_response(f"BO목록_{today()}.csv",
                        ["고객사ID", "기업명", "산업군", "규모", "BO점수", "등급", "상태", "담당자", "신호수", "최근신호"],
                        [[r["client_code"], r["name"], r["industry"], r["size"], r["bo_score"], r["bo_grade"],
                          BO_STATUS.get(r["bo_status"]), r["owner_name"] or "", r["signal_n"], (r["last_signal"] or "")[:10]]
                         for r in rows])


@bp.route("/collect", methods=["POST"])
@roles_required(*SALES_ROLES)
def collect():
    msg = jobs.collect_bo(session["uid"])
    flash(f"수집 완료 — {msg}", "success")
    return redirect(url_for("bo.index"))


@bp.route("/rescore", methods=["POST"])
@roles_required(*LEAD_ROLES)
def rescore():
    n = bo_svc.rescore_all()
    audit("RESCORE", "client", None, f"{n}건")
    commit()
    flash(f"{n}개 고객사의 BO 점수를 다시 계산했습니다.", "success")
    return redirect(back(url_for("bo.index")))


@bp.route("/template.csv")
def template():
    return csv_response("BO_업로드_템플릿.csv", CSV_HEADER,
                        [["샘플기업(가상)", "123-45-67890", "IT/SW", "중견기업", "외국인 채용", "12", "2027-03-01",
                          "AI 엔지니어 외국인 채용 공고", "채용 사이트", "https://example.invalid/job/1"]])


@bp.route("/upload", methods=["POST"])
@roles_required(*SALES_ROLES)
def upload():
    fs = request.files.get("file")
    if not fs or not fs.filename:
        flash("업로드할 CSV 파일을 선택하세요.", "warning")
        return redirect(url_for("bo.index"))
    raw = fs.read()
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            text = None
    if text is None:
        flash("파일 인코딩을 읽을 수 없습니다. UTF-8 또는 CP949 CSV로 저장해 주세요.", "danger")
        return redirect(url_for("bo.index"))
    reader = csv.DictReader(io.StringIO(text))
    headers = reader.fieldnames or []
    bad = pii_headers(headers)
    if bad:
        flash(f"개인정보로 의심되는 컬럼({', '.join(bad)})이 포함되어 업로드를 거부했습니다. "
              "본 시스템은 고객사 단위 비식별 정보만 저장합니다.", "danger")
        audit("UPLOAD_REJECTED", "bo_signal", None, {"pii_columns": bad})
        commit()
        return redirect(url_for("bo.index"))
    if "기업명" not in headers:
        flash("필수 컬럼 '기업명'이 없습니다. 템플릿을 내려받아 사용하세요.", "danger")
        return redirect(url_for("bo.index"))
    ok = merged = skipped = 0
    for row in reader:
        name = (row.get("기업명") or "").strip()
        if not name:
            skipped += 1
            continue
        pii = find_pii(*row.values())
        if pii:
            flash(f"'{name}' 행에 개인정보({pii})로 의심되는 값이 있어 업로드를 중단했습니다.", "danger")
            get_db_rollback()
            return redirect(url_for("bo.index"))
        st = row.get("신호유형", "").strip()
        info = {
            "company": name, "biz_reg_no": (row.get("사업자등록번호") or "").strip() or None,
            "origin_country": None, "signal_type": TYPE_BY_LABEL.get(st, st if st in SIGNAL_TYPES else "FOREIGN_HIRING"),
            "industry": (row.get("산업군") or "기타").strip(), "size": (row.get("기업규모") or "중소기업").strip(),
            "expected_headcount": to_int(row.get("예상지원인원")), "expected_date": (row.get("예정일") or "").strip() or None,
            "title": (row.get("수요배경") or "")[:80] or f"{name} 수요 신호 (CSV 업로드)",
            "background": row.get("수요배경", ""), "source_name": row.get("출처") or "CSV 업로드",
            "source_url": row.get("출처URL", ""),
        }
        info["direction"] = "OUTBOUND" if info["signal_type"] in ("OVERSEAS_EXPANSION", "EXPAT_DISPATCH") else "INBOUND"
        _cid, created, _d = bo_svc.ingest_signal(info, row, owner_id=session["uid"] if has_role("SALES") else None)
        ok += 1 if created else 0
        merged += 0 if created else 1
    audit("UPLOAD", "bo_signal", None, {"new": ok, "merged": merged, "skipped": skipped})
    commit()
    flash(f"CSV 업로드 완료 — 신규 BO {ok}건, 기존 고객사 통합 {merged}건, 건너뜀 {skipped}건", "success")
    return redirect(url_for("bo.index"))


def get_db_rollback():
    from ..db import get_db
    get_db().rollback()


@bp.route("/new", methods=["GET", "POST"])
@roles_required(*SALES_ROLES)
def new():
    if request.method == "POST":
        fm = request.form
        name = fm.get("name", "").strip()
        if not name:
            flash("기업명을 입력하세요.", "warning")
            return redirect(url_for("bo.new"))
        pii = find_pii(fm.get("background"), fm.get("title"), fm.get("memo"))
        if pii:
            flash(f"개인정보({pii})로 의심되는 값이 있습니다. 고객사 단위 정보만 입력하세요.", "danger")
            return render_template("pages/bo_form.html", fm=fm, industries=industries(), sizes=sizes(), users=users(["SALES", "SALES_LEAD"]))
        info = {"company": name, "biz_reg_no": fm.get("biz_reg_no", "").strip() or None,
                "origin_country": fm.get("origin_country") or None, "signal_type": fm.get("signal_type"),
                "industry": fm.get("industry"), "size": fm.get("size"),
                "expected_headcount": to_int(fm.get("expected_headcount")),
                "expected_date": fm.get("expected_date") or None,
                "title": fm.get("title") or f"{name} 수요 신호 (수동 등록)", "background": fm.get("background", ""),
                "source_name": fm.get("source_name") or "수동 등록", "source_url": fm.get("source_url", ""),
                "direction": fm.get("direction") or "INBOUND"}
        existing, reason = bo_svc.find_existing(name, info["biz_reg_no"])
        cid, created, dups = bo_svc.ingest_signal(info, dict(fm), owner_id=to_int(fm.get("owner_id")) or None)
        if fm.get("memo"):
            update("client", cid, {"memo": fm.get("memo")})
        audit("CREATE", "bo", cid)
        commit()
        if created:
            flash("BO를 등록했습니다." + (f" 유사 기업명 중복 후보 {dups}건이 있습니다." if dups else ""), "success")
        else:
            flash(f"이미 등록된 고객사입니다({reason}). 신호를 기존 고객사 이력에 통합했습니다.", "info")
        return redirect(url_for("bo.detail", cid=cid))
    return render_template("pages/bo_form.html", fm={}, industries=industries(), sizes=sizes(),
                           users=users(["SALES", "SALES_LEAD"]))


@bp.route("/<int:cid>")
def detail(cid):
    c = get_or_404("client", cid)
    if c["merged_into_id"]:
        flash("이 고객사는 다른 고객사로 통합되었습니다.", "info")
        return redirect(url_for("bo.detail", cid=c["merged_into_id"]))
    signals = q("SELECT * FROM bo_signal WHERE client_id = ? ORDER BY collected_at DESC", (cid,))
    history = q("SELECT h.*, u.name AS user_name FROM client_history h LEFT JOIN user u ON u.id = h.user_id "
                "WHERE h.client_id = ? ORDER BY h.at DESC", (cid,))
    dups = q("SELECT d.*, CASE WHEN d.client_a = ? THEN d.client_b ELSE d.client_a END AS other_id FROM dup_candidate d "
             "WHERE d.status = 'PENDING' AND (d.client_a = ? OR d.client_b = ?)", (cid, cid, cid))
    for d in dups:
        d["other"] = q1("SELECT id, name, client_code FROM client WHERE id = ?", (d["other_id"],))
    for s in signals:
        s["verified"] = bo_svc.signal_verified(s)
        s["approach"] = bo_svc.approach(s["signal_type"])
    return render_template("pages/bo_detail.html", c=c, sd=bo_svc.score_detail(c), signals=signals, history=history,
                           dups=dups, users=users(["SALES", "SALES_LEAD"]), industries=industries(), sizes=sizes(),
                           um=user_map())


@bp.route("/signals/<int:sid>/verify", methods=["POST"])
@roles_required(*SALES_ROLES)
def verify_signal(sid):
    sig = q1("SELECT * FROM bo_signal WHERE id = ?", (sid,))
    if not sig:
        abort(404)
    require_client_edit(q1("SELECT * FROM client WHERE id = ?", (sig["client_id"],)))
    cid = bo_svc.verify_signal(sid, session["uid"])
    audit("VERIFY", "bo_signal", sid)
    commit()
    flash(f"출처 확인일을 {today()}로 기록하고 점수를 다시 계산했습니다.", "success")
    return redirect(url_for("bo.detail", cid=cid))


@bp.route("/<int:cid>/rebo-done", methods=["POST"])
@roles_required(*SALES_ROLES)
def rebo_done(cid):
    c = get_or_404("client", cid)
    require_client_edit(c)
    update("client", cid, {"rebo_at": None, "updated_at": now_str()})
    bo_svc.add_history(cid, "REBO_DONE", "후속 BO 검토 완료 — 목록에서 제외")
    audit("REBO_DONE", "client", cid)
    commit()
    flash("후속 BO 검토를 완료 처리했습니다.", "success")
    return redirect(url_for("bo.index", scope="rebo"))


@bp.route("/<int:cid>/edit", methods=["POST"])
@roles_required(*SALES_ROLES)
def edit(cid):
    c = get_or_404("client", cid)
    require_client_edit(c)
    fm = request.form
    if find_pii(fm.get("memo")):
        flash("메모에 개인정보로 의심되는 값이 있습니다.", "danger")
        return redirect(url_for("bo.detail", cid=cid))
    data = {"name": fm.get("name", c["name"]).strip(), "biz_reg_no": fm.get("biz_reg_no") or None,
            "industry": fm.get("industry"), "size": fm.get("size"), "direction": fm.get("direction"),
            "origin_country": fm.get("origin_country") or None, "past_customer": to_int(fm.get("past_customer")),
            "memo": fm.get("memo"), "updated_at": now_str()}
    data["name_normalized"] = bo_svc.normalize_name(data["name"])
    update("client", cid, data)
    bo_svc.rescore_client(cid)
    if data["name"] != c["name"]:
        bo_svc.register_dup_candidates(cid)
    audit("UPDATE", "client", cid, {k: v for k, v in data.items() if c.get(k) != v})
    commit()
    flash("고객사 정보를 저장하고 BO 점수를 다시 계산했습니다.", "success")
    return redirect(back(url_for("bo.detail", cid=cid)))


@bp.route("/<int:cid>/status", methods=["POST"])
@roles_required(*SALES_ROLES)
def status(cid):
    c = get_or_404("client", cid)
    require_client_edit(c)
    st = request.form.get("bo_status")
    owner = request.form.get("owner_id")
    data = {"updated_at": now_str()}
    if st in BO_STATUS and st != "CONVERTED":
        data["bo_status"] = st
    if owner is not None and has_role(*LEAD_ROLES):
        data["owner_id"] = to_int(owner) or None
    elif owner and has_role("SALES") and not c["owner_id"]:
        data["owner_id"] = session["uid"]
    update("client", cid, data)
    if data.get("bo_status") and data["bo_status"] != c["bo_status"]:
        bo_svc.add_history(cid, "STATUS", f"BO 상태 변경: {BO_STATUS.get(c['bo_status'])} → {BO_STATUS.get(st)}")
        if st == "QUALIFIED":
            workflow.create_task("BO_QUALIFIED", data.get("owner_id") or c["owner_id"] or session["uid"], client_id=cid)
    if data.get("owner_id") and data["owner_id"] != c["owner_id"]:
        bo_svc.add_history(cid, "ASSIGN", f"담당자 배정: {user_map().get(data['owner_id'])}")
        workflow.notify(data["owner_id"], "ASSIGN", f"[담당 배정] {c['name']} BO가 배정되었습니다.", f"/bo/{cid}")
    audit("UPDATE", "client", cid, data)
    commit()
    flash("BO 상태·담당자를 저장했습니다.", "success")
    return redirect(back(url_for("bo.detail", cid=cid)))


@bp.route("/bulk", methods=["POST"])
@roles_required(*LEAD_ROLES)
def bulk():
    ids = [to_int(x) for x in request.form.getlist("ids") if to_int(x)]
    owner = to_int(request.form.get("owner_id")) or None
    st = request.form.get("bo_status")
    for cid in ids:
        data = {}
        if owner:
            data["owner_id"] = owner
        if st in ("NEW", "REVIEWING", "QUALIFIED", "DROPPED"):
            data["bo_status"] = st
        if data:
            update("client", cid, data)
            if st == "QUALIFIED":
                workflow.create_task("BO_QUALIFIED", owner or session["uid"], client_id=cid)
    if owner and ids:
        workflow.notify(owner, "ASSIGN", f"[담당 배정] BO {len(ids)}건이 배정되었습니다.", "/bo/?owner=" + str(owner))
    audit("BULK_UPDATE", "client", ",".join(map(str, ids)), {"owner": owner, "status": st})
    commit()
    flash(f"{len(ids)}건을 일괄 처리했습니다.", "success")
    return redirect(back(url_for("bo.index")))


@bp.route("/<int:cid>/convert", methods=["POST"])
@roles_required(*SALES_ROLES)
def convert(cid):
    c = get_or_404("client", cid)
    require_client_edit(c)
    owner = c["owner_id"] or session["uid"]
    if not c["owner_id"]:
        update("client", cid, {"owner_id": owner})
    did = workflow.create_deal(cid, f"{c['name']} 신규 릴로케이션 영업", owner)
    workflow.set_journey(cid, "ANALYSIS")
    bo_svc.add_history(cid, "CONVERT", "BO → 영업 전환 (딜 생성)")
    workflow.create_task("STAGE_NEEDS", owner, client_id=cid, deal_id=did,
                         title="고객사 프로필 입력 및 서비스 큐레이션 실행")
    audit("CONVERT", "client", cid, {"deal": did})
    commit()
    flash("영업 대상으로 전환했습니다. 고객사 프로필을 입력해 분석·큐레이션을 진행하세요.", "success")
    return redirect(url_for("clients.profile", cid=cid))


@bp.route("/duplicates")
def duplicates():
    rows = q("SELECT d.* FROM dup_candidate d WHERE d.status = 'PENDING' ORDER BY d.similarity DESC")
    for d in rows:
        for k in ("client_a", "client_b"):
            c = q1("SELECT c.*, (SELECT COUNT(*) FROM bo_signal s WHERE s.client_id = c.id) AS signal_n, "
                   "u.name AS owner_name FROM client c LEFT JOIN user u ON u.id = c.owner_id WHERE c.id = ?", (d[k],))
            d[k + "_row"] = c
    rows = [d for d in rows if d["client_a_row"] and d["client_b_row"]]
    done = q("SELECT d.*, a.name AS a_name, b.name AS b_name, u.name AS user_name FROM dup_candidate d "
             "JOIN client a ON a.id = d.client_a JOIN client b ON b.id = d.client_b LEFT JOIN user u ON u.id = d.handled_by "
             "WHERE d.status != 'PENDING' ORDER BY d.handled_at DESC LIMIT 30")
    return render_template("pages/bo_duplicates.html", rows=rows, done=done)


@bp.route("/duplicates/<int:did>/resolve", methods=["POST"])
@roles_required(*SALES_ROLES)
def resolve_dup(did):
    d = get_or_404("dup_candidate", did)
    action = request.form.get("action")
    if action == "merge":
        keep = to_int(request.form.get("keep_id"))
        if keep not in (d["client_a"], d["client_b"]):
            abort(400)
        drop = d["client_b"] if keep == d["client_a"] else d["client_a"]
        bo_svc.merge_clients(keep, drop)
        flash("두 고객사를 병합하고 발굴 이력을 통합했습니다.", "success")
    else:
        update("dup_candidate", did, {"status": "DISTINCT", "handled_by": session["uid"], "handled_at": now_str()})
        audit("DUP_DISTINCT", "dup_candidate", did)
        flash("별개 기업으로 처리했습니다.", "info")
    commit()
    return redirect(back(url_for("bo.duplicates")))
