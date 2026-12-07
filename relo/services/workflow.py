"""영업 단계, 후속 업무 자동 추천, 알림, 계약 생성 흐름."""
from datetime import timedelta

from ..constants import DEAL_STAGE_LABEL, DEAL_STAGE_PROB
from ..db import (add_business_days, audit, insert, now_str, q, q1, qv, today, today_str,
                  update, ex, jdump)

# 트리거 → (할 일, 영업일)
TASK_RULES = {
    "BO_QUALIFIED": ("첫 접촉 메일 발송", 2),
    "STAGE_CONTACT": ("니즈 파악 미팅 일정 확정", 5),
    "STAGE_NEEDS": ("고객사 프로필 입력 및 서비스 큐레이션 실행", 3),
    "STAGE_PROPOSAL": ("맞춤형 제안서·견적 작성 및 승인 요청", 3),
    "PROPOSAL_SUBMIT": ("제안서 피드백 확인 연락", 5),
    "NO_REPLY": ("미회신 고객사 리마인드 메일 발송", 0),
    "STAGE_NEGOTIATION": ("최종 견적 승인 요청", 3),
    "STAGE_WON": ("계약 정보 확정 및 운영 인수인계서 생성", 2),
    "CONTRACT_KICKOFF": ("운영 킥오프 미팅 진행", 7),
}


def notify(user_id, ntype, title, link=None, ref_key=None):
    if not user_id:
        return None
    if ref_key and q1("SELECT id FROM notification WHERE user_id = ? AND ref_key = ?", (user_id, ref_key)):
        return None
    return insert("notification", {"user_id": user_id, "type": ntype, "title": title, "link": link,
                                   "ref_key": ref_key, "created_at": now_str()})


def notify_role(roles, ntype, title, link=None, ref_key=None):
    marks = ",".join("?" for _ in roles)
    for u in q(f"SELECT id FROM user WHERE role IN ({marks}) AND is_active = 1", tuple(roles)):
        notify(u["id"], ntype, title, link, ref_key)


def create_task(rule_code, assignee_id, client_id=None, deal_id=None, contract_id=None,
                title=None, due=None, source="AUTO"):
    if rule_code in TASK_RULES:
        t, days = TASK_RULES[rule_code]
        title = title or t
        due = due or add_business_days(today(), days)
    # 같은 규칙의 열린 자동 업무가 있으면 중복 생성하지 않음
    if source == "AUTO" and q1("SELECT id FROM task WHERE rule_code = ? AND status = 'OPEN' AND "
                               "IFNULL(deal_id,0) = IFNULL(?,0) AND IFNULL(client_id,0) = IFNULL(?,0) AND "
                               "IFNULL(contract_id,0) = IFNULL(?,0)", (rule_code, deal_id, client_id, contract_id)):
        return None
    tid = insert("task", {"client_id": client_id, "deal_id": deal_id, "contract_id": contract_id,
                          "title": title, "due_date": str(due), "assignee_id": assignee_id,
                          "source": source, "rule_code": rule_code, "status": "OPEN",
                          "created_at": now_str()})
    if source == "AUTO":
        cname = qv("SELECT name FROM client WHERE id = ?", (client_id,), "") if client_id else ""
        notify(assignee_id, "TASK", f"[자동 업무] {cname} — {title} (기한 {due})",
               f"/clients/{client_id}#tab-sales" if client_id else "/tasks")
    return tid


def set_journey(client_id, journey):
    update("client", client_id, {"journey": journey, "updated_at": now_str()})


def next_code(prefix, table, col):
    year = today().year
    n = qv(f"SELECT COUNT(*) FROM {table} WHERE {col} LIKE ?", (f"{prefix}-{year}-%",)) + 1
    while q1(f"SELECT id FROM {table} WHERE {col} = ?", (f"{prefix}-{year}-{n:04d}",)):
        n += 1
    return f"{prefix}-{year}-{n:04d}"


def create_deal(client_id, title, owner_id, expected_amount=0, opportunity_id=None, stage="LEAD"):
    did = insert("deal", {"deal_code": next_code("DL", "deal", "deal_code"), "client_id": client_id,
                          "title": title, "stage": stage, "expected_amount": expected_amount,
                          "probability": DEAL_STAGE_PROB[stage], "owner_id": owner_id,
                          "opportunity_id": opportunity_id, "created_at": now_str(),
                          "updated_at": now_str(), "stage_changed_at": now_str()})
    c = q1("SELECT status FROM client WHERE id = ?", (client_id,))
    if c and c["status"] == "PROSPECT":
        update("client", client_id, {"status": "SALES", "bo_status": "CONVERTED"})
    return did


