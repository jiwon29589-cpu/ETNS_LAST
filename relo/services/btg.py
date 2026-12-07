"""BTG 공공기관 BO: 공고 탐색, 참여 가능성 검토, 적합도 평가, 과업 큐레이션, 제안 지원, 수행·검수, 후속 BO.

시스템은 자동 입찰·가격 제출·낙찰 예측을 하지 않는다. 참여 확정과 결과 기록은 담당자가 직접 처리한다.
"""
from datetime import timedelta

from ..constants import BTG_TASK_ITEMS, QUAL_STATUS
from ..db import (audit, cfgf, current_uid, insert, jdump, jload, now_str, parse_date, q, q1, qv, today, update)
from . import bo as bo_svc
from .workflow import create_task, next_code, notify

# 과업 요구사항 문구 → 수행 항목 자동 매핑 (담당자가 대응표에서 수정)
TASK_KEYWORDS = [
    ("IMM", ["비자", "출입국", "체류", "입국", "외국인등록"]),
    ("HOU", ["숙소", "주거", "숙박", "기숙"]),
    ("SET", ["생활", "정착", "계좌", "의료", "통신", "보험"]),
    ("HOT", ["상담", "통역", "긴급", "핫라인", "콜센터"]),
    ("CUL", ["문화", "체험", "견학", "투어", "관광"]),
    ("EXC", ["교류회", "성과", "행사", "네트워킹", "포럼", "워크숍"]),
    ("EDU", ["한국어", "교육", "오리엔테이션", "적응"]),
    ("RPT", ["보고", "증빙", "결과물", "만족도 조사", "정산"]),
]
CORE_CATEGORIES = {"외국인 초청", "생활정착", "출입국 지원"}

# 수행 항목별 표준 산출물 (산출물·검수 일정 초안)
DELIVERABLES = {
    "IMM": ["출입국·체류 지원 실적 보고"],
    "HOU": ["숙소 배정·입주 확인서"],
    "SET": ["생활정착 지원 완료 보고"],
    "HOT": ["다국어 상담 운영 보고 (상반기)", "다국어 상담 운영 보고 (하반기)"],
    "CUL": ["문화체험 프로그램 결과 보고"],
    "EXC": ["성과교류회 운영 결과 보고"],
    "EDU": ["적응 교육 이수 현황"],
    "RPT": [],
}


def auto_map(req):
    low = (req or "").lower()
    for code, words in TASK_KEYWORDS:
        if any(w in low for w in words):
            return code
    return None


def bid(bid_id):
    b = q1("SELECT * FROM bid_notice WHERE id = ?", (bid_id,))
    if b:
        b["quals"] = jload(b["quals_json"], [])
        b["tasks"] = jload(b["tasks_json"], [])
        b["sd"] = jload(b["score_detail"], {})
        b["proposal"] = jload(b["proposal_json"], {})
    return b


def qual_summary(quals):
    return {k: sum(1 for x in quals if x.get("status") == k) for k in QUAL_STATUS}


def warnings(b):
    """참여 검토 경고: 자격 미충족·미확인, 미매핑 과업, 마감 임박."""
    out = []
    qs = qual_summary(b["quals"])
    if qs["UNMET"]:
        names = ", ".join(x["name"] for x in b["quals"] if x["status"] == "UNMET")
        out.append(("danger", f"필수 자격 미충족 {qs['UNMET']}건 ({names}) — 검토 보류 권고"))
    if qs["UNKNOWN"]:
        names = ", ".join(x["name"] for x in b["quals"] if x["status"] == "UNKNOWN")
        out.append(("warning", f"자격 미확인 {qs['UNKNOWN']}건 ({names}) — 담당자 확인 요청 필요. 점수와 별도로 판단하세요."))
    unmapped = [t["req"] for t in b["tasks"] if not t.get("item")]
    if unmapped:
        out.append(("warning", f"수행 항목 미매핑 과업 {len(unmapped)}건: {', '.join(unmapped)}"))
    dl = parse_date(b["deadline"])
    if dl:
        left = (dl - today()).days
        if left < 0:
            out.append(("secondary", "제출 마감이 지났습니다."))
        elif left <= 3:
            out.append(("danger", f"제출 마감 D-{left}"))
    if not b.get("verified_at"):
        out.append(("info", "공고 원문(출처) 확인 전입니다. 공고 링크에서 내용을 확인한 뒤 '공고 확인'을 눌러 주세요."))
    return out


