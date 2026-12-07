-- SQLite INTEGER는 64비트이므로 금액·건수 계산이 넘치지 않도록 PostgreSQL 정수 컬럼을 BIGINT로 맞춘다.
DO $$
DECLARE r record;
BEGIN
    FOR r IN SELECT table_name, column_name FROM information_schema.columns
             WHERE table_schema = current_schema() AND data_type = 'integer'
    LOOP
        EXECUTE format('ALTER TABLE %I ALTER COLUMN %I TYPE BIGINT', r.table_name, r.column_name);
    END LOOP;
END $$;
