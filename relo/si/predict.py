"""과거 이력 기반 추정 (요청 3~7): 예산·인원·금액 추정, 차기 공고 시점, 성사 가능성, 유사 사례 매칭.

- AI가 아닌 통계 규칙: 같은 기관·유사 사업의 과거 값으로 중간값과 범위를 낸다.
- 모든 결과는 '추정'이며 참고 건수·산출 근거·신뢰도를 함께 돌려준다. 확정 값(담당자 입력)을 덮어쓰지 않는다.
- 이력이 쌓일수록(BO 종료 시 자동 적재) 정확해진다.
"""
import statistics
from datetime import timedelta

from flask import g, has_app_context

from ..db import jload, parse_date, q, today
from .bo import normalize_name

PREP_LEAD_DAYS = 60  # 차기 공고 예상일 기준 선제 영업 착수 시점


def history():
    """이력 전체 (요청 단위 캐시)."""
    if has_app_context() and "si_hist" in g:
        return g.si_hist
    rows = q("SELECT * FROM sales_history ORDER BY published_at")
    for r in rows:
        r["kw"] = set(jload(r["keywords"], [])) | set(jload(r["target_groups"], []))
        r["svc"] = jload(r["services"], [])
        r["tokens"] = r["kw"] | {w for w in (r["title"] or "").split() if len(w) >= 2}
    if has_app_context():
        g.si_hist = rows
    return rows


def _tokens(b):
    return (set(b.get("keywords") or []) | set(b.get("target_groups") or [])
            | {w for w in (b.get("title") or "").split() if len(w) >= 2})


def similar(b, limit=5, segment=None, won_only=False):
    """유사 사례: 같은 기관 +0.5, 키워드·지원대상·사업명 단어 Jaccard, 인원 근접도."""
    seg = segment or ("BTG" if b["bo_type"] == "BTG" else "BTB")
    norm = normalize_name(b.get("client_name"))
    mine = _tokens(b)
    out = []
    for h in history():
        if h["segment"] != seg or (won_only and h["result"] != "WON") or (b.get("id") and h["bo_id"] == b.get("id")):
            continue
        inter = len(mine & h["tokens"])
        union = len(mine | h["tokens"]) or 1
        sim = inter / union
        same = bool(norm) and h["client_norm"] == norm
        if same:
            sim += 0.5
        if b.get("headcount") and h["headcount"]:
            sim += 0.15 * (1 - min(abs(b["headcount"] - h["headcount"]) / max(b["headcount"], h["headcount"]), 1))
        if sim >= 0.12:
            out.append(dict(h, sim=round(min(sim, 1.0), 2), same_client=same))
    out.sort(key=lambda x: -x["sim"])
    return out[:limit]


def _conf(n, same):
    return int(min(90, 25 + 12 * n + (20 if same else 0)))


def _range(vals):
    vals = [v for v in vals if v]
    if not vals:
        return None
    return {"mid": int(statistics.median(vals)), "min": min(vals), "max": max(vals), "n": len(vals)}


def estimate(b):
    """예산·인원·기간·계약 금액·예상 매출 추정."""
    cases = similar(b, limit=6)
    if not cases:
        return {"n": 0, "confidence": 0, "basis": [], "note": "유사 이력 없음 — 추정 불가"}
    same = any(c["same_client"] for c in cases)
    if sum(c["same_client"] for c in cases) >= 2:  # 같은 기관 이력이 충분하면 그 이력만 사용
        cases = [c for c in cases if c["same_client"]]
    won = [c for c in cases if c["result"] == "WON"]
    res = {
        "n": len(cases), "same_client": same, "confidence": _conf(len(cases), same),
        "budget": _range([c["budget"] for c in cases]),
        "headcount": _range([c["headcount"] for c in cases]),
        "period": _range([c["period_months"] for c in cases]),
        "amount": _range([c["amount"] for c in won]) or _range([c["amount"] for c in cases]),
        "basis": [f"{(c['published_at'] or '')[:7]} {c['client_name']} · {c['title']} (유사도 {c['sim']})" for c in cases],
    }
    # 예상 매출: 유사 사례 인당 금액 × 현재 인원 (인원 미확인이면 사례 금액 중간값)
    per = [c["amount"] / c["headcount"] for c in won if c["amount"] and c["headcount"]]
    hc = b.get("headcount") or (res["headcount"] or {}).get("mid")
    if per and hc:
        res["revenue"] = int(round(statistics.median(per) * hc, -4))
        res["revenue_basis"] = f"유사 수주 {len(per)}건 인당 중간값 {int(statistics.median(per)):,}원 × {hc}명" + \
            ("" if b.get("headcount") else " (인원도 추정)")
    elif res["amount"]:
        res["revenue"] = res["amount"]["mid"]
        res["revenue_basis"] = f"유사 사례 계약 금액 중간값 ({res['amount']['n']}건)"
    return res


