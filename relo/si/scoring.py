"""유형별 평가 (PRD v2 2장).

- BTB·BTG·후속 BO는 서로 다른 평가 기준(100점)을 쓴다. 배점은 rule_config에서 관리자가 수정한다.
- 정보가 없으면 0점으로 단정하지 않고 잠정 점수(배점 × 잠정 비율)를 주고 신뢰도를 낮춘다.
- 필수 정보 부족·자격 미확인은 HOLD, 필수 자격 미충족은 EXCLUDED, 마감·취소 공고는 CLOSED(활성 순위 제외).
"""
import json

from ..db import audit, cfg, cfgf, insert, jdump, now_str, parse_date, q, q1, today, update
from . import bo as bo_svc
from . import biz

# (key, 라벨, 기본 배점, 설명)
CRITERIA = {
    "BTB": [("fit", "서비스 적합도", 30), ("scale", "인원·기간", 20), ("revenue", "예상 매출", 20),
            ("demand", "수요·시급성", 15), ("cross", "타 사업부 연계", 10), ("access", "접근 가능성", 5)],
    "BTG": [("task", "과업·서비스 적합도", 30), ("budget", "예산·수익성", 25), ("scale", "대상 인원·기간", 15),
            ("capability", "자사 수행 역량", 15), ("ready", "입찰 준비 가능성", 10), ("cross", "타 사업부 연계", 5)],
    "FOLLOWUP": [("fit", "추가 서비스 적합도", 25), ("urgency", "계약 만료 시급성", 20), ("revenue", "예상 추가 매출", 20),
                 ("demand", "신규 수요 근거", 20), ("relation", "거래 관계·재계약 가능성", 15)],
}
RULE_PREFIX = {"BTB": "btb", "BTG": "btg", "FOLLOWUP": "fu"}

DEFAULT_RULES = (
    [(f"{RULE_PREFIX[t]}_{k}", str(w), f"SCORE_{t}", f"{t if t != 'FOLLOWUP' else '후속'} 평가 — {lbl} 배점")
     for t, items in CRITERIA.items() for k, lbl, w in items]
    + [("grade_s", "90", "GRADE", "S 등급 최저 점수"), ("grade_a", "80", "GRADE", "A 등급 최저 점수"),
       ("grade_b", "60", "GRADE", "B 등급 최저 점수 (미만은 C)"),
       ("provisional_ratio", "0.5", "GRADE", "정보 미확인 항목의 잠정 점수 비율 (배점 대비)"),
       ("revenue_full_btb", "100000000", "GRADE", "BTB 예상 매출 만점 기준 (원, 부가세 제외)"),
       ("revenue_full_fu", "50000000", "GRADE", "후속 영업기회 예상 추가 매출 만점 기준 (원)"),
       ("margin_full_btg", "25", "GRADE", "BTG 예상 영업이익률 만점 기준 (%)"),
       ("rule_version", "1", "SYSTEM", "평가 규칙 버전")]
)

ACCESS_POINTS = {"REFERRAL": 1.0, "OTHER_DIVISION": 1.0, "INTERNAL_DB": 1.0, "FAIR": 0.8, "NETWORKING": 0.8,
                 "LANDING": 0.8, "HR_COMMUNITY": 0.6, "JOB": 0.4, "NEWS": 0.4, "CONTRACT": 1.0}


def weights(bo_type):
    p = RULE_PREFIX[bo_type]
    return [(k, lbl, cfgf(f"{p}_{k}", w)) for k, lbl, w in CRITERIA[bo_type]]


def grade_of(score):
    if score >= cfgf("grade_s", 90):
        return "S"
    if score >= cfgf("grade_a", 80):
        return "A"
    if score >= cfgf("grade_b", 60):
        return "B"
    return "C"


