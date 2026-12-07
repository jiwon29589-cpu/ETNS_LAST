"""PostgreSQL(Supabase) 연결을 sqlite3 연결처럼 쓰기 위한 얇은 호환 계층.

앱의 SQL은 SQLite 문법(? 자리표시자, IFNULL, INSERT OR IGNORE 등)으로 작성되어 있다.
DATABASE_URL 이 있으면 이 모듈이 SQL을 PostgreSQL 문법으로 바꿔 실행하고,
결과는 sqlite3 와 같은 방식(dict 행, lastrowid)으로 돌려준다.
"""
import os
import re
from datetime import date, datetime
from decimal import Decimal

# id 컬럼이 없는 테이블 (INSERT 후 RETURNING id 를 붙이지 않음)
NO_ID_TABLES = {"rule_config", "service_module", "job_state"}

_USER_TABLE = re.compile(r'\b(FROM|JOIN|INTO|UPDATE|TABLE|REFERENCES)(\s+)user\b', re.I)
_USER_QUALIFIED = re.compile(r'(?<![\w."])user\.(?=\w)')
_INSERT_TABLE = re.compile(r'^\s*INSERT\s+(?:OR\s+IGNORE\s+)?INTO\s+"?(\w+)"?', re.I)
_LIKE = re.compile(r'(?<![IN])\bLIKE\b', re.I)
_IFNULL = re.compile(r'\bIFNULL\s*\(', re.I)
_OR_IGNORE = re.compile(r'^\s*INSERT\s+OR\s+IGNORE\s+INTO', re.I)

_cache = {}


def load_env_file(path):
    """KEY=VALUE 형식의 .env 파일을 읽어 아직 없는 환경 변수만 채운다."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _placeholders(sql):
    """문자열 리터럴 밖의 ? 를 %s 로, % 를 %% 로 바꾼다."""
    out = []
    in_str = False
    for ch in sql:
        if ch == "'":
            in_str = not in_str
            out.append(ch)
        elif ch == "%":
            out.append("%%")
        elif ch == "?" and not in_str:
            out.append("%s")
        else:
            out.append(ch)
    return "".join(out)


def translate(sql):
    hit = _cache.get(sql)
    if hit is not None:
        return hit
    s = _USER_TABLE.sub(lambda m: f'{m.group(1)}{m.group(2)}"user"', sql)
    s = _USER_QUALIFIED.sub('"user".', s)
    s = _IFNULL.sub("COALESCE(", s)
    s = _LIKE.sub("ILIKE", s)
    returning_id = False
    m = _INSERT_TABLE.match(s)
    if m:
        if _OR_IGNORE.match(s):
            s = _OR_IGNORE.sub("INSERT INTO", s).rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
        if m.group(1).lower() not in NO_ID_TABLES and "RETURNING" not in s.upper():
            s = s.rstrip().rstrip(";") + " RETURNING id"
            returning_id = True
    res = (_placeholders(s), returning_id)
    _cache[sql] = res
    return res


def _param(v):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, date):
        return v.strftime("%Y-%m-%d")
    return v


def _num(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    return v


class Cursor:
    def __init__(self, cur, returning_id):
        self._cur = cur
        self.lastrowid = None
        if returning_id:
            row = cur.fetchone()
            self.lastrowid = row["id"] if row else None

    @staticmethod
    def _fix(row):
        if row is None:
            return None
        return {k: _num(v) for k, v in row.items()}

    def fetchone(self):
        if self._cur.description is None:
            return None
        return self._fix(self._cur.fetchone())

    def fetchall(self):
        if self._cur.description is None:
            return []
        return [self._fix(r) for r in self._cur.fetchall()]

    @property
    def rowcount(self):
        return self._cur.rowcount

    @property
    def description(self):
        return self._cur.description


class Connection:
    """sqlite3.Connection 과 같은 모양의 래퍼 (execute / commit / rollback / close)."""

    def __init__(self, url, schema=None):
        import psycopg
        from psycopg.rows import dict_row

        # Supabase 트랜잭션 풀러(6543) 호환을 위해 prepared statement 비활성
        self._conn = psycopg.connect(url, row_factory=dict_row, prepare_threshold=None, connect_timeout=15)
        if schema:
            self._conn.execute(f'SET search_path TO "{schema}"')

    def execute(self, sql, args=()):
        s, returning_id = translate(sql)
        cur = self._conn.cursor()
        cur.execute(s, tuple(_param(a) for a in (args or ())))
        return Cursor(cur, returning_id)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        try:
            self._conn.rollback()
        finally:
            self._conn.close()
