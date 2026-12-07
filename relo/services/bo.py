"""BO 발굴: 자동 분류, 중복 식별, BO 점수 산정."""
import re
from difflib import SequenceMatcher

from ..db import (audit, cfgf, current_uid, insert, jdump, jload, now_str, parse_date,
                  q, q1, qv, today, update, ex)

# ------------------------------------------------------------------ 정규화·중복
_CORP_PATTERNS = [r"\(가상\)", r"주식회사", r"\(주\)", r"㈜", r"\(유\)", r"유한회사",
                  r"\bco\.?,?\s*ltd\.?", r"\bltd\.?", r"\binc\.?", r"\bcorp(oration)?\.?",
                  r"\bllc\b", r"\bgmbh\b", r"\bplc\b", r"\bs\.a\.", r"\bk\.k\."]


def normalize_name(name):
    s = (name or "").lower()
    for p in _CORP_PATTERNS:
        s = re.sub(p, "", s)
    s = re.sub(r"[\s\.\,\-\_\(\)\[\]&·'\"]", "", s)
    return s


def similarity(a, b):
    return SequenceMatcher(None, a or "", b or "").ratio()


def find_existing(name, biz_reg_no=None, exclude_id=None):
    """확정 중복(사업자번호 또는 정규화명 일치) 고객사를 찾는다."""
    if biz_reg_no:
        row = q1("SELECT * FROM client WHERE biz_reg_no = ? AND is_deleted = 0 AND merged_into_id IS NULL"
                 + (" AND id != ?" if exclude_id else ""),
                 (biz_reg_no, exclude_id) if exclude_id else (biz_reg_no,))
        if row:
            return row, "사업자등록번호 일치"
    norm = normalize_name(name)
    if norm:
        row = q1("SELECT * FROM client WHERE name_normalized = ? AND is_deleted = 0 AND merged_into_id IS NULL"
                 + (" AND id != ?" if exclude_id else ""),
                 (norm, exclude_id) if exclude_id else (norm,))
        if row:
            return row, "정규화 기업명 일치"
    return None, None


def find_similar(client_id, name, threshold=None):
    threshold = threshold or cfgf("dup_similarity", 0.85)
    norm = normalize_name(name)
    out = []
    for row in q("SELECT id, name, name_normalized FROM client WHERE id != ? AND is_deleted = 0 "
                 "AND merged_into_id IS NULL", (client_id,)):
        sim = similarity(norm, row["name_normalized"])
        if sim >= threshold:
            out.append((row, sim))
    return out


def register_dup_candidates(client_id):
    c = q1("SELECT * FROM client WHERE id = ?", (client_id,))
    n = 0
    for other, sim in find_similar(client_id, c["name"]):
        a, b = sorted([client_id, other["id"]])
        exists = q1("SELECT id FROM dup_candidate WHERE client_a = ? AND client_b = ?", (a, b))
        if exists:
            continue
        insert("dup_candidate", {"client_a": a, "client_b": b, "similarity": round(sim, 3),
                                 "reason": f"기업명 유사도 {sim:.0%}", "created_at": now_str()})
        n += 1
    return n


def merge_clients(keep_id, drop_id):
    """drop 고객사의 신호·이력·영업 데이터를 keep 고객사로 통합한다."""
    keep = q1("SELECT * FROM client WHERE id = ?", (keep_id,))
    drop = q1("SELECT * FROM client WHERE id = ?", (drop_id,))
    for table in ("bo_signal", "client_profile", "curation", "deal", "activity", "quote", "document",
                  "contract", "esrm_case", "anomaly", "report", "opportunity", "task", "client_history"):
        ex(f"UPDATE {table} SET client_id = ? WHERE client_id = ?", (keep_id, drop_id))
    update("client", drop_id, {"merged_into_id": keep_id, "is_deleted": 1, "updated_at": now_str()})
    if not keep["biz_reg_no"] and drop["biz_reg_no"]:
        update("client", keep_id, {"biz_reg_no": drop["biz_reg_no"]})
    if not keep["owner_id"] and drop["owner_id"]:
        update("client", keep_id, {"owner_id": drop["owner_id"]})
    add_history(keep_id, "MERGE", f"중복 고객사 '{drop['name']}'({drop['client_code']})의 이력을 통합")
    ex("UPDATE dup_candidate SET status = 'MERGED', handled_by = ?, handled_at = ? "
       "WHERE (client_a = ? AND client_b = ?) OR (client_a = ? AND client_b = ?)",
       (current_uid(), now_str(), keep_id, drop_id, drop_id, keep_id))
    # 다른 후보 쌍에서 drop 고객사는 정리
    ex("UPDATE dup_candidate SET status = 'MERGED' WHERE status = 'PENDING' AND (client_a = ? OR client_b = ?)",
       (drop_id, drop_id))
    rescore_client(keep_id)
    audit("MERGE", "client", keep_id, {"merged": drop_id})


