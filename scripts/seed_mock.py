"""가상 데이터 생성 스크립트.

사용법:
    python scripts/seed_mock.py --reset     # DB를 지우고 스키마·기초코드·가상 데이터를 새로 만든다
    python scripts/seed_mock.py --base      # 스키마와 기초코드(사용자·모듈·규칙)만 만든다

난수 시드를 고정해 항상 같은 결과를 만든다. 모든 기업명은 '(가상)' 표기가 붙은 가상 기업이다.
"""
import argparse
import os
import random
import sys
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from werkzeug.security import generate_password_hash  # noqa: E402

from relo import create_app  # noqa: E402
from relo.db import NEW_RULES, commit, ex, init_schema, insert, jdump, q, q1, today, update  # noqa: E402

SEED_PASSWORD = "Relo!2026"  # 가상 데이터 전용 초기 비밀번호 (README 참고, 운영 시 변경)

USERS = [
    ("admin", "시스템관리자", "ADMIN", "경영지원"),
    ("lead01", "한서윤", "SALES_LEAD", "릴로사업팀"),
    ("sales01", "정민재", "SALES", "릴로사업팀"),
    ("sales02", "윤하린", "SALES", "릴로사업팀"),
    ("sales03", "오태경", "SALES", "릴로사업팀"),
    ("sales04", "배지안", "SALES", "릴로사업팀"),
    ("ops01", "신도윤", "OPS", "릴로운영팀"),
    ("ops02", "류채원", "OPS", "릴로운영팀"),
    ("ops03", "문시우", "OPS", "릴로운영팀"),
    ("viewer01", "임조회", "VIEWER", "경영기획"),
]

MODULES = [
    ("IMM", "Immigration", "RELO", "PER_PERSON", 800000, 5, "비자 신청·체류 연장·외국인등록 등 출입국 행정 대행", 1),
    ("LFT", "Look & Feel Trip", "RELO", "PER_CASE", 1500000, 3, "부임 전 사전 답사 (주거·학교·생활 환경 투어)", 2),
    ("HOU", "Housing", "RELO", "PER_CASE", 1200000, 7, "주거 탐색·투어·임대차 계약 지원", 3),
    ("SET", "Settle-in", "RELO", "PER_PERSON", 900000, 3, "계좌·통신·면허·의료·학교 등 초기 정착 지원", 4),
    ("DEP", "Departure", "RELO", "PER_PERSON", 600000, 5, "귀임·출국 시 임대차 해지·공과금 정산 지원", 5),
    ("OUT", "Outbound", "RELO", "PER_PERSON", 1800000, 7, "국내 임직원 해외 파견 비자·주거·정착 지원", 6),
    ("HOT", "Hotline", "RELO", "PER_MONTH", 50000, 1, "다국어 생활 상담·긴급 지원 (인·월 단위)", 7),
    ("MOV", "무빙 (이사)", "MOVING", "PER_CASE", 2500000, 5, "국내외 이사 및 짐 보관 — 무빙사업부 연계", 8),
    ("REC", "부동산케어", "REALESTATE", "PER_CASE", 700000, 5, "임차 주택 관리·하자 대응·계약 갱신 — 부동산사업부 연계", 9),
]

INDUSTRY = [("IT/SW", 15), ("반도체·전자", 15), ("자동차·모빌리티", 15), ("제약·바이오", 15), ("금융", 15),
            ("컨설팅·전문서비스", 15), ("제조", 10), ("유통·소비재", 10), ("에너지·화학", 10), ("기타", 5)]
SIZE = [("대기업", 10), ("외국계 지사", 10), ("중견기업", 7), ("중소기업", 4), ("스타트업", 4)]

