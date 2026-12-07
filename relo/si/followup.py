"""기존 고객사 후속 BO (PRD v2 5-1): 계약 종료 알림, 후속 BO 추천.

기존 계약을 자동 연장하거나 재계약을 확정하지 않는다. 담당자가 추천을 검토해 진행한다.
"""
import json

from ..constants import END_REASON_STRATEGY, FOLLOWUP_KINDS
from ..db import cfg, now_str, parse_date, q, q1, today, update
from . import bo as bo_svc
from .common import create_task, notify


def alert_days():
    return sorted({int(x) for x in str(cfg("alert_days", "90,60,30")).split(",") if x.strip().isdigit()}, reverse=True)


def contract_rows():
    rows = q("SELECT ct.*, c.name AS client_name, c.segment, u.name AS owner_name FROM contract ct "
             "JOIN client c ON c.id = ct.client_id LEFT JOIN user u ON u.id = ct.owner_id "
             "WHERE ct.is_deleted = 0 ORDER BY ct.end_date")
    for r in rows:
        d = parse_date(r["end_date"])
        r["d_day"] = (d - today()).days if d else None
        r["services"] = json.loads(r["services_json"] or "[]")
        r["strategy"] = END_REASON_STRATEGY.get(r.get("end_reason"))
        r["open_followups"] = q("SELECT id, bo_code, title, followup_kind, grade, score FROM bo WHERE contract_id = ? "
                                "AND is_deleted = 0 AND status != 'CLOSED'", (r["id"],))
    return rows


def suggest_kind(ct):
    """계약 정보로 후속 영업기회 유형을 추천한다 (추정)."""
    svcs = set(json.loads(ct["services_json"] or "[]"))
    if ct.get("segment") == "BTG":
        return "REBID", "유사 후속 공고 예상 (추정) — 신규 입찰 자격 확인 절차 적용"
    if ct.get("package") == "P3M":
        return "CONVERT_1Y", "초기정착 3개월 패키지 종료 → 1년 생활지원 전환 제안"
    if (ct.get("out_of_scope_count") or 0) >= 3:
        return "ADD_SERVICE", f"범위 외 요청 {ct['out_of_scope_count']}건 → 추가 서비스 제안"
    if ct.get("headcount") and (ct.get("usage_count") or 0) > ct["headcount"] * 3:
        return "EXPAND", "서비스 이용량이 많음 → 신규 채용 인원 확대 제안"
    if "OUT" not in svcs and "주재원" in (ct.get("title") or ""):
        return "OUTBOUND", "해외 파견 → Outbound·무빙 연계"
    return "RENEWAL", "계약 만료 전 재계약 검토"


def scan(user_id=None):
    """계약 상태 갱신, 종료 90·60·30일 전 알림, 후속 영업기회 추천 생성."""
    alerts = made = 0
    days = alert_days()
    for ct in contract_rows():
        dd = ct["d_day"]
        if dd is None:
            continue
        status = ct["status"]
        if status != "RENEWED":
            status = "ENDED" if dd < 0 else "EXPIRING" if dd <= max(days or [90]) else "ACTIVE"
            if status != ct["status"]:
                update("contract", ct["id"], {"status": status, "updated_at": now_str()})
        for th in days:
            if 0 <= dd <= th:
                if notify(ct["owner_id"], "EXPIRY", f"[계약 종료 D-{dd}] {ct['client_name']} {ct['contract_code']} — 재계약·추가 영업 검토",
                          "/followup/", f"EXP:{ct['id']}:{th}"):
                    alerts += 1
                break
        # 종료 120일 전 ~ 종료 후 180일: 열린 후속 BO가 없으면 추천 생성
        if -180 <= dd <= 120 and not ct["open_followups"] and status != "RENEWED":
            kind, why = suggest_kind(ct)
            bid = bo_svc.create({
                "client_id": ct["client_id"], "client_name": ct["client_name"], "bo_type": "FOLLOWUP",
                "title": f"{ct['client_name']} {FOLLOWUP_KINDS[kind]}", "contract_id": ct["id"], "followup_kind": kind,
                "source_channel": "CONTRACT", "discovered_at": str(today()), "owner_id": ct["owner_id"],
                "headcount": ct["headcount"], "headcount_conf": "ESTIMATED", "period_months": 12, "period_conf": "ESTIMATED",
                "evidence": why + (f" / 종료 사유: {ct['end_reason']} → {ct['strategy']}" if ct.get("end_reason") else ""),
                "requirements_text": why, "is_virtual": ct.get("is_virtual", 1)}, user_id)
            from . import analysis
            analysis.run(bid, user_id, "후속 영업기회 추천 생성")
            create_task(f"{ct['client_name']} 후속 영업기회 검토 ({FOLLOWUP_KINDS[kind]})", ct["owner_id"], bid,
                        "FOLLOWUP_NEW", days=5)
            made += 1
    return f"종료 알림 {alerts}건 · 후속 영업기회 추천 {made}건"


def deadline_scan(user_id=None):
    """BTG 마감 임박 알림 및 마감·취소 공고 순위 제외."""
    from . import scoring
    n = 0
    for b in q("SELECT id, bo_code, title, deadline, owner_id FROM bo WHERE bo_type = 'BTG' AND is_deleted = 0 "
               "AND status != 'CLOSED' AND deadline IS NOT NULL"):
        d = parse_date(b["deadline"])
        if not d:
            continue
        left = (d - today()).days
        if 0 <= left <= 7:
            if notify(b["owner_id"], "DEADLINE", f"[입찰 마감 D-{left}] {b['bo_code']} {b['title']}", f"/bo/{b['id']}",
                      f"DL:{b['id']}:{left}"):
                n += 1
        scoring.evaluate(b["id"], user_id, "마감일 점검")
    return f"마감 임박 알림 {n}건"
