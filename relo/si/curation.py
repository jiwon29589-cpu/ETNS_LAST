"""서비스 큐레이션 (PRD v2 3장): 추천 규칙, 패키지 비교, BTG 과업 대응표, 타 사업부 연계."""
from ..db import audit, ex, insert, now_str, q, q1, update
from . import bo as bo_svc

# (조건 키워드, 모듈, 수준, 근거)
RULES = [
    (["외국인 채용", "외국인 임직원", "채용"], ["IMM", "HOU", "SET"], "REQUIRED", "외국인 신규 채용 → 출입국·주거·정착 지원 필요"),
    (["사전 답사", "답사", "생활환경", "입국 전"], ["LFT"], "REQUIRED", "입국 전 생활환경 확인 수요"),
    (["주재원", "해외 파견", "파견 인력", "해외 진출"], ["OUT"], "REQUIRED", "해외 파견 → Outbound 비자·초기정착"),
    (["귀국", "퇴사", "귀임", "계약 종료"], ["DEP"], "REQUIRED", "귀국·퇴사 → Departure 지원"),
    (["동반 가족", "가족", "국제학교", "자녀"], ["HOU", "SET"], "REQUIRED", "동반 가족 → 주거·교육·의료 정착 지원"),
    (["초청", "연수", "연구원", "유학생", "국제교류"], ["IMM", "SET"], "REQUIRED", "초청·연수 대상자 → 출입국·생활정착 지원"),
    (["문화체험", "문화 체험", "견학"], ["CUL"], "REQUIRED", "과업에 문화체험 프로그램 포함"),
    (["성과교류회", "교류회", "네트워킹 행사", "포럼"], ["EXC"], "REQUIRED", "과업에 성과교류회·행사 운영 포함"),
    (["숙소", "사택", "주거", "숙박"], ["HOU"], "REQUIRED", "숙소·주거 지원 요구"),
    (["비자", "체류", "외국인등록", "출입국"], ["IMM"], "REQUIRED", "비자·체류 행정 요구"),
    (["24시간", "응급", "긴급", "핫라인"], ["HOT"], "REQUIRED", "24시간 응급 지원 요구"),
]

# 공공 과업 문구 → 수행 항목
TASK_KEYWORDS = [
    ("IMM", ["비자", "출입국", "체류", "입국", "외국인등록"]),
    ("HOU", ["숙소", "주거", "숙박", "기숙"]),
    ("SET", ["생활", "정착", "계좌", "의료", "통신", "보험"]),
    ("HOT", ["상담", "통역", "긴급", "핫라인", "콜센터"]),
    ("CUL", ["문화", "체험", "견학", "투어", "관광"]),
    ("EXC", ["교류회", "성과", "행사", "네트워킹", "포럼", "워크숍"]),
    ("LFT", ["오리엔테이션", "답사"]),
]
TASK_NOT_POSSIBLE = ["공사", "건설", "시스템 구축", "소프트웨어 개발", "장비 구매"]
TASK_NEEDS_PARTNER = ["이사", "운송", "부동산", "임대 관리"]

CROSS_RULES = [
    ("MOVING", ["해외 파견", "파견", "귀국", "이사", "귀임", "주재원"], "해외 파견·귀국에 따른 국내외 이사 수요"),
    ("REALESTATE", ["사택", "사택 관리", "부동산", "임대"], "사택 관리·부동산 관련 수요"),
]


def modules():
    return {m["code"]: m for m in q("SELECT * FROM service_module WHERE is_active = 1 ORDER BY sort")}


def _signals(b):
    text = bo_svc.full_text(b) + "\n" + " ".join(b.get("target_groups") or []) + " " + \
        " ".join(b.get("keywords") or []) + " " + " ".join(b.get("required_services") or [])
    found, negated = bo_svc.detect_keywords(text, extra=["채용", "가족", "국제학교", "자녀", "답사", "생활환경", "입국 전",
                                                          "퇴사", "귀임", "견학", "교류회", "포럼", "숙박", "출입국",
                                                          "외국인등록", "24시간", "응급", "긴급", "핫라인", "파견 인력",
                                                          "문화 체험", "네트워킹 행사", "사전 답사", "계약 종료",
                                                          "부동산", "임대", "이사", "사택 관리"])
    return text, found, negated