RULES = [
    ("w_fit", "30", "BO_SCORE", "BTB 점수 — 서비스 적합성 배점"),
    ("w_urgency", "20", "BO_SCORE", "BTB 점수 — 시급성 배점"),
    ("grade_a", "80", "BO_SCORE", "A등급 기준 점수"),
    ("grade_b", "60", "BO_SCORE", "B등급 기준 점수"),
    ("grade_c", "40", "BO_SCORE", "C등급 기준 점수"),
    ("dup_similarity", "0.85", "BO_SCORE", "중복 후보 기업명 유사도 기준 (0~1)"),
    ("cur_recommend", "60", "CURATION", "모듈 '추천' 기준 점수"),
    ("cur_consider", "40", "CURATION", "모듈 '선택 검토' 기준 점수"),
    ("disc_vol_20", "0.05", "QUOTE", "볼륨 할인율 — 20명 이상"),
    ("disc_vol_50", "0.10", "QUOTE", "볼륨 할인율 — 50명 이상"),
    ("disc_vol_100", "0.15", "QUOTE", "볼륨 할인율 — 100명 이상"),
    ("disc_package", "0.05", "QUOTE", "표준 패키지 할인율"),
    ("disc_long", "0.05", "QUOTE", "장기 계약(24개월 이상) 할인율"),
    ("disc_cap", "0.25", "QUOTE", "총 할인율 상한"),
    ("vat_rate", "0.10", "QUOTE", "부가세율"),
    ("upsell_oos_count", "3", "OPPORTUNITY", "업셀 — 범위 외 반복 요청 횟수 (90일)"),
    ("upsell_usage_pct", "90", "OPPORTUNITY", "업셀 — 수량 증액 기준 이용률(%)"),
    ("renewal_days", "120", "OPPORTUNITY", "재계약 기회 생성 시점 (만료 전 일수)"),
    ("renew_expand", "0.85", "OPPORTUNITY", "재계약 확대 제안 기준 성과 점수"),
    ("renew_keep", "0.65", "OPPORTUNITY", "재계약 유지 제안 기준 성과 점수"),
    ("sim_date", "", "SYSTEM", "기준일 시뮬레이션"),
]

ACT_TEXT = {
    "MEETING": ["인사팀과 외국인 입국 일정 및 정착 지원 범위 논의", "온라인 미팅 — 서비스 소개 및 고객사 현황 청취",
                "현장 미팅 — 주거 지원 기준과 예산 범위 확인"],
    "CALL": ["담당 부서와 통화 — 입국 예정 인원(집계) 및 시기 확인", "제안 일정 조율 통화"],
    "EMAIL": ["서비스 소개 자료 송부", "추가 요청 자료(집계 인원·일정) 회신 받음"],
    "FEEDBACK": ["가족 동반 인원이 많아 학교·정착 지원 강화 요청", "예산 상한 내 패키지 조정 요청",
                 "Housing 투어 횟수 확대 요청 — 범위 외 추가 비용 조건 안내함", "24시간 상담 채널 필요성 강조"],
    "NEGOTIATION": ["계약 기간 12개월 및 월별 정산 조건 협의", "볼륨 할인 적용 범위 협의"],
}


def base_data():
    for u, n, r, t in USERS:
        insert("user", {"username": u, "password_hash": generate_password_hash(SEED_PASSWORD), "name": n, "role": r,
                        "team": t, "is_active": 1})
    for code, name, div, unit, price, sla, desc, sort in MODULES:
        insert("service_module", {"code": code, "name": name, "division": div, "unit_type": unit, "unit_price": price,
                                  "sla_days": sla, "description": desc, "sort": sort})
    for i, (n, s) in enumerate(INDUSTRY):
        insert("code_table", {"grp": "INDUSTRY", "code": n, "name": n, "extra": str(s), "sort": i})
    for i, (n, s) in enumerate(SIZE):
        insert("code_table", {"grp": "SIZE", "code": n, "name": n, "extra": str(s), "sort": i})
    for k, v, g, d in RULES + NEW_RULES:
        insert("rule_config", {"key": k, "value": v, "grp": g, "description": d})
    commit()


def ts(d, h=10, m=0):
    return datetime(d.year, d.month, d.day, h, m).strftime("%Y-%m-%d %H:%M:%S")


