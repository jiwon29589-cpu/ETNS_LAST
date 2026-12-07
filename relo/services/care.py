"""고객사 사후 케어: KPI, 계약 대비 이용량, 특이사항 감지, 알림."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from ..constants import ANOMALY_RULES, CONTRACT_STATUS
from ..db import (business_days_between, insert, nth_business_day, now_str, parse_date, q, q1,
                  qv, today, update, ex)
from .workflow import notify


def _dt(s):
    return datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S") if s and len(s) >= 19 else (
        datetime.strptime(s[:10], "%Y-%m-%d") if s else None)


def kpis(cases):
    total = len([c for c in cases if c["status"] != "CANCELLED"])
    done = [c for c in cases if c["status"] == "DONE"]
    rate = (len(done) / total * 100) if total else 0
    durs = [(_dt(c["completed_at"]) - _dt(c["requested_at"])).total_seconds() / 86400
            for c in done if c["completed_at"]]
    avg = sum(durs) / len(durs) if durs else 0
    cs = [c["csat"] for c in done if c["csat"]]
    csat = sum(cs) / len(cs) if cs else 0
    oos = len([c for c in cases if not c["in_scope"]])
    return {"total": total, "done": len(done), "open": total - len(done), "completion_rate": round(rate, 1),
            "avg_days": round(avg, 1), "csat": round(csat, 2),
            "oos_ratio": round(oos / total * 100, 1) if total else 0, "oos": oos}


def contract_cases(contract_id, start=None, end=None):
    sql = "SELECT * FROM esrm_case WHERE contract_id = ?"
    args = [contract_id]
    if start:
        sql += " AND requested_at >= ?"
        args.append(str(start))
    if end:
        sql += " AND requested_at <= ?"
        args.append(str(end) + " 23:59:59")
    return q(sql + " ORDER BY requested_at DESC", tuple(args))


def usage(contract_id):
    """모듈별 계약 수량 대비 실제 이용량."""
    out = []
    used = {r["module_code"]: r["n"] for r in q(
        "SELECT module_code, COUNT(*) AS n FROM esrm_case WHERE contract_id = ? AND status != 'CANCELLED' "
        "AND in_scope = 1 GROUP BY module_code", (contract_id,))}
    oos = {r["module_code"]: r["n"] for r in q(
        "SELECT module_code, COUNT(*) AS n FROM esrm_case WHERE contract_id = ? AND in_scope = 0 "
        "GROUP BY module_code", (contract_id,))}
    for s in q("SELECT cs.*, sm.name AS module_name FROM contract_scope cs LEFT JOIN service_module sm "
               "ON sm.code = cs.module_code WHERE cs.contract_id = ? ORDER BY cs.in_scope DESC, cs.id",
               (contract_id,)):
        u = used.get(s["module_code"], 0)
        pct = round(u / s["contracted_qty"] * 100, 1) if s["contracted_qty"] else 0
        level = "danger" if pct > 100 else "warning" if pct >= 80 else "success"
        out.append(dict(s, used=u, pct=pct, level=level, oos=oos.get(s["module_code"], 0)))
    return out


def _add_anomaly(ct, code, detail, ref_key, extra_rec=None):
    if q1("SELECT id FROM anomaly WHERE ref_key = ?", (ref_key,)):
        return 0
    label, sev, rec = ANOMALY_RULES[code]
    aid = insert("anomaly", {"client_id": ct["client_id"], "contract_id": ct["id"], "rule_code": code,
                             "severity": sev, "detail": detail, "recommendation": extra_rec or rec,
                             "ref_key": ref_key, "status": "OPEN", "detected_at": now_str()})
    cname = qv("SELECT name FROM client WHERE id = ?", (ct["client_id"],), "")
    title = f"[특이사항·{label}] {cname}: {detail[:60]}"
    notify(ct["ops_owner_id"], "ANOMALY", title, f"/care/{ct['client_id']}", f"ANOM:{aid}:ops")
    if sev == "HIGH":
        notify(ct["sales_owner_id"], "ANOMALY", title, f"/care/{ct['client_id']}", f"ANOM:{aid}:sales")
    return 1


def detect_anomalies(contract_id=None):
    t = today()
    now = datetime(t.year, t.month, t.day, 23, 59)
    sla = {m["code"]: m["sla_days"] for m in q("SELECT code, sla_days FROM service_module")}
    names = {m["code"]: m["name"] for m in q("SELECT code, name FROM service_module")}
    sql = "SELECT * FROM contract WHERE status IN ('ACTIVE','EXPIRING') AND is_deleted = 0"
    cts = q(sql + " AND id = ?", (contract_id,)) if contract_id else q(sql)
    found = 0
    d30 = (t - timedelta(days=30)).strftime("%Y-%m-%d")
    d60 = (t - timedelta(days=60)).strftime("%Y-%m-%d")
    d120 = (t - timedelta(days=120)).strftime("%Y-%m-%d")
    ym = t.strftime("%Y%m")
    for ct in cts:
        cases = q("SELECT * FROM esrm_case WHERE contract_id = ? AND requested_at >= ?", (ct["id"], d120))
        # DELAY
        for c in cases:
            if c["status"] in ("OPEN", "IN_PROGRESS"):
                bd = business_days_between(c["requested_at"][:10], t)
                limit = sla.get(c["module_code"], 5)
                if bd > limit:
                    found += _add_anomaly(ct, "DELAY",
                                          f"{c['case_id']} {names.get(c['module_code'])}·{c['request_type']} — "
                                          f"{bd}영업일 경과 (SLA {limit}일)", f"DELAY:{c['case_id']}")
        recent = [c for c in cases if c["requested_at"][:10] >= d30]
        # REPEAT
        cnt = Counter((c["module_code"], c["request_type"]) for c in recent)
        for (m, rt), n in cnt.items():
            if n >= 3:
                found += _add_anomaly(ct, "REPEAT", f"{names.get(m)}·{rt} 요청 최근 30일 {n}회 반복",
                                      f"REPEAT:{ct['id']}:{m}:{rt}:{ym}")
        # OUT_OF_SCOPE
        oos = Counter((c["module_code"], c["request_type"]) for c in recent if not c["in_scope"])
        for (m, rt), n in oos.items():
            found += _add_anomaly(ct, "OUT_OF_SCOPE", f"계약 범위 외 요청: {names.get(m)}·{rt} {n}건 (최근 30일)",
                                  f"OOS:{ct['id']}:{m}:{rt}:{ym}")
        # USAGE_SURGE: 최근 30일 vs 직전 90일 월평균
        prev = [c for c in cases if d120 <= c["requested_at"][:10] < d30]
        prev_avg = len(prev) / 3
        if prev_avg >= 3 and len(recent) >= prev_avg * 1.5:
            found += _add_anomaly(ct, "USAGE_SURGE",
                                  f"최근 30일 이용 {len(recent)}건 — 직전 3개월 월평균 {prev_avg:.1f}건 대비 "
                                  f"{len(recent) / prev_avg * 100:.0f}%", f"SURGE:{ct['id']}:{ym}")
        # CSAT_DROP
        cur = [c["csat"] for c in recent if c["csat"]]
        pv = [c["csat"] for c in cases if c["csat"] and (t - timedelta(days=60)).strftime("%Y-%m-%d")
              <= c["requested_at"][:10] < d30]
        if len(cur) >= 3:
            ca = sum(cur) / len(cur)
            pa = sum(pv) / len(pv) if len(pv) >= 3 else None
            if ca < 3.5 or (pa and pa - ca >= 0.5):
                found += _add_anomaly(ct, "CSAT_DROP",
                                      f"최근 30일 만족도 {ca:.2f}점" + (f" (직전 {pa:.2f}점)" if pa else ""),
                                      f"CSAT:{ct['id']}:{ym}")
        # NO_USAGE
        if parse_date(ct["start_date"]) and (t - parse_date(ct["start_date"])).days > 60:
            used = {c["module_code"] for c in cases if c["requested_at"][:10] >= d60}
            for s in q("SELECT module_code FROM contract_scope WHERE contract_id = ? AND in_scope = 1 "
                       "AND contracted_qty > 0", (ct["id"],)):
                if s["module_code"] not in used:
                    found += _add_anomaly(ct, "NO_USAGE", f"{names.get(s['module_code'])} 60일간 이용 0건",
                                          f"NOUSE:{ct['id']}:{s['module_code']}:{ym}")
    return found


def refresh_contract_status():
    """계약 상태 자동 갱신 및 만료 알림 (D-90/60/30)."""
    t = today()
    n = 0
    for ct in q("SELECT * FROM contract WHERE status IN ('ACTIVE','EXPIRING') AND is_deleted = 0"):
        end = parse_date(ct["end_date"])
        left = (end - t).days
        cname = qv("SELECT name FROM client WHERE id = ?", (ct["client_id"],), "")
        if left < 0:
            update("contract", ct["id"], {"status": "EXPIRED", "updated_at": now_str()})
            if not q1("SELECT id FROM contract WHERE client_id = ? AND status IN ('ACTIVE','EXPIRING','DRAFT') "
                      "AND id != ?", (ct["client_id"], ct["id"])):
                update("client", ct["client_id"], {"status": "CHURNED"})
            continue
        if left <= 90 and ct["status"] == "ACTIVE":
            update("contract", ct["id"], {"status": "EXPIRING", "updated_at": now_str()})
        for d in (90, 60, 30):
            if left <= d:
                for uid in {ct["sales_owner_id"], ct["ops_owner_id"]}:
                    if notify(uid, "EXPIRY", f"[계약 만료 D-{left}] {cname} {ct['contract_code']} — 만료일 {ct['end_date']}",
                              f"/contracts/{ct['id']}", f"EXP:{ct['id']}:{d}:{uid}"):
                        n += 1
                break
    return n


def report_due_alerts():
    """정기 리포트 제출 일정 알림 (월간: 익월 5영업일, 분기: 분기 종료 후 10영업일)."""
    t = today()
    n = 0
    first = t.replace(day=1)
    prev_end = first - timedelta(days=1)
    prev_start = prev_end.replace(day=1)
    due = nth_business_day(t.year, t.month, 5)
    q_due = None
    if t.month in (1, 4, 7, 10):
        q_due = nth_business_day(t.year, t.month, 10)
    for ct in q("SELECT * FROM contract WHERE status IN ('ACTIVE','EXPIRING') AND is_deleted = 0"):
        if parse_date(ct["start_date"]) > prev_end:
            continue
        cname = qv("SELECT name FROM client WHERE id = ?", (ct["client_id"],), "")
        has = q1("SELECT id FROM report WHERE contract_id = ? AND period_type = 'MONTHLY' AND period_start = ? "
                 "AND submitted_at IS NOT NULL", (ct["id"], str(prev_start)))
        if not has:
            if notify(ct["ops_owner_id"], "REPORT",
                      f"[정기 리포트] {cname} {prev_start:%Y-%m} 월간 리포트 제출 기한 {due}",
                      f"/reports?client_id={ct['client_id']}", f"RPT:{ct['id']}:{prev_start:%Y%m}"):
                n += 1
        if q_due:
            qs = (prev_end.replace(day=1) - timedelta(days=62)).replace(day=1)
            hasq = q1("SELECT id FROM report WHERE contract_id = ? AND period_type = 'QUARTERLY' AND period_end = ?",
                      (ct["id"], str(prev_end)))
            if not hasq and notify(ct["ops_owner_id"], "REPORT",
                                   f"[정기 리포트] {cname} 분기 리포트({qs:%Y-%m}~{prev_end:%Y-%m}) 제출 기한 {q_due}",
                                   f"/reports?client_id={ct['client_id']}", f"RPTQ:{ct['id']}:{prev_end:%Y%m}"):
                n += 1
    return n


def task_due_alerts():
    t = today()
    n = 0
    for tk in q("SELECT * FROM task WHERE status = 'OPEN' AND due_date <= ?", (str(t),)):
        label = "기한 경과" if tk["due_date"] < str(t) else "오늘 마감"
        if notify(tk["assignee_id"], "TASK", f"[{label}] {tk['title']} (기한 {tk['due_date']})",
                  f"/clients/{tk['client_id']}" if tk["client_id"] else "/tasks",
                  f"TASKDUE:{tk['id']}:{t}"):
            n += 1
    return n


def contract_status_label(s):
    return CONTRACT_STATUS.get(s, s)


def module_monthly(contract_ids, months=12, end=None):
    """모듈별 월간 이용 추이."""
    end = end or today()
    keys = []
    y, m = end.year, end.month
    for _ in range(months):
        keys.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    keys.reverse()
    if not contract_ids:
        return keys, {}
    marks = ",".join("?" for _ in contract_ids)
    rows = q(f"SELECT substr(requested_at,1,7) AS ym, module_code, COUNT(*) AS n FROM esrm_case "
             f"WHERE contract_id IN ({marks}) AND status != 'CANCELLED' AND substr(requested_at,1,7) >= ? "
             f"AND substr(requested_at,1,7) <= ? GROUP BY ym, module_code",
             tuple(contract_ids) + (keys[0], keys[-1]))
    data = defaultdict(lambda: [0] * len(keys))
    for r in rows:
        if r["ym"] in keys:
            data[r["module_code"]][keys.index(r["ym"])] = r["n"]
    return keys, dict(data)


def contract_progress(ct):
    """계약 기간 경과율 (계약 진행 상태)."""
    s, e = parse_date(ct["start_date"]), parse_date(ct["end_date"])
    if not s or not e:
        return {"pct": 0, "label": "-", "days_left": None}
    t = today()
    total = max((e - s).days, 1)
    pct = round(min(max((t - s).days / total, 0), 1) * 100, 1)
    left = (e - t).days
    label = "시작 전" if t < s else ("종료" if t > e else f"진행 {pct:g}% · 만료 D-{left}")
    return {"pct": pct, "label": label, "days_left": left}