def recommend(bo_id, keep_manual=True):
    """규칙 기반 추천을 다시 계산한다. 담당자가 수동 조정한 모듈은 유지한다."""
    b = bo_svc.get(bo_id)
    mods = modules()
    _text, found, _neg = _signals(b)
    rec = {}
    for words, codes, level, why in RULES:
        hit = [w for w in words if w in found]
        if not hit:
            continue
        for c in codes:
            if c not in mods:
                continue
            if b["bo_type"] != "BTG" and mods[c]["for_btg"]:
                continue
            r = rec.setdefault(c, {"level": level, "why": []})
            r["why"].append(f"{why} (근거: {', '.join(hit)})")
    # 장기 체류 → Hotline·생활지원
    if (b.get("period_months") or 0) >= 12:
        for c in ("HOT", "SET"):
            if c in mods:
                rec.setdefault(c, {"level": "REQUIRED", "why": []})["why"].append("장기 체류(12개월 이상) → Hotline·생활지원")
    # 동반 가족·장기가 아니면 Hotline은 선택
    if "HOT" in mods and "HOT" not in rec:
        rec["HOT"] = {"level": "OPTIONAL", "why": ["24/7 응급 지원은 선택 항목으로 제안"]}
    if "LFT" in mods and "LFT" not in rec and b["bo_type"] != "BTG" and any(
            k in found for k in ("외국인 채용", "외국인 임직원", "주재원")):
        rec["LFT"] = {"level": "OPTIONAL", "why": ["입국 전 생활환경 확인 투어는 선택 항목으로 제안"]}
    if not any(r["level"] == "REQUIRED" for r in rec.values()):
        for c in ("IMM", "SET"):
            if c in mods:
                rec.setdefault(c, {"level": "CHECK", "why": []})["why"].append("수요 근거 부족 — 상담에서 필요 여부 확인")
    manual = {r["module_code"]: r for r in q("SELECT * FROM bo_recommendation WHERE bo_id = ? AND is_manual = 1",
                                             (bo_id,))} if keep_manual else {}
    ex("DELETE FROM bo_recommendation WHERE bo_id = ?" + (" AND is_manual = 0" if keep_manual else ""), (bo_id,))
    hc, months = b.get("headcount"), b.get("period_months")
    for code, m in mods.items():
        if code in manual:
            continue
        if b["bo_type"] != "BTG" and m["for_btg"]:
            continue
        r = rec.get(code)
        level = r["level"] if r else "EXCLUDED"
        why = " / ".join(r["why"]) if r else "수요 근거 없음"
        insert("bo_recommendation", {
            "bo_id": bo_id, "module_code": code, "level": level, "rationale": why,
            "headcount": hc, "months": months if m["unit_type"] == "PER_PERSON_MONTH" else None,
            "qty": 1 if m["unit_type"] in ("PER_CASE", "PER_TIMES") else None,
            "is_manual": 0, "updated_at": now_str()})
    suggest_cross_sell(bo_id, found)
    return q("SELECT * FROM bo_recommendation WHERE bo_id = ?", (bo_id,))


def set_level(bo_id, module_code, level, reason, user_id=None, headcount=None, months=None, qty=None, scope_note=None):
    """담당자 수동 조정 (변경 사유 필수)."""
    cur = q1("SELECT * FROM bo_recommendation WHERE bo_id = ? AND module_code = ?", (bo_id, module_code))
    data = {"level": level, "is_manual": 1, "change_reason": reason, "updated_at": now_str(),
            "headcount": headcount, "months": months, "qty": qty, "scope_note": scope_note}
    if cur:
        update("bo_recommendation", cur["id"], data)
    else:
        insert("bo_recommendation", dict(data, bo_id=bo_id, module_code=module_code, rationale="담당자 추가"))
    audit("CURATION_ADJUST", "bo", bo_id, {"module": module_code, "level": level, "reason": reason})


