"""다음 업무 자동 추천 (PRD v2 7-2) 과 Today's Action (8-3)."""
from ..constants import GRADES
from ..db import q, q1, today, update

INTERNAL_BASE = {"BTB": "BO_ANALYSIS", "BTG": "BTG_REVIEW", "FOLLOWUP": "RENEWAL_REVIEW"}
EXTERNAL_BASE = {"BTB": ["PROPOSAL", "ESTIMATE"], "BTG": ["BID_PROPOSAL"], "FOLLOWUP": ["RENEWAL_PROPOSAL", "ESTIMATE"]}


def actions(b):
    """영업기회 하나의 다음 업무 목록 (우선순위 순). 각 항목: (코드, 업무, 링크, 차단 여부)."""
    bid = b["id"]
    link = f"/bo/{bid}"
    docs = q("SELECT * FROM sales_doc WHERE bo_id = ? AND is_deleted = 0", (bid,))
    by_type = {}
    for d in docs:
        by_type.setdefault(d["doc_type"], []).append(d)
    out = []
    if b["status"] == "CLOSED" or b.get("stage") in ("WON", "LOST", "CLOSED"):
        return [("CLOSED", "영업 종료 — 결과·사유 기록 확인", link, False)]
    if b["status"] == "DRAFT":
        out.append(("DRAFT", "임시 저장 영업기회 — 누락 정보 보완 후 등록 완료", f"{link}/edit", True))
    if b["rank_status"] == "EXCLUDED":
        out.append(("EXCLUDED", "필수 자격 미충족 — 참여 제외 확정 또는 자격 재확인", f"{link}?tab=fit", True))
        return out
    sd = b.get("sd") or {}
    if b["bo_type"] == "BTG":
        if q1("SELECT 1 FROM bo_requirement WHERE bo_id = ? AND required = 1 AND status = 'UNKNOWN'", (bid,)):
            out.append(("REQ_CHECK", "필수 자격 미확인 — 증빙 확인", f"{link}?tab=fit", True))
        if not b.get("proposal_amount") or not q1("SELECT 1 FROM cost_item WHERE bo_id = ?", (bid,)):
            out.append(("BIZ_CHECK", "사업성 미완료 — 비용·수익성 검토", f"{link}?tab=biz", False))
    elif b.get("expected_revenue") is None:
        out.append(("ESTIMATE", "견적 단가·수량 확인 후 예상 매출 확정", f"{link}?tab=biz", False))
    if b["rank_status"] == "HOLD" and not out:
        out.append(("HOLD", "보류 사유 확인: " + "; ".join(sd.get("hold", [])), f"{link}?tab=fit", True))
    if any(d["needs_update"] for d in docs if d["status"] != "SENT"):
        out.append(("DOC_UPDATE", "영업기회 분석 변경 — 관련 문서 최신화 필요", f"{link}?tab=docs_in", False))
    for d in docs:
        if d["status"] == "REVISION_REQUESTED":
            out.append(("REVISION", f"수정 요청 확인 및 문서 수정 ({d['doc_no']})", f"/docs/{d['id']}", False))
    internal = by_type.get(INTERNAL_BASE[b["bo_type"]], [])
    if not internal:
        out.append(("INTERNAL_NEW", "영업기회 분석 완료 — 내부 검토 보고서 생성", f"{link}?tab=docs_in", False))
    else:
        if any(d["status"] == "SUBMIT_NEEDED" for d in docs) and not by_type.get("APPROVAL_REQ"):
            out.append(("APPROVAL_REQ", "내부 검토 완료 — 품의서 작성 및 상신", f"{link}?tab=docs_in", False))
        for d in docs:
            if d["status"] == "SUBMIT_NEEDED":
                out.append(("SUBMIT", f"상신 필요 ({d['doc_no']})", f"/docs/{d['id']}", False))
            if d["status"] == "PENDING_APPROVAL":
                out.append(("WAIT_APPROVAL", f"상신 완료 — 승인 결과 확인 ({d['doc_no']})", f"/docs/{d['id']}", False))
    missing = [t for t in EXTERNAL_BASE[b["bo_type"]] if t not in by_type]
    if missing and b.get("rank_status") == "RANKED":
        from ..constants import DOC_TYPES
        out.append(("EXTERNAL_NEW", "누락 문서 생성: " + ", ".join(DOC_TYPES[t] for t in missing), f"{link}?tab=docs_ex", False))
    ext = [d for d in docs if d["audience"] == "EXTERNAL"]
    if ext and not missing and all(d["status"] in ("APPROVED", "READY_TO_SEND", "SENT") for d in ext):
        if any(d["status"] == "APPROVED" for d in ext):
            out.append(("SEND_READY", "필수 문서 승인 완료 — " + ("BTG 제출 준비" if b["bo_type"] == "BTG" else "고객사 발송 준비"),
                        f"{link}?tab=docs_ex", False))
    if any(d["status"] == "SENT" for d in ext):
        out.append(("FOLLOW_UP", "발송 완료 — 고객 회신 확인 및 후속 연락", f"{link}?tab=sales", False))
    if b["bo_type"] == "FOLLOWUP" and b.get("d_day") is not None and 0 <= b["d_day"] <= 90:
        out.append(("RENEWAL", f"계약 종료 D-{b['d_day']} — 재계약 및 추가 서비스 제안 검토", link, False))
    if not out:
        out.append(("CONTACT", "영업 진행 — 고객 접촉·협의 기록", f"{link}?tab=sales", False))
    return out


def refresh_next_action(b):
    acts = actions(b)
    first = acts[0][1] if acts else None
    if first != b.get("next_action"):
        update("bo", b["id"], {"next_action": first})
    return acts


def priority(b):
    """Today's Action 정렬 점수: 마감 임박 + 등급 + 예상 매출 + 업무 상태."""
    p = 0.0
    dd = b.get("d_day")
    if dd is not None and dd >= 0:
        p += 40 if dd <= 3 else 30 if dd <= 7 else 15 if dd <= 30 else 0
    p += {"S": 30, "A": 22, "B": 12, "C": 4}.get(b.get("grade"), 0)
    rev = b.get("expected_revenue") or b.get("proposal_amount") or 0
    p += min(rev / 10_000_000, 15)
    if b.get("due_date") and b["due_date"] <= str(today()):
        p += 15
    if b.get("rank_status") == "HOLD":
        p -= 10
    return p


def todays_actions(rows, limit=12):
    """rows: bo dict 목록(get() 결과). 차단된 영업기회는 필요한 확인 업무만 표시한다."""
    out = []
    for b in rows:
        if b.get("rank_status") in ("EXCLUDED", "CLOSED") or b.get("status") == "CLOSED":
            continue
        acts = actions(b)
        if b.get("rank_status") == "HOLD":
            acts = [a for a in acts if a[3]] or acts[:1]
        if not acts:
            continue
        out.append({"b": b, "action": acts[0], "priority": priority(b)})
    out.sort(key=lambda x: -x["priority"])
    return out[:limit]


GRADE_ORDER = {g: i for i, g in enumerate(GRADES)}
