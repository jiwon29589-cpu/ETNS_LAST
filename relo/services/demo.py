"""시연 시나리오 A(민간·A테크)·B(공공·B국제교류기관) — 모두 가상 고객·가상 수치.

각 단계의 완료 여부는 실제 데이터에서 계산한다. '다음 단계 자동 진행'은 같은 서비스 함수를 호출해
화면에서 클릭하는 것과 같은 결과를 만든다. '데모 초기화'는 두 시나리오 데이터만 지우고 처음 상태로 되돌린다.
"""
from datetime import timedelta

from ..db import ex, insert, jdump, now_str, q, q1, qv, today, update
from . import bo as bo_svc
from . import btg as btg_svc

A_CODE, B_CODE = "CL-DEMO-A", "CL-DEMO-B"
B_NOTICE = "DEMO-B-001"


def _ts(d, h=10):
    return f"{d} {h:02d}:00:00"


# ------------------------------------------------------------------ 생성
def create_a():
    t = today()
    owner = q1("SELECT id FROM user WHERE username = 'sales01'")
    cid = insert("client", {
        "client_code": A_CODE, "name": "A테크(가상)", "name_normalized": bo_svc.normalize_name("A테크(가상)"),
        "industry": "IT/SW", "size": "중견기업", "segment": "BTB", "direction": "INBOUND", "status": "PROSPECT",
        "owner_id": owner["id"] if owner else None, "bo_status": "NEW",
        "memo": "시연 시나리오 A — 가상 고객, 실제 고객·수치 아님", "created_at": now_str(), "updated_at": now_str(),
    })
    insert("bo_signal", {
        "client_id": cid, "signal_type": "FOREIGN_HIRING", "title": "AI 연구소 외국인 엔지니어 12명 신규 채용 (가상)",
        "background": "글로벌 R&D 확대로 외국인 엔지니어 12명 채용 공고. 입사 후 초기정착 3개월 지원 필요 (가상 공고).",
        "expected_headcount": 12, "expected_date": str((t.replace(day=1) + timedelta(days=40)).replace(day=1)),
        "source_name": "가상 채용 공고", "source_url": "https://example.invalid/jobs/a-tech-ai",
        "collected_at": _ts(t - timedelta(days=2), 9), "raw_json": jdump({"demo": "A"}),
    })
    bo_svc.add_history(cid, "DISCOVERED", "시연 시나리오 A — 가상 채용 신호 수집")
    bo_svc.rescore_client(cid)
    return cid


def create_b():
    t = today()
    owner = q1("SELECT id FROM user WHERE username = 'sales02'")
    cid = insert("client", {
        "client_code": B_CODE, "name": "B국제교류기관(가상)", "name_normalized": bo_svc.normalize_name("B국제교류기관(가상)"),
        "industry": "공공기관", "size": "공공기관", "segment": "BTG", "direction": "INBOUND", "status": "PROSPECT",
        "owner_id": owner["id"] if owner else None, "bo_status": "NEW",
        "memo": "시연 시나리오 B — 가상 기관, 실제 기관·수치 아님", "created_at": now_str(), "updated_at": now_str(),
    })
    bo_svc.add_history(cid, "DISCOVERED", "시연 시나리오 B — 가상 공고 발주 기관")
    btg_svc.ingest_notice({
        "notice_no": B_NOTICE, "agency": "B국제교류기관(가상)",
        "title": "외국인 초청 연수생 30명 생활지원·문화교류 운영 용역 (가상)", "category": "외국인 초청",
        "budget": 360_000_000, "period_months": 12, "headcount": 30, "deadline": str(t + timedelta(days=16)),
        "url": "https://example.invalid/bid/demo-b-001", "source": "가상 나라장터 공고",
        "tasks": ["외국인 초청 연수생 출입국·체류 지원", "숙소 운영 및 입주 지원", "생활지원 (계좌·통신·의료 안내)",
                  "문화체험 프로그램 운영", "성과교류회 개최", "다국어 상담 창구 운영", "결과보고서 및 증빙 제출",
                  "참가자 안전관리 계획 수립"],
        "quals": [("중소기업 확인서", "MET"), ("직접생산확인증명", "MET"),
                  ("유사 사업 수행 실적 (최근 3년 2건 이상)", "UNKNOWN")],
    }, owner_id=owner["id"] if owner else None, collected_at=_ts(t - timedelta(days=1), 9))
    return cid


