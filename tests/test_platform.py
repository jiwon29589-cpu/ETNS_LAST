"""RELO Sales Intelligence (PRD v2) 인수 시나리오 테스트.

임시 SQLite에 seed_v2 가상 데이터를 만들어 검증한다.
"""
import io
import os
import sys
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DATABASE_URL"] = ""

from relo import create_app  # noqa: E402
from relo.db import q, q1, qv  # noqa: E402


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    import config
    db = str(tmp_path_factory.mktemp("db") / "relo.db")

    class T(config.TestConfig):
        DATABASE = db
        DATABASE_URL = None
        SESSION_COOKIE_SECURE = False
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import seed_v2
    a = create_app(T, start_scheduler=False)
    orig = seed_v2.create_app
    seed_v2.create_app = lambda *x, **k: a
    try:
        seed_v2.main()
    finally:
        seed_v2.create_app = orig
    return a


def login(app, username):
    c = app.test_client()
    with app.app_context():
        u = q1("SELECT * FROM user WHERE username = ?", (username,))
    with c.session_transaction() as s:
        s.update(uid=u["id"], role=u["role"], name=u["name"], username=username, _csrf="t")
    return c


def post(c, url, **data):
    data["csrf_token"] = "t"
    return c.post(url, data=data)


def test_all_pages_no_server_error(app):
    with app.app_context():
        bos = [r["id"] for r in q("SELECT id FROM bo")]
        docs = [r["id"] for r in q("SELECT id FROM sales_doc")]
    urls = ["/", "/bo/", "/bo/?type=BTG", "/bo/?type=FOLLOWUP", "/bo/new?bo_type=BTG", "/bo/parse", "/bo/upload",
            "/pipeline", "/clients/", "/docs/", "/approvals", "/followup/", "/tasks", "/admin/rules", "/admin/modules",
            "/admin/capabilities", "/admin/links", "/admin/settings", "/admin/jobs", "/admin/trash"]
    urls += [f"/bo/{b}?tab={t}" for b in bos[:4] for t in ("overview", "fit", "curation", "biz", "cross", "sales",
                                                                 "docs_in", "docs_ex", "history")]
    urls += [f"/docs/{d}" for d in docs] + [f"/docs/{d}/compare" for d in docs]
    for user in ("admin", "sales01", "approver01", "viewer01"):
        c = login(app, user)
        for u in urls:
            assert c.get(u).status_code < 500, (user, u)


def test_unknown_values_are_not_zero(app):
    """미확정 단가·인원은 0원이 아니라 확인 필요, 예상 매출 미확정."""
    with app.app_context():
        b = q1("SELECT * FROM bo WHERE title LIKE '%주재원 지원%'")
        e = q1("SELECT * FROM bo_estimate WHERE bo_id = ? ORDER BY version DESC", (b["id"],))
        assert e["unconfirmed_count"] > 0
        assert b["expected_revenue"] is None


def test_btg_rank_states(app):
    with app.app_context():
        unmet = q1("SELECT rank_status FROM bo WHERE notice_no = 'R26BK00104'")
        unknown = q1("SELECT rank_status FROM bo WHERE notice_no = 'R26BK00102'")
        closed = q1("SELECT rank_status FROM bo WHERE notice_no = 'R26BK00099'")
    assert unmet["rank_status"] == "EXCLUDED"
    assert unknown["rank_status"] == "HOLD"
    assert closed["rank_status"] == "CLOSED"


def test_btg_budget_is_not_revenue(app):
    with app.app_context():
        b = q1("SELECT * FROM bo WHERE notice_no = 'R26BK00102'")
        assert b["budget"] and b["proposal_amount"] is None
        from relo.si import biz
        from relo.si import bo as bo_svc
        a = biz.analyze(bo_svc.get(b["id"]))
        assert a["revenue"] is None and a["margin"] is None and "산정 불가" in a["note"]


def test_excluded_bo_cannot_go(app):
    c = login(app, "admin")
    with app.app_context():
        bid = q1("SELECT id FROM bo WHERE notice_no = 'R26BK00104'")["id"]
    post(c, f"/bo/{bid}/stage", stage="GO", reason="")
    with app.app_context():
        assert q1("SELECT stage FROM bo WHERE id = ?", (bid,))["stage"] != "GO"


def test_external_doc_has_no_internal_info(app):
    from relo.si import docs
    with app.app_context():
        for d in q("SELECT id FROM sales_doc WHERE audience = 'EXTERNAL'"):
            dd = docs.get(d["id"])
            assert not docs.confidential_hits(dd["sections"]), dd["doc_no"]


