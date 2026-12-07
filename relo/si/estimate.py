"""민간기업 예상 견적 (PRD v2 4-1).

과금 단위(인당·인·월당·건당·횟수당·고정금액)별로 필요한 수량만 곱한다.
단가·수량·기간이 미확정이면 0원으로 바꾸지 않고 '확인 필요'로 남긴다.
"""
from datetime import timedelta

from ..constants import UNIT_TYPES
from ..db import cfg, cfgf, insert, jdump, jload, now_str, q, q1, qv, today, update
from . import curation


def _int(v):
    if v in (None, ""):
        return None
    try:
        return int(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def line_amount(unit_type, price, headcount=None, months=None, qty=None):
    """(금액, 미확정 사유) — 필요한 값이 없으면 금액은 None."""
    need = {"PER_PERSON": [("인원", headcount)], "PER_PERSON_MONTH": [("인원", headcount), ("기간", months)],
            "PER_CASE": [("건수", qty)], "PER_TIMES": [("횟수", qty)], "FIXED": []}.get(unit_type, [])
    missing = [n for n, v in [("단가", price)] + need if v in (None, "")]
    if missing:
        return None, "·".join(missing) + " 확인 필요"
    p = int(price)
    if unit_type == "PER_PERSON":
        return p * int(headcount), None
    if unit_type == "PER_PERSON_MONTH":
        return p * int(headcount) * int(months), None
    if unit_type in ("PER_CASE", "PER_TIMES"):
        return p * int(qty), None
    return p, None


def calculate(lines, discount_rate=0.0, vat_applied=True):
    mods = curation.modules()
    out, subtotal, unconfirmed = [], 0, 0
    for ln in lines:
        m = mods.get(ln.get("module_code"))
        if not m:
            continue
        price = _int(ln.get("unit_price")) if ln.get("unit_price") not in (None, "") else m["unit_price"]
        hc, mon, qty = _int(ln.get("headcount")), _int(ln.get("months")), _int(ln.get("qty"))
        amt, why = line_amount(m["unit_type"], price, hc, mon, qty)
        if amt is None:
            unconfirmed += 1
        else:
            subtotal += amt
        out.append({"module_code": m["code"], "module_name": m["name"], "unit_type": m["unit_type"],
                    "unit_label": UNIT_TYPES.get(m["unit_type"]), "unit_price": price, "headcount": hc,
                    "months": mon, "qty": qty, "amount": amt, "missing": why,
                    "virtual_price": bool(m["is_virtual_price"]) and ln.get("unit_price") in (None, "")})
    rate = max(0.0, min(float(discount_rate or 0), 0.5))
    disc = int(round(subtotal * rate, -3))
    supply = subtotal - disc
    vat = int(round(supply * cfgf("vat_rate", 0.10))) if vat_applied else 0
    return {"lines": out, "subtotal": subtotal, "discount_rate": rate, "discount_amount": disc,
            "supply_amount": supply, "vat_applied": 1 if vat_applied else 0, "vat": vat, "total": supply + vat,
            "unconfirmed_count": unconfirmed}


def default_lines(bo_id):
    """추천 결과(필수·선택)를 기본 견적 라인으로 만든다."""
    return [{"module_code": r["module_code"], "headcount": r["headcount"], "months": r["months"], "qty": r["qty"]}
            for r in curation.items(bo_id) if r["level"] in ("REQUIRED", "OPTIONAL")]


def save(bo_id, lines, discount_rate=0.0, vat_applied=True, terms=None, note=None, user_id=None):
    calc = calculate(lines, discount_rate, vat_applied)
    ver = qv("SELECT MAX(version) FROM bo_estimate WHERE bo_id = ?", (bo_id,), 0) + 1
    days = int(cfgf("estimate_valid_days", 30))
    eid = insert("bo_estimate", {
        "bo_id": bo_id, "version": ver, "lines_json": jdump(calc["lines"]), "subtotal": calc["subtotal"],
        "discount_rate": calc["discount_rate"], "discount_amount": calc["discount_amount"],
        "supply_amount": calc["supply_amount"], "vat_applied": calc["vat_applied"], "vat": calc["vat"],
        "total": calc["total"], "unconfirmed_count": calc["unconfirmed_count"],
        "valid_until": str(today() + timedelta(days=days)),
        "terms": terms or cfg("estimate_terms", "계약 체결 후 월별 실적 정산, 익월 말 지급"), "note": note,
        "created_by": user_id, "created_at": now_str()})
    # 예상 매출(부가세 제외): 미확정 항목이 있으면 확정하지 않는다
    update("bo", bo_id, {"expected_revenue": calc["supply_amount"] if calc["unconfirmed_count"] == 0 else None,
                         "updated_at": now_str()})
    return eid, calc


def latest(bo_id):
    e = q1("SELECT * FROM bo_estimate WHERE bo_id = ? ORDER BY version DESC LIMIT 1", (bo_id,))
    if e:
        e["lines"] = jload(e["lines_json"], [])
        e["expired"] = bool(e["valid_until"] and e["valid_until"] < str(today()))
    return e


def get(estimate_id):
    e = q1("SELECT * FROM bo_estimate WHERE id = ?", (estimate_id,))
    if e:
        e["lines"] = jload(e["lines_json"], [])
        e["expired"] = bool(e["valid_until"] and e["valid_until"] < str(today()))
    return e
