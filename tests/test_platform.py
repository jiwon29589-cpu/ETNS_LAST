"""통합 테스트: 가상 데이터로 주요 화면과 검수 시나리오(AC)를 확인한다.

실행: python -m pytest -q   (scripts/seed_mock.py 로 만든 DB를 임시 폴더에 복사해 사용)
"""
import io
import os
import re
import shutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from config import TestConfig  # noqa: E402
from relo import create_app  # noqa: E402

SEED_DB = os.path.join(ROOT, "instance", "relo.db")
PW = "Relo!2026"


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    if not os.path.exists(SEED_DB):
        pytest.skip("먼저 python scripts/seed_mock.py --reset 을 실행하세요.")
    tmp = tmp_path_factory.mktemp("db")
    db = str(tmp / "relo.db")
    shutil.copy(SEED_DB, db)
    if TestConfig.DATABASE_URL:
        # Supabase test 스키마를 시드 DB로 다시 채운다 (운영 public 스키마는 건드리지 않음)
        import subprocess
        subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "migrate_sqlite_to_pg.py"), "--schema", "test"],
                       check=True, capture_output=True)

    class Cfg(TestConfig):
        DATABASE = db
        LOG_DIR = str(tmp / "logs")
        BACKUP_DIR = str(tmp / "backups")
    return create_app(Cfg, start_scheduler=False)


def login(app, username):
    c = app.test_client()
    r = c.get("/login")
    tok = re.search(r'name="csrf_token" value="([0-9a-f]+)"', r.get_data(as_text=True)).group(1)
    r = c.post("/login", data={"username": username, "password": PW, "csrf_token": tok})
    assert r.status_code == 302, "로그인 실패"
    # 로그인 시 세션이 새로 만들어지므로 토큰을 다시 받는다
    r = c.get("/tasks")
    c.tok = re.search(r'name="csrf-token" content="([0-9a-f]+)"', r.get_data(as_text=True)).group(1)
    return c


def post(c, url, data=None, **kw):
    data = dict(data or {})
    data["csrf_token"] = c.tok
    return c.post(url, data=data, **kw)


def q1(app, sql, args=()):
    from relo.db import q1 as _q1
    with app.app_context():
        return _q1(sql, args)


PAGES = ["/", "/clients/", "/bo/", "/bo/duplicates", "/deals/", "/deals/?view=list", "/documents", "/contracts",
         "/care/", "/care/anomalies", "/reports/", "/opportunities/", "/tasks", "/approvals", "/notifications",
         "/admin/jobs", "/admin/rules", "/admin/modules", "/admin/codes", "/admin/users", "/admin/audit",
         "/admin/trash", "/api/dashboard/metrics", "/bo/export.csv", "/clients/export.csv", "/bo/template.csv"]


def test_pages_render(app):
    c = login(app, "admin")
    for p in PAGES:
        r = c.get(p)
        assert r.status_code == 200, p


def test_detail_pages_render(app):
    c = login(app, "admin")
    cl = q1(app, "SELECT id FROM client WHERE status = 'ACTIVE' LIMIT 1")
    pr = q1(app, "SELECT id FROM client WHERE status = 'PROSPECT' LIMIT 1")
    deal = q1(app, "SELECT id FROM deal WHERE stage = 'NEGOTIATION' LIMIT 1")
    qt = q1(app, "SELECT id, deal_id FROM quote LIMIT 1")
    doc = q1(app, "SELECT id FROM document WHERE doc_type = 'PROPOSAL' LIMIT 1")
    ho = q1(app, "SELECT id FROM document WHERE doc_type = 'HANDOVER' LIMIT 1")
    ct = q1(app, "SELECT id FROM contract WHERE status = 'ACTIVE' LIMIT 1")
    rp = q1(app, "SELECT id FROM report LIMIT 1")
    op = q1(app, "SELECT id FROM opportunity LIMIT 1")
    for url in [f"/clients/{cl['id']}", f"/bo/{pr['id']}", f"/clients/{cl['id']}/profile", f"/clients/{cl['id']}/curation",
                f"/deals/{deal['id']}", f"/deals/{deal['id']}/quotes/new", f"/deals/{qt['deal_id']}/quotes/{qt['id']}",
                f"/documents/{doc['id']}", f"/documents/{ho['id']}", f"/contracts/{ct['id']}", f"/care/{cl['id']}",
                f"/reports/{rp['id']}", f"/opportunities/{op['id']}", f"/api/esrm/contracts/{ct['id']}"]:
        r = c.get(url)
        assert r.status_code == 200, url


