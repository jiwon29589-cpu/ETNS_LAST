-- 릴로사업팀 BTB BO 발굴 및 고객사 통합 관리 플랫폼 스키마 (SQLite)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS user (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL,              -- ADMIN / SALES_LEAD / SALES / OPS / VIEWER
    team TEXT,
    is_active INTEGER DEFAULT 1,
    failed_count INTEGER DEFAULT 0,
    locked_until TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS code_table (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    grp TEXT NOT NULL,               -- INDUSTRY / SIZE / NEED
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    extra TEXT,                      -- 점수 등 부가값
    sort INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1,
    UNIQUE (grp, code)
);

CREATE TABLE IF NOT EXISTS rule_config (
    key TEXT PRIMARY KEY,
    value TEXT,
    grp TEXT,
    description TEXT
);

CREATE TABLE IF NOT EXISTS service_module (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    division TEXT NOT NULL,          -- RELO / MOVING / REALESTATE
    unit_type TEXT NOT NULL,         -- PER_PERSON / PER_CASE / PER_MONTH
    unit_price INTEGER NOT NULL,
    sla_days INTEGER DEFAULT 5,
    description TEXT,
    sort INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS client (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_code TEXT UNIQUE,
    name TEXT NOT NULL,
    name_normalized TEXT,
    biz_reg_no TEXT,
    industry TEXT,
    size TEXT,
    origin_country TEXT,
    direction TEXT DEFAULT 'INBOUND',      -- INBOUND / OUTBOUND / BOTH
    status TEXT DEFAULT 'PROSPECT',        -- PROSPECT / SALES / ACTIVE / CHURNED
    journey TEXT DEFAULT 'BO',             -- BO / ANALYSIS / CURATION / PROPOSAL / CONTRACT / CARE / REPORT / RENEWAL
    owner_id INTEGER REFERENCES user(id),
    bo_score REAL DEFAULT 0,
    bo_grade TEXT,
    bo_priority REAL DEFAULT 0,
    bo_status TEXT DEFAULT 'NEW',          -- NEW / REVIEWING / QUALIFIED / CONVERTED / DROPPED
    score_detail TEXT,
    past_customer INTEGER DEFAULT 0,       -- 0 없음 / 1 휴면
    merged_into_id INTEGER REFERENCES client(id),
    segment TEXT DEFAULT 'BTB',            -- BTB 민간기업 / BTG 공공기관
    rebo_at TEXT,                          -- 기존 고객 후속 BO 재등록 시각 (처리 후 NULL)
    rebo_note TEXT,
    memo TEXT,
    is_deleted INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_client_norm ON client(name_normalized);
CREATE INDEX IF NOT EXISTS ix_client_biz ON client(biz_reg_no);

CREATE TABLE IF NOT EXISTS bo_signal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER REFERENCES client(id),
    signal_type TEXT,
    title TEXT,
    background TEXT,
    expected_headcount INTEGER DEFAULT 0,
    expected_date TEXT,
    source_name TEXT,
    source_url TEXT,
    collected_at TEXT,
    verified_at TEXT,                     -- 담당자 출처 확인일 (NULL = 미확인)
    verified_by INTEGER,
    raw_json TEXT
);
CREATE INDEX IF NOT EXISTS ix_signal_client ON bo_signal(client_id);

CREATE TABLE IF NOT EXISTS dup_candidate (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_a INTEGER REFERENCES client(id),
    client_b INTEGER REFERENCES client(id),
    similarity REAL,
    reason TEXT,
    status TEXT DEFAULT 'PENDING',        -- PENDING / MERGED / DISTINCT
    handled_by INTEGER,
    handled_at TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS client_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER REFERENCES client(id),
    event TEXT,
    detail TEXT,
    user_id INTEGER,
    at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS client_profile (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER REFERENCES client(id),
    direction TEXT,
    foreign_headcount INTEGER DEFAULT 0,
    new_entry_count INTEGER DEFAULT 0,
    departing_count INTEGER DEFAULT 0,
    outbound_count INTEGER DEFAULT 0,
    avg_stay_months INTEGER DEFAULT 12,
    long_stay_ratio INTEGER DEFAULT 0,
    family_ratio INTEGER DEFAULT 0,
    work_ratio INTEGER DEFAULT 0,
    region_count INTEGER DEFAULT 1,
    budget_band TEXT DEFAULT 'MID',
    planned_months INTEGER DEFAULT 12,
    needs TEXT,
    note TEXT,
    created_by INTEGER,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS curation (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER REFERENCES client(id),
    profile_id INTEGER REFERENCES client_profile(id),
    recommended_package TEXT,
    packages_json TEXT,
    analysis_json TEXT,
    status TEXT DEFAULT 'DRAFT',          -- DRAFT / CONFIRMED
    adjust_note TEXT,
    created_by INTEGER,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    confirmed_at TEXT
);

CREATE TABLE IF NOT EXISTS curation_item (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    curation_id INTEGER REFERENCES curation(id),
    module_code TEXT,
    score INTEGER,
    level TEXT,                           -- RECOMMEND / CONSIDER / EXCLUDE
    rationale TEXT,
    is_selected INTEGER DEFAULT 0,
    is_cross_sell INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS deal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_code TEXT UNIQUE,
    client_id INTEGER REFERENCES client(id),
    title TEXT,
    stage TEXT DEFAULT 'LEAD',
    expected_amount INTEGER DEFAULT 0,
    probability INTEGER DEFAULT 10,
    owner_id INTEGER REFERENCES user(id),
    close_date TEXT,
    lost_reason TEXT,
    opportunity_id INTEGER,
    is_deleted INTEGER DEFAULT 0,
    stage_changed_at TEXT DEFAULT (datetime('now','localtime')),
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_deal_stage ON deal(stage, owner_id);

CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_id INTEGER REFERENCES deal(id),
    client_id INTEGER REFERENCES client(id),
    type TEXT,
    occurred_at TEXT,
    summary TEXT,
    next_action TEXT,
    next_action_date TEXT,
    created_by INTEGER,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS quote (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_id INTEGER REFERENCES deal(id),
    client_id INTEGER REFERENCES client(id),
    version INTEGER DEFAULT 1,
    package TEXT,
    headcount INTEGER DEFAULT 0,
    months INTEGER DEFAULT 12,
    subtotal INTEGER DEFAULT 0,
    volume_rate REAL DEFAULT 0,
    package_rate REAL DEFAULT 0,
    long_rate REAL DEFAULT 0,
    discount_rate REAL DEFAULT 0,
    supply_amount INTEGER DEFAULT 0,
    vat INTEGER DEFAULT 0,
    total INTEGER DEFAULT 0,
    note TEXT,
    approval_status TEXT DEFAULT 'DRAFT',
    reviewer_id INTEGER,
    reviewed_at TEXT,
    review_comment TEXT,
    created_by INTEGER,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS quote_item (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quote_id INTEGER REFERENCES quote(id),
    module_code TEXT,
    module_name TEXT,
    unit_type TEXT,
    unit_price INTEGER,
    headcount INTEGER,
    qty INTEGER,
    months INTEGER,
    line_amount INTEGER
);

CREATE TABLE IF NOT EXISTS document (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER REFERENCES client(id),
    deal_id INTEGER REFERENCES deal(id),
    contract_id INTEGER,
    quote_id INTEGER,
    opportunity_id INTEGER,
    doc_type TEXT,                        -- PROPOSAL / EMAIL / HANDOVER / UPSELL_PROPOSAL
    sub_type TEXT,
    title TEXT,
    content_json TEXT,
    version INTEGER DEFAULT 1,
    approval_status TEXT DEFAULT 'DRAFT', -- DRAFT / REVIEW_REQUESTED / APPROVED / REJECTED
    requested_by INTEGER,
    reviewer_id INTEGER,
    reviewed_at TEXT,
    review_comment TEXT,
    submitted_at TEXT,
    is_deleted INTEGER DEFAULT 0,
    created_by INTEGER,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS contract (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_code TEXT UNIQUE,
    client_id INTEGER REFERENCES client(id),
    deal_id INTEGER REFERENCES deal(id),
    quote_id INTEGER,
    title TEXT,
    start_date TEXT,
    end_date TEXT,
    amount INTEGER DEFAULT 0,
    vat INTEGER DEFAULT 0,
    headcount INTEGER DEFAULT 0,
    sales_owner_id INTEGER REFERENCES user(id),
    ops_owner_id INTEGER REFERENCES user(id),
    client_dept TEXT,
    payment_terms TEXT,
    status TEXT DEFAULT 'DRAFT',          -- DRAFT / ACTIVE / EXPIRING / EXPIRED / TERMINATED / RENEWED
    renewed_from_id INTEGER,
    esrm_synced_at TEXT,
    esrm_pulled_at TEXT,                  -- ESRM 집계 최종 갱신(성공) 시각
    bid_id INTEGER,                       -- BTG: 원천 입찰 공고
    is_deleted INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_contract_end ON contract(end_date, status);

CREATE TABLE IF NOT EXISTS contract_scope (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_id INTEGER REFERENCES contract(id),
    module_code TEXT,
    in_scope INTEGER DEFAULT 1,
    contracted_qty INTEGER DEFAULT 0,
    unit TEXT,
    extra_unit_price INTEGER DEFAULT 0,
    extra_condition TEXT
);

CREATE TABLE IF NOT EXISTS contract_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_id INTEGER REFERENCES contract(id),
    changed_by INTEGER,
    changed_at TEXT DEFAULT (datetime('now','localtime')),
    diff_json TEXT
);

CREATE TABLE IF NOT EXISTS handover (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_id INTEGER REFERENCES contract(id),
    document_id INTEGER REFERENCES document(id),
    ops_owner_id INTEGER,
    confirmed INTEGER DEFAULT 0,
    confirmed_at TEXT,
    confirmed_by INTEGER,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS esrm_case (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT UNIQUE,
    contract_id INTEGER REFERENCES contract(id),
    client_id INTEGER REFERENCES client(id),
    module_code TEXT,
    request_type TEXT,
    requested_at TEXT,
    status TEXT,                          -- OPEN / IN_PROGRESS / DONE / CANCELLED
    completed_at TEXT,
    in_scope INTEGER DEFAULT 1,
    csat REAL
);
CREATE INDEX IF NOT EXISTS ix_case_contract ON esrm_case(contract_id, requested_at);

CREATE TABLE IF NOT EXISTS sync_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT,                            -- BO_COLLECT / ESRM_SYNC / ESRM_EXPORT / ALERT_SCAN / OPP_SCAN / ANOMALY_SCAN / AUTO_REPORT
    status TEXT,
    count INTEGER DEFAULT 0,
    message TEXT,
    payload TEXT,
    user_id INTEGER,
    at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS anomaly (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER REFERENCES client(id),
    contract_id INTEGER REFERENCES contract(id),
    rule_code TEXT,
    severity TEXT,                        -- HIGH / MEDIUM / LOW
    detail TEXT,
    recommendation TEXT,
    ref_key TEXT,
    status TEXT DEFAULT 'OPEN',
    detected_at TEXT DEFAULT (datetime('now','localtime')),
    resolved_note TEXT,
    resolved_at TEXT,
    resolved_by INTEGER
);
CREATE INDEX IF NOT EXISTS ix_anomaly_ref ON anomaly(ref_key);

CREATE TABLE IF NOT EXISTS report (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER REFERENCES client(id),
    contract_id INTEGER REFERENCES contract(id),
    period_type TEXT,                     -- MONTHLY / QUARTERLY / FINAL
    period_start TEXT,
    period_end TEXT,
    title TEXT,
    kpi_json TEXT,
    insight_json TEXT,
    approval_status TEXT DEFAULT 'DRAFT',
    requested_by INTEGER,
    reviewer_id INTEGER,
    reviewed_at TEXT,
    review_comment TEXT,
    submitted_at TEXT,
    auto_generated INTEGER DEFAULT 0,
    created_by INTEGER,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS opportunity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER REFERENCES client(id),
    contract_id INTEGER REFERENCES contract(id),
    opp_type TEXT,                        -- UPSELL / CROSS_SELL / RENEWAL / ADD_ON
    module_code TEXT,
    title TEXT,
    rationale TEXT,
    expected_amount INTEGER DEFAULT 0,
    direction TEXT,                       -- EXPAND / KEEP / RESTRUCTURE
    status TEXT DEFAULT 'OPEN',           -- OPEN / IN_PROGRESS / WON / LOST
    owner_id INTEGER,
    deal_id INTEGER,
    ref_key TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS task (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER,
    deal_id INTEGER,
    contract_id INTEGER,
    title TEXT,
    due_date TEXT,
    assignee_id INTEGER,
    source TEXT DEFAULT 'MANUAL',         -- AUTO / MANUAL
    rule_code TEXT,
    status TEXT DEFAULT 'OPEN',           -- OPEN / DONE
    created_at TEXT DEFAULT (datetime('now','localtime')),
    done_at TEXT
);

CREATE TABLE IF NOT EXISTS notification (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    type TEXT,
    title TEXT,
    link TEXT,
    ref_key TEXT,
    is_read INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_noti_user ON notification(user_id, is_read);

-- BTG: 공공기관 입찰 공고 (가상 나라장터 등 승인된 공고 데이터)
CREATE TABLE IF NOT EXISTS bid_notice (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_no TEXT UNIQUE,
    client_id INTEGER REFERENCES client(id),   -- 발주 기관 (segment = BTG)
    title TEXT,
    category TEXT,                             -- 외국인 초청 / 국제교류 / 생활정착 / 출입국 지원 / 문화체험 / 성과교류회
    budget INTEGER DEFAULT 0,
    period_months INTEGER DEFAULT 12,
    headcount INTEGER DEFAULT 0,
    deadline TEXT,
    notice_url TEXT,
    source_name TEXT,
    collected_at TEXT,
    verified_at TEXT,
    quals_json TEXT,                           -- [{name, status: MET/UNKNOWN/UNMET, note}]
    tasks_json TEXT,                           -- [{req, item, method}] 과업 요구사항 ↔ 수행 항목 대응표
    score REAL DEFAULT 0,
    grade TEXT,
    score_detail TEXT,
    status TEXT DEFAULT 'NEW',                 -- NEW / REVIEWING / GO / NO_GO / SUBMITTED / WON / LOST / WATCH
    decision_note TEXT,
    decided_by INTEGER,
    decided_at TEXT,
    owner_id INTEGER REFERENCES user(id),
    proposal_json TEXT,
    contract_id INTEGER,
    parent_id INTEGER,                         -- 차기 공고 후보: 원 사업
    watch_date TEXT,                           -- 차기 공고 확인 예정일
    is_deleted INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);

-- BTG: 계약별 산출물·검수
CREATE TABLE IF NOT EXISTS deliverable (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_id INTEGER REFERENCES contract(id),
    seq INTEGER,
    name TEXT,
    task_item TEXT,
    due_date TEXT,
    status TEXT DEFAULT 'PLANNED',             -- PLANNED / DONE
    done_at TEXT,
    inspected INTEGER DEFAULT 0,
    evidence TEXT
);

CREATE TABLE IF NOT EXISTS job_state (
    job TEXT PRIMARY KEY,
    last_run TEXT,
    last_result TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    username TEXT,
    action TEXT,
    entity TEXT,
    entity_id TEXT,
    detail TEXT,
    ip TEXT,
    at TEXT DEFAULT (datetime('now','localtime'))
);

-- 감사 로그 변경·삭제 금지
CREATE TRIGGER IF NOT EXISTS trg_audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is immutable'); END;
CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is immutable'); END;