def create_all():
    return create_a(), create_b()


# ------------------------------------------------------------------ 초기화
def _ids(sql, args=()):
    return [r["id"] for r in q(sql, args)]


def _in(ids):
    return "(" + ",".join(str(int(i)) for i in ids) + ")" if ids else "(NULL)"


def delete_client_data(cid):
    cts = _ids("SELECT id FROM contract WHERE client_id = ?", (cid,))
    deals = _ids("SELECT id FROM deal WHERE client_id = ?", (cid,))
    quotes = _ids("SELECT id FROM quote WHERE client_id = ?", (cid,))
    curs = _ids("SELECT id FROM curation WHERE client_id = ?", (cid,))
    docs = _ids("SELECT id FROM document WHERE client_id = ?", (cid,))
    ex(f"DELETE FROM deliverable WHERE contract_id IN {_in(cts)}")
    ex(f"DELETE FROM contract_scope WHERE contract_id IN {_in(cts)}")
    ex(f"DELETE FROM contract_history WHERE contract_id IN {_in(cts)}")
    ex(f"DELETE FROM handover WHERE contract_id IN {_in(cts)} OR document_id IN {_in(docs)}")
    for table in ("esrm_case", "anomaly", "report", "opportunity", "task", "activity", "client_history",
                  "bid_notice"):
        ex(f"DELETE FROM {table} WHERE client_id = ?", (cid,))
    ex(f"DELETE FROM quote_item WHERE quote_id IN {_in(quotes)}")
    ex(f"DELETE FROM document WHERE id IN {_in(docs)}")
    ex(f"DELETE FROM contract WHERE id IN {_in(cts)}")
    ex(f"DELETE FROM quote WHERE id IN {_in(quotes)}")
    ex(f"DELETE FROM deal WHERE id IN {_in(deals)}")
    ex(f"DELETE FROM curation_item WHERE curation_id IN {_in(curs)}")
    ex(f"DELETE FROM curation WHERE id IN {_in(curs)}")
    ex("DELETE FROM client_profile WHERE client_id = ?", (cid,))
    ex("DELETE FROM bo_signal WHERE client_id = ?", (cid,))
    ex("DELETE FROM dup_candidate WHERE client_a = ? OR client_b = ?", (cid, cid))
    ex("DELETE FROM client WHERE id = ?", (cid,))


def reset(which=("A", "B")):
    for code, fn in ((A_CODE, create_a), (B_CODE, create_b)):
        if code[-1] not in which:
            continue
        c = q1("SELECT id FROM client WHERE client_code = ?", (code,))
        if c:
            delete_client_data(c["id"])
        fn()


# ------------------------------------------------------------------ 상태
def _a():
    c = q1("SELECT * FROM client WHERE client_code = ?", (A_CODE,))
    if not c:
        return None, {}
    d = {"c": c}
    d["signal"] = q1("SELECT * FROM bo_signal WHERE client_id = ? AND signal_type = 'FOREIGN_HIRING' ORDER BY id LIMIT 1", (c["id"],))
    d["deal"] = q1("SELECT * FROM deal WHERE client_id = ? AND is_deleted = 0 ORDER BY id LIMIT 1", (c["id"],))
    d["profile"] = q1("SELECT * FROM client_profile WHERE client_id = ? ORDER BY id DESC LIMIT 1", (c["id"],))
    d["cur"] = q1("SELECT * FROM curation WHERE client_id = ? ORDER BY id DESC LIMIT 1", (c["id"],))
    d["doc"] = q1("SELECT * FROM document WHERE client_id = ? AND doc_type = 'PROPOSAL' AND is_deleted = 0 "
                  "ORDER BY id DESC LIMIT 1", (c["id"],))
    d["ct"] = q1("SELECT * FROM contract WHERE client_id = ? AND is_deleted = 0 ORDER BY id DESC LIMIT 1", (c["id"],))
    d["cases"] = qv("SELECT COUNT(*) FROM esrm_case WHERE client_id = ?", (c["id"],))
    d["done"] = qv("SELECT COUNT(*) FROM esrm_case WHERE client_id = ? AND status = 'DONE'", (c["id"],))
    d["oos"] = qv("SELECT COUNT(*) FROM esrm_case WHERE client_id = ? AND in_scope = 0", (c["id"],))
    d["report"] = q1("SELECT * FROM report WHERE client_id = ? ORDER BY id DESC LIMIT 1", (c["id"],))
    d["opp"] = q1("SELECT * FROM opportunity WHERE client_id = ? AND module_code = 'HOT' ORDER BY id LIMIT 1", (c["id"],))
    return c, d