class Sheet:
    def __init__(self, bo_type):
        self.w = {k: (lbl, mx) for k, lbl, mx in weights(bo_type)}
        self.items = []
        self.ratio = cfgf("provisional_ratio", 0.5)

    def known(self, key, frac, note):
        lbl, mx = self.w[key]
        self.items.append({"key": key, "label": lbl, "max": mx, "points": round(mx * max(0.0, min(frac, 1.0)), 1),
                           "known": True, "note": note})

    def unknown(self, key, note):
        lbl, mx = self.w[key]
        self.items.append({"key": key, "label": lbl, "max": mx, "points": round(mx * self.ratio, 1),
                           "known": False, "note": f"잠정 — {note}"})

    def partial(self, key, parts, note):
        """parts: [(비중, frac 또는 None)] — None은 미확인."""
        lbl, mx = self.w[key]
        pts, known_all = 0.0, True
        for share, frac in parts:
            if frac is None:
                pts += share * self.ratio
                known_all = False
            else:
                pts += share * max(0.0, min(frac, 1.0))
        self.items.append({"key": key, "label": lbl, "max": mx, "points": round(mx * pts, 1), "known": known_all,
                           "note": note if known_all else f"일부 잠정 — {note}"})

    @property
    def total(self):
        return round(sum(i["points"] for i in self.items), 1)

    @property
    def confidence(self):
        tot = sum(i["max"] for i in self.items) or 1
        return int(round(sum(i["max"] for i in self.items if i["known"]) / tot * 100))


def _scale(hc, months):
    hcf = None if hc is None else (1.0 if hc >= 50 else 0.75 if hc >= 20 else 0.5 if hc >= 10 else 0.25 if hc >= 1 else 0)
    mf = None if months is None else (1.0 if months >= 12 else 0.6 if months >= 6 else 0.4 if months >= 1 else 0)
    return hcf, mf


def _cross_frac(bo_id):
    rows = q("SELECT * FROM cross_sell WHERE bo_id = ? AND status != 'LOST'", (bo_id,))
    if any(r["expected_revenue"] for r in rows):
        return 1.0, "연계 예상 매출 있음"
    if rows:
        return 0.6, "연계 가능성 있음 (" + ", ".join(sorted({r["division"] for r in rows})) + ")"
    return 0.0, "연계 수요 없음"


def requirement_summary(bo_id):
    rows = q("SELECT * FROM bo_requirement WHERE bo_id = ? ORDER BY id", (bo_id,))
    req = [r for r in rows if r["required"]]
    return rows, {s: [r for r in req if r["status"] == s] for s in ("MET", "UNMET", "UNKNOWN")}


