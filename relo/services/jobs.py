"""배치 작업 (수집·동기화·알림·기회 스캔·자동 리포트)과 간이 스케줄러."""
import threading
import time
import traceback
from datetime import datetime, timedelta

from flask import current_app

from ..adapters import bo_source, esrm
from ..db import (audit, commit, insert, jdump, now_str, parse_date, q, q1, qv, today, update)
from . import bo as bo_svc
from . import care, opportunity, report
from .workflow import check_no_reply


def log(kind, status, count=0, message="", payload=None, user_id=None):
    insert("sync_log", {"kind": kind, "status": status, "count": count, "message": message,
                        "payload": jdump(payload) if payload is not None else None, "user_id": user_id,
                        "at": now_str()})


def collect_bo(user_id=None, count=None):
    adapter = bo_source.get_adapter(current_app.config.get("BO_SOURCE_ADAPTER", "mock"))
    names = [r["name"] for r in q("SELECT name FROM client WHERE is_deleted = 0 ORDER BY RANDOM() LIMIT 60")]
    raws = adapter.fetch(today(), count, names)
    new_clients = merged = dups = 0
    for raw in raws:
        info = bo_svc.classify_signal(raw)
        _cid, created, d = bo_svc.ingest_signal(info, raw, collected_at=raw["published_at"] + " 09:00:00")
        new_clients += 1 if created else 0
        merged += 0 if created else 1
        dups += d
    msg = f"신호 {len(raws)}건 수집 · 신규 BO {new_clients}건 · 기존 고객사 통합 {merged}건 · 중복 후보 {dups}건"
    log("BO_COLLECT", "OK", len(raws), msg, user_id=user_id)
    audit("COLLECT", "bo_signal", None, msg, user_id)
    commit()
    return msg


class SyncFailed(Exception):
    pass


def esrm_sync(user_id=None, contract_id=None, simulate_fail=False):
    """ESRM 집계 모의 동기화. 실패 시 이번 동기화분을 모두 되돌리고 기존 데이터를 보존한다.
    중복 전송 방지 키: case_id (이미 있는 케이스는 건너뜀)."""
    from ..db import get_db
    adapter = esrm.get_adapter(current_app.config.get("ESRM_ADAPTER", "mock"))
    t = today()
    sql = ("SELECT ct.*, c.client_code FROM contract ct JOIN client c ON c.id = ct.client_id "
           "WHERE ct.status IN ('ACTIVE','EXPIRING') AND ct.is_deleted = 0 AND ct.bid_id IS NULL")
    cts = q(sql + " AND ct.id = ?", (contract_id,)) if contract_id else q(sql)
    new_n = upd_n = 0
    try:
        for i, ct in enumerate(cts):
            if simulate_fail and i == len(cts) // 2:
                adapter.health_check(simulate_fail=True)   # 중간에 실패 → 앞선 반영분도 롤백
            if ct["client_code"] == "CL-DEMO-A":
                mods = [r["module_code"] for r in q("SELECT module_code FROM contract_scope WHERE contract_id = ? "
                                                    "AND in_scope = 1", (ct["id"],))]
                new = esrm.demo_a_cases(ct, t, mods)
                updated, open_cases = [], []
            else:
                scopes = q("SELECT * FROM contract_scope WHERE contract_id = ?", (ct["id"],))
                last = qv("SELECT MAX(requested_at) FROM esrm_case WHERE contract_id = ?", (ct["id"],), None)
                since = ((parse_date(last) + timedelta(days=1)) if last
                         else max(parse_date(ct["start_date"]), t - timedelta(days=30)))
                seq = qv("SELECT COUNT(*) FROM esrm_case WHERE contract_id = ?", (ct["id"],)) + 1
                open_cases = q("SELECT * FROM esrm_case WHERE contract_id = ? AND status IN ('OPEN','IN_PROGRESS')",
                               (ct["id"],))
                new, updated = adapter.fetch_cases(ct, scopes, since, t, seq, open_cases)
            for c in new:
                if not q1("SELECT id FROM esrm_case WHERE case_id = ?", (c["case_id"],)):
                    insert("esrm_case", c)
                    new_n += 1
            for c, old in zip(updated, open_cases):
                if c["status"] != old["status"]:
                    update("esrm_case", old["id"], {"status": c["status"], "completed_at": c["completed_at"],
                                                    "csat": c["csat"]})
                    upd_n += 1
            update("contract", ct["id"], {"esrm_pulled_at": now_str()})
        if simulate_fail and not cts:
            adapter.health_check(simulate_fail=True)
    except esrm.ESRMUnavailable as e:
        get_db().rollback()
        msg = f"동기화 실패 — {e}. 이번 동기화분은 반영하지 않았고 기존 데이터를 그대로 유지했습니다. 잠시 후 다시 시도하세요."
        log("ESRM_SYNC", "ERROR", 0, msg, user_id=user_id)
        audit("ESRM_SYNC_FAIL", "contract", contract_id, msg, user_id)
        commit()
        raise SyncFailed(msg) from e
    anomalies = care.detect_anomalies(contract_id)
    opps = opportunity.scan(contract_id)
    msg = (f"계약 {len(cts)}건 동기화 · 신규 케이스 {new_n}건 · 상태 갱신 {upd_n}건 · 특이사항 {anomalies}건 · "
           f"추가 영업 기회 {opps}건")
    log("ESRM_SYNC", "OK", new_n + upd_n, msg, user_id=user_id)
    commit()
    return msg