def test_ac01_collect_and_score(app):
    c = login(app, "sales01")
    before = q1(app, "SELECT COUNT(*) AS n FROM bo_signal")["n"]
    r = post(c, "/bo/collect")
    assert r.status_code == 302
    after = q1(app, "SELECT COUNT(*) AS n FROM bo_signal")["n"]
    assert after > before
    assert q1(app, "SELECT COUNT(*) AS n FROM client WHERE bo_grade IS NULL AND is_deleted = 0")["n"] == 0


def test_ac02_merge_duplicates(app):
    c = login(app, "lead01")
    d = q1(app, "SELECT * FROM dup_candidate WHERE status = 'PENDING' LIMIT 1")
    if not d:
        pytest.skip("중복 후보 없음")
    r = post(c, f"/bo/duplicates/{d['id']}/resolve", {"action": "merge", "keep_id": d["client_a"]})
    assert r.status_code == 302
    assert q1(app, "SELECT merged_into_id FROM client WHERE id = ?", (d["client_b"],))["merged_into_id"] == d["client_a"]
    assert q1(app, "SELECT COUNT(*) AS n FROM bo_signal WHERE client_id = ?", (d["client_b"],))["n"] == 0


def test_ac03_rescore_after_weight_change(app):
    c = login(app, "lead01")
    before = q1(app, "SELECT SUM(bo_score) AS s FROM client WHERE is_deleted = 0")["s"]
    post(c, "/admin/rules", {"w_fit": "60", "w_demand": "25", "w_urgency": "15"})
    after = q1(app, "SELECT SUM(bo_score) AS s FROM client WHERE is_deleted = 0")["s"]
    assert before != after
    post(c, "/admin/rules", {"w_fit": "40", "w_demand": "35", "w_urgency": "25"})


