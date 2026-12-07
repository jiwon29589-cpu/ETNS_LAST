"""고객사 분석 및 서비스 모듈 큐레이션 (규칙 기반)."""
from ..constants import NEEDS, PACKAGES
from ..db import cfgf, insert, jdump, jload, now_str, q, q1
from . import quote as quote_svc

RELO_MODULES = ["IMM", "LFT", "HOU", "SET", "DEP", "OUT", "HOT"]


def analyze(profile, client=None):
    """프로필에서 분석 카드 값을 계산한다."""
    hc = profile["foreign_headcount"] or 0
    band = ("대규모 (50명 이상)" if hc >= 50 else "중규모 (20~49명)" if hc >= 20
            else "소규모 (5~19명)" if hc >= 5 else "소수 (5명 미만)")
    stay = "장기 체류 위주 (1년 이상)" if (profile["avg_stay_months"] or 0) >= 12 else "단기 체류 위주 (1년 미만)"
    budget = {"LOW": "하", "MID": "중", "HIGH": "상"}.get(profile["budget_band"], "중")
    needs = jload(profile.get("needs"), [])
    top = [NEEDS.get(n, n) for n in needs][:3]
    if len(top) < 3:
        if profile["family_ratio"] >= 30:
            top.append("가족 동반 정착 지원")
        if profile["long_stay_ratio"] >= 50:
            top.append("장기 주거 안정")
        if profile["new_entry_count"] >= 10:
            top.append("대규모 입국 행정 처리")
    return {
        "headcount_band": band, "stay_type": stay, "budget_grade": budget,
        "top_needs": top[:3] or ["추가 상담 필요"],
        "inbound": profile["direction"] in ("INBOUND", "BOTH"),
        "outbound": profile["direction"] in ("OUTBOUND", "BOTH"),
    }


def _module_rules(p, client_signals):
    needs = set(jload(p.get("needs"), []))
    inbound = p["direction"] in ("INBOUND", "BOTH")
    outbound = p["direction"] in ("OUTBOUND", "BOTH")
    long_stay = (p["avg_stay_months"] or 0) >= 12 or (p["long_stay_ratio"] or 0) >= 50
    hc = p["foreign_headcount"] or 0
    sig_types = {s["signal_type"] for s in client_signals}
    R = {}

    def add(code, cond, pts, why):
        R.setdefault(code, [])
        if cond:
            R[code].append((pts, why))

    add("IMM", inbound, 50, "외국인 임직원 국내 입국(Inbound) 수요")
    add("IMM", p["work_ratio"] >= 50, 30, f"취업·주재 목적 비중 {p['work_ratio']}%")
    add("IMM", p["new_entry_count"] >= 10, 20, f"신규 입국 예정 {p['new_entry_count']}명")
    add("IMM", "VISA" in needs, 10, "비자·체류 행정 요구")
    add("LFT", long_stay, 40, "장기 체류(1년 이상) 위주")
    add("LFT", p["family_ratio"] >= 30, 30, f"가족 동반 비중 {p['family_ratio']}%")
    add("LFT", p["budget_band"] == "HIGH", 30, "1인당 예산 상위")
    add("LFT", "PRETRIP" in needs, 20, "사전 답사 요구")
    add("HOU", long_stay, 40, "장기 체류로 주거 확보 필요")
    add("HOU", "HOUSING" in needs, 40, "주거 지원 요구")
    add("HOU", hc >= 10, 20, f"지원 인원 {hc}명 (10명 이상)")
    add("SET", inbound, 40, "국내 입국 후 초기 정착 필요")
    add("SET", p["family_ratio"] >= 30, 30, f"가족 동반 비중 {p['family_ratio']}%")
    add("SET", "SETTLE" in needs or "SCHOOL" in needs, 30, "생활 정착·자녀 학교 요구")
    add("DEP", p["departing_count"] > 0, 50, f"체류 종료(귀임) 예정 {p['departing_count']}명")
    add("DEP", (p["avg_stay_months"] or 0) <= (p["planned_months"] or 12), 30, "계약 기간 내 귀임 예상")
    add("DEP", "DEPARTURE" in needs, 20, "귀임·출국 지원 요구")
    add("OUT", outbound, 70, "해외 파견(Outbound) 수요")
    add("OUT", bool(sig_types & {"OVERSEAS_EXPANSION", "EXPAT_DISPATCH"}) or "OVERSEAS" in needs, 30,
        "해외 진출·주재원 파견 신호")
    add("HOT", hc >= 20, 40, f"지원 인원 {hc}명 (20명 이상)")
    add("HOT", p["region_count"] >= 3, 30, f"국적 권역 {p['region_count']}개 (다국적)")
    add("HOT", "HOTLINE24" in needs, 30, "24시간 상담 요구")
    return R


def _level(score):
    if score >= cfgf("cur_recommend", 60):
        return "RECOMMEND"
    if score >= cfgf("cur_consider", 40):
        return "CONSIDER"
    return "EXCLUDE"