def test_doc_new_version_after_approval_and_compare(app):
    from relo.si import docs
    with app.app_context():
        d = q1("SELECT * FROM sales_doc WHERE status = 'APPROVED'")
        n_before = qv("SELECT COUNT(*) FROM sales_doc_version WHERE doc_id = ?", (d["id"],))
        secs = docs.get(d["id"])["sections"]
    c = login(app, "admin")
    data = {"title": d["title"], "sec_title": [s["title"] for s in secs],
            "sec_body": [s["body"] + ("\n추가 수정" if i == 0 else "") for i, s in enumerate(secs)], "csrf_token": "t"}
    c.post(f"/docs/{d['id']}/save", data=data)
    with app.app_context():
        d2 = q1("SELECT * FROM sales_doc WHERE id = ?", (d["id"],))
        assert d2["status"] == "WRITING" and d2["version"] == d["version"] + 1
        assert d2["approved_version"] == d["approved_version"]
        assert qv("SELECT COUNT(*) FROM sales_doc_version WHERE doc_id = ?", (d["id"],)) == n_before + 1
    r = c.get(f"/docs/{d['id']}/compare")
    assert "추가 수정" in r.get_data(as_text=True)


def test_review_roles_and_revision_comment(app):
    with app.app_context():
        d = q1("SELECT id FROM sales_doc WHERE status = 'REVIEW_REQUESTED'")
    sales = login(app, "sales01")
    assert post(sales, f"/docs/{d['id']}/action", action="start_review").status_code == 403
    lead = login(app, "lead01")
    post(lead, f"/docs/{d['id']}/action", action="start_review")
    post(lead, f"/docs/{d['id']}/action", action="request_revision", comment="")
    with app.app_context():
        assert q1("SELECT status FROM sales_doc WHERE id = ?", (d["id"],))["status"] == "IN_REVIEW"


def test_viewer_cannot_post(app):
    v = login(app, "viewer01")
    with app.app_context():
        bid = q1("SELECT id FROM bo")["id"]
    assert post(v, f"/bo/{bid}/analyze").status_code == 403


def test_parse_notice_text_rule_based(app):
    from relo.si import intake
    with app.app_context():
        out, found, neg = intake.parse_notice_text(
            "공고번호: R26BK00999\n사업명: 외국인 연구원 정착지원\n추정가격 1.5억원\n50명 내외, 8개월\n입찰 마감 2027-01-15\n"
            "외국인 채용 계획 없음")
    assert out["notice_no"] == "R26BK00999" and out["budget"] == 150_000_000
    assert out["headcount"] == 50 and out["period_months"] == 8 and out["deadline"] == "2027-01-15"
    assert "외국인 채용" in neg


def test_csv_upload_blocks_pii_and_flags_errors(app):
    from relo.si import intake
    with app.app_context():
        with pytest.raises(ValueError):
            intake.parse_csv("유형,고객사명,사업명,연락처\nBTB,A,B,010-1234-5678\n".encode())
        rows, _ = intake.parse_csv("유형,고객사명,사업명,예상인원\n민간,(가상) 새회사,정착 지원,abc\nXYZ,,,\n".encode())
    assert rows[0]["errors"] and rows[1]["errors"]


def test_ssrf_guard_blocks_internal(app):
    from relo.si import discover
    for url in ("http://127.0.0.1/", "http://localhost/", "http://169.254.169.254/latest", "file:///etc/passwd",
                "http://10.0.0.1/", "http://example.com:8080/", "http://user:pw@example.com/"):
        with pytest.raises(discover.FetchError):
            discover.check_url(url)


def test_docx_export_is_valid_zip(app):
    c = login(app, "admin")
    with app.app_context():
        did = q1("SELECT id FROM sales_doc")["id"]
    r = c.get(f"/docs/{did}/docx")
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert "word/document.xml" in z.namelist()


def test_rule_change_bumps_version_and_rescores(app):
    c = login(app, "admin")
    with app.app_context():
        v0 = int(float(q1("SELECT value FROM rule_config WHERE key = 'rule_version'")["value"]))
    post(c, "/admin/rules", btb_fit="35")
    with app.app_context():
        assert int(float(q1("SELECT value FROM rule_config WHERE key = 'rule_version'")["value"])) == v0 + 1
        assert qv("SELECT COUNT(*) FROM rule_history") >= 1


def test_audit_log_immutable(app):
    from relo.db import ex
    with app.app_context():
        with pytest.raises(Exception):
            ex("DELETE FROM audit_log")


