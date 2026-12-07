"""견적 자동 산출."""
from ..db import cfgf, insert, now_str, q, q1, qv


def _modules():
    return {m["code"]: m for m in q("SELECT * FROM service_module")}


def discount_rates(headcount, months, package):
    hc = headcount or 0
    if hc >= 100:
        vol = cfgf("disc_vol_100", 0.15)
    elif hc >= 50:
        vol = cfgf("disc_vol_50", 0.10)
    elif hc >= 20:
        vol = cfgf("disc_vol_20", 0.05)
    else:
        vol = 0.0
    pkg = cfgf("disc_package", 0.05) if package in ("P3M", "P1Y") else 0.0
    lng = cfgf("disc_long", 0.05) if (months or 0) >= 24 else 0.0
    total = min(vol + pkg + lng, cfgf("disc_cap", 0.25))
    return vol, pkg, lng, total


def calculate(lines, headcount, months, package=None):
    """lines: [{module_code, headcount, qty, months, unit_price(optional)}]"""
    mods = _modules()
    out_lines = []
    subtotal = 0
    for ln in lines:
        m = mods.get(ln.get("module_code"))
        if not m:
            continue
        price = int(ln.get("unit_price") or m["unit_price"])
        hc = int(ln.get("headcount") or 0)
        qty = int(ln.get("qty") or 0)
        mon = int(ln.get("months") or 1)
        amount = price * hc * qty * (mon if m["unit_type"] == "PER_MONTH" else 1)
        subtotal += amount
        out_lines.append({"module_code": m["code"], "module_name": m["name"], "unit_type": m["unit_type"],
                          "unit_price": price, "headcount": hc, "qty": qty, "months": mon,
                          "line_amount": amount})
    vol, pkg, lng, rate = discount_rates(headcount, months, package)
    supply = int(round(subtotal * (1 - rate), -3))
    vat = int(round(supply * cfgf("vat_rate", 0.10)))
    return {"lines": out_lines, "subtotal": subtotal, "volume_rate": vol, "package_rate": pkg,
            "long_rate": lng, "discount_rate": rate, "supply_amount": supply, "vat": vat,
            "total": supply + vat}


def save_quote(deal_id, client_id, lines, headcount, months, package, note, user_id):
    calc = calculate(lines, headcount, months, package)
    ver = qv("SELECT MAX(version) FROM quote WHERE deal_id = ?", (deal_id,), 0) + 1
    qid = insert("quote", {
        "deal_id": deal_id, "client_id": client_id, "version": ver, "package": package,
        "headcount": headcount, "months": months, "subtotal": calc["subtotal"],
        "volume_rate": calc["volume_rate"], "package_rate": calc["package_rate"],
        "long_rate": calc["long_rate"], "discount_rate": calc["discount_rate"],
        "supply_amount": calc["supply_amount"], "vat": calc["vat"], "total": calc["total"],
        "note": note, "created_by": user_id, "created_at": now_str(),
    })
    for ln in calc["lines"]:
        insert("quote_item", dict(ln, quote_id=qid))
    return qid, calc


def quote_with_items(quote_id):
    qt = q1("SELECT * FROM quote WHERE id = ?", (quote_id,))
    if qt:
        qt["items"] = q("SELECT * FROM quote_item WHERE quote_id = ? ORDER BY id", (quote_id,))
    return qt


def latest_quote(deal_id, approved_only=False):
    sql = "SELECT * FROM quote WHERE deal_id = ?"
    if approved_only:
        sql += " AND approval_status = 'APPROVED'"
    row = q1(sql + " ORDER BY version DESC LIMIT 1", (deal_id,))
    return quote_with_items(row["id"]) if row else None
