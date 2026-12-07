"""DB 접근 헬퍼 (Flask app context 기반).

DATABASE_URL 이 설정되어 있으면 Supabase(PostgreSQL)에, 없으면 로컬 SQLite 파일에 연결한다.
"""
import json
import os
import sqlite3
from datetime import date, datetime, timedelta

from flask import current_app, g, has_request_context, request, session


def _dict_factory(cursor, row):
    return {col[0]: row[idx] for idx, col in enumerate(cursor.description)}


def is_pg(app=None):
    return bool((app or current_app).config.get("DATABASE_URL"))


def get_db():
    if "db" not in g:
        if is_pg():
            from .pgcompat import Connection
            g.db = Connection(current_app.config["DATABASE_URL"], current_app.config.get("DB_SCHEMA"))
            return g.db
        conn = sqlite3.connect(current_app.config["DATABASE"], timeout=30)
        conn.row_factory = _dict_factory
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        g.db = conn
    return g.db


def close_db(_e=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_schema():
    path = os.path.join(os.path.dirname(__file__), "schema.sql")
    with open(path, encoding="utf-8") as f:
        get_db().executescript(f.read())
    get_db().commit()


# 기존 DB에 새 컬럼을 추가하기 위한 경량 마이그레이션 (테이블은 schema.sql의 IF NOT EXISTS로 생성)
_MIGRATIONS = [
    ("client", "segment", "TEXT DEFAULT 'BTB'"),
    ("client", "rebo_at", "TEXT"),
    ("client", "rebo_note", "TEXT"),
    ("bo_signal", "verified_at", "TEXT"),
    ("bo_signal", "verified_by", "INTEGER"),
    ("contract", "esrm_pulled_at", "TEXT"),
    ("contract", "bid_id", "INTEGER"),
]


def migrate():
    if is_pg():
        return  # PostgreSQL 스키마는 supabase/migrations 로 관리
    db = get_db()
    if not db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='user'").fetchone():
        return
    init_schema()
    for table, col, ddl in _MIGRATIONS:
        cols = [r["name"] for r in db.execute(f"PRAGMA table_info({table})").fetchall()]
        if col not in cols:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    if not db.execute("SELECT key FROM rule_config WHERE key = 'w_signal'").fetchone():
        for k, v, g, d in NEW_RULES:
            db.execute("INSERT OR IGNORE INTO rule_config (key, value, grp, description) VALUES (?, ?, ?, ?)", (k, v, g, d))
        db.execute("DELETE FROM rule_config WHERE key = 'w_demand'")
        db.execute("UPDATE rule_config SET value = '30', description = 'BTB 점수 — 서비스 적합성 배점' WHERE key = 'w_fit'")
        db.execute("UPDATE rule_config SET value = '20', description = 'BTB 점수 — 시급성 배점' WHERE key = 'w_urgency'")
    db.commit()


# 제안서 기준 점수 산식 (가설): BTB 35/30/20/15, BTG 40/25/20/15
NEW_RULES = [
    ("w_signal", "35", "BO_SCORE", "BTB 점수 — 수요 신호 배점"),
    ("w_access", "15", "BO_SCORE", "BTB 점수 — 접근 가능성 배점"),
    ("g_task", "40", "BTG_SCORE", "BTG 적합도 — 과업 적합성 배점"),
    ("g_ops", "25", "BTG_SCORE", "BTG 적합도 — 운영 역량 배점"),
    ("g_profit", "20", "BTG_SCORE", "BTG 적합도 — 수익성 검토 배점"),
    ("g_ready", "15", "BTG_SCORE", "BTG 적합도 — 준비 가능성 배점"),
    ("verify_days", "30", "BO_SCORE", "출처 확인 유효 기간 (일) — 초과 시 미확인 처리"),
]


def q(sql, args=()):
    return get_db().execute(sql, args).fetchall()


def q1(sql, args=()):
    return get_db().execute(sql, args).fetchone()


def qv(sql, args=(), default=0):
    row = get_db().execute(sql, args).fetchone()
    if not row:
        return default
    v = list(row.values())[0]
    return default if v is None else v


def ex(sql, args=()):
    cur = get_db().execute(sql, args)
    return cur.lastrowid


def commit():
    get_db().commit()


def insert(table, data):
    cols = ", ".join(data.keys())
    marks = ", ".join("?" for _ in data)
    return ex(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(data.values()))


def update(table, row_id, data, pk="id"):
    if not data:
        return
    sets = ", ".join(f"{k} = ?" for k in data)
    ex(f"UPDATE {table} SET {sets} WHERE {pk} = ?", tuple(data.values()) + (row_id,))


# ---------------------------------------------------------------- 설정·규칙
def cfg(key, default=None, cast=None):
    row = q1("SELECT value FROM rule_config WHERE key = ?", (key,))
    if not row or row["value"] in (None, ""):
        return default
    v = row["value"]
    if cast:
        try:
            return cast(v)
        except (TypeError, ValueError):
            return default
    return v


def cfgf(key, default=0.0):
    return cfg(key, default, float)


def today():
    """기준일. 관리자 화면에서 시뮬레이션 날짜를 지정하면 그 날짜를 사용한다."""
    sim = cfg("sim_date")
    if sim:
        try:
            return datetime.strptime(sim, "%Y-%m-%d").date()
        except ValueError:
            pass
    return date.today()


def now_str():
    t = today()
    n = datetime.now()
    return datetime(t.year, t.month, t.day, n.hour, n.minute, n.second).strftime("%Y-%m-%d %H:%M:%S")


def today_str():
    return today().strftime("%Y-%m-%d")


def parse_date(s):
    if not s:
        return None
    if isinstance(s, date):
        return s
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def add_business_days(d, n):
    d = parse_date(d) or today()
    step = 1 if n >= 0 else -1
    left = abs(n)
    while left > 0:
        d += timedelta(days=step)
        if d.weekday() < 5:
            left -= 1
    return d


def business_days_between(a, b):
    a, b = parse_date(a), parse_date(b)
    if not a or not b:
        return 0
    if b < a:
        return 0
    days = 0
    d = a
    while d < b:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days += 1
    return days


def nth_business_day(year, month, n):
    d = date(year, month, 1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    count = 1
    while count < n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            count += 1
    return d


# ---------------------------------------------------------------- 감사 로그
def audit(action, entity, entity_id=None, detail=None, user_id=None):
    uid = user_id
    uname = None
    ip = None
    if has_request_context():
        uid = uid or session.get("uid")
        uname = session.get("username")
        ip = request.remote_addr
    if isinstance(detail, (dict, list)):
        detail = json.dumps(detail, ensure_ascii=False, default=str)
    insert("audit_log", {
        "user_id": uid, "username": uname or "system", "action": action, "entity": entity,
        "entity_id": str(entity_id) if entity_id is not None else None,
        "detail": detail, "ip": ip, "at": now_str(),
    })


def current_uid():
    if has_request_context():
        return session.get("uid")
    return None


def jload(s, default=None):
    if not s:
        return default if default is not None else {}
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return default if default is not None else {}


def jdump(o):
    return json.dumps(o, ensure_ascii=False, default=str)
