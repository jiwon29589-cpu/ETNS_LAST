"""BO(영업 기회) 공통: 조회, 고객사 연결, 키워드 분석, 중복 감지, 등록·수정, 단계 변경."""
import re
from difflib import SequenceMatcher

from ..constants import (CHANNELS, DEMAND_KEYWORDS, NEGATION_WORDS, STAGE_LABEL, STAGES, TARGET_GROUPS,
                         TERMINAL_STAGES)
from ..db import audit, insert, jdump, jload, now_str, parse_date, q, q1, today, update
from .common import next_code

JSON_FIELDS = ("target_groups", "keywords", "required_services")
TEXT_FIELDS = ("title", "purpose", "requirements_text", "evidence", "consult_summary", "task_summary")


def normalize_name(name):
    s = (name or "").lower()
    for w in ("주식회사", "(주)", "㈜", "유한회사", "inc.", "inc", "co.,ltd.", "co., ltd.", "ltd.", "ltd", "corp.", "corp",
              "korea", "코리아"):
        s = s.replace(w, "")
    return re.sub(r"[\s\.\,\-\(\)·]", "", s)


def get(bo_id):
    b = q1("SELECT b.*, c.name AS client_name, c.segment, c.industry, c.size, c.country, c.site, "
           "u.name AS owner_name FROM bo b LEFT JOIN client c ON c.id = b.client_id "
           "LEFT JOIN user u ON u.id = b.owner_id WHERE b.id = ? AND b.is_deleted = 0", (bo_id,))
    if b:
        for f in JSON_FIELDS:
            b[f] = jload(b[f], [])
        b["sd"] = jload(b["score_detail"], {})
        b["stage_label"] = STAGE_LABEL.get(b["bo_type"], {}).get(b["stage"], b["stage"] or "-")
        b["channel_label"] = CHANNELS.get(b["source_channel"], b["source_channel"] or "-")
        b["d_day"] = d_day(b)
    return b


def d_day(b):
    """BTG 마감일 또는 후속 BO 계약 종료일까지 남은 일수."""
    ref = b.get("deadline")
    if b.get("bo_type") == "FOLLOWUP" and b.get("contract_id"):
        ct = q1("SELECT end_date FROM contract WHERE id = ?", (b["contract_id"],))
        ref = ct["end_date"] if ct else None
    d = parse_date(ref)
    return (d - today()).days if d else None


def stages(bo_type):
    return STAGES.get(bo_type, [])


def full_text(b):
    return "\n".join(str(b.get(f) or "") for f in TEXT_FIELDS)


def detect_keywords(text, extra=()):
    """수요 키워드 탐지. 같은 문장에 부정 표현이 있으면 수요 근거로 보지 않는다."""
    found, negated = [], []
    sentences = re.split(r"[\n\.\!\?;]|(?:다\s)", text or "")
    for kw in list(DEMAND_KEYWORDS) + [k for k in extra if k]:
        hit = neg = False
        for s in sentences:
            if kw in s:
                if any(n in s for n in NEGATION_WORDS):
                    neg = True
                else:
                    hit = True
        if hit and kw not in found:
            found.append(kw)
        elif neg and not hit and kw not in negated:
            negated.append(kw)
    # 긴 키워드에 포함된 짧은 키워드는 중복 근거로 세지 않음 (예: '해외 파견' ⊃ '파견')
    found = [k for k in found if not any(k != o and k in o for o in found)]
    return found, negated


def detect_targets(text):
    return [t for t in TARGET_GROUPS if t in (text or "")]


def find_or_create_client(name, segment="BTB", industry=None, size=None, country=None, owner_id=None,
                          is_virtual=1):
    norm = normalize_name(name)
    c = q1("SELECT * FROM client WHERE name_normalized = ? AND is_deleted = 0", (norm,))
    if c:
        return c["id"], False
    cid = insert("client", {"client_code": next_code("C", "client", "client_code"), "name": name.strip(),
                            "name_normalized": norm, "segment": segment, "industry": industry, "size": size,
                            "country": country, "owner_id": owner_id, "is_virtual": is_virtual,
                            "created_at": now_str(), "updated_at": now_str()})
    return cid, True


def find_duplicates(client_name, title, bo_type, exclude_id=None, notice_no=None):
    """같은 고객사의 같은 BO(사업명 유사도 0.8 이상 또는 같은 공고 번호)를 찾는다.
    같은 고객사라도 다른 채용·사업·입찰 기회는 별도 BO로 본다."""
    norm = normalize_name(client_name)
    rows = q("SELECT b.id, b.bo_code, b.title, b.notice_no, b.bo_type FROM bo b JOIN client c ON c.id = b.client_id "
             "WHERE c.name_normalized = ? AND b.is_deleted = 0 AND b.bo_type = ?", (norm, bo_type))
    out = []
    for r in rows:
        if exclude_id and r["id"] == exclude_id:
            continue
        if notice_no and r["notice_no"] and notice_no.strip() == r["notice_no"].strip():
            out.append(dict(r, similarity=1.0))
            continue
        sim = SequenceMatcher(None, normalize_name(title), normalize_name(r["title"])).ratio()
        if sim >= 0.8:
            out.append(dict(r, similarity=round(sim, 2)))
    return out