def steps_a():
    c, d = _a()
    if not c:
        return []
    cid = c["id"]
    ct = d["ct"]
    return [
        ("BO 카드에서 채용 신호 확인", "BO Radar에서 A테크 카드의 채용 신호(12명)·점수 근거를 보고 출처를 확인합니다.",
         bool(d["signal"] and d["signal"]["verified_at"]), f"/bo/{cid}"),
        ("상담 정보 입력", "영업 전환 후 고객사 프로필(외국인 12명, 초기정착 3개월, 필요 서비스)을 입력합니다.",
         bool(d["profile"]), f"/clients/{cid}/profile"),
        ("서비스 추천 확인", "Immigration·Housing·Settle-in 추천과 근거, 필수/선택/보류 구분을 확인합니다.",
         bool(d["cur"]), f"/clients/{cid}/curation"),
        ("범위 수정·제안 승인", "담당자가 Hotline을 보류하는 등 범위를 수정하고 견적·제안서를 팀장 승인받습니다.",
         bool(d["doc"] and d["doc"]["approval_status"] == "APPROVED"), f"/deals/{d['deal']['id']}" if d["deal"] else f"/bo/{cid}"),
        ("계약 확정", "수주 처리 → 인수인계 확인 → 계약 활성화. 인계 체크리스트와 ESRM 연결 키가 만들어집니다.",
         bool(ct and ct["status"] == "ACTIVE"), f"/contracts/{ct['id']}" if ct else "/contracts"),
        ("모의 ESRM 갱신", "ESRM 모의 동기화 → 20건 중 18건 완료, 범위 외 요청 4건(전체 20건에 포함).",
         d["cases"] >= 20, f"/care/{cid}"),
        ("리포트·Hotline 추가 제안", "완료율 90%와 반복 생활 문의를 리포트로 확인하고 Hotline 추가 제안을 후속 BO로 재등록합니다.",
         bool(d["report"] and c["rebo_at"]), f"/reports/{d['report']['id']}" if d["report"] else f"/care/{cid}"),
    ], d


def _b():
    b = q1("SELECT * FROM bid_notice WHERE notice_no = ?", (B_NOTICE,))
    return btg_svc.bid(b["id"]) if b else None


def steps_b():
    b = _b()
    if not b:
        return []
    p = btg_svc.progress(b["contract_id"]) if b["contract_id"] else {"done": 0, "total": 0, "pct": 0}
    doc = q1("SELECT * FROM document WHERE client_id = ? AND doc_type = 'BID_PROPOSAL' AND is_deleted = 0 "
             "ORDER BY id DESC LIMIT 1", (b["client_id"],))
    rpt = q1("SELECT * FROM document WHERE client_id = ? AND doc_type = 'BID_REPORT' AND is_deleted = 0 "
             "ORDER BY id DESC LIMIT 1", (b["client_id"],))
    nxt = q1("SELECT * FROM bid_notice WHERE parent_id = ? AND is_deleted = 0", (b["id"],))
    unmapped = sum(1 for t in b["tasks"] if not t.get("item"))
    unknown = sum(1 for x in b["quals"] if x["status"] == "UNKNOWN")
    ctl = f"/btg/contracts/{b['contract_id']}" if b["contract_id"] else f"/btg/{b['id']}"
    return [
        ("자격·마감 검토", "가상 공고 원문을 확인하고 필수 자격(유사 실적 '미확인')과 마감일을 검토합니다.",
         bool(b["verified_at"]) and unknown == 0, f"/btg/{b['id']}"),
        ("필수 과업 대응표", "공고 요구사항을 수행 항목과 매핑합니다. 미매핑 과업(안전관리)은 경고됩니다.",
         unmapped == 0, f"/btg/{b['id']}"),
        ("수행안 작성", "생활지원·문화체험·성과교류회 수행안이 담긴 제안 지원 초안을 만듭니다.", bool(doc),
         f"/documents/{doc['id']}" if doc else f"/btg/{b['id']}"),
        ("참여 확정·가상 낙찰", "담당자가 참여를 확정하고 결과를 '가상 낙찰'로 기록하면 계약·산출물 일정이 생깁니다.",
         b["status"] == "WON" or bool(b["contract_id"]), f"/btg/{b['id']}"),
        ("모의 실적 갱신", "계획 10개 산출물 중 8개 완료 → 검수 대비 진행률 80%와 미완료 목록 확인.",
         p["done"] >= 8, ctl),
        ("결과보고 초안", "동일 데이터로 정량 성과·증빙 목록이 담긴 결과보고 초안을 만듭니다.", bool(rpt),
         f"/documents/{rpt['id']}" if rpt else ctl),
        ("차기 공고 확인 일정", "차기 유사 공고 확인 일정을 BTG 검토 목록과 할 일에 등록합니다.", bool(nxt),
         f"/btg/{nxt['id']}" if nxt else ctl),
    ], b