def evaluate(bo_id, user_id=None, reason="자동 재평가"):
    b = bo_svc.get(bo_id)
    s = Sheet(b["bo_type"])
    text = bo_svc.full_text(b) + " " + " ".join(b["target_groups"] or [])
    found, negated = bo_svc.detect_keywords(text)
    recs = q("SELECT * FROM bo_recommendation WHERE bo_id = ?", (bo_id,))
    req_n = sum(1 for r in recs if r["level"] == "REQUIRED")
    opt_n = sum(1 for r in recs if r["level"] == "OPTIONAL")
    hold, excl, checks = [], [], []
    hc, months = b.get("headcount"), b.get("period_months")
    if hc is None:
        checks.append("지원 인원 확인")
    if months is None:
        checks.append("사업·계약 기간 확인")
    a = biz.analyze(b)

    if b["bo_type"] == "BTB":
        signals = set(found) | set(b["target_groups"] or [])
        if signals or recs:
            s.known("fit", (len(signals) / 4) * 0.6 + min(req_n / 3, 1) * 0.4,
                    f"수요 근거 {len(signals)}건, 필수 추천 모듈 {req_n}개")
        else:
            s.unknown("fit", "수요 키워드·지원 대상 없음")
            hold.append("지원 대상·수요 정보 부족")
        hcf, mf = _scale(hc, months)
        s.partial("scale", [(0.6, hcf), (0.4, mf)], f"인원 {hc if hc is not None else '미확인'}, 기간 {months if months is not None else '미확인'}개월")
        if b.get("expected_revenue"):
            full = cfgf("revenue_full_btb", 1e8)
            s.known("revenue", b["expected_revenue"] / full, f"예상 매출 {b['expected_revenue']:,}원")
        else:
            s.unknown("revenue", "견적 미확정")
            checks.append("견적 단가·수량 확인")
        disc = parse_date(b.get("discovered_at"))
        age = (today() - disc).days if disc else None
        urg = None if age is None else (1.0 if age <= 30 else 0.6 if age <= 90 else 0.3)
        dem = min(len(found) / 3, 1.0)
        s.partial("demand", [(0.6, dem), (0.4, urg)], f"수요 키워드 {len(found)}건" + (f", 발굴 {age}일 경과" if age is not None else ""))
        frac, note = _cross_frac(bo_id)
        s.known("cross", frac, note)
        s.known("access", ACCESS_POINTS.get(b.get("source_channel"), 0.4), f"발굴 경로: {b['channel_label']}")

    elif b["bo_type"] == "BTG":
        rows, rs = requirement_summary(bo_id)
        if not rows:
            hold.append("참가 자격 조건 미입력")
        if rs["UNMET"]:
            excl.append("필수 자격 미충족: " + ", ".join(r["name"] for r in rs["UNMET"]))
        if rs["UNKNOWN"]:
            hold.append("필수 자격 확인 필요: " + ", ".join(r["name"] for r in rs["UNKNOWN"]))
            checks.append("필수 자격 증빙 확인")
        from . import curation
        tm = curation.task_matrix(b)
        if tm:
            ok = sum(1 for t in tm if t["status"] == "수행 가능") + 0.5 * sum(1 for t in tm if t["status"] == "연계 필요")
            s.known("task", ok / len(tm), f"과업 {len(tm)}건 중 수행 가능 {sum(1 for t in tm if t['status'] == '수행 가능')}건")
        else:
            s.unknown("task", "과업 내용 미입력")
            checks.append("과업 내용 입력")
        if a["margin"] is not None:
            s.known("budget", a["margin"] / cfgf("margin_full_btg", 25), f"예상 영업이익률 {a['margin']}%")
        else:
            s.unknown("budget", a["note"] or "사업성 미완료")
            checks.append("비용·수익성 검토")
        hcf, mf = _scale(hc, months)
        s.partial("scale", [(0.6, hcf), (0.4, mf)], f"대상 {hc if hc is not None else '미확인'}명, {months if months is not None else '미확인'}개월")
        if rows:
            req = [r for r in rows if r["required"]]
            s.known("capability", (len(rs["MET"]) / len(req)) if req else 1.0, f"필수 자격 {len(req)}건 중 충족 {len(rs['MET'])}건")
        else:
            s.unknown("capability", "자격 조건 미입력")
        dd = b["d_day"]
        if dd is None or b.get("prep_days") is None:
            s.unknown("ready", "마감일 또는 준비 소요일 미입력")
        else:
            prep = b["prep_days"] or 1
            s.known("ready", 1.0 if dd >= prep * 1.5 else 0.6 if dd >= prep else 0.2, f"D-{dd}, 준비 {prep}일 필요")
        frac, note = _cross_frac(bo_id)
        s.known("cross", frac, note)
        if b.get("notice_status") == "CANCELLED":
            excl.append("취소 공고")
        if dd is not None and dd < 0:
            excl.append("입찰 마감일 경과")
        if b.get("notice_status") == "AMENDED":
            checks.append("정정 공고 — 조건 재검토")

    else:  # FOLLOWUP
        ct = q1("SELECT * FROM contract WHERE id = ?", (b["contract_id"],)) if b.get("contract_id") else None
        if not ct:
            hold.append("연결된 계약 정보 없음")
        cur = set(json.loads(ct["services_json"] or "[]")) if ct else set()
        add = [r for r in recs if r["level"] in ("REQUIRED", "OPTIONAL") and r["module_code"] not in cur]
        if recs or found:
            s.known("fit", min(len(add) / 2, 1.0) * 0.7 + min(len(found) / 3, 1.0) * 0.3,
                    f"기존 계약에 없는 추천 모듈 {len(add)}개")
        else:
            s.unknown("fit", "추가 수요 정보 없음")
        dd = b["d_day"]
        if dd is None:
            s.unknown("urgency", "계약 종료일 미확인")
        else:
            s.known("urgency", 1.0 if dd <= 30 else 0.75 if dd <= 60 else 0.5 if dd <= 90 else 0.25 if dd <= 180 else 0.1,
                    f"계약 종료 D{'-' if dd >= 0 else '+'}{abs(dd)}")
        if b.get("expected_revenue"):
            s.known("revenue", b["expected_revenue"] / cfgf("revenue_full_fu", 5e7), f"예상 추가 매출 {b['expected_revenue']:,}원")
        else:
            s.unknown("revenue", "추가 견적 미확정")
        oos = (ct or {}).get("out_of_scope_count") or 0
        s.known("demand", min(len(found) / 3, 1.0) * 0.6 + (0.4 if oos >= 3 else 0.2 if oos else 0),
                f"신규 수요 근거 {len(found)}건, 범위 외 요청 {oos}건")
        if ct:
            rel = 1.0 if ct["status"] in ("ACTIVE", "EXPIRING") else 0.5
            if ct.get("end_reason") in ("서비스 불만족", "경쟁사 전환"):
                rel -= 0.4
            last = parse_date(ct.get("last_contact_at"))
            if last and (today() - last).days > 90:
                rel -= 0.2
                checks.append("최근 접촉 90일 경과 — 관계 점검")
            s.known("relation", rel, f"계약 상태 {ct['status']}" + (f", 종료 사유 {ct['end_reason']}" if ct.get("end_reason") else ""))
        else:
            s.unknown("relation", "계약 정보 없음")

    if negated:
        checks.append("부정 표현이 있는 키워드 확인: " + ", ".join(negated))
    if b["status"] == "DRAFT":
        hold.append("임시 저장 상태 (정보 보완 필요)")

    score = round(min(max(s.total + (b.get("manual_adjust") or 0), 0), 100), 1)
    if b["status"] == "CLOSED" or b["stage"] in ("WON", "LOST", "CLOSED"):
        rank = "CLOSED"
    elif excl:
        rank = "EXCLUDED" if not any(x in ("취소 공고", "입찰 마감일 경과") for x in excl) else "CLOSED"
    elif hold:
        rank = "HOLD"
    else:
        rank = "RANKED"
    detail = {"items": s.items, "found": found, "negated": negated, "hold": hold, "exclude": excl,
              "checks": list(dict.fromkeys(checks)), "confidence": s.confidence, "base": s.total,
              "manual": b.get("manual_adjust") or 0}
    version = int(cfgf("rule_version", 1))
    changed = (b.get("score") != score or b.get("rank_status") != rank)
    update("bo", bo_id, {"score": score, "grade": grade_of(score), "rank_status": rank, "confidence": s.confidence,
                         "score_detail": jdump(detail), "rule_version": version, "updated_at": now_str()})
    if changed:
        insert("score_history", {"bo_id": bo_id, "score": score, "grade": grade_of(score), "rank_status": rank,
                                 "rule_version": version, "reason": reason, "user_id": user_id, "at": now_str()})
    return score, rank, detail


