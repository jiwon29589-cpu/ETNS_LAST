"""추가 영업(업셀·크로스셀) 및 재계약 기회 자동 발굴."""
from collections import Counter
from datetime import timedelta

from ..db import cfgf, insert, now_str, parse_date, q, q1, today
from . import care
from .workflow import notify


def _add(ct, opp_type, module, title, rationale, amount, ref_key, direction=None):
    if q1("SELECT id FROM opportunity WHERE ref_key = ?", (ref_key,)):
        return 0
    oid = insert("opportunity", {"client_id": ct["client_id"], "contract_id": ct["id"], "opp_type": opp_type,
                                 "module_code": module, "title": title, "rationale": rationale,
                                 "expected_amount": int(amount), "direction": direction, "status": "OPEN",
                                 "owner_id": ct["sales_owner_id"], "ref_key": ref_key,
                                 "created_at": now_str(), "updated_at": now_str()})
    if opp_type == "RENEWAL":
        from .workflow import set_journey
        set_journey(ct["client_id"], "RENEWAL")
    cname = q1("SELECT name FROM client WHERE id = ?", (ct["client_id"],))["name"]
    notify(ct["sales_owner_id"], "OPPORTUNITY", f"[추가 영업 기회] {cname} — {title}", f"/opportunities/{oid}")
    return 1


def performance_score(contract_id):
    k = care.kpis(care.contract_cases(contract_id))
    us = [u for u in care.usage(contract_id) if u["in_scope"] and u["contracted_qty"]]
    util = sum(min(u["pct"], 100) for u in us) / len(us) / 100 if us else 0
    # 경과 기간 대비 이용률 보정
    ct = q1("SELECT start_date, end_date FROM contract WHERE id = ?", (contract_id,))
    s, e = parse_date(ct["start_date"]), parse_date(ct["end_date"])
    elapsed = max(min((today() - s).days / max((e - s).days, 1), 1), 0.1)
    util_adj = min(util / elapsed, 1)
    score = (k["completion_rate"] / 100) * 0.4 + (k["csat"] / 5) * 0.4 + util_adj * 0.2
    return round(score, 3), k, round(util_adj * 100, 1)


def scan(contract_id=None):
    t = today()
    mods = {m["code"]: m for m in q("SELECT * FROM service_module")}
    d90 = (t - timedelta(days=90)).strftime("%Y-%m-%d")
    sql = "SELECT * FROM contract WHERE status IN ('ACTIVE','EXPIRING') AND is_deleted = 0"
    cts = q(sql + " AND id = ?", (contract_id,)) if contract_id else q(sql)
    n = 0
    for ct in cts:
        scopes = {s["module_code"]: s for s in q("SELECT * FROM contract_scope WHERE contract_id = ?", (ct["id"],))}
        in_scope = {c for c, s in scopes.items() if s["in_scope"]}
        cases = q("SELECT * FROM esrm_case WHERE contract_id = ? AND requested_at >= ?", (ct["id"], d90))
        # 1) 업셀: 범위 외 요청 반복
        oos = Counter((c["module_code"], c["request_type"]) for c in cases if not c["in_scope"])
        for (m, rt), cnt in oos.items():
            if cnt >= cfgf("upsell_oos_count", 3):
                price = (scopes.get(m) or {}).get("extra_unit_price") or mods.get(m, {}).get("unit_price", 0)
                n += _add(ct, "UPSELL", m, f"{mods.get(m, {}).get('name', m)} '{rt}' 계약 범위 편입",
                          f"최근 90일 범위 외 '{rt}' 요청 {cnt}회 발생 → 계약 범위 편입 시 처리 속도·비용 예측성 향상",
                          price * cnt * 4, f"UPS:{ct['id']}:{m}:{rt}")
        # 2) 수량 증액
        for u in care.usage(ct["id"]):
            if u["in_scope"] and u["contracted_qty"] and u["pct"] >= cfgf("upsell_usage_pct", 90):
                price = mods.get(u["module_code"], {}).get("unit_price", 0)
                n += _add(ct, "UPSELL", u["module_code"], f"{u['module_name']} 계약 수량 증액",
                          f"계약 수량 {u['contracted_qty']} 대비 {u['used']}건 사용 (이용률 {u['pct']}%)",
                          price * max(int(u["contracted_qty"] * 0.3), 1), f"QTY:{ct['id']}:{u['module_code']}")
        # 3) 미계약 모듈 추가 수요
        req = Counter(c["module_code"] for c in cases if c["module_code"] not in in_scope
                      and c["module_code"] not in ("MOV", "REC"))
        for m, cnt in req.items():
            if cnt >= 2:
                n += _add(ct, "ADD_ON", m, f"{mods.get(m, {}).get('name', m)} 모듈 신규 추가",
                          f"미계약 모듈 관련 요청 최근 90일 {cnt}건", mods.get(m, {}).get("unit_price", 0) * cnt * 4,
                          f"ADD:{ct['id']}:{m}")
        # 4) 크로스셀: 무빙
        moves = [c for c in cases if c["request_type"] in ("귀임 지원", "임대차 계약 지원", "임대차 해지")]
        if len(moves) >= 5 and "MOV" not in in_scope:
            n += _add(ct, "CROSS_SELL", "MOV", "무빙(이사) 서비스 연계",
                      f"최근 90일 입국·귀임·주거 이동 관련 케이스 {len(moves)}건 → 이사 수요 발생 예상",
                      mods.get("MOV", {}).get("unit_price", 0) * len(moves), f"XMOV:{ct['id']}")
        # 5) 크로스셀: 부동산케어
        hou = q1("SELECT COUNT(*) AS n FROM esrm_case WHERE contract_id = ? AND module_code = 'HOU'", (ct["id"],))["n"]
        prof = q1("SELECT long_stay_ratio FROM client_profile WHERE client_id = ? ORDER BY id DESC LIMIT 1",
                  (ct["client_id"],))
        if hou >= 10 and prof and prof["long_stay_ratio"] >= 50 and "REC" not in in_scope:
            n += _add(ct, "CROSS_SELL", "REC", "부동산케어(임차 주택 관리) 연계",
                      f"Housing 이용 {hou}건, 장기 체류 비중 {prof['long_stay_ratio']}% → 임차 주택 관리 수요",
                      mods.get("REC", {}).get("unit_price", 0) * hou, f"XREC:{ct['id']}")
        # 6) 재계약
        left = (parse_date(ct["end_date"]) - t).days
        if 0 <= left <= cfgf("renewal_days", 120):
            score, k, util = performance_score(ct["id"])
            if score >= cfgf("renew_expand", 0.85):
                direction, ratio, why = "EXPAND", 1.2, "성과 우수 — 추천 모듈 추가 및 인원 확대 제안"
            elif score >= cfgf("renew_keep", 0.65):
                direction, ratio, why = "KEEP", 1.0, "성과 양호 — 동일 조건 유지, 개선 사항 반영"
            else:
                direction, ratio, why = "RESTRUCTURE", 0.85, "성과 미흡 — 저이용 모듈 축소 및 문제 모듈 개선 계획 포함"
            n += _add(ct, "RENEWAL", None, f"재계약 제안 (만료 D-{left})",
                      f"성과 점수 {score:.2f} (완료율 {k['completion_rate']}%, 만족도 {k['csat']}점, "
                      f"기간 대비 이용률 {util}%) → {why}",
                      ct["amount"] * ratio, f"REN:{ct['id']}", direction)
    return n
