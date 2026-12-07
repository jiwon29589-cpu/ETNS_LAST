import os
import shutil

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 로컬에서는 .env.local 의 DATABASE_URL 등을 읽는다 (Vercel에서는 프로젝트 환경 변수 사용)
from relo.pgcompat import load_env_file  # noqa: E402

load_env_file(os.path.join(BASE_DIR, ".env.local"))

# Vercel 서버리스 환경(Supabase 미사용 시): 배포 파일은 읽기 전용이므로 /tmp에 DB·로그·백업을 둔다.
# /tmp는 인스턴스가 새로 뜰 때마다 비워지므로, 번들된 instance/relo.db를 복사해 시작한다.
ON_VERCEL = bool(os.environ.get("VERCEL"))
if ON_VERCEL and not os.environ.get("DATABASE_URL"):
    _RUNTIME_DIR = "/tmp/relo"
    _DB_PATH = os.path.join(_RUNTIME_DIR, "relo.db")
    os.makedirs(_RUNTIME_DIR, exist_ok=True)
    _bundled = os.path.join(BASE_DIR, "instance", "relo.db")
    if not os.path.exists(_DB_PATH) and os.path.exists(_bundled):
        shutil.copyfile(_bundled, _DB_PATH)
elif ON_VERCEL:
    _RUNTIME_DIR = "/tmp/relo"
    _DB_PATH = os.path.join(BASE_DIR, "instance", "relo.db")
else:
    _RUNTIME_DIR = BASE_DIR
    _DB_PATH = os.path.join(BASE_DIR, "instance", "relo.db")


class Config:
    SECRET_KEY = os.environ.get("RELO_SECRET_KEY", "change-me-in-production-relo-platform")
    DATABASE = os.environ.get("RELO_DB", _DB_PATH)
    # 설정되어 있으면 SQLite 대신 Supabase(PostgreSQL)를 사용
    DATABASE_URL = os.environ.get("DATABASE_URL")
    DB_SCHEMA = os.environ.get("RELO_DB_SCHEMA")
    LOG_DIR = os.path.join(_RUNTIME_DIR, "logs")
    BACKUP_DIR = os.path.join(_RUNTIME_DIR, "backups")
    # 외부 연동 어댑터: mock | real (승인된 API 확보 전까지 mock)
    BO_SOURCE_ADAPTER = os.environ.get("BO_SOURCE_ADAPTER", "mock")
    ESRM_ADAPTER = os.environ.get("ESRM_ADAPTER", "mock")
    # 서버리스에서는 백그라운드 스케줄러가 동작하지 않으므로 Vercel에서는 기본 비활성
    SCHEDULER_ENABLED = os.environ.get("RELO_SCHEDULER", "0" if ON_VERCEL else "1") == "1"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = ON_VERCEL
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
    PAGE_SIZE = 20


class TestConfig(Config):
    TESTING = True
    SCHEDULER_ENABLED = False
    # 테스트는 기본적으로 임시 SQLite 사본을 쓴다. RELO_TEST_PG=1 이면 Supabase의 test 스키마를 쓴다.
    DATABASE_URL = os.environ.get("DATABASE_URL") if os.environ.get("RELO_TEST_PG") == "1" else None
    DB_SCHEMA = "test"