def next_notice(client_name):
    """같은 기관의 과거 공고 게시일로 차기 공고 예상 시점을 낸다."""
    norm = normalize_name(client_name)
    rows = [h for h in history() if h["segment"] == "BTG" and h["client_norm"] == norm and h["published_at"]]
    dates = sorted({parse_date(h["published_at"]) for h in rows if parse_date(h["published_at"])})
    if not dates:
        return None
    if len(dates) >= 2:
        gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
        cycle = int(statistics.median(gaps))
        spread = statistics.pstdev(gaps) if len(gaps) > 1 else 60
    else:
        cycle, spread = 365, 120
    cycle = max(cycle, 90)
    nxt = dates[-1] + timedelta(days=cycle)
    while nxt < today() - timedelta(days=30):
        nxt += timedelta(days=cycle)
    conf = int(max(15, min(90, 30 + 12 * len(dates) - spread / 3)))
    months = sorted({d.month for d in dates})
    return {"client_name": rows[-1]["client_name"], "predicted": nxt, "prep_from": nxt - timedelta(days=PREP_LEAD_DAYS),
            "cycle_days": cycle, "n": len(dates), "confidence": conf, "months": months,
            "last": dates[-1], "last_title": rows[-1]["title"], "last_budget": rows[-1]["budget"],
            "basis": f"과거 공고 {len(dates)}건 ({', '.join(str(d)[:7] for d in dates[-4:])}), 주기 약 {cycle}일"}


def forecasts(horizon_days=240):
    """차기 공고가 예상되는 기관 목록 (예상일 오름차순)."""
    names = {h["client_norm"]: h["client_name"] for h in history() if h["segment"] == "BTG"}
    out = []
    for norm, name in names.items():
        f = next_notice(name)
        if f and f["predicted"] <= today() + timedelta(days=horizon_days):
            out.append(f)
    return sorted(out, key=lambda f: f["predicted"])


def win_likelihood(b):
    """과거 수주·실패 이력으로 본 성사 가능성 (참고용 추정, 담당자 입력 성사 확률을 대체하지 않음)."""
    seg = "BTG" if b["bo_type"] == "BTG" else "BTB"
    decided = [h for h in history() if h["segment"] == seg and h["result"] in ("WON", "LOST")]
    if len(decided) < 3:
        return None
    k = 3.0
    p0 = sum(h["result"] == "WON" for h in decided) / len(decided)

    def rate(rows):
        return (sum(h["result"] == "WON" for h in rows) + p0 * k) / (len(rows) + k)
    factors = [("전체 " + seg, p0, len(decided))]
    norm = normalize_name(b.get("client_name"))
    same = [h for h in decided if h["client_norm"] == norm]
    if same:
        factors.append(("같은 기관·고객사", rate(same), len(same)))
    if b.get("source_channel"):
        ch = [h for h in decided if h["channel"] == b["source_channel"]]
        if ch:
            factors.append(("같은 발굴 경로", rate(ch), len(ch)))
    sim = [h for h in similar(b, limit=8) if h["result"] in ("WON", "LOST")]
    if sim:
        factors.append(("유사 사업", rate(sim), len(sim)))
    weights = {"전체 " + seg: 1, "같은 기관·고객사": 2, "같은 발굴 경로": 1, "유사 사업": 2}
    pct = sum(r * weights[n] for n, r, _ in factors) / sum(weights[n] for n, _, _ in factors)
    n_total = sum(c for _, _, c in factors[1:]) or 0
    reasons = [h["fail_reason"] for h in same + sim if h["result"] == "LOST" and h["fail_reason"]]
    return {"pct": int(round(pct * 100)), "confidence": int(min(85, 20 + 8 * n_total)),
            "factors": [(n, int(round(r * 100)), c) for n, r, c in factors],
            "top_fail": statistics.mode(reasons) if reasons else None}


def case_curation(b):
    """유사 수주 사례의 서비스 구성·인당 금액 → 큐레이션·견적 근거."""
    cases = similar(b, limit=5, won_only=True)
    freq = {}
    for c in cases:
        for s in c["svc"]:
            freq[s] = freq.get(s, 0) + 1
    return {"cases": cases, "services": sorted(freq.items(), key=lambda x: -x[1]),
            "per_person": _range([int(c["amount"] / c["headcount"]) for c in cases if c["amount"] and c["headcount"]])}