def add_source(bo_id, channel, url=None, event_name=None, found_at=None, excerpt=None):
    return insert("bo_source", {"bo_id": bo_id, "channel": channel, "url": url, "event_name": event_name,
                                "found_at": found_at or str(today()), "excerpt": excerpt, "created_at": now_str()})


BO_COLUMNS = ("title", "status", "stage", "source_channel", "source_url", "source_event", "discovered_at",
              "verified_at", "purpose", "target_groups", "headcount", "headcount_conf", "entry_period",
              "period_months", "period_conf", "budget", "budget_conf", "keywords", "required_services",
              "requirements_text", "evidence", "consult_summary", "follow_up_date", "owner_id", "next_action",
              "due_date", "notice_no", "deadline", "task_summary", "eval_criteria", "submit_docs",
              "contract_method", "notice_status", "prep_days", "contract_id", "followup_kind",
              "expected_revenue", "win_prob", "proposal_amount", "is_virtual")


def _clean(data):
    out = {}
    for k in BO_COLUMNS:
        if k in data:
            v = data[k]
            if k in JSON_FIELDS and not isinstance(v, str):
                v = jdump(v or [])
            out[k] = v
    return out


def create(data, user_id=None):
    """BO 등록. data에는 client_name·bo_type·title 등 공통 필드를 넣는다."""
    seg = "BTG" if data["bo_type"] == "BTG" else "BTB"
    cid = data.get("client_id")
    if not cid:
        cid, _ = find_or_create_client(data["client_name"], seg, data.get("industry"), data.get("size"),
                                       data.get("country"), data.get("owner_id"), data.get("is_virtual", 1))
    row = _clean(data)
    row.update({"bo_code": next_code("BO", "bo", "bo_code"), "client_id": cid, "bo_type": data["bo_type"],
                "stage": data.get("stage") or stages(data["bo_type"])[0][0],
                "status": data.get("status") or "ACTIVE", "created_by": user_id,
                "created_at": now_str(), "updated_at": now_str()})
    row.setdefault("discovered_at", str(today()))
    # 검색 키워드 자동 보강 (부정 표현 제외)
    kws, _neg = detect_keywords(full_text(row) if isinstance(row, dict) else "")
    cur = jload(row.get("keywords"), [])
    row["keywords"] = jdump(cur + [k for k in kws if k not in cur])
    bo_id = insert("bo", row)
    if data.get("source_channel") or data.get("source_url") or data.get("source_event"):
        add_source(bo_id, data.get("source_channel"), data.get("source_url"), data.get("source_event"),
                   data.get("discovered_at"), (data.get("evidence") or "")[:500])
    audit("CREATE", "bo", bo_id, {"type": data["bo_type"], "title": data["title"]})
    return bo_id


def save(bo_id, data, user_id=None, reason=None):
    old = q1("SELECT * FROM bo WHERE id = ?", (bo_id,))
    row = _clean(data)
    changed = {k: v for k, v in row.items() if str(old.get(k) if old.get(k) is not None else "") != str(v if v is not None else "")}
    if not changed:
        return {}
    changed["updated_at"] = now_str()
    update("bo", bo_id, changed)
    diff = {k: {"before": old.get(k), "after": v} for k, v in changed.items() if k != "updated_at"}
    audit("UPDATE", "bo", bo_id, {"changes": diff, "reason": reason} if reason else {"changes": diff})
    return diff


def change_stage(bo_id, stage, user_id=None, reason=None):
    b = q1("SELECT * FROM bo WHERE id = ?", (bo_id,))
    valid = [s for s, _ in stages(b["bo_type"])]
    if stage not in valid:
        raise ValueError("잘못된 영업 단계입니다.")
    data = {"stage": stage, "updated_at": now_str()}
    if stage in TERMINAL_STAGES:
        data.update({"result": {"WON": "WON", "LOST": "LOST"}.get(stage, "DROPPED"), "result_reason": reason,
                     "closed_at": now_str(), "status": "CLOSED"})
    elif b["status"] == "CLOSED":
        data.update({"status": "ACTIVE", "result": None, "closed_at": None})
    update("bo", bo_id, data)
    audit("STAGE", "bo", bo_id, {"from": b["stage"], "to": stage, "reason": reason})


def mark_docs_outdated(bo_id, reason):
    """BO 분석(평가·큐레이션·견적·사업성)이 바뀌면 관련 문서를 '수정 필요'로 표시한다. 기존 문서는 덮어쓰지 않는다."""
    rows = q("SELECT id FROM sales_doc WHERE bo_id = ? AND is_deleted = 0 AND status != 'SENT'", (bo_id,))
    for r in rows:
        update("sales_doc", r["id"], {"needs_update": 1, "update_reason": reason, "updated_at": now_str()})
    update("bo", bo_id, {"analysis_updated_at": now_str()})
    return len(rows)