def items(bo_id):
    mods = modules()
    rows = q("SELECT * FROM bo_recommendation WHERE bo_id = ?", (bo_id,))
    order = {"REQUIRED": 0, "OPTIONAL": 1, "CHECK": 2, "EXCLUDED": 3}
    for r in rows:
        m = mods.get(r["module_code"], {})
        r["module_name"] = m.get("name", r["module_code"])
        r["scope"] = m.get("scope")
        r["unit_type"] = m.get("unit_type")
    return sorted(rows, key=lambda r: (order.get(r["level"], 9), mods.get(r["module_code"], {}).get("sort", 99)))


def packages(b, recs):
    """패키지 비교: BTB는 3개월 집중·1년 생활지원·맞춤형, BTG는 기본형·권장형·종합형."""
    sel = {r["module_code"] for r in recs if r["level"] in ("REQUIRED", "OPTIONAL")}
    req = {r["module_code"] for r in recs if r["level"] == "REQUIRED"}
    if b["bo_type"] == "BTG":
        allm = {r["module_code"] for r in recs if r["level"] != "EXCLUDED"}
        return [("BASIC", "기본형", sorted(req), "필수 과업만 수행"),
                ("RECOMMENDED", "권장형", sorted(sel), "필수 + 선택 과업"),
                ("FULL", "종합형", sorted(allm | {"HOT"}), "확인 필요 과업과 24시간 지원까지 포함")]
    p3m = {"IMM", "HOU", "SET", "LFT"} & (sel | {"IMM", "SET"})
    return [("P3M", "초기정착 3개월 집중 케어", sorted(p3m), "입국 후 3개월 집중 정착 지원"),
            ("P1Y", "1년 생활지원", sorted(p3m | {"HOT"}), "초기정착 + 1년 생활지원·24시간 지원"),
            ("CUSTOM", "모듈별 맞춤형", sorted(sel), "추천 결과 기준 맞춤 구성")]


def task_matrix(b):
    """BTG 과업 대응표: 요구 과업별 수행 가능·연계 필요·추가 검토·수행 불가."""
    lines = [s.strip(" -•·\t") for s in (b.get("task_summary") or "").replace(";", "\n").split("\n") if s.strip(" -•·\t")]
    mods = modules()
    out = []
    for ln in lines:
        code = next((c for c, words in TASK_KEYWORDS if any(w in ln for w in words)), None)
        if any(w in ln for w in TASK_NOT_POSSIBLE):
            out.append({"req": ln, "status": "수행 불가", "module": None, "why": "릴로 서비스 범위 밖 과업", "output": "-"})
        elif any(w in ln for w in TASK_NEEDS_PARTNER):
            out.append({"req": ln, "status": "연계 필요", "module": None, "why": "타 사업부 연계 필요", "output": "연계 수행 확인서"})
        elif code and code in mods:
            out.append({"req": ln, "status": "수행 가능", "module": code, "why": f"{mods[code]['name']} 모듈로 수행",
                        "output": f"{mods[code]['name']} 수행 결과 보고"})
        else:
            out.append({"req": ln, "status": "추가 검토", "module": None, "why": "매핑 가능한 모듈 없음 — 담당자 검토", "output": "-"})
    return out


def suggest_cross_sell(bo_id, found=None):
    if found is None:
        b = bo_svc.get(bo_id)
        _t, found, _n = _signals(b)
    made = 0
    for div, words, why in CROSS_RULES:
        hit = [w for w in words if w in found]
        if hit and not q1("SELECT id FROM cross_sell WHERE bo_id = ? AND division = ?", (bo_id, div)):
            insert("cross_sell", {"bo_id": bo_id, "division": div, "direction": "OUT",
                                  "rationale": f"{why} (근거: {', '.join(hit)})", "expected_revenue": None,
                                  "status": "PROPOSED", "created_at": now_str()})
            made += 1
    return made