def test_full_sales_flow(app):
    """AC-04~09: 프로필→큐레이션→견적→제안서→승인→수주→인수인계→활성화→ESRM 전송"""
    sales = login(app, "sales02")
    lead = login(app, "lead01")
    ops_c = login(app, "ops01")
    cl = q1(app, "SELECT * FROM client WHERE status = 'PROSPECT' AND bo_status != 'DROPPED' AND owner_id IS NULL LIMIT 1")
    cid = cl["id"]
    assert post(sales, f"/bo/{cid}/convert").status_code == 302
    deal = q1(app, "SELECT * FROM deal WHERE client_id = ? ORDER BY id DESC", (cid,))
    r = post(sales, f"/clients/{cid}/profile", {"direction": "INBOUND", "foreign_headcount": 30, "new_entry_count": 25,
                                                "departing_count": 3, "avg_stay_months": 24, "long_stay_ratio": 70,
                                                "family_ratio": 40, "work_ratio": 80, "region_count": 4,
                                                "budget_band": "HIGH", "planned_months": 12,
                                                "needs": ["HOUSING", "SETTLE", "HOTLINE24"]})
    assert r.status_code == 302
    cur = q1(app, "SELECT * FROM curation WHERE client_id = ? ORDER BY id DESC", (cid,))
    assert q1(app, "SELECT COUNT(*) AS n FROM curation_item WHERE curation_id = ?", (cur["id"],))["n"] == 9
    post(sales, f"/clients/{cid}/curation/{cur['id']}/save", {"selected": ["IMM", "HOU", "SET", "HOT"], "action": "confirm"})
    assert q1(app, "SELECT status FROM curation WHERE id = ?", (cur["id"],))["status"] == "CONFIRMED"
    assert sales.get(f"/deals/{deal['id']}/quotes/new").status_code == 200
    import json
    lines = [{"module_code": "IMM", "headcount": 30, "qty": 1, "months": 1},
             {"module_code": "HOT", "headcount": 30, "qty": 1, "months": 12}]
    r = post(sales, f"/deals/{deal['id']}/quotes", {"lines_json": json.dumps(lines), "headcount": 30, "months": 12})
    assert r.status_code == 302
    qt = q1(app, "SELECT * FROM quote WHERE deal_id = ? ORDER BY id DESC", (deal["id"],))
    # 800,000*30 + 50,000*30*12 = 42,000,000, 볼륨 5% → 39,900,000
    assert qt["subtotal"] == 42_000_000 and qt["supply_amount"] == 39_900_000
    post(sales, f"/deals/{deal['id']}/proposal/new")
    doc = q1(app, "SELECT * FROM document WHERE deal_id = ? AND doc_type = 'PROPOSAL' ORDER BY id DESC", (deal["id"],))
    pdf_draft = sales.get(f"/documents/{doc['id']}/pdf")
    assert pdf_draft.status_code == 200 and pdf_draft.data[:4] == b"%PDF"
    # 검토 요청 전 문서는 승인할 수 없음 (DRAFT → REVIEW_REQUESTED → APPROVED)
    post(lead, f"/review/document/{doc['id']}/decide", {"action": "approve"})
    assert q1(app, "SELECT approval_status FROM document WHERE id = ?", (doc["id"],))["approval_status"] == "DRAFT"
    post(sales, f"/review/document/{doc['id']}/request")
    # 검토 요청 중에는 수정 불가
    post(sales, f"/documents/{doc['id']}/save", {"title": "변경 시도", "sec_title": ["x"], "sec_body": ["y"]})
    assert q1(app, "SELECT title FROM document WHERE id = ?", (doc["id"],))["title"] != "변경 시도"
    post(sales, f"/review/quote/{qt['id']}/request")
    assert post(sales, f"/review/document/{doc['id']}/decide", {"action": "approve"}).status_code == 403
    post(lead, f"/review/document/{doc['id']}/decide", {"action": "approve"})
    post(lead, f"/review/quote/{qt['id']}/decide", {"action": "approve"})
    assert q1(app, "SELECT approval_status FROM document WHERE id = ?", (doc["id"],))["approval_status"] == "APPROVED"
    # AC-07 칸반 단계 변경 + 후속 업무
    r = sales.post(f"/api/deals/{deal['id']}/stage", json={"stage": "NEGOTIATION"}, headers={"X-CSRFToken": sales.tok})
    assert r.get_json()["ok"]
    assert q1(app, "SELECT COUNT(*) AS n FROM task WHERE deal_id = ? AND rule_code = 'STAGE_NEGOTIATION'", (deal["id"],))["n"] == 1
    # AC-08 수주 → 계약 초안 + 인수인계
    r = sales.post(f"/api/deals/{deal['id']}/stage", json={"stage": "WON"}, headers={"X-CSRFToken": sales.tok})
    ct = q1(app, "SELECT * FROM contract WHERE deal_id = ?", (deal["id"],))
    assert ct and ct["amount"] == 39_900_000 and ct["status"] == "DRAFT"
    post(sales, f"/contracts/{ct['id']}/status", {"action": "activate"})
    assert q1(app, "SELECT status FROM contract WHERE id = ?", (ct["id"],))["status"] == "DRAFT"  # 인수인계 전 불가
    ho = q1(app, "SELECT * FROM handover WHERE contract_id = ?", (ct["id"],))
    assert ho, "수주 처리만으로 인수인계서가 자동 생성되어야 함"
    ops_id = ct["ops_owner_id"]
    ops_user = q1(app, "SELECT username FROM user WHERE id = ?", (ops_id,))["username"]
    oc = login(app, ops_user)
    post(oc, f"/handovers/{ho['id']}/confirm")
    post(sales, f"/contracts/{ct['id']}/status", {"action": "activate"})
    assert q1(app, "SELECT status FROM contract WHERE id = ?", (ct["id"],))["status"] == "ACTIVE"
    # AC-09 ESRM 전송
    post(sales, f"/contracts/{ct['id']}/esrm-export")
    assert q1(app, "SELECT esrm_synced_at FROM contract WHERE id = ?", (ct["id"],))["esrm_synced_at"]
    payload = sales.get(f"/api/esrm/contracts/{ct['id']}").get_json()["data"]
    assert payload["contract_id"] == ct["contract_code"] and "name" not in str(payload.keys())


def test_ac10_esrm_sync_and_anomalies(app):
    c = login(app, "ops01")
    assert post(c, "/care/sync").status_code == 302
    assert q1(app, "SELECT COUNT(*) AS n FROM sync_log WHERE kind = 'ESRM_SYNC'")["n"] >= 1
    codes = {r for r in [x["rule_code"] for x in _all(app, "SELECT DISTINCT rule_code FROM anomaly")]}
    assert {"DELAY", "OUT_OF_SCOPE", "REPEAT"} <= codes


def _all(app, sql):
    from relo.db import q
    with app.app_context():
        return q(sql)


