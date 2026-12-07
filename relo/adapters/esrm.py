"""ESRM 연동 어댑터.

1차: MockESRMAdapter — 계약별 서비스 케이스를 가상으로 생성·진행시킨다 (비식별 데이터만).
2차: 승인된 ESRM API 확보 시 RealESRMAdapter의 fetch_cases / push_contract만 구현한다.
"""
import random
from datetime import datetime, timedelta

from ..constants import REQUEST_TYPES

MODULE_WEIGHT = {"IMM": 3, "LFT": 1, "HOU": 2, "SET": 3, "DEP": 1, "OUT": 2, "HOT": 3}
OOS_TYPES = {"HOU": "추가 주거 투어", "SET": "자녀 학교 상담", "IMM": "가족 비자", "HOT": "야간 긴급 지원"}


def trait(contract_id):
    """계약별 시나리오: 0 일반 / 1 범위 외 다발 / 2 처리 지연 / 3 만족도 저하 / 4 최근 급증 / 5 고이용."""
    return contract_id % 6


def _fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def generate_cases(ct, scopes, start, end, rng, seq_start=1, today=None):
    """[start, end] 구간의 신규 케이스 원문(ESRM 응답 형식)을 만든다."""
    today = today or end
    tr = trait(ct["id"])
    in_mods = [s["module_code"] for s in scopes if s["in_scope"] and s["module_code"] in MODULE_WEIGHT]
    if not in_mods:
        return []
    weights = [MODULE_WEIGHT[m] for m in in_mods]
    not_in = [m for m in MODULE_WEIGHT if m not in in_mods]
    hc = max(ct["headcount"] or 5, 3)
    per_day = hc * 0.25 / 30 * (1.4 if tr == 5 else 1.0)
    out = []
    seq = seq_start
    d = start
    while d <= end:
        rate = per_day * (0.4 if d.weekday() >= 5 else 1.0)
        if tr == 4 and (today - d).days <= 30:
            rate *= 2.2
        n = int(rate) + (1 if rng.random() < rate - int(rate) else 0)
        for _ in range(n):
            oos_p = 0.18 if tr == 1 else 0.04
            in_scope = 1
            if rng.random() < oos_p:
                in_scope = 0
                if not_in and rng.random() < 0.35:
                    m = rng.choice(not_in)
                    rt = rng.choice(REQUEST_TYPES[m])
                else:
                    m = rng.choice([x for x in in_mods if x in OOS_TYPES] or in_mods)
                    rt = OOS_TYPES.get(m, rng.choice(REQUEST_TYPES[m]))
            else:
                m = rng.choices(in_mods, weights)[0]
                rt = rng.choice(REQUEST_TYPES[m])
            req = datetime(d.year, d.month, d.day, rng.randint(9, 18), rng.randint(0, 59))
            out.append({"case_id": f"CS-{ct['id']:04d}-{seq:05d}", "contract_id": ct["id"],
                        "client_id": ct["client_id"], "module_code": m, "request_type": rt,
                        "requested_at": _fmt(req), "status": "OPEN", "completed_at": None,
                        "in_scope": in_scope, "csat": None})
            seq += 1
        d += timedelta(days=1)
    for c in out:
        progress_case(c, ct["id"], rng, today)
    return out


def progress_case(c, contract_id, rng, today):
    """케이스 처리 진행 시뮬레이션 (경과일에 따라 완료 처리, 만족도 부여)."""
    if c["status"] in ("DONE", "CANCELLED"):
        return c
    tr = trait(contract_id)
    req = datetime.strptime(c["requested_at"], "%Y-%m-%d %H:%M:%S")
    age = (datetime(today.year, today.month, today.day, 23, 0) - req).days
    base = {"IMM": 6, "LFT": 3, "HOU": 7, "SET": 3, "DEP": 5, "OUT": 8, "HOT": 1}.get(c["module_code"], 4)
    dur = max(1, int(rng.gauss(base * (1.9 if tr == 2 else 1.0), base * 0.35)))
    if tr == 2 and age <= 25 and rng.random() < 0.35:
        dur = age + 10  # 지연 케이스
    if age >= dur:
        if rng.random() < 0.02:
            c["status"] = "CANCELLED"
            return c
        c["status"] = "DONE"
        comp = req + timedelta(days=dur, hours=rng.randint(0, 6))
        c["completed_at"] = _fmt(comp)
        mean = 3.2 if (tr == 3 and age <= 45) else (3.9 if tr == 2 else 4.5)
        c["csat"] = round(max(1, min(5, rng.gauss(mean, 0.5))), 1)
    elif age >= 1:
        c["status"] = "IN_PROGRESS"
    return c


class ESRMUnavailable(Exception):
    """모의 ESRM 응답 실패 (실패 재현용)."""


def demo_a_cases(ct, today, in_scope_modules=("IMM", "HOU", "SET")):
    """시나리오 A(가상): 20건 중 18건 완료, 범위 외 요청 4건(반복 생활 문의)은 전체 20건에 포함."""
    plan = ([("IMM", "비자 신청")] * 5 + [("IMM", "외국인등록")] * 3 + [("HOU", "주거 투어")] * 3 +
            [("HOU", "임대차 계약 지원")] * 1 + [("SET", "은행 계좌 개설")] * 2 + [("SET", "휴대폰 개통")] * 2)
    out = []
    for i, (m, rt) in enumerate(plan + [("HOT", "생활 상담")] * 4):
        req = datetime(today.year, today.month, today.day, 10, 0) - timedelta(days=24 - i)
        in_scope = 1 if m in in_scope_modules else 0
        done = i not in (10, 15)          # 2건 처리 중
        comp = req + timedelta(days=2 if m in ("SET", "HOT") else 4)
        out.append({"case_id": f"CS-DEMOA-{i + 1:03d}", "contract_id": ct["id"], "client_id": ct["client_id"],
                    "module_code": m, "request_type": rt, "requested_at": _fmt(req),
                    "status": "DONE" if done else "IN_PROGRESS", "completed_at": _fmt(comp) if done else None,
                    "in_scope": in_scope, "csat": (4.6 if i % 3 else 4.2) if done else None})
    return out


class MockESRMAdapter:
    name = "mock"

    def __init__(self, seed=None):
        self.rng = random.Random(seed)

    def health_check(self, simulate_fail=False):
        if simulate_fail:
            raise ESRMUnavailable("ESRM 모의 응답 오류 (HTTP 503 Service Unavailable)")

    def fetch_cases(self, ct, scopes, since, today, seq_start, open_cases):
        """since 이후 신규 케이스와, 기존 미완료 케이스의 갱신 상태를 반환한다."""
        new = generate_cases(ct, scopes, since, today, self.rng, seq_start, today) if since <= today else []
        updated = [progress_case(dict(c), ct["id"], self.rng, today) for c in open_cases]
        return new, updated

    def push_contract(self, payload):
        return {"status": "ACCEPTED", "receipt_id": f"ESRM-RCV-{self.rng.randint(100000, 999999)}",
                "contract_id": payload.get("contract_id")}


class RealESRMAdapter:
    name = "real"

    def fetch_cases(self, *a, **kw):
        raise NotImplementedError("승인된 ESRM API 확보 후 구현합니다.")

    def push_contract(self, payload):
        raise NotImplementedError("승인된 ESRM API 확보 후 구현합니다.")


def get_adapter(kind="mock", seed=None):
    return RealESRMAdapter() if kind == "real" else MockESRMAdapter(seed)