# ------------------------------------------------------------------ 다음 단계 자동 진행
def advance_a(uid):
    from . import curation as cur_svc
    from . import docgen, jobs, opportunity, quote as quote_svc, report as report_svc, workflow
    steps, d = steps_a()
    idx = next((i for i, s in enumerate(steps) if not s[2]), None)
    if idx is None:
        return "시나리오 A의 모든 단계가 완료되었습니다."
    c = d["c"]
    owner = c["owner_id"] or uid
    lead = q1("SELECT id FROM user WHERE role = 'SALES_LEAD' LIMIT 1")["id"]
    if idx == 0:
        bo_svc.verify_signal(d["signal"]["id"], uid)
        return "1단계: 채용 신호 출처 확인을 기록했습니다."
    if idx == 1:
        if not d["deal"]:
            workflow.create_deal(c["id"], f"{c['name']} 신규 릴로케이션 영업", owner)
            update("client", c["id"], {"bo_status": "QUALIFIED"})
            workflow.set_journey(c["id"], "ANALYSIS")
            bo_svc.add_history(c["id"], "CONVERT", "BO → 영업 전환 (딜 생성)")
        insert("client_profile", {
            "client_id": c["id"], "direction": "INBOUND", "foreign_headcount": 12, "new_entry_count": 12,
            "departing_count": 0, "outbound_count": 0, "avg_stay_months": 6, "long_stay_ratio": 20, "family_ratio": 10,
            "work_ratio": 100, "region_count": 2, "budget_band": "MID", "planned_months": 3,
            "needs": jdump(["VISA", "HOUSING", "SETTLE"]), "note": "시연 A — 상담 집계 정보 (가상)",
            "created_by": owner, "created_at": now_str()})
        return "2단계: 영업 전환과 상담 정보(프로필) 입력을 마쳤습니다."
    if idx == 2:
        cur_svc.run_curation(c["id"], d["profile"]["id"], owner)
        workflow.set_journey(c["id"], "CURATION")
        return "3단계: 서비스 큐레이션을 실행했습니다."
    if idx == 3:
        deal = d["deal"]
        ex("UPDATE curation_item SET is_selected = CASE WHEN module_code IN ('IMM','HOU','SET') AND is_cross_sell = 0 "
           "THEN 1 ELSE 0 END WHERE curation_id = ?", (d["cur"]["id"],))
        update("curation", d["cur"]["id"], {"status": "CONFIRMED", "confirmed_at": now_str(),
                                            "adjust_note": "담당자 수정: Hotline 보류 (계약 후 이용 패턴 확인)"})
        lines = [{"module_code": m, "headcount": 12, "qty": 1, "months": 1} for m in ("IMM", "HOU", "SET")]
        qid, calc = quote_svc.save_quote(deal["id"], c["id"], lines, 12, 3, None, "시연 A", owner)
        update("deal", deal["id"], {"expected_amount": calc["supply_amount"]})
        for s in ("CONTACT", "NEEDS", "PROPOSAL"):
            workflow.change_stage(deal["id"], s, owner)
        doc_id = docgen.generate_proposal(deal["id"], owner)
        update("quote", qid, {"approval_status": "APPROVED", "reviewer_id": lead, "reviewed_at": now_str()})
        update("document", doc_id, {"approval_status": "APPROVED", "reviewer_id": lead, "reviewed_at": now_str()})
        return "4단계: 범위(Immigration·Housing·Settle-in)를 확정하고 견적·제안서 승인을 기록했습니다."
    if idx == 4:
        deal = d["deal"]
        workflow.change_stage(deal["id"], "NEGOTIATION", owner)
        ctid = workflow.change_stage(deal["id"], "WON", owner)
        doc_id, hid = docgen.generate_handover(ctid, owner)
        ct = q1("SELECT * FROM contract WHERE id = ?", (ctid,))
        s = today()
        update("contract", ctid, {"start_date": str(s - timedelta(days=30)),
                                  "end_date": str(s - timedelta(days=30) + timedelta(days=91))})
        update("document", doc_id, {"approval_status": "APPROVED", "reviewer_id": lead})
        update("handover", hid, {"confirmed": 1, "confirmed_at": now_str(), "confirmed_by": ct["ops_owner_id"]})
        workflow.activate_contract(ctid, uid)
        jobs.esrm_export(ctid, uid)
        return "5단계: 계약 확정 — 인수인계 확인, 계약 활성화, ESRM 연결 키(계약 데이터) 전송을 기록했습니다."
    if idx == 5:
        return jobs.esrm_sync(uid, d["ct"]["id"])
    if idx == 6:
        ct = d["ct"]
        rid = report_svc.generate(ct["id"], "MONTHLY", str(today() - timedelta(days=30)), str(today()), uid)
        opportunity.scan(ct["id"])
        opp = q1("SELECT * FROM opportunity WHERE contract_id = ? AND module_code = 'HOT' ORDER BY id LIMIT 1", (ct["id"],))
        note = (opp["title"] if opp else "Hotline 추가") + " — 근거: 완료율 90%, 반복 생활 문의 4건(범위 외)"
        insert("bo_signal", {"client_id": c["id"], "signal_type": "EXISTING_DEMAND", "title": "[후속 BO] Hotline 추가 제안",
                             "background": note, "source_name": f"결과 리포트 #{rid}", "source_url": f"/reports/{rid}",
                             "collected_at": now_str(), "verified_at": str(today()), "verified_by": uid})
        update("client", c["id"], {"rebo_at": now_str(), "rebo_note": note, "bo_status": "REVIEWING"})
        bo_svc.rescore_client(c["id"])
        return "7단계: 리포트 초안을 만들고 Hotline 추가 제안을 후속 BO로 재등록했습니다."
    return ""