def adjust(bo_id, delta, reason, user_id=None):
    """수동 점수 조정 (사유 필수, 이력 기록)."""
    update("bo", bo_id, {"manual_adjust": float(delta), "adjust_reason": reason})
    audit("SCORE_ADJUST", "bo", bo_id, {"delta": delta, "reason": reason})
    return evaluate(bo_id, user_id, f"수동 조정 {delta:+g}점: {reason}")


def rescore_all(user_id=None, reason="평가 규칙 변경"):
    rows = q("SELECT id FROM bo WHERE is_deleted = 0")
    for r in rows:
        evaluate(r["id"], user_id, reason)
    return len(rows)


def match_capabilities(bo_id):
    """자사 역량 DB와 공고 요구 조건을 비교해 근거 후보를 붙인다.
    상태는 바꾸지 않는다 — 필수 자격 충족은 담당자 확인을 거쳐야 한다(PRD 2-1)."""
    caps = q("SELECT * FROM company_capability WHERE is_active = 1")
    out = 0
    for r in q("SELECT * FROM bo_requirement WHERE bo_id = ? AND checked_by IS NULL", (bo_id,)):
        match = next((c for c in caps if c["name"] and (c["name"] in (r["name"] or "") or (r["name"] or "") in c["name"])), None)
        if match:
            update("bo_requirement", r["id"], {"capability_id": match["id"],
                                               "evidence": f"역량 DB 일치 후보: '{match['name']}' (증빙 확인일 "
                                                           f"{match['evidence_date'] or '미기재'}) — 담당자 확인 필요"})
            out += 1
    return out