# ---- 이력 기반 예측·캘린더·결과 표준화 ----
def test_new_pages_and_exports(app):
    c = login(app, "lead01")
    for u in ("/calendar", "/calendar?view=list", "/calendar?ym=2027-02", "/forecast", "/team", "/watch",
              "/bo/?type=ALL&new=1", "/bo/export.csv", "/docs/?export=1", "/calendar/export.csv"):
        assert c.get(u).status_code == 200, u
    assert login(app, "sales01").get("/team").status_code == 403
    csv = c.get("/bo/export.csv?type=ALL").get_data(as_text=True)
    assert "최초 발굴일" in csv and "확인 필요" in csv


def test_new_badge_by_discovered_date(app):
    from datetime import timedelta
    from relo.db import today
    with app.app_context():
        n = qv("SELECT COUNT(*) FROM bo WHERE is_deleted = 0 AND status != 'CLOSED' AND discovered_at >= ?",
               (str(today() - timedelta(days=7)),))
    html = login(app, "admin").get("/bo/?type=ALL&new=1").get_data(as_text=True)
    assert html.count(">NEW</span>") == n


def test_predictions_have_basis_and_confidence(app):
    from relo.si import bo as bo_svc
    from relo.si import predict
    with app.test_request_context():
        bid = qv("SELECT b.id FROM bo b JOIN client c ON c.id = b.client_id WHERE c.name = '(가상) 한국과학기술진흥원'")
        b = bo_svc.get(bid)
        est = predict.estimate(b)
        assert est["n"] >= 2 and est["same_client"] and est["basis"] and 0 < est["confidence"] <= 90
        assert est["budget"]["min"] <= est["budget"]["mid"] <= est["budget"]["max"]
        nx = predict.next_notice(b["client_name"])
        assert nx and nx["n"] == 3 and 300 <= nx["cycle_days"] <= 400 and nx["prep_from"] < nx["predicted"]
        lk = predict.win_likelihood(b)
        assert 0 < lk["pct"] < 100 and lk["factors"]
        fc = predict.forecasts(365)
        assert fc == sorted(fc, key=lambda f: f["predicted"])
    html = login(app, "admin").get(f"/bo/{bid}").get_data(as_text=True)
    assert "과거 이력 기반 추정" in html and "추정 · 신뢰도" in html and "확정" in html


def test_lost_requires_standard_reason_and_feeds_history(app):
    c = login(app, "admin")
    with app.app_context():
        bid = qv("SELECT id FROM bo WHERE bo_type = 'BTG' AND status != 'CLOSED' AND rank_status != 'EXCLUDED' "
                 "ORDER BY id DESC")
        btb = qv("SELECT id FROM bo WHERE bo_type = 'BTB' AND status != 'CLOSED' ORDER BY id DESC")
        before = qv("SELECT COUNT(*) FROM sales_history")
    post(c, f"/bo/{bid}/stage", stage="LOST", reason="가격 차이")
    with app.app_context():
        assert q1("SELECT stage FROM bo WHERE id = ?", (bid,))["stage"] != "LOST"
    post(c, f"/bo/{bid}/stage", stage="LOST", reason="가격 차이", fail_reason="PRICE", winner="(가상) 경쟁사",
         win_amount="12000000")
    with app.app_context():
        b = q1("SELECT * FROM bo WHERE id = ?", (bid,))
        assert b["result"] == "LOST" and b["fail_reason"] == "PRICE" and b["winner"] == "(가상) 경쟁사"
        h = q1("SELECT * FROM sales_history WHERE bo_id = ?", (bid,))
        assert h and h["result"] == "LOST" and h["fail_reason"] == "PRICE"
        assert qv("SELECT COUNT(*) FROM sales_history") == before + 1
    post(c, f"/bo/{btb}/stage", stage="CLOSED", reason="경쟁사 선정", fail_reason="COMPETITOR")
    with app.app_context():
        assert q1("SELECT result FROM sales_history WHERE bo_id = ?", (btb,))["result"] == "LOST"


def test_keyword_watch_notifies_on_new_bo(app):
    from relo.si import bo as bo_svc
    c = login(app, "sales02")
    post(c, "/watch", keyword="극지연구")
    with app.test_request_context():
        uid = qv("SELECT id FROM user WHERE username = 'sales02'")
        bo_svc.create({"bo_type": "BTB", "client_name": "(가상) 극지연구센터", "title": "극지연구 인력 정착 지원",
                       "discovered_at": "2026-12-01"}, uid)
        assert qv("SELECT COUNT(*) FROM notification WHERE user_id = ? AND title LIKE '%극지연구%'", (uid,)) == 1
