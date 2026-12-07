"""알림, 업무, 코드 채번 공통 헬퍼."""
from ..db import add_business_days, insert, now_str, q, q1, qv, today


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


def create_task(title, assignee_id, bo_id=None, rule_code=None, due=None, days=3, source="AUTO",
                contract_id=None, doc_id=None):
    """업무 생성. 같은 규칙의 열린 자동 업무가 있으면 만들지 않는다."""
    if source == "AUTO" and rule_code and q1(
            "SELECT id FROM task WHERE rule_code = ? AND status = 'OPEN' AND IFNULL(bo_id,0) = IFNULL(?,0) "
            "AND IFNULL(contract_id,0) = IFNULL(?,0)", (rule_code, bo_id, contract_id)):
        return None
    due = due or add_business_days(today(), days)
    tid = insert("task", {"bo_id": bo_id, "contract_id": contract_id, "doc_id": doc_id, "title": title,
                          "due_date": str(due), "assignee_id": assignee_id, "source": source,
                          "rule_code": rule_code, "status": "OPEN", "created_at": now_str()})
    if source == "AUTO":
        notify(assignee_id, "TASK", f"[다음 업무] {title} (기한 {due})", f"/bo/{bo_id}" if bo_id else "/tasks")
    return tid


def next_code(prefix, table, col):
    year = today().year
    n = qv(f"SELECT COUNT(*) FROM {table} WHERE {col} LIKE ?", (f"{prefix}-{year}-%",)) + 1
    while q1(f"SELECT 1 FROM {table} WHERE {col} = ?", (f"{prefix}-{year}-{n:04d}",)):
        n += 1
    return f"{prefix}-{year}-{n:04d}"
