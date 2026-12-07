"""사업성 분석 (PRD v2 4-2, 4-3): 원가, 영업이익률, 시나리오, 가중 예상 매출, 타 사업부 연계 매출 분리.

- 공고 예산을 릴로 예상 매출로 간주하지 않는다 (BTG는 담당자가 입력한 예상 제안 금액 사용).
- 매출이 0 또는 미확정이면 이익률은 '산정 불가'.
- 적합도 점수를 성사 확률로 자동 환산하지 않는다 (담당자 입력값만 사용).
"""
from ..db import ex, insert, now_str, q, q1, update

SCENARIO_FACTORS = {"CONSERVATIVE": (0.8, 0.9), "BASE": (1.0, 1.0), "OPTIMISTIC": (1.2, 1.1)}


def revenue_of(b):
    """예상 매출(부가세 제외). BTG는 예상 제안 금액, 그 외는 견적 공급가액."""
    if b["bo_type"] == "BTG":
        return b.get("proposal_amount")
    return b.get("expected_revenue")


def costs(bo_id):
    return q("SELECT * FROM cost_item WHERE bo_id = ? ORDER BY id", (bo_id,))


def analyze(b):
    rows = costs(b["id"])
    rev = revenue_of(b)
    cost_known = [r["amount"] for r in rows if r["amount"] is not None]
    cost_missing = [r["name"] for r in rows if r["amount"] is None]
    total_cost = sum(cost_known) if rows else None
    hours = sum(r["hours"] or 0 for r in rows) if rows else None
    res = {"revenue": rev, "cost": total_cost, "cost_missing": cost_missing, "hours": hours,
           "profit": None, "margin": None, "note": None, "weighted": None, "rows": rows}
    if not rev:
        res["note"] = "예상 매출 미확정 — 이익률 산정 불가"
    elif total_cost is None:
        res["note"] = "원가 미입력 — 이익률 산정 불가"
    elif cost_missing:
        res["note"] = f"미확정 원가 {len(cost_missing)}건 ({', '.join(cost_missing)}) — 이익률 산정 불가"
    else:
        res["profit"] = rev - total_cost
        res["margin"] = round(res["profit"] / rev * 100, 1)
        if hours:
            res["profit_per_hour"] = int(res["profit"] / hours)
    if rev and b.get("win_prob") is not None:
        res["weighted"] = int(rev * b["win_prob"] / 100)
    res["cross_revenue"] = sum(r["expected_revenue"] or 0 for r in q(
        "SELECT expected_revenue FROM cross_sell WHERE bo_id = ? AND status != 'LOST'", (b["id"],)))
    return res


def save_costs(bo_id, rows):
    """rows: [{category, name, amount(None=미확정), hours}]"""
    ex("DELETE FROM cost_item WHERE bo_id = ?", (bo_id,))
    for r in rows:
        if not (r.get("name") or "").strip():
            continue
        insert("cost_item", {"bo_id": bo_id, "category": r.get("category") or "DIRECT", "name": r["name"].strip(),
                             "amount": r.get("amount"), "hours": r.get("hours")})


def scenarios(b):
    """보수적·기본·낙관적 시나리오. 저장된 값이 없으면 기본값에서 계산해 보여준다."""
    a = analyze(b)
    saved = {r["scenario"]: r for r in q("SELECT * FROM bo_scenario WHERE bo_id = ?", (b["id"],))}
    out = []
    for key, (rf, cf) in SCENARIO_FACTORS.items():
        s = saved.get(key)
        if s:
            row = dict(s)
        else:
            row = {"scenario": key,
                   "headcount": int(round(b["headcount"] * rf)) if b.get("headcount") else None,
                   "months": b.get("period_months"),
                   "revenue": int(round(a["revenue"] * rf, -3)) if a["revenue"] else None,
                   "cost": int(round(a["cost"] * cf, -3)) if a["cost"] is not None and not a["cost_missing"] else None,
                   "hours": round(a["hours"] * cf, 1) if a["hours"] else None}
        if row["revenue"] and row["cost"] is not None:
            row["profit"] = row["revenue"] - row["cost"]
            row["margin"] = round(row["profit"] / row["revenue"] * 100, 1)
        else:
            row["profit"] = row["margin"] = None
        row["saved"] = bool(s)
        out.append(row)
    return out


def save_scenario(bo_id, key, headcount, months, revenue, cost, hours):
    cur = q1("SELECT id FROM bo_scenario WHERE bo_id = ? AND scenario = ?", (bo_id, key))
    data = {"headcount": headcount, "months": months, "revenue": revenue, "cost": cost, "hours": hours}
    if cur:
        update("bo_scenario", cur["id"], data)
    else:
        insert("bo_scenario", dict(data, bo_id=bo_id, scenario=key))


def default_costs(b):
    """원가 초안 (가상 기준): 인건비·외주비·기타 직접비. 담당자가 수정한다."""
    hc = b.get("headcount")
    months = b.get("period_months") or 0
    rows = [{"category": "LABOR", "name": "코디네이터 인건비", "amount": None, "hours": None},
            {"category": "OUTSOURCE", "name": "현지 파트너 외주비", "amount": None, "hours": None},
            {"category": "DIRECT", "name": "기타 직접비 (교통·통역 등)", "amount": None, "hours": None}]
    if hc:
        hours = hc * (6 + months)
        rows[0].update(amount=int(hours * 45000), hours=hours)
        rows[1].update(amount=int(hc * 250000))
        rows[2].update(amount=int(hc * 80000))
    return rows


def touch(bo_id):
    update("bo", bo_id, {"updated_at": now_str()})
