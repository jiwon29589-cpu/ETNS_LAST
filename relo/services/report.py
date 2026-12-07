"""고객사 성과·결과 리포트 생성."""
from collections import Counter
from datetime import timedelta

from ..constants import PERIOD_TYPES
from ..db import insert, jdump, now_str, parse_date, q, q1, today
from . import care


def prev_period(start, end, period_type):
    start, end = parse_date(start), parse_date(end)
    if period_type == "MONTHLY":
        pe = start - timedelta(days=1)
        return pe.replace(day=1), pe
    if period_type == "QUARTERLY":
        pe = start - timedelta(days=1)
        ps = (pe.replace(day=1) - timedelta(days=62)).replace(day=1)
        return ps, pe
    length = (end - start).days
    pe = start - timedelta(days=1)
    return pe - timedelta(days=length), pe


def _pct(cur, prev):
    if not prev:
        return None
    return round((cur - prev) / prev * 100, 1)


def build_kpi(contract_id, start, end, period_type):
    names = {m["code"]: m["name"] for m in q("SELECT code, name FROM service_module")}
    cur_cases = care.contract_cases(contract_id, start, end)
    ps, pe = prev_period(start, end, period_type)
    prev_cases = care.contract_cases(contract_id, ps, pe)
    k, pk = care.kpis(cur_cases), care.kpis(prev_cases)
    by_mod = Counter(c["module_code"] for c in cur_cases if c["status"] != "CANCELLED")
    by_mod_prev = Counter(c["module_code"] for c in prev_cases if c["status"] != "CANCELLED")
    modules = []
    for code in sorted(set(by_mod) | set(by_mod_prev), key=lambda x: -by_mod.get(x, 0)):
        mc = [c for c in cur_cases if c["module_code"] == code]
        mk = care.kpis(mc)
        modules.append({"code": code, "name": names.get(code, code), "count": by_mod.get(code, 0),
                        "prev": by_mod_prev.get(code, 0),
                        "change": _pct(by_mod.get(code, 0), by_mod_prev.get(code, 0)),
                        "avg_days": mk["avg_days"], "csat": mk["csat"], "completion_rate": mk["completion_rate"]})
    keys, trend = care.module_monthly([contract_id], 12, parse_date(end))
    top = Counter(f"{names.get(c['module_code'], c['module_code'])} · {c['request_type']}" for c in cur_cases)
    return {
        "period": {"start": str(start), "end": str(end), "prev_start": str(ps), "prev_end": str(pe)},
        "kpi": k, "prev": pk,
        "change": {key: (round(k[key] - pk[key], 2) if key in ("completion_rate", "avg_days", "csat", "oos_ratio")
                         else _pct(k[key], pk[key])) for key in ("total", "completion_rate", "avg_days", "csat", "oos_ratio")},
        "modules": modules,
        "trend": {"labels": keys, "series": {names.get(c, c): v for c, v in trend.items()}},
        "top_requests": top.most_common(5),
        "usage": [{"name": u["module_name"], "used": u["used"], "qty": u["contracted_qty"], "pct": u["pct"]}
                  for u in care.usage(contract_id) if u["in_scope"]],
    }