def compute_score(b):
    """BTG 적합도 (가설, 100점): 과업 적합성 40 + 운영 역량 25 + 수익성 검토 20 + 준비 가능성 15.
    자격 미확인·미충족은 점수에 섞지 않고 별도로 경고한다."""
    t = today()
    tasks = b["tasks"]
    detail = []
    mapped = [x for x in tasks if x.get("item")]
    cov = len(mapped) / len(tasks) if tasks else 0
    detail.append(("T", "과업 매핑률", f"{len(mapped)}/{len(tasks)}건", round(cov * 30, 1), 30))
    detail.append(("T", "핵심 분야 일치", b["category"] or "-", 10 if b["category"] in CORE_CATEGORIES else 5, 10))
    hc = b["headcount"] or 0
    detail.append(("O", "지원 규모 대비 운영 가능", f"{hc}명" if hc else "미확인",
                   15 if 0 < hc <= 50 else 10 if 0 < hc <= 100 else 5 if hc else 3, 15))
    core = [x for x in mapped if x["item"] in ("IMM", "HOU", "SET", "HOT", "EDU", "RPT")]
    detail.append(("O", "자체 수행 가능 항목 비율", f"{len(core)}/{len(mapped) or 0}건",
                   round(len(core) / len(mapped) * 10, 1) if mapped else 0, 10))
    months = b["period_months"] or 12
    per = (b["budget"] or 0) / max(hc, 1) / months if hc else 0
    detail.append(("P", "1인·월 예산", f"{per / 10000:,.0f}만원" if per else "미확인",
                   20 if per >= 100_0000 else 14 if per >= 60_0000 else 8 if per >= 30_0000 else 3 if per else 0, 20))
    dl = parse_date(b["deadline"])
    left = (dl - t).days if dl else None
    detail.append(("R", "제출까지 남은 기간", f"D-{left}" if left is not None and left >= 0 else ("마감" if dl else "미확인"),
                   15 if left is not None and left >= 14 else 10 if left is not None and left >= 7
                   else 5 if left is not None and left >= 3 else 0, 15))
    base = {"T": 40, "O": 25, "P": 20, "R": 15}
    weights = {"T": cfgf("g_task", 40), "O": cfgf("g_ops", 25), "P": cfgf("g_profit", 20), "R": cfgf("g_ready", 15)}
    wsum = sum(weights.values()) or 100
    sec = {k: 0.0 for k in base}
    for g, _l, _v, s, _m in detail:
        sec[g] += s
    sections = {k: round(sec[k] / base[k] * weights[k] * 100 / wsum, 1) for k in base}
    total = round(min(sum(sections.values()), 100), 1)
    grade = ("A" if total >= cfgf("grade_a", 80) else "B" if total >= cfgf("grade_b", 60)
             else "C" if total >= cfgf("grade_c", 40) else "D")
    return total, grade, {
        "items": [{"group": g, "label": l, "value": v, "score": s, "max": m} for g, l, v, s, m in detail],
        "sections": sections, "weights": {k: round(weights[k] * 100 / wsum, 1) for k in base},
    }


def rescore(bid_id):
    b = bid(bid_id)
    total, grade, sd = compute_score(b)
    update("bid_notice", bid_id, {"score": total, "grade": grade, "score_detail": jdump(sd), "updated_at": now_str()})
    return total


def rescore_all():
    ids = [r["id"] for r in q("SELECT id FROM bid_notice WHERE is_deleted = 0")]
    for i in ids:
        rescore(i)
    return len(ids)


def agency_client(name, owner_id=None):
    """발주 기관을 고객사(segment=BTG)로 찾거나 만든다."""
    existing, _r = bo_svc.find_existing(name)
    if existing:
        if existing.get("segment") != "BTG":
            update("client", existing["id"], {"segment": "BTG"})
        return existing["id"]
    cid = insert("client", {"client_code": bo_svc.next_client_code(), "name": name,
                            "name_normalized": bo_svc.normalize_name(name), "industry": "공공기관", "size": "공공기관",
                            "segment": "BTG", "direction": "INBOUND", "owner_id": owner_id, "bo_status": "NEW",
                            "created_at": now_str(), "updated_at": now_str()})
    bo_svc.add_history(cid, "DISCOVERED", "BTG 공고 발주 기관으로 등록")
    return cid