def add_history(client_id, event, detail):
    insert("client_history", {"client_id": client_id, "event": event, "detail": detail,
                              "user_id": current_uid(), "at": now_str()})


def next_client_code():
    n = qv("SELECT COUNT(*) FROM client") + 1
    while q1("SELECT id FROM client WHERE client_code = ?", (f"CL-{n:06d}",)):
        n += 1
    return f"CL-{n:06d}"


# ------------------------------------------------------------------ 자동 분류
TYPE_KEYWORDS = [
    ("EXPAT_DISPATCH", ["주재원", "파견", "expat", "assignment"]),
    ("FOREIGN_ENTRY", ["한국 법인", "한국법인", "국내 진출", "한국 지사", "지사 설립", "한국 진출", "korea entry"]),
    ("OVERSEAS_EXPANSION", ["해외 법인", "해외 진출", "현지 공장", "해외 공장", "글로벌 거점", "해외 지사"]),
    ("FOREIGN_HIRING", ["채용", "hiring", "모집", "recruit", "외국인 인재"]),
]
INDUSTRY_KEYWORDS = [
    ("반도체·전자", ["반도체", "전자", "디스플레이", "배터리", "semiconductor"]),
    ("IT/SW", ["it", "소프트웨어", "ai", "플랫폼", "클라우드", "게임", "software"]),
    ("자동차·모빌리티", ["자동차", "모빌리티", "전기차", "부품", "automotive"]),
    ("제약·바이오", ["제약", "바이오", "의료기기", "헬스케어", "pharma"]),
    ("금융", ["금융", "은행", "증권", "보험", "핀테크", "bank"]),
    ("컨설팅·전문서비스", ["컨설팅", "회계", "법무", "consulting"]),
    ("에너지·화학", ["에너지", "화학", "정유", "수소", "태양광"]),
    ("유통·소비재", ["유통", "소비재", "식품", "화장품", "리테일", "패션"]),
    ("제조", ["제조", "기계", "조선", "철강", "플랜트"]),
]
SIZE_KEYWORDS = [
    ("외국계 지사", ["외국계", "글로벌 본사", "한국 지사", "한국 법인"]),
    ("대기업", ["대기업", "그룹", "상장"]),
    ("중견기업", ["중견"]),
    ("스타트업", ["스타트업", "startup"]),
    ("중소기업", ["중소"]),
]


def _match(text, table, default):
    low = text.lower()
    for value, words in table:
        if any(w in low for w in words):
            return value
    return default


def classify_signal(raw):
    """수집 원문(raw)에서 기업 정보와 수요 신호를 추출·분류한다."""
    text = " ".join(str(raw.get(k, "")) for k in ("title", "body", "company_info"))
    signal_type = _match(text, TYPE_KEYWORDS, "FOREIGN_HIRING")
    industry = _match(raw.get("company_info", "") + " " + text, INDUSTRY_KEYWORDS, "기타")
    size = _match(raw.get("company_info", ""), SIZE_KEYWORDS, None) or _match(text, SIZE_KEYWORDS, "중소기업")
    m = re.findall(r"(\d{1,4})\s*명", text)
    headcount = max(int(x) for x in m) if m else 0
    d = re.search(r"(20\d\d)[-./년 ]\s*(\d{1,2})", raw.get("body", ""))
    expected = f"{d.group(1)}-{int(d.group(2)):02d}-01" if d else None
    return {
        "company": raw.get("company", "").strip(),
        "biz_reg_no": raw.get("biz_reg_no") or None,
        "origin_country": raw.get("origin_country") or ("대한민국" if signal_type in ("OVERSEAS_EXPANSION", "EXPAT_DISPATCH") else None),
        "signal_type": signal_type,
        "industry": industry,
        "size": size,
        "expected_headcount": headcount,
        "expected_date": expected,
        "title": raw.get("title", ""),
        "background": raw.get("body", ""),
        "source_name": raw.get("source", ""),
        "source_url": raw.get("url", ""),
        "direction": "OUTBOUND" if signal_type in ("OVERSEAS_EXPANSION", "EXPAT_DISPATCH") else "INBOUND",
    }