def make_profile(rng, c, uid, when):
    sig = q1("SELECT MAX(expected_headcount) AS hc, MAX(signal_type) AS t FROM bo_signal WHERE client_id = ?", (c["id"],))
    hc = max(sig["hc"] or 0, rng.choice([8, 12, 15, 20, 25, 30, 40, 60]))
    direction = c["direction"] or "INBOUND"
    long_ratio = rng.choice([20, 40, 60, 70, 80])
    needs = rng.sample(["VISA", "PRETRIP", "HOUSING", "SETTLE", "SCHOOL", "HOTLINE24", "DEPARTURE"], rng.randint(2, 4))
    if direction != "INBOUND":
        needs.append("OVERSEAS")
    return insert("client_profile", {
        "client_id": c["id"], "direction": direction, "foreign_headcount": hc,
        "new_entry_count": int(hc * rng.choice([0.3, 0.5, 0.8])), "departing_count": int(hc * rng.choice([0, 0.1, 0.2])),
        "outbound_count": int(hc * 0.5) if direction != "INBOUND" else 0,
        "avg_stay_months": rng.choice([6, 12, 18, 24, 36]), "long_stay_ratio": long_ratio,
        "family_ratio": rng.choice([10, 20, 35, 50]), "work_ratio": rng.choice([40, 60, 80, 90]),
        "region_count": rng.randint(1, 5), "budget_band": rng.choice(["LOW", "MID", "MID", "HIGH"]),
        "planned_months": rng.choice([12, 12, 24]), "needs": jdump(needs),
        "note": "고객사 인사팀 상담 내용 기반 집계 정보", "created_by": uid, "created_at": ts(when),
    })