def esrm_payload(contract_id):
    ct = q1("SELECT * FROM contract WHERE id = ?", (contract_id,))
    client = q1("SELECT client_code FROM client WHERE id = ?", (ct["client_id"],))
    scopes = q("SELECT * FROM contract_scope WHERE contract_id = ?", (contract_id,))
    sla = {m["code"]: m["sla_days"] for m in q("SELECT code, sla_days FROM service_module")}
    return {
        "schema_version": "1.0",
        "contract_id": ct["contract_code"],
        "client_id": client["client_code"],
        "status": ct["status"],
        "period": {"start": ct["start_date"], "end": ct["end_date"]},
        "headcount": ct["headcount"],
        "amount": {"supply": ct["amount"], "vat": ct["vat"], "currency": "KRW"},
        "owners": {"sales_user_id": f"U-{ct['sales_owner_id'] or 0:03d}", "ops_user_id": f"U-{ct['ops_owner_id'] or 0:03d}"},
        "scope": [{"module": s["module_code"], "in_scope": bool(s["in_scope"]), "qty": s["contracted_qty"],
                   "unit": s["unit"], "sla_days": sla.get(s["module_code"], 5),
                   "extra": {"unit_price": s["extra_unit_price"], "condition": s["extra_condition"]}}
                  for s in scopes],
        "exported_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S+09:00"),
    }


def esrm_export(contract_id, user_id=None):
    adapter = esrm.get_adapter(current_app.config.get("ESRM_ADAPTER", "mock"))
    payload = esrm_payload(contract_id)
    res = adapter.push_contract(payload)
    update("contract", contract_id, {"esrm_synced_at": now_str()})
    log("ESRM_EXPORT", res.get("status", "OK"), 1, f"{payload['contract_id']} 전송 — 접수번호 {res.get('receipt_id')}",
        payload, user_id)
    audit("ESRM_EXPORT", "contract", contract_id, res, user_id)
    commit()
    return payload, res


def alert_scan(user_id=None):
    a = care.refresh_contract_status()
    b = care.report_due_alerts()
    c = care.task_due_alerts()
    d = check_no_reply()
    msg = f"만료 알림 {a}건 · 리포트 일정 알림 {b}건 · 업무 기한 알림 {c}건 · 리마인드 업무 {d}건"
    log("ALERT_SCAN", "OK", a + b + c + d, msg, user_id=user_id)
    commit()
    return msg


def opp_scan(user_id=None):
    n = opportunity.scan()
    msg = f"추가 영업·재계약 기회 {n}건 신규 발굴"
    log("OPP_SCAN", "OK", n, msg, user_id=user_id)
    commit()
    return msg


def anomaly_scan(user_id=None):
    n = care.detect_anomalies()
    msg = f"특이사항 {n}건 신규 감지"
    log("ANOMALY_SCAN", "OK", n, msg, user_id=user_id)
    commit()
    return msg


def auto_report(user_id=None):
    n = report.auto_monthly()
    msg = f"월간 리포트 초안 {n}건 자동 생성"
    log("AUTO_REPORT", "OK", n, msg, user_id=user_id)
    commit()
    return msg


# 작업명: (설명, 함수, 실행 주기 판정)
JOBS = {
    "BO_COLLECT": ("BO 신호 수집 (매일 09시)", collect_bo, "daily09"),
    "ESRM_SYNC": ("ESRM 케이스 동기화 (매시)", esrm_sync, "hourly"),
    "ALERT_SCAN": ("만료·일정·업무 알림 점검 (매일)", alert_scan, "daily"),
    "OPP_SCAN": ("추가 영업·재계약 기회 스캔 (매일)", opp_scan, "daily"),
    "AUTO_REPORT": ("월간 리포트 초안 자동 생성 (매월 1일)", auto_report, "monthly"),
}


def _due(kind, last):
    now = datetime.now()
    if not last:
        return kind != "daily09" or now.hour >= 9
    last = datetime.strptime(last, "%Y-%m-%d %H:%M:%S")
    if kind == "hourly":
        return now - last >= timedelta(hours=1)
    if kind == "daily":
        return last.date() < now.date()
    if kind == "daily09":
        return last.date() < now.date() and now.hour >= 9
    if kind == "monthly":
        return (last.year, last.month) != (now.year, now.month)
    return False


def run_job(job, user_id=None):
    _desc, fn, _kind = JOBS[job]
    try:
        res = fn(user_id=user_id)
    except SyncFailed as e:
        res = str(e)
    except Exception as e:  # noqa: BLE001
        current_app.logger.error("job %s failed: %s", job, traceback.format_exc())
        res = f"오류: {e}"
        log(job, "ERROR", 0, res, user_id=user_id)
    st = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if q1("SELECT job FROM job_state WHERE job = ?", (job,)):
        update("job_state", job, {"last_run": st, "last_result": res}, pk="job")
    else:
        insert("job_state", {"job": job, "last_run": st, "last_result": res})
    commit()
    return res


def start_scheduler(app, interval=60):
    def loop():
        time.sleep(15)
        while True:
            try:
                with app.app_context():
                    for job, (_d, _f, kind) in JOBS.items():
                        st = q1("SELECT last_run FROM job_state WHERE job = ?", (job,))
                        if _due(kind, st["last_run"] if st else None):
                            run_job(job)
            except Exception:  # noqa: BLE001
                app.logger.error("scheduler error: %s", traceback.format_exc())
            time.sleep(interval)

    t = threading.Thread(target=loop, name="relo-scheduler", daemon=True)
    t.start()
    return t