def ingest_signal(info, raw=None, collected_at=None, owner_id=None):
    """분류된 신호를 저장한다. 확정 중복이면 기존 고객사에 이력을 통합하고, 유사명이면 중복 후보로 등록한다.
    반환: (client_id, is_new_client, dup_candidates)"""
    existing, reason = find_existing(info["company"], info.get("biz_reg_no"))
    created = False
    if existing:
        client_id = existing["id"]
        add_history(client_id, "SIGNAL_MERGED", f"신규 신호 자동 통합 ({reason}): {info['title'][:60]}")
        if existing["direction"] != info["direction"] and existing["direction"] != "BOTH":
            update("client", client_id, {"direction": "BOTH"})
    else:
        client_id = insert("client", {
            "client_code": next_client_code(), "name": info["company"],
            "name_normalized": normalize_name(info["company"]), "biz_reg_no": info.get("biz_reg_no"),
            "industry": info["industry"], "size": info["size"], "origin_country": info.get("origin_country"),
            "direction": info["direction"], "owner_id": owner_id,
            "created_at": collected_at or now_str(), "updated_at": collected_at or now_str(),
        })
        created = True
        add_history(client_id, "DISCOVERED", f"BO 자동 발굴 — {info['source_name']}")
    insert("bo_signal", {
        "client_id": client_id, "signal_type": info["signal_type"], "title": info["title"],
        "background": info["background"], "expected_headcount": info["expected_headcount"],
        "expected_date": info["expected_date"], "source_name": info["source_name"],
        "source_url": info["source_url"], "collected_at": collected_at or now_str(),
        "raw_json": jdump(raw or {}),
    })
    dups = register_dup_candidates(client_id) if created else 0
    rescore_client(client_id)
    return client_id, created, dups


# ------------------------------------------------------------------ BO 점수
def _industry_score(industry):
    row = q1("SELECT extra FROM code_table WHERE grp = 'INDUSTRY' AND name = ?", (industry,))
    try:
        return float(row["extra"]) if row else 5.0
    except (TypeError, ValueError):
        return 5.0


def _size_score(size):
    row = q1("SELECT extra FROM code_table WHERE grp = 'SIZE' AND name = ?", (size,))
    try:
        return float(row["extra"]) if row else 4.0
    except (TypeError, ValueError):
        return 4.0


TYPE_SCORE = {"FOREIGN_ENTRY": 15, "EXPAT_DISPATCH": 13, "FOREIGN_HIRING": 12, "EXISTING_DEMAND": 12,
              "OVERSEAS_EXPANSION": 9}


def signal_verified(sig, t=None):
    """출처 확인일이 유효 기간 안이면 True. 확인 기록이 없거나 오래되면 미확인."""
    t = t or today()
    d = parse_date(sig.get("verified_at"))
    return bool(d) and (t - d).days <= cfgf("verify_days", 30)