def seed(rng):
    from relo.adapters import bo_source, esrm
    from relo.services import bo as bo_svc
    from relo.services import care, docgen, opportunity, report, workflow
    from relo.services import curation as cur_svc
    from relo.services import quote as quote_svc
    from relo.services.jobs import esrm_payload, log

    t = today()
    sales = [u["id"] for u in q("SELECT id FROM user WHERE role = 'SALES'")]
    lead = q1("SELECT id FROM user WHERE role = 'SALES_LEAD'")["id"]
    ops = [u["id"] for u in q("SELECT id FROM user WHERE role = 'OPS'")]

    # 1) BO 신호 300건 (최근 18개월)
    print("· BO 신호 수집 시뮬레이션 (300건)")
    adapter = bo_source.MockBOSourceAdapter(seed=11)
    dates = sorted(t - timedelta(days=rng.randint(0, 540)) for _ in range(300))
    for d in dates:
        names = [r["name"] for r in q("SELECT name FROM client WHERE is_deleted = 0")]
        raw = adapter.fetch(d, 1, names[-80:])[0]
        info = bo_svc.classify_signal(raw)
        owner = rng.choice(sales) if rng.random() < 0.6 else None
        bo_svc.ingest_signal(info, raw, collected_at=ts(d, rng.randint(8, 18)), owner_id=owner)
    commit()
    clients = q("SELECT * FROM client WHERE is_deleted = 0 ORDER BY bo_score DESC")
    print(f"  고객사 {len(clients)}개, 중복 후보 {q1('SELECT COUNT(*) AS n FROM dup_candidate')['n']}건")
    for c in clients:
        update("client", c["id"], {"bo_status": rng.choices(["NEW", "REVIEWING", "QUALIFIED", "DROPPED"], [45, 25, 20, 10])[0],
                                   "past_customer": 1 if rng.random() < 0.08 else 0})

    # 2) 영업 딜 (상위 고객사 위주)
    print("· 영업 딜·분석·큐레이션·견적·제안서")
    plan = ["WON"] * 30 + ["LEAD"] * 7 + ["CONTACT"] * 8 + ["NEEDS"] * 7 + ["PROPOSAL"] * 7 + ["NEGOTIATION"] * 5 + ["LOST"] * 6
    pool = clients[:75]
    rng.shuffle(pool)
    won_deals = []
    for stage, c in zip(plan, pool):
        owner = c["owner_id"] or rng.choice(sales)
        update("client", c["id"], {"owner_id": owner})
        created = t - timedelta(days=rng.randint(20, 120)) if stage != "WON" else t - timedelta(days=rng.randint(200, 560))
        did = workflow.create_deal(c["id"], f"{c['name']} 릴로케이션 서비스 영업", owner)
        update("deal", did, {"created_at": ts(created), "updated_at": ts(created), "stage_changed_at": ts(created)})
        workflow.set_journey(c["id"], "ANALYSIS")
        bo_svc.add_history(c["id"], "CONVERT", "BO → 영업 전환 (딜 생성)")
        # 활동 이력
        for k in range(rng.randint(2, 5)):
            typ = rng.choice(list(ACT_TEXT))
            when = created + timedelta(days=k * rng.randint(3, 12))
            if when > t:
                break
            insert("activity", {"deal_id": did, "client_id": c["id"], "type": typ, "occurred_at": ts(when, rng.randint(9, 17)),
                                "summary": rng.choice(ACT_TEXT[typ]), "created_by": owner, "created_at": ts(when)})
        if stage in ("LEAD", "CONTACT"):
            if stage == "CONTACT":
                workflow.change_stage(did, "CONTACT", owner)
            continue
        pid = make_profile(rng, c, owner, created + timedelta(days=5))
        cur_id = cur_svc.run_curation(c["id"], pid, owner)
        if stage == "NEEDS":
            workflow.change_stage(did, "CONTACT", owner)
            workflow.change_stage(did, "NEEDS", owner)
            workflow.set_journey(c["id"], "CURATION")
            continue
        update("curation", cur_id, {"status": "CONFIRMED", "confirmed_at": ts(created + timedelta(days=6))})
        cur = q1("SELECT * FROM curation WHERE id = ?", (cur_id,))
        items = q("SELECT * FROM curation_item WHERE curation_id = ?", (cur_id,))
        prof = q1("SELECT * FROM client_profile WHERE id = ?", (pid,))
        pkg = cur["recommended_package"]
        mods = cur_svc.package_modules(pkg, items) or [("IMM", 1, 1), ("SET", 1, 1)]
        hc = prof["foreign_headcount"]
        months = 3 if pkg == "P3M" else prof["planned_months"]
        lines = [{"module_code": m, "headcount": hc, "qty": qty, "months": mon if m != "HOT" else months}
                 for m, qty, mon in mods]
        qid, calc = quote_svc.save_quote(did, c["id"], lines, hc, max(months, 12) if pkg != "P3M" else 3,
                                         pkg if pkg != "CUSTOM" else None, None, owner)
        update("deal", did, {"expected_amount": calc["supply_amount"]})
        for s in ("CONTACT", "NEEDS", "PROPOSAL"):
            workflow.change_stage(did, s, owner)
        doc_id = docgen.generate_proposal(did, owner)
        if stage in ("NEGOTIATION", "WON", "LOST") or rng.random() < 0.4:
            update("quote", qid, {"approval_status": "APPROVED", "reviewer_id": lead, "reviewed_at": ts(created + timedelta(days=10))})
            update("document", doc_id, {"approval_status": "APPROVED", "reviewer_id": lead,
                                        "reviewed_at": ts(created + timedelta(days=10)), "submitted_at": ts(created + timedelta(days=11))})
        elif rng.random() < 0.5:
            update("document", doc_id, {"approval_status": "REVIEW_REQUESTED", "requested_by": owner})
            update("quote", qid, {"approval_status": "REVIEW_REQUESTED"})
        if rng.random() < 0.5:
            docgen.generate_email(did, rng.choice(["FIRST_CONTACT", "PROPOSAL_SEND", "THANKS"]), owner)
        if stage == "PROPOSAL":
            continue
        workflow.change_stage(did, "NEGOTIATION", owner)
        if stage == "LOST":
            workflow.change_stage(did, "LOST", owner, rng.choice(["예산 미확보", "경쟁사 선정", "사업 계획 연기"]))
            continue
        if stage == "WON":
            won_deals.append((did, c, created))
    commit()

    # 3) 계약 (수주 딜) + ESRM 케이스
    print("· 계약·인수인계·ESRM 케이스 생성")
    esrm_ad = esrm.MockESRMAdapter(seed=5)
    for i, (did, c, created) in enumerate(won_deals):
        owner = q1("SELECT owner_id FROM deal WHERE id = ?", (did,))["owner_id"]
        ctid = workflow.change_stage(did, "WON", owner)
        qt = quote_svc.latest_quote(did)
        months = 24 if (qt and qt["months"] >= 24) else 12
        if i < 5:   # 만료 임박 시나리오
            start = t - timedelta(days=365 - rng.randint(20, 85))
            months = 12
        else:
            start = created + timedelta(days=rng.randint(25, 45))
        start = start.replace(day=1)
        end_m = start.month - 1 + months
        end = start.replace(year=start.year + end_m // 12, month=end_m % 12 + 1) - timedelta(days=1)
        if start >= t:
            start = (t - timedelta(days=40)).replace(day=1)
            end = start.replace(year=start.year + 1) - timedelta(days=1)
        update("contract", ctid, {"start_date": str(start), "end_date": str(end), "ops_owner_id": ops[i % len(ops)],
                                  "created_at": ts(start - timedelta(days=10))})
        update("deal", did, {"close_date": str(start - timedelta(days=10)), "updated_at": ts(start - timedelta(days=10))})
        doc_id, hid = docgen.generate_handover(ctid, owner)
        update("document", doc_id, {"approval_status": "APPROVED", "reviewer_id": lead})
        update("handover", hid, {"confirmed": 1, "confirmed_at": ts(start - timedelta(days=5)), "confirmed_by": ops[i % len(ops)]})
        update("contract", ctid, {"status": "ACTIVE", "esrm_synced_at": ts(start - timedelta(days=3))})
        update("client", c["id"], {"status": "ACTIVE", "journey": "CARE"})
        log("ESRM_EXPORT", "ACCEPTED", 1, f"계약 전송 (초기 데이터)", esrm_payload(ctid))
        ex("UPDATE task SET status = 'DONE', done_at = ? WHERE contract_id = ? OR deal_id = ?", (ts(start), ctid, did))
        ct = q1("SELECT * FROM contract WHERE id = ?", (ctid,))
        scopes = q("SELECT * FROM contract_scope WHERE contract_id = ?", (ctid,))
        cases = esrm.generate_cases(ct, scopes, start, min(end, t), esrm_ad.rng, 1, t)
        for cs in cases:
            insert("esrm_case", cs)
        # 만료된 계약: 절반은 재계약
        if end < t:
            if rng.random() < 0.6:
                new_id = workflow.renew_contract(ctid, 12, owner)
                nct = q1("SELECT * FROM contract WHERE id = ?", (new_id,))
                d2, h2 = docgen.generate_handover(new_id, owner)
                update("handover", h2, {"confirmed": 1, "confirmed_at": ts(end), "confirmed_by": ops[i % len(ops)]})
                update("document", d2, {"approval_status": "APPROVED", "reviewer_id": lead})
                update("contract", new_id, {"status": "ACTIVE", "created_at": ts(end - timedelta(days=20))})
                update("client", c["id"], {"status": "ACTIVE", "journey": "CARE"})
                nscopes = q("SELECT * FROM contract_scope WHERE contract_id = ?", (new_id,))
                ncases = esrm.generate_cases(nct, nscopes, end + timedelta(days=1), min(end + timedelta(days=365), t),
                                             esrm_ad.rng, 1, t)
                for cs in ncases:
                    insert("esrm_case", cs)
            else:
                update("contract", ctid, {"status": "EXPIRED"})
                update("client", c["id"], {"status": "CHURNED", "journey": "CARE"})
    commit()
    print(f"  계약 {q1('SELECT COUNT(*) AS n FROM contract')['n']}건, ESRM 케이스 {q1('SELECT COUNT(*) AS n FROM esrm_case')['n']}건")

    # 4) 리포트
    print("· 결과 리포트·특이사항·추가 영업 기회")
    pe = t.replace(day=1) - timedelta(days=1)
    ps = pe.replace(day=1)
    ppe = ps - timedelta(days=1)
    pps = ppe.replace(day=1)
    for i, ct in enumerate(q("SELECT * FROM contract WHERE status = 'ACTIVE' AND start_date <= ?", (str(pps),))):
        rid = report.generate(ct["id"], "MONTHLY", pps, ppe, ct["ops_owner_id"])
        update("report", rid, {"approval_status": "APPROVED", "reviewer_id": lead, "submitted_at": ts(ppe + timedelta(days=8)),
                               "created_at": ts(ppe + timedelta(days=4))})
        if i % 2 == 0:
            rid = report.generate(ct["id"], "MONTHLY", ps, pe, ct["ops_owner_id"])
            update("report", rid, {"approval_status": "REVIEW_REQUESTED", "requested_by": ct["ops_owner_id"]})
    for ct in q("SELECT * FROM contract WHERE status = 'ACTIVE' LIMIT 4"):
        qm = (t.month - 1) // 3 * 3 + 1
        qe = t.replace(month=qm, day=1) - timedelta(days=1)
        qs = (qe.replace(day=1) - timedelta(days=62)).replace(day=1)
        if ct["start_date"] <= str(qs):
            report.generate(ct["id"], "QUARTERLY", qs, qe, ct["ops_owner_id"])
    commit()

    # 5) 특이사항·기회·알림
    care.refresh_contract_status()
    n1 = care.detect_anomalies()
    n2 = opportunity.scan()
    care.report_due_alerts()
    care.task_due_alerts()
    workflow.check_no_reply()

    # 6) BTG 가상 공고 + 출처 확인 일부 + 시연 시나리오 A/B
    print("· BTG 가상 공고·시연 시나리오 A/B")
    from relo.adapters import bid_source
    from relo.services import btg as btg_svc
    from relo.services import demo
    ex("UPDATE bo_signal SET verified_at = date(collected_at, '+1 day') WHERE id % 5 < 2")
    ba = bid_source.MockBidSourceAdapter(seed=7)
    for i, raw in enumerate(ba.fetch(t, 8)):
        owner = sales[i % len(sales)] if i % 3 else None
        bid_id = btg_svc.ingest_notice(raw, owner_id=owner, collected_at=ts(t - timedelta(days=rng.randint(0, 20))))
        if bid_id and i % 2 == 0:
            update("bid_notice", bid_id, {"verified_at": str(t - timedelta(days=1)), "status": "REVIEWING"})
    demo.create_all()
    bo_svc.rescore_all()
    btg_svc.rescore_all()
    print(f"  BTG 공고 {q1('SELECT COUNT(*) AS n FROM bid_notice')['n']}건")
    print(f"  특이사항 {n1}건, 추가 영업 기회 {n2}건")
    # 스케줄러가 기동 직후 중복 실행하지 않도록 작업 상태 기록
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for job in ("BO_COLLECT", "ESRM_SYNC", "ALERT_SCAN", "OPP_SCAN", "AUTO_REPORT"):
        insert("job_state", {"job": job, "last_run": now, "last_result": "초기 데이터 생성 시 실행"})
    log("BO_COLLECT", "OK", 300, "초기 가상 데이터 생성 (300건)")
    commit()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="DB 파일을 삭제하고 새로 생성")
    ap.add_argument("--base", action="store_true", help="기초 코드만 생성 (가상 업무 데이터 제외)")
    args = ap.parse_args()
    app = create_app(start_scheduler=False)
    db_path = app.config["DATABASE"]
    if args.reset:
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(db_path + suffix):
                os.remove(db_path + suffix)
    with app.app_context():
        init_schema()
        if q1("SELECT COUNT(*) AS n FROM user")["n"]:
            print("이미 데이터가 있습니다. 초기화하려면 --reset 옵션을 사용하세요.")
            return
        base_data()
        print("· 기초 코드 생성 완료 (사용자·서비스 모듈·규칙)")
        if not args.base:
            seed(random.Random(42))
        print(f"완료: {db_path}")
        print(f"초기 계정: admin / lead01 / sales01~04 / ops01~03 / viewer01 - 비밀번호 {SEED_PASSWORD}")


if __name__ == "__main__":
    main()
