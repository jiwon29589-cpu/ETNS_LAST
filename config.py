import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


class Config:
    SECRET_KEY = os.environ.get("RELO_SECRET_KEY", "change-me-in-production-relo-platform")
    DATABASE = os.environ.get("RELO_DB", os.path.join(BASE_DIR, "instance", "relo.db"))
    LOG_DIR = os.path.join(BASE_DIR, "logs")
    BACKUP_DIR = os.path.join(BASE_DIR, "backups")
    # 외부 연동 어댑터: mock | real (승인된 API 확보 전까지 mock)
    BO_SOURCE_ADAPTER = os.environ.get("BO_SOURCE_ADAPTER", "mock")
    ESRM_ADAPTER = os.environ.get("ESRM_ADAPTER", "mock")
    SCHEDULER_ENABLED = os.environ.get("RELO_SCHEDULER", "1") == "1"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
    PAGE_SIZE = 20


class TestConfig(Config):
    TESTING = True
    SCHEDULER_ENABLED = False