def change_stage(deal_id, stage, user_id=None, lost_reason=None):
    """영업 단계 변경 + 후속 업무 자동 생성. 수주 시 계약 초안 id를 반환한다."""
    deal = q1("SELECT * FROM deal WHERE id = ?", (deal_id,))
    if not deal or deal["stage"] == stage:
        return None
    data = {"stage": stage, "probability": DEAL_STAGE_PROB.get(stage, 0), "updated_at": now_str(),
            "stage_changed_at": now_str()}
    if stage == "LOST":
        data["lost_reason"] = lost_reason or "사유 미입력"
        data["close_date"] = today_str()
    insert("activity", {"deal_id": deal_id, "client_id": deal["client_id"], "type": "NEGOTIATION" if stage in ("NEGOTIATION", "WON") else "MEETING",
                        "occurred_at": now_str(),
                        "summary": f"영업 단계 변경: {DEAL_STAGE_LABEL.get(deal['stage'])} → {DEAL_STAGE_LABEL.get(stage)}"
                        + (f" (사유: {lost_reason})" if lost_reason else ""),
                        "created_by": user_id, "created_at": now_str()})
    update("deal", deal_id, data)
    owner = deal["owner_id"] or user_id
    cid = deal["client_id"]
    if stage in ("CONTACT", "NEEDS", "PROPOSAL", "NEGOTIATION"):
        create_task(f"STAGE_{stage}", owner, client_id=cid, deal_id=deal_id)
    if stage == "NEEDS":
        set_journey(cid, "ANALYSIS")
    if stage in ("PROPOSAL", "NEGOTIATION"):
        set_journey(cid, "PROPOSAL")
    contract_id = None
    if stage == "WON":
        update("deal", deal_id, {"close_date": today_str()})
        contract_id = create_contract_from_deal(deal_id, user_id)
        create_task("STAGE_WON", owner, client_id=cid, deal_id=deal_id, contract_id=contract_id)
        if deal["opportunity_id"]:
            update("opportunity", deal["opportunity_id"], {"status": "WON", "updated_at": now_str()})
    if stage == "LOST" and deal["opportunity_id"]:
        update("opportunity", deal["opportunity_id"], {"status": "LOST", "updated_at": now_str()})
    # 열린 단계성 업무 정리
    ex("UPDATE task SET status = 'DONE', done_at = ? WHERE deal_id = ? AND status = 'OPEN' AND rule_code = ?",
       (now_str(), deal_id, f"STAGE_{deal['stage']}"))
    audit("STAGE_CHANGE", "deal", deal_id, {"from": deal["stage"], "to": stage})
    return contract_id