def recommend(profile, client_id):
    """모듈 점수, 패키지 비교, 타 사업부 연계 추천을 계산한다."""
    signals = q("SELECT signal_type FROM bo_signal WHERE client_id = ?", (client_id,))
    rules = _module_rules(profile, signals)
    modules = {m["code"]: m for m in q("SELECT * FROM service_module")}
    items = []
    for code in RELO_MODULES:
        hits = rules.get(code, [])
        score = min(100, sum(p for p, _ in hits))
        why = " / ".join(w for _, w in hits) if hits else "해당 규칙 없음"
        items.append({"module_code": code, "module_name": modules.get(code, {}).get("name", code),
                      "score": score, "level": _level(score), "rationale": why,
                      "is_selected": 1 if _level(score) == "RECOMMEND" else 0, "is_cross_sell": 0})
    sc = {i["module_code"]: i["score"] for i in items}
    inbound = profile["direction"] in ("INBOUND", "BOTH")
    hc = profile["foreign_headcount"] or 0

    # 타 사업부 연계
    mov_ok = sc["HOU"] >= 60 and (inbound or sc["DEP"] >= 60 or sc["OUT"] >= 60)
    items.append({"module_code": "MOV", "module_name": modules.get("MOV", {}).get("name", "무빙"),
                  "score": 80 if mov_ok else 20, "level": "RECOMMEND" if mov_ok else "EXCLUDE",
                  "rationale": ("주거 지원과 입국·귀임 이동이 함께 발생 → 이사(무빙) 연계 수요" if mov_ok
                                else "주거 이동 수요 낮음"),
                  "is_selected": 0, "is_cross_sell": 1})
    rec_ok = profile["long_stay_ratio"] >= 50 and sc["HOU"] >= 60 and hc >= 10
    items.append({"module_code": "REC", "module_name": modules.get("REC", {}).get("name", "부동산케어"),
                  "score": 80 if rec_ok else 20, "level": "RECOMMEND" if rec_ok else "EXCLUDE",
                  "rationale": (f"장기 체류 비중 {profile['long_stay_ratio']}%·인원 {hc}명 → 임차 주택 관리(부동산케어) 수요"
                                if rec_ok else "장기 임차 관리 수요 낮음"),
                  "is_selected": 0, "is_cross_sell": 1})

    packages = compare_packages(profile, items)
    return items, packages


def package_modules(pkg, items):
    if pkg == "P3M":
        return [("IMM", 1, 1), ("SET", 1, 1), ("HOU", 1, 1), ("HOT", 1, 3)]
    if pkg == "P1Y":
        return [("IMM", 1, 1), ("SET", 1, 1), ("HOU", 1, 1), ("HOT", 1, 12), ("DEP", 1, 1)]
    sel = [i["module_code"] for i in items if i["is_selected"] and not i["is_cross_sell"]]
    return [(c, 1, 12 if c == "HOT" else 1) for c in sel]


def compare_packages(profile, items):
    sc = {i["module_code"]: i["score"] for i in items}
    hc = max(profile["foreign_headcount"] or 0, 1)
    new_ratio = (profile["new_entry_count"] or 0) / hc * 100
    if profile["direction"] == "OUTBOUND":
        rec = "CUSTOM"
    elif profile["long_stay_ratio"] >= 50 and profile["budget_band"] in ("MID", "HIGH"):
        rec = "P1Y"
    elif new_ratio >= 70 or (profile["avg_stay_months"] or 0) < 12:
        rec = "P3M"
    else:
        rec = "CUSTOM"
    out = []
    for pkg in ("P3M", "P1Y", "CUSTOM"):
        mods = package_modules(pkg, items)
        lines = []
        for code, qty, months in mods:
            lines.append({"module_code": code, "headcount": hc, "qty": qty, "months": months})
        calc = quote_svc.calculate(lines, headcount=hc, months=12 if pkg != "P3M" else 3,
                                   package=pkg if pkg != "CUSTOM" else None)
        fit = round(sum(sc.get(c, 0) for c, _, _ in mods) / len(mods)) if mods else 0
        out.append({"code": pkg, "name": PACKAGES[pkg], "modules": [c for c, _, _ in mods],
                    "fit": fit, "total": calc["total"], "supply": calc["supply_amount"],
                    "recommended": pkg == rec})
    return out


def run_curation(client_id, profile_id, user_id=None):
    profile = q1("SELECT * FROM client_profile WHERE id = ?", (profile_id,))
    items, packages = recommend(profile, client_id)
    rec = next((p["code"] for p in packages if p["recommended"]), "CUSTOM")
    # 추천 패키지 구성 모듈을 기본 선택으로 반영
    pkg_mods = {c for c, _, _ in package_modules(rec, items)}
    for it in items:
        if not it["is_cross_sell"] and it["module_code"] in pkg_mods:
            it["is_selected"] = 1
    cid = insert("curation", {
        "client_id": client_id, "profile_id": profile_id, "recommended_package": rec,
        "packages_json": jdump(packages), "analysis_json": jdump(analyze(profile)),
        "status": "DRAFT", "created_by": user_id, "created_at": now_str(),
    })
    for it in items:
        insert("curation_item", {"curation_id": cid, "module_code": it["module_code"], "score": it["score"],
                                 "level": it["level"], "rationale": it["rationale"],
                                 "is_selected": it["is_selected"], "is_cross_sell": it["is_cross_sell"]})
    return cid


def latest_curation(client_id, confirmed_only=False):
    sql = "SELECT * FROM curation WHERE client_id = ?"
    if confirmed_only:
        sql += " AND status = 'CONFIRMED'"
    return q1(sql + " ORDER BY id DESC LIMIT 1", (client_id,))