def test_ac11_sim_date_expiry_alert(app):
    c = login(app, "admin")
    ct = q1(app, "SELECT * FROM contract WHERE status IN ('ACTIVE','EXPIRING') ORDER BY end_date DESC LIMIT 1")
    from datetime import date, timedelta
    sim = (date.fromisoformat(ct["end_date"]) - timedelta(days=89)).isoformat()
    post(c, "/admin/jobs", {"job": "SIM_DATE", "sim_date": sim})
    post(c, "/admin/jobs", {"job": "ALERT_SCAN"})
    post(c, "/admin/jobs", {"job": "OPP_SCAN"})
    assert q1(app, "SELECT status FROM contract WHERE id = ?", (ct["id"],))["status"] == "EXPIRING"
    assert q1(app, "SELECT COUNT(*) AS n FROM notification WHERE ref_key LIKE ?", (f"EXP:{ct['id']}:90:%",))["n"] >= 1
    assert q1(app, "SELECT COUNT(*) AS n FROM opportunity WHERE ref_key = ?", (f"REN:{ct['id']}",))["n"] == 1
    post(c, "/admin/jobs", {"job": "SIM_DATE", "sim_date": ""})


def test_ac12_report_pdf(app):
    c = login(app, "ops02")
    ct = q1(app, "SELECT id FROM contract WHERE status IN ('ACTIVE','EXPIRING') LIMIT 1")
    post(c, "/reports/generate", {"contract_id": ct["id"], "period_type": "QUARTERLY"})
    rp = q1(app, "SELECT * FROM report ORDER BY id DESC LIMIT 1")
    r = c.get(f"/reports/{rp['id']}/pdf")
    assert r.status_code == 200 and r.data[:4] == b"%PDF"


def test_ac13_opportunity_proposal(app):
    c = login(app, "lead01")
    op = q1(app, "SELECT * FROM opportunity WHERE status = 'OPEN' LIMIT 1")
    r = post(c, f"/opportunities/{op['id']}/proposal")
    assert r.status_code == 302
    assert q1(app, "SELECT status FROM opportunity WHERE id = ?", (op["id"],))["status"] == "IN_PROGRESS"
    assert q1(app, "SELECT COUNT(*) AS n FROM document WHERE opportunity_id = ?", (op["id"],))["n"] == 1


def test_ac14_filters(app):
    c = login(app, "viewer01")
    r = c.get("/clients/?industry=IT/SW&contract=ACTIVE&module=IMM")
    assert r.status_code == 200
    assert c.get("/clients/export.csv?industry=IT/SW").status_code == 200


def test_ac15_viewer_forbidden(app):
    c = login(app, "viewer01")
    assert post(c, "/bo/collect").status_code == 403
    assert post(c, "/tasks/new", {"title": "x"}).status_code == 403


def test_ac16_pii_csv_rejected(app):
    c = login(app, "sales01")
    data = "기업명,담당자 연락처\n테스트(가상),010-1234-5678\n".encode("utf-8")
    before = q1(app, "SELECT COUNT(*) AS n FROM client")["n"]
    r = post(c, "/bo/upload", {"file": (io.BytesIO(data), "x.csv")}, content_type="multipart/form-data",
             follow_redirects=True)
    assert "개인정보" in r.get_data(as_text=True)
    assert q1(app, "SELECT COUNT(*) AS n FROM client")["n"] == before


def test_csrf_required(app):
    c = login(app, "admin")
    assert c.post("/bo/collect").status_code == 400


def test_audit_immutable(app):
    import sqlite3
    errors = (sqlite3.DatabaseError,)
    if app.config.get("DATABASE_URL"):
        import psycopg
        errors += (psycopg.Error,)
    with app.app_context():
        from relo.db import get_db
        with pytest.raises(errors):
            get_db().execute("DELETE FROM audit_log")


def test_sales_cannot_write_other_owners_client(app):
    """NFR-S-04: 영업 담당자는 다른 담당자의 고객사 딜·문서·계약을 수정할 수 없다."""
    d = q1(app, "SELECT d.id, d.client_id, c.owner_id FROM deal d JOIN client c ON c.id = d.client_id "
                "JOIN user u ON u.id = c.owner_id WHERE u.username != 'sales01' AND d.is_deleted = 0 LIMIT 1")
    c = login(app, "sales01")
    assert post(c, f"/deals/{d['id']}/activities", {"summary": "권한 없는 기록", "type": "CALL"}).status_code == 403
    assert post(c, f"/deals/{d['id']}/proposal/new").status_code == 403
    doc = q1(app, "SELECT id FROM document WHERE client_id = ? AND is_deleted = 0 LIMIT 1", (d["client_id"],))
    if doc:
        assert post(c, f"/documents/{doc['id']}/delete").status_code == 403
    ct = q1(app, "SELECT ct.id FROM contract ct JOIN client cl ON cl.id = ct.client_id JOIN user u ON u.id = cl.owner_id "
                 "WHERE u.username != 'sales01' AND ct.is_deleted = 0 LIMIT 1")
    if ct:
        assert post(c, f"/contracts/{ct['id']}/status", {"action": "terminate"}).status_code == 403