def ingest_notice(raw, owner_id=None, collected_at=None):
    """공고 원문(raw)을 검토 목록에 추가한다. 같은 공고번호는 중복 등록하지 않는다(중복 방지 키)."""
    if raw.get("notice_no") and q1("SELECT id FROM bid_notice WHERE notice_no = ?", (raw["notice_no"],)):
        return None
    cid = agency_client(raw["agency"], owner_id)
    tasks = [{"req": r, "item": auto_map(r), "method": ""} for r in raw.get("tasks", [])]
    quals = [{"name": n, "status": st, "note": ""} for n, st in raw.get("quals", [])]
    bid_id = insert("bid_notice", {
        "notice_no": raw.get("notice_no") or next_code("BID", "bid_notice", "notice_no"), "client_id": cid,
        "title": raw["title"], "category": raw.get("category"), "budget": raw.get("budget", 0),
        "period_months": raw.get("period_months", 12), "headcount": raw.get("headcount", 0),
        "deadline": raw.get("deadline"), "notice_url": raw.get("url", ""), "source_name": raw.get("source", "가상 공고"),
        "collected_at": collected_at or now_str(), "quals_json": jdump(quals), "tasks_json": jdump(tasks),
        "status": raw.get("status", "NEW"), "owner_id": owner_id, "parent_id": raw.get("parent_id"),
        "watch_date": raw.get("watch_date"), "created_at": now_str(), "updated_at": now_str(),
    })
    rescore(bid_id)
    bo_svc.add_history(cid, "BID", f"공고 등록: {raw['title']}")
    return bid_id


def save_review(bid_id, quals, tasks):
    update("bid_notice", bid_id, {"quals_json": jdump(quals), "tasks_json": jdump(tasks), "updated_at": now_str()})
    b = q1("SELECT status FROM bid_notice WHERE id = ?", (bid_id,))
    if b["status"] == "NEW":
        update("bid_notice", bid_id, {"status": "REVIEWING"})
    return rescore(bid_id)


def decide(bid_id, decision, note, user_id):
    """참여 확정(GO) / 검토 보류(NO_GO) — 담당자 직접 처리."""
    b = bid(bid_id)
    update("bid_notice", bid_id, {"status": decision, "decision_note": note, "decided_by": user_id,
                                  "decided_at": now_str(), "updated_at": now_str(),
                                  "owner_id": b["owner_id"] or user_id})
    label = "참여 확정" if decision == "GO" else "검토 보류"
    bo_svc.add_history(b["client_id"], "BID_DECISION", f"{b['title']} — {label}" + (f" ({note})" if note else ""))
    if decision == "GO":
        dl = parse_date(b["deadline"]) or today()
        create_task("BID_SUBMIT", b["owner_id"] or user_id, client_id=b["client_id"],
                    title=f"[BTG] {b['title']} 제출 서류 준비 (마감 {b['deadline']})", due=dl - timedelta(days=2))
    audit("BID_DECISION", "bid_notice", bid_id, {"decision": decision, "note": note})


