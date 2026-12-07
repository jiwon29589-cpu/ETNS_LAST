"""SQLite(instance/relo.db) 데이터를 Supabase(PostgreSQL)로 옮긴다.

사용:
    $env:DATABASE_URL = "postgresql://..."   # .env.local 에 넣어 두면 자동으로 읽음
    python scripts/migrate_sqlite_to_pg.py                 # public 스키마로 이관 (기존 데이터 삭제 후 복사)
    python scripts/migrate_sqlite_to_pg.py --schema test   # 테스트용 스키마를 만들고 이관

public 스키마의 테이블은 supabase/migrations/ 의 마이그레이션(supabase db push)으로 먼저 만들어 두어야 한다.
--schema 를 주면 그 스키마를 새로 만들고 같은 마이그레이션 SQL로 테이블을 만든다.
"""
import argparse
import glob
import os
import sqlite3
import sys

import psycopg

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from relo.pgcompat import load_env_file  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sqlite", default=os.path.join(BASE, "instance", "relo.db"))
    ap.add_argument("--schema", default="public")
    args = ap.parse_args()

    load_env_file(os.path.join(BASE, ".env.local"))
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL 이 없습니다.")

    src = sqlite3.connect(args.sqlite)
    src.row_factory = sqlite3.Row
    schema = args.schema
    with psycopg.connect(url, prepare_threshold=None) as pg:
        cur = pg.cursor()
        if schema != "public":
            cur.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            cur.execute(f'CREATE SCHEMA "{schema}"')
            cur.execute(f'SET search_path TO "{schema}"')
            for f in sorted(glob.glob(os.path.join(BASE, "supabase", "migrations", "*.sql"))):
                sql = open(f, encoding="utf-8").read().replace("IN SCHEMA public", f'IN SCHEMA "{schema}"')
                cur.execute(sql)
        else:
            cur.execute("SET search_path TO public")

        tables = [r[0] for r in src.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        # 외래 키·감사 로그 트리거를 잠시 끄고 통째로 복사
        cur.execute("SET session_replication_role = replica")
        cur.execute("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " RESTART IDENTITY CASCADE")
        for t in tables:
            rows = src.execute(f'SELECT * FROM "{t}"').fetchall()
            if not rows:
                print(f"{t}: 0")
                continue
            cols = rows[0].keys()
            collist = ", ".join(f'"{c}"' for c in cols)
            with cur.copy(f'COPY "{t}" ({collist}) FROM STDIN') as cp:
                for r in rows:
                    cp.write_row(tuple(r))
            print(f"{t}: {len(rows)}")
        cur.execute("SET session_replication_role = DEFAULT")

        # IDENTITY 시퀀스를 현재 최대 id 다음으로 맞춤
        for t in tables:
            has_id = cur.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_schema = %s AND table_name = %s AND column_name = 'id'",
                (schema, t)).fetchone()
            if has_id:
                cur.execute(f"""SELECT setval(pg_get_serial_sequence('"{schema}"."{t}"', 'id'),
                                COALESCE((SELECT MAX(id) FROM "{t}"), 0) + 1, false)""")
        pg.commit()
    print("완료")


if __name__ == "__main__":
    main()