def compute_bo_score(client, signals):
    """BTB 후보 점수 (가설, 100점): 수요 신호 35 + 서비스 적합성 30 + 시급성 20 + 접근 가능성 15.
    정보가 부족한 항목은 '미확인'으로 표시하고 점수를 낮게 준다. 실제 수요는 담당자가 검증한다."""
    from ..constants import SIGNAL_TYPES
    t = today()
    detail = []   # (group, label, value, score, max, unverified)

    # S. 수요 신호 35
    best_type = max(signals, key=lambda s: TYPE_SCORE.get(s["signal_type"], 0))["signal_type"] if signals else None
    detail.append(("S", "수요 유형", SIGNAL_TYPES.get(best_type, "미확인"), TYPE_SCORE.get(best_type, 0), 15, not best_type))
    hc = max([s["expected_headcount"] or 0 for s in signals] or [0])
    hcs = 12 if hc >= 50 else 10 if hc >= 20 else 8 if hc >= 10 else 5 if hc >= 5 else 3 if hc >= 1 else 0
    detail.append(("S", "예상 지원 인원", f"{hc}명" if hc else "미확인", hcs, 12, not hc))
    recent = [s for s in signals if (d := parse_date(s["collected_at"])) and (t - d).days <= 183]
    rc = len(recent)
    detail.append(("S", "최근 6개월 신호", f"{rc}건", 8 if rc >= 3 else 6 if rc == 2 else 4 if rc == 1 else 0, 8, False))

    # F. 서비스 적합성 30
    ind = _industry_score(client["industry"]) * 12 / 15
    detail.append(("F", "산업군 적합도", client["industry"] or "미확인", round(ind, 1), 12, not client["industry"]))
    detail.append(("F", "기업 규모", client["size"] or "미확인", _size_score(client["size"]), 10, not client["size"]))
    kinds = {s["signal_type"] for s in signals}
    detail.append(("F", "복합 수요 (서비스 연계 폭)", f"수요 유형 {len(kinds)}종", 8 if len(kinds) >= 2 else 5 if kinds else 0, 8,
                   False))

    # U. 시급성 20
    last = max([parse_date(s["collected_at"]) for s in signals if s["collected_at"]] or [None], default=None)
    age = (t - last).days if last else 999
    detail.append(("U", "최근 신호 경과일", f"{age}일" if last else "미확인",
                   12 if age <= 7 else 8 if age <= 30 else 4 if age <= 90 else 0, 12, not last))
    future = [parse_date(s["expected_date"]) for s in signals if s["expected_date"]]
    future = [d for d in future if d and d >= t.replace(day=1)]
    if future:
        months = ((min(future) - t).days) / 30.4
        detail.append(("U", "입국·파견 예정 시점", f"{min(future):%Y-%m}", 8 if months <= 3 else 5 if months <= 6 else 2, 8, False))
    else:
        detail.append(("U", "입국·파견 예정 시점", "미확인", 1, 8, True))

    # A. 접근 가능성 15
    if client["status"] == "ACTIVE":
        acs, acl = 6, "기존 계약 고객 (접점 있음)"
    elif client["past_customer"]:
        acs, acl = 4, "과거 거래 후 휴면"
    else:
        acs, acl = 2, "신규 개척"
    detail.append(("A", "거래 이력·접점", acl, acs, 6, False))
    detail.append(("A", "담당자 배정", "배정" if client["owner_id"] else "미배정", 4 if client["owner_id"] else 0, 4, False))
    verified = [s for s in signals if signal_verified(s, t)]
    if verified:
        vd = max(parse_date(s["verified_at"]) for s in verified)
        detail.append(("A", "출처 확인", f"확인 {vd}", 5, 5, False))
    elif any(s["source_url"] for s in signals):
        detail.append(("A", "출처 확인", "미확인 (출처 링크만 있음)", 2, 5, True))
    else:
        detail.append(("A", "출처 확인", "미확인", 0, 5, True))

    base = {"S": 35, "F": 30, "U": 20, "A": 15}
    weights = {"S": cfgf("w_signal", 35), "F": cfgf("w_fit", 30), "U": cfgf("w_urgency", 20), "A": cfgf("w_access", 15)}
    wsum = sum(weights.values()) or 100
    sec = {k: 0.0 for k in base}
    for g, _l, _v, got, _mx, _u in detail:
        sec[g] += got
    # 각 구분 달성률 × 배점, 배점 합이 100이 아니면 100점 만점으로 환산
    sections = {k: sec[k] / base[k] * weights[k] * 100 / wsum for k in base}
    total = round(min(sum(sections.values()), 100), 1)
    grade = ("A" if total >= cfgf("grade_a", 80) else "B" if total >= cfgf("grade_b", 60)
             else "C" if total >= cfgf("grade_c", 40) else "D")
    bonus = 5 if age <= 7 else 2 if age <= 30 else 0
    reasons = sorted(detail, key=lambda d: d[3] / d[4] if d[4] else 0, reverse=True)[:3]
    payload = {
        "items": [{"group": g, "label": l, "value": v, "score": s, "max": m, "unverified": u}
                  for g, l, v, s, m, u in detail],
        "sections": {k: round(v, 1) for k, v in sections.items()},
        "weights": {k: round(weights[k] * 100 / wsum, 1) for k in base},
        "reasons": [f"{l}: {v} ({s:g}/{m})" for _g, l, v, s, m, _u in reasons],
        "unverified": [l for _g, l, _v, _s, _m, u in detail if u],
    }
    return total, grade, round(total + bonus, 1), payload


def rescore_client(client_id):
    c = q1("SELECT * FROM client WHERE id = ?", (client_id,))
    if not c:
        return
    signals = q("SELECT * FROM bo_signal WHERE client_id = ?", (client_id,))
    score, grade, prio, payload = compute_bo_score(c, signals)
    update("client", client_id, {"bo_score": score, "bo_grade": grade, "bo_priority": prio,
                                 "score_detail": jdump(payload)})


def rescore_all():
    ids = [r["id"] for r in q("SELECT id FROM client WHERE is_deleted = 0")]
    for i in ids:
        rescore_client(i)
    return len(ids)


def score_detail(client):
    return jload(client.get("score_detail"), {"items": [], "sections": {}, "reasons": [], "unverified": []})


def verify_signal(signal_id, user_id=None):
    sig = q1("SELECT * FROM bo_signal WHERE id = ?", (signal_id,))
    update("bo_signal", signal_id, {"verified_at": str(today()), "verified_by": user_id or current_uid()})
    add_history(sig["client_id"], "VERIFY", f"출처 확인: {sig['source_name'] or '-'} — {sig['title'][:50]}")
    rescore_client(sig["client_id"])
    return sig["client_id"]


def approach(signal_type):
    from ..constants import SIGNAL_APPROACH
    return SIGNAL_APPROACH.get(signal_type, ("담당자 판단", []))