def proposal_sections(b):
    """제안 지원 초안: 요구사항 대응표, 목차, 수행 일정, 인력·예산 검토, 제출 체크리스트."""
    months = b["period_months"] or 12
    rows = []
    for i, t in enumerate(b["tasks"], 1):
        item = BTG_TASK_ITEMS.get(t.get("item"), "※ 미매핑 — 수행 방안 확인 필요")
        rows.append(f"{i}. [{t['req']}] → {item}" + (f" / {t['method']}" if t.get("method") else ""))
    mapped = [t for t in b["tasks"] if t.get("item")]
    q1_end, q2_end = max(months // 4, 1), max(months * 3 // 4, 2)
    schedule = [f"1~{q1_end}개월: 착수보고, 입국 준비(출입국·숙소), 오리엔테이션",
                f"{q1_end + 1}~{q2_end}개월: 생활정착 지원, 정기 상담, 문화체험 프로그램 운영",
                f"{q2_end + 1}~{months}개월: 성과교류회, 만족도 조사, 최종 결과보고·증빙 정리"]
    budget = b["budget"] or 0
    share = {"IMM": 0.15, "HOU": 0.30, "SET": 0.15, "HOT": 0.10, "CUL": 0.10, "EXC": 0.10, "EDU": 0.05, "RPT": 0.05}
    keys = [t["item"] for t in mapped]
    tot = sum(share.get(k, 0.05) for k in keys) or 1
    lines = [f"- {BTG_TASK_ITEMS[k]}: 약 {budget * share.get(k, 0.05) / tot / 10000:,.0f}만원" for k in dict.fromkeys(keys)]
    quals = [f"- {x['name']}: {QUAL_STATUS[x['status']]}" for x in b["quals"]]
    dl = parse_date(b["deadline"])
    return [
        {"title": "요구사항 대응표", "body": "\n".join(rows) or "과업 요구사항이 없습니다."},
        {"title": "제안서 목차 (초안)", "body": "1. 사업 이해 및 추진 전략\n2. 과업별 수행 방안\n3. 추진 일정\n"
                                          "4. 투입 인력 및 조직\n5. 품질·안전·개인정보 보호 관리\n6. 성과 관리 및 보고 계획\n7. 유사 사업 수행 실적"},
        {"title": "수행 일정 (초안)", "body": "\n".join(schedule)},
        {"title": "인력·예산 검토 초안 (내부 검토용)",
         "body": f"공고 예산 {budget / 10000:,.0f}만원 · {months}개월 · 지원 인원 {b['headcount']}명\n" + "\n".join(lines) +
                 "\n※ 승인된 내부 가격표가 없으므로 배분은 가상 비율입니다. 실제 가격 제출은 담당자가 별도로 결정합니다."},
        {"title": "제출 마감 체크리스트",
         "body": f"제출 마감: {b['deadline']}" + (f" (내부 마감 {dl - timedelta(days=2)})" if dl else "") +
                 "\n" + "\n".join(quals) + "\n- 제안서·가격 제안서 최종본 팀장 승인\n- 나라장터 제출은 담당자가 직접 진행 (시스템 자동 입찰 없음)"},
    ]


def generate_proposal(bid_id, user_id):
    from .docgen import create_document
    b = bid(bid_id)
    did = create_document("BID_PROPOSAL", None, b["client_id"], proposal_sections(b),
                          f"{b['title']} 제안 지원 초안", user_id)
    update("bid_notice", bid_id, {"proposal_json": jdump({"document_id": did}), "updated_at": now_str()})
    audit("GENERATE", "document", did, {"bid": bid_id})
    return did


def award(bid_id, amount, user_id):
    """가상 낙찰 처리: 담당자가 결과를 기록하면 계약·산출물 일정이 만들어진다 (낙찰 예측·자동 입찰 아님)."""
    b = bid(bid_id)
    start = today()
    months = b["period_months"] or 12
    end_m = start.month - 1 + months
    end = start.replace(day=1).replace(year=start.year + end_m // 12, month=end_m % 12 + 1) - timedelta(days=1)
    ops = q1("SELECT id FROM user WHERE role = 'OPS' AND is_active = 1 ORDER BY id LIMIT 1")
    ctid = insert("contract", {
        "contract_code": next_code("CT", "contract", "contract_code"), "client_id": b["client_id"],
        "title": b["title"], "start_date": str(start), "end_date": str(end), "amount": amount,
        "vat": int(amount * 0.1), "headcount": b["headcount"], "sales_owner_id": b["owner_id"] or user_id,
        "ops_owner_id": ops["id"] if ops else None, "client_dept": "사업 담당 부서",
        "payment_terms": "선금 80% / 잔금 20% (교육 자료 예시 — 실제 계약 조건 우선)",
        "status": "ACTIVE", "bid_id": bid_id, "created_at": now_str(), "updated_at": now_str(),
    })
    make_deliverables(ctid, b, start, end)
    update("bid_notice", bid_id, {"status": "WON", "contract_id": ctid, "updated_at": now_str()})
    update("client", b["client_id"], {"status": "ACTIVE", "journey": "CARE", "updated_at": now_str()})
    bo_svc.add_history(b["client_id"], "BID_AWARD", f"{b['title']} — 가상 낙찰 기록, 계약 {ctid} 생성")
    if ops:
        notify(ops["id"], "CONTRACT", f"[BTG 계약] {b['title']} 수행·검수 일정을 확인하세요.", f"/btg/contracts/{ctid}")
    audit("BID_AWARD", "bid_notice", bid_id, {"contract": ctid, "amount": amount})
    return ctid


def make_deliverables(ctid, b, start, end):
    names = [("RPT", "착수보고서")]
    for t in b["tasks"]:
        for n in DELIVERABLES.get(t.get("item"), []):
            if (t["item"], n) not in names:
                names.append((t["item"], n))
    names += [("RPT", "중간보고서"), ("RPT", "최종 결과보고서·증빙 목록")]
    span = max((end - start).days, 30)
    for i, (item, n) in enumerate(names, 1):
        due = start + timedelta(days=int(span * i / len(names)))
        insert("deliverable", {"contract_id": ctid, "seq": i, "name": n, "task_item": item, "due_date": str(due)})
    return len(names)


def deliverables(ctid):
    return q("SELECT * FROM deliverable WHERE contract_id = ? ORDER BY seq", (ctid,))


def progress(ctid):
    ds = deliverables(ctid)
    done = sum(1 for d in ds if d["status"] == "DONE")
    insp = sum(1 for d in ds if d["inspected"])
    return {"total": len(ds), "done": done, "inspected": insp,
            "pct": round(done / len(ds) * 100, 1) if ds else 0,
            "insp_pct": round(insp / len(ds) * 100, 1) if ds else 0,
            "pending": [d for d in ds if d["status"] != "DONE"]}


class PerfSyncFailed(Exception):
    pass


def mock_perf_sync(ctid, simulate_fail=False, user_id=None):
    """계약별 모의 수행 실적 갱신. 시나리오 B 공고는 계획 산출물의 80%를 완료로 만든다.
    실패를 재현하면 변경을 반영하지 않고 기존 데이터를 보존한다."""
    from ..db import get_db
    from .jobs import log
    ct = q1("SELECT * FROM contract WHERE id = ?", (ctid,))
    b = q1("SELECT notice_no FROM bid_notice WHERE id = ?", (ct["bid_id"],))
    ds = deliverables(ctid)
    try:
        if b and b["notice_no"].startswith("DEMO"):
            target = int(len(ds) * 0.8)
        else:
            s, e = parse_date(ct["start_date"]), parse_date(ct["end_date"])
            ratio = min(max((today() - s).days / max((e - s).days, 1), 0), 1)
            target = max(int(len(ds) * ratio), sum(1 for d in ds if d["status"] == "DONE"))
        changed = 0
        for i, d in enumerate(ds):
            if simulate_fail and i == len(ds) // 2:
                raise PerfSyncFailed("모의 실적 연동 응답 오류 (HTTP 503)")
            if i < target and d["status"] != "DONE":
                update("deliverable", d["id"], {"status": "DONE", "done_at": now_str(),
                                                "evidence": f"모의 증빙 EV-{ctid:04d}-{d['seq']:02d}"})
                changed += 1
        update("contract", ctid, {"esrm_pulled_at": now_str()})
    except PerfSyncFailed as e:
        get_db().rollback()
        msg = f"실적 갱신 실패 — {e}. 기존 데이터를 그대로 유지했습니다."
        log("BTG_PERF_SYNC", "ERROR", 0, msg, user_id=user_id)
        return False, msg
    p = progress(ctid)
    msg = f"산출물 {changed}건 완료 반영 · 계획 {p['total']}개 중 {p['done']}개 완료 (진행률 {p['pct']:g}%)"
    log("BTG_PERF_SYNC", "OK", changed, msg, user_id=user_id)
    return True, msg


def register_next_bid(ctid, watch_date, user_id):
    """종료·후속 BO: 차기 유사 공고 확인 일정을 BTG 검토 목록과 할 일에 등록한다."""
    ct = q1("SELECT * FROM contract WHERE id = ?", (ctid,))
    b = bid(ct["bid_id"])
    exists = q1("SELECT id FROM bid_notice WHERE parent_id = ? AND status = 'WATCH' AND is_deleted = 0", (b["id"],))
    if exists:
        return exists["id"], False
    nid = ingest_notice({
        "notice_no": f"{b['notice_no']}-NEXT", "agency": q1("SELECT name FROM client WHERE id = ?", (b["client_id"],))["name"],
        "title": f"[차기 공고 확인] {b['title']}", "category": b["category"], "budget": b["budget"],
        "period_months": b["period_months"], "headcount": b["headcount"], "deadline": None,
        "tasks": [t["req"] for t in b["tasks"]], "quals": [(x["name"], "UNKNOWN") for x in b["quals"]],
        "source": "후속 BO (자체 등록)", "status": "WATCH", "parent_id": b["id"], "watch_date": watch_date,
    }, owner_id=b["owner_id"] or user_id)
    create_task("BID_WATCH", b["owner_id"] or user_id, client_id=b["client_id"], contract_id=ctid,
                title=f"[BTG] 차기 유사 공고 확인 — {b['title']}", due=parse_date(watch_date))
    audit("NEXT_BID", "bid_notice", nid, {"parent": b["id"], "watch_date": watch_date})
    return nid, True


def final_report_sections(ctid):
    """종료 리포트 초안: 정량·정성 성과와 증빙 목록 (동일 데이터에서 계산)."""
    ct = q1("SELECT * FROM contract WHERE id = ?", (ctid,))
    b = bid(ct["bid_id"])
    p = progress(ctid)
    ds = deliverables(ctid)
    done = [f"- {d['name']} (완료 {d['done_at'][:10] if d['done_at'] else '-'}"
            f"{', 검수 완료' if d['inspected'] else ', 검수 대기'}) {d['evidence'] or ''}" for d in ds if d["status"] == "DONE"]
    pend = [f"- {d['name']} (예정 {d['due_date']})" for d in p["pending"]]
    return [
        {"title": "사업 개요", "body": f"{b['title']} · {ct['start_date']} ~ {ct['end_date']} · 지원 인원 {ct['headcount']}명"},
        {"title": "정량 성과", "body": f"계획 산출물 {p['total']}개 중 {p['done']}개 완료 (진행률 {p['pct']:g}%)\n"
                                    f"검수 완료 {p['inspected']}개 ({p['insp_pct']:g}%)"},
        {"title": "정성 성과 (담당자 작성)", "body": "참여자 만족도 조사 결과와 기관 담당자 의견을 정리해 주세요."},
        {"title": "증빙 목록", "body": "\n".join(done) or "완료 산출물이 없습니다."},
        {"title": "미완료 산출물", "body": "\n".join(pend) or "없음"},
        {"title": "차기 사업 제안 근거", "body": "유사 공고 확인 일정을 등록하고, 이번 사업의 성과·증빙을 실적 자료로 활용합니다."},
    ]


def generate_final_report(ctid, user_id):
    from .docgen import create_document
    ct = q1("SELECT * FROM contract WHERE id = ?", (ctid,))
    did = create_document("BID_REPORT", None, ct["client_id"], final_report_sections(ctid),
                          f"{ct['title']} 결과보고 초안", user_id, contract_id=ctid)
    audit("GENERATE", "document", did, {"contract": ctid})
    return did


def stats():
    return {
        "total": qv("SELECT COUNT(*) FROM bid_notice WHERE is_deleted = 0 AND status NOT IN ('NO_GO','LOST')"),
        "reviewing": qv("SELECT COUNT(*) FROM bid_notice WHERE is_deleted = 0 AND status IN ('NEW','REVIEWING')"),
        "go": qv("SELECT COUNT(*) FROM bid_notice WHERE is_deleted = 0 AND status IN ('GO','SUBMITTED')"),
        "won": qv("SELECT COUNT(*) FROM bid_notice WHERE is_deleted = 0 AND status = 'WON'"),
        "watch": qv("SELECT COUNT(*) FROM bid_notice WHERE is_deleted = 0 AND status = 'WATCH'"),
    }


def uid():
    return current_uid()
