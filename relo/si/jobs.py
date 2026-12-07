"""배치 작업: 계약 종료 알림·후속 영업기회 추천, BTG 마감 점검. 관리자 화면에서 수동 실행하거나 로컬 스케줄러로 매일 실행."""
import threading
import time
from datetime import datetime

from ..db import audit, commit, now_str, q1, update, insert
from . import followup

JOBS = {
    "FOLLOWUP_SCAN": ("계약 종료 알림·후속 영업기회 추천", followup.scan),
    "DEADLINE_SCAN": ("BTG 입찰 마감 점검", followup.deadline_scan),
}


def run_job(job, user_id=None):
    desc, fn = JOBS[job]
    try:
        res = fn(user_id)
        status = "OK"
    except Exception as e:  # noqa: BLE001
        res, status = f"실패: {e}", "FAIL"
    if q1("SELECT job FROM job_state WHERE job = ?", (job,)):
        update("job_state", job, {"last_run": now_str(), "last_result": f"{status} · {res}"}, pk="job")
    else:
        insert("job_state", {"job": job, "last_run": now_str(), "last_result": f"{status} · {res}"})
    audit("JOB", "job", job, res)
    commit()
    return res


def start_scheduler(app, interval=3600):
    """로컬 실행 전용 일일 배치 (서버리스 환경에서는 사용하지 않음)."""
    def loop():
        while True:
            try:
                with app.app_context():
                    for job in JOBS:
                        st = q1("SELECT last_run FROM job_state WHERE job = ?", (job,))
                        last = datetime.strptime(st["last_run"], "%Y-%m-%d %H:%M:%S") if st and st["last_run"] else None
                        if not last or last.date() < datetime.now().date():
                            run_job(job)
            except Exception:  # noqa: BLE001
                app.logger.exception("scheduler error")
            time.sleep(interval)
    threading.Thread(target=loop, daemon=True).start()