def advance_b(uid):
    steps, b = steps_b()
    idx = next((i for i, s in enumerate(steps) if not s[2]), None)
    if idx is None:
        return "시나리오 B의 모든 단계가 완료되었습니다."
    if idx == 0:
        quals = [dict(x, status="MET", note="실적증명서 2건 확인 (가상)") if x["status"] == "UNKNOWN" else x
                 for x in b["quals"]]
        update("bid_notice", b["id"], {"verified_at": str(today())})
        btg_svc.save_review(b["id"], quals, b["tasks"])
        return "1단계: 공고 원문 확인, 유사 실적 자격 확인(미확인 → 확인)을 기록했습니다."
    if idx == 1:
        tasks = [dict(t, item=t.get("item") or "SET", method=t.get("method") or "안전관리 계획서 별도 작성")
                 for t in b["tasks"]]
        btg_svc.save_review(b["id"], b["quals"], tasks)
        return "2단계: 미매핑 과업(안전관리)을 생활정착 지원 항목에 매핑해 대응표를 완성했습니다."
    if idx == 2:
        btg_svc.generate_proposal(b["id"], uid)
        return "3단계: 제안 지원 초안(대응표·목차·일정·예산 검토·체크리스트)을 만들었습니다."
    if idx == 3:
        if b["status"] not in ("GO", "SUBMITTED"):
            btg_svc.decide(b["id"], "GO", "시연 B — 참여 확정", uid)
        btg_svc.award(b["id"], b["budget"], uid)
        return "4단계: 참여 확정과 가상 낙찰을 기록하고 계약·산출물 일정을 만들었습니다."
    if idx == 4:
        ok, msg = btg_svc.mock_perf_sync(b["contract_id"], user_id=uid)
        return msg
    if idx == 5:
        btg_svc.generate_final_report(b["contract_id"], uid)
        return "6단계: 결과보고 초안을 만들었습니다."
    if idx == 6:
        ct = q1("SELECT end_date FROM contract WHERE id = ?", (b["contract_id"],))
        btg_svc.register_next_bid(b["contract_id"], ct["end_date"], uid)
        return "7단계: 차기 유사 공고 확인 일정을 등록했습니다."
    return ""