def build_insights(kpi):
    k, ch = kpi["kpi"], kpi["change"]
    top = [f"{name} ({n}건)" for name, n in kpi["top_requests"]]
    improve = []
    for m in kpi["modules"]:
        if m["csat"] and m["csat"] < 4.0:
            improve.append(f"{m['name']} 만족도 {m['csat']:.2f}점 — 응대 품질 점검 필요")
        if m["avg_days"] and m["avg_days"] > 7:
            improve.append(f"{m['name']} 평균 처리 {m['avg_days']}일 — 처리 프로세스 단축 필요")
        if m["completion_rate"] < 80 and m["count"] >= 3:
            improve.append(f"{m['name']} 완료율 {m['completion_rate']}% — 미결 건 관리 강화")
    if k["oos_ratio"] >= 10:
        improve.append(f"범위 외 요청 비율 {k['oos_ratio']}% — 계약 범위 조정 검토")
    for u in kpi["usage"]:
        if u["pct"] > 100:
            improve.append(f"{u['name']} 계약 수량 초과 사용 ({u['pct']}%) — 추가 비용 정산 및 증액 협의")
    direction = []
    if ch.get("total") is not None and ch["total"] >= 20:
        direction.append(f"이용 건수가 전기 대비 {ch['total']}% 증가 — 운영 인력 보강 및 수량 증액 제안 검토")
    elif ch.get("total") is not None and ch["total"] <= -20:
        direction.append(f"이용 건수가 전기 대비 {abs(ch['total'])}% 감소 — 서비스 활용 안내 및 니즈 재점검")
    if k["csat"] >= 4.5:
        direction.append("높은 만족도를 바탕으로 재계약·확대 제안의 근거로 활용")
    elif k["csat"] and k["csat"] < 4.0:
        direction.append("만족도 개선을 최우선 과제로 설정하고 월 단위 모니터링 강화")
    hot = [u for u in kpi["usage"] if u["pct"] >= 90]
    if hot:
        direction.append(", ".join(u["name"] for u in hot) + " 이용률 높음 — 수량 증액 또는 패키지 업그레이드 제안")
    if not direction:
        direction.append("현재 운영 수준을 유지하며 정기 리포트로 성과를 공유")
    return {"top_requests": top or ["해당 기간 요청 없음"], "improvements": improve or ["특이 개선 사항 없음"],
            "directions": direction}


def generate(contract_id, period_type, start, end, user_id=None, auto=False):
    ct = q1("SELECT * FROM contract WHERE id = ?", (contract_id,))
    client = q1("SELECT name FROM client WHERE id = ?", (ct["client_id"],))
    kpi = build_kpi(contract_id, start, end, period_type)
    ins = build_insights(kpi)
    title = f"{client['name']} {PERIOD_TYPES[period_type]} 결과 리포트 ({start} ~ {end})"
    rid = insert("report", {"client_id": ct["client_id"], "contract_id": contract_id, "period_type": period_type,
                            "period_start": str(start), "period_end": str(end), "title": title,
                            "kpi_json": jdump(kpi), "insight_json": jdump(ins), "approval_status": "DRAFT",
                            "auto_generated": 1 if auto else 0, "created_by": user_id, "created_at": now_str()})
    from .workflow import set_journey
    cl = q1("SELECT journey FROM client WHERE id = ?", (ct["client_id"],))
    if cl and cl["journey"] in ("CARE", "CONTRACT"):
        set_journey(ct["client_id"], "REPORT")
    return rid


def auto_monthly():
    """매월 1일: 진행 중 계약의 전월 리포트 초안 자동 생성."""
    t = today()
    pe = t.replace(day=1) - timedelta(days=1)
    ps = pe.replace(day=1)
    n = 0
    for ct in q("SELECT * FROM contract WHERE status IN ('ACTIVE','EXPIRING') AND is_deleted = 0 AND start_date <= ?",
                (str(pe),)):
        if q1("SELECT id FROM report WHERE contract_id = ? AND period_type = 'MONTHLY' AND period_start = ?",
              (ct["id"], str(ps))):
            continue
        generate(ct["id"], "MONTHLY", ps, pe, None, auto=True)
        n += 1
    return n


def default_period(period_type, contract=None):
    t = today()
    if period_type == "MONTHLY":
        pe = t.replace(day=1) - timedelta(days=1)
        return pe.replace(day=1), pe
    if period_type == "QUARTERLY":
        qm = (t.month - 1) // 3 * 3 + 1
        pe = t.replace(month=qm, day=1) - timedelta(days=1)
        return (pe.replace(day=1) - timedelta(days=62)).replace(day=1), pe
    if contract:
        return parse_date(contract["start_date"]), min(parse_date(contract["end_date"]), t)
    return t.replace(day=1), t