def create_contract_from_deal(deal_id, user_id=None):
    from . import quote as quote_svc
    deal = q1("SELECT * FROM deal WHERE id = ?", (deal_id,))
    qt = quote_svc.latest_quote(deal_id, approved_only=True) or quote_svc.latest_quote(deal_id)
    start = today().replace(day=1) + timedelta(days=32)
    start = start.replace(day=1)
    months = (qt["months"] if qt else 12) or 12
    end_m = start.month - 1 + months
    end = start.replace(year=start.year + end_m // 12, month=end_m % 12 + 1) - timedelta(days=1)
    client = q1("SELECT * FROM client WHERE id = ?", (deal["client_id"],))
    ops = q1("SELECT id FROM user WHERE role = 'OPS' AND is_active = 1 ORDER BY "
             "(SELECT COUNT(*) FROM contract WHERE ops_owner_id = user.id AND status IN ('ACTIVE','EXPIRING')) LIMIT 1")
    ctid = insert("contract", {
        "contract_code": next_code("CT", "contract", "contract_code"), "client_id": deal["client_id"],
        "deal_id": deal_id, "quote_id": qt["id"] if qt else None,
        "title": f"{client['name']} 릴로케이션 서비스 계약",
        "start_date": str(start), "end_date": str(end),
        "amount": qt["supply_amount"] if qt else deal["expected_amount"], "vat": qt["vat"] if qt else 0,
        "headcount": qt["headcount"] if qt else 0, "sales_owner_id": deal["owner_id"],
        "ops_owner_id": ops["id"] if ops else None, "client_dept": "인사팀 (HR)",
        "payment_terms": "월별 실적 정산, 익월 말 지급", "status": "DRAFT",
        "created_at": now_str(), "updated_at": now_str(),
    })
    modules = {m["code"]: m for m in q("SELECT * FROM service_module")}
    if qt:
        for it in qt["items"]:
            m = modules.get(it["module_code"], {})
            qty = it["headcount"] * it["qty"] * (it["months"] if it["unit_type"] == "PER_MONTH" else 1)
            insert("contract_scope", {"contract_id": ctid, "module_code": it["module_code"], "in_scope": 1,
                                      "contracted_qty": qty, "unit": it["unit_type"],
                                      "extra_unit_price": int((m.get("unit_price") or it["unit_price"]) * 1.1),
                                      "extra_condition": f"계약 수량({qty}) 초과 시 건당 추가 과금"})
    # 범위 외 기본 항목
    for code in ("MOV", "REC"):
        if code in modules and not (qt and any(i["module_code"] == code for i in qt["items"])):
            insert("contract_scope", {"contract_id": ctid, "module_code": code, "in_scope": 0,
                                      "contracted_qty": 0, "unit": modules[code]["unit_type"],
                                      "extra_unit_price": modules[code]["unit_price"],
                                      "extra_condition": "요청 시 타 사업부 연계, 별도 견적"})
    set_journey(deal["client_id"], "CONTRACT")
    if ops:
        notify(ops["id"], "CONTRACT", f"[신규 계약] {client['name']} 계약 초안이 생성되었습니다. 인수인계를 확인하세요.",
               f"/contracts/{ctid}")
    audit("CREATE", "contract", ctid, {"from_deal": deal_id})
    # AC-08: 수주 처리만으로 운영 인수인계서까지 자동 생성
    from . import docgen
    _doc_id, hid = docgen.generate_handover(ctid, user_id)
    audit("GENERATE", "handover", hid, {"auto": True})
    return ctid


def activate_contract(contract_id, user_id=None):
    ct = q1("SELECT * FROM contract WHERE id = ?", (contract_id,))
    update("contract", contract_id, {"status": "ACTIVE", "updated_at": now_str()})
    update("client", ct["client_id"], {"status": "ACTIVE", "journey": "CARE", "updated_at": now_str()})
    create_task("CONTRACT_KICKOFF", ct["ops_owner_id"] or user_id, client_id=ct["client_id"],
                contract_id=contract_id)
    start = today()
    nm = (start.replace(day=1) + timedelta(days=32)).replace(day=1)
    from ..db import nth_business_day
    due = nth_business_day(nm.year, nm.month, 5)
    create_task("FIRST_REPORT", ct["ops_owner_id"] or user_id, client_id=ct["client_id"],
                contract_id=contract_id, title="첫 월간 결과 리포트 작성·제출", due=due)
    audit("ACTIVATE", "contract", contract_id)


def check_no_reply():
    """진행 중인 딜에서 마지막 활동 후 10일 이상 경과 시 리마인드 업무 생성."""
    n = 0
    limit = (today() - timedelta(days=10)).strftime("%Y-%m-%d")
    for d in q("SELECT d.* FROM deal d WHERE d.stage IN ('CONTACT','NEEDS','PROPOSAL','NEGOTIATION') "
               "AND d.is_deleted = 0"):
        last = qv("SELECT MAX(occurred_at) FROM activity WHERE deal_id = ?", (d["id"],), None)
        if last and last[:10] <= limit:
            if create_task("NO_REPLY", d["owner_id"], client_id=d["client_id"], deal_id=d["id"],
                           due=today()):
                n += 1
    return n


def renew_contract(contract_id, months=12, user_id=None):
    ct = q1("SELECT * FROM contract WHERE id = ?", (contract_id,))
    from ..db import parse_date
    start = parse_date(ct["end_date"]) + timedelta(days=1)
    end_m = start.month - 1 + months
    end = start.replace(year=start.year + end_m // 12, month=end_m % 12 + 1, day=1) - timedelta(days=1)
    new_id = insert("contract", {
        "contract_code": next_code("CT", "contract", "contract_code"), "client_id": ct["client_id"],
        "deal_id": ct["deal_id"], "quote_id": ct["quote_id"], "title": ct["title"] + " (재계약)",
        "start_date": str(start), "end_date": str(end), "amount": ct["amount"], "vat": ct["vat"],
        "headcount": ct["headcount"], "sales_owner_id": ct["sales_owner_id"],
        "ops_owner_id": ct["ops_owner_id"], "client_dept": ct["client_dept"],
        "payment_terms": ct["payment_terms"], "status": "DRAFT", "renewed_from_id": contract_id,
        "created_at": now_str(), "updated_at": now_str(),
    })
    for s in q("SELECT * FROM contract_scope WHERE contract_id = ?", (contract_id,)):
        s = dict(s)
        s.pop("id")
        s["contract_id"] = new_id
        insert("contract_scope", s)
    update("contract", contract_id, {"status": "RENEWED", "updated_at": now_str()})
    ex("UPDATE opportunity SET status = 'WON', updated_at = ? WHERE contract_id = ? AND opp_type = 'RENEWAL' "
       "AND status IN ('OPEN','IN_PROGRESS')", (now_str(), contract_id))
    set_journey(ct["client_id"], "CONTRACT")
    insert("contract_history", {"contract_id": contract_id, "changed_by": user_id, "changed_at": now_str(),
                                "diff_json": jdump({"renewed_to": new_id})})
    audit("RENEW", "contract", contract_id, {"new_contract": new_id})
    return new_id
