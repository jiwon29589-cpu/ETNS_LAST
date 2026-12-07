-- RELO Sales Intelligence 스키마 (SQLite). PostgreSQL(Supabase)은 supabase/migrations 에 같은 구조로 둔다.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS user (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL,              -- ADMIN / APPROVER / SALES_LEAD / SALES / VIEWER
    team TEXT,
    is_active INTEGER DEFAULT 1,
    failed_count INTEGER DEFAULT 0,
    locked_until TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS code_table (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    grp TEXT NOT NULL,               -- INDUSTRY / SIZE / TARGET / CHANNEL
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    extra TEXT,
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

-- 평가 규칙 변경 이력 (규칙 버전)
CREATE TABLE IF NOT EXISTS rule_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version INTEGER,
    changes TEXT,
    user_id INTEGER,
    at TEXT DEFAULT (datetime('now','localtime'))
);

-- 서비스 모듈·단가 마스터 (unit_price NULL = 단가 미확정)
CREATE TABLE IF NOT EXISTS service_module (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    division TEXT NOT NULL,          -- RELO
    unit_type TEXT NOT NULL,         -- PER_PERSON / PER_PERSON_MONTH / PER_CASE / PER_TIMES / FIXED
    unit_price INTEGER,
    scope TEXT,
    for_btg INTEGER DEFAULT 0,       -- 공공 과업형 모듈
    is_virtual_price INTEGER DEFAULT 1,
    sort INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1
);

-- 고객사·기관 (BO의 상위)
CREATE TABLE IF NOT EXISTS client (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_code TEXT UNIQUE,
    name TEXT NOT NULL,
    name_normalized TEXT,
    biz_reg_no TEXT,
    segment TEXT DEFAULT 'BTB',      -- BTB 민간기업 / BTG 공공기관
    industry TEXT,
    size TEXT,
    country TEXT,
    site TEXT,
    owner_id INTEGER REFERENCES user(id),
    memo TEXT,
    is_virtual INTEGER DEFAULT 1,
    is_deleted INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_client_norm ON client(name_normalized);

-- 계약 (후속 BO 판단용: 계약 정보와 승인된 비식별 집계만)
CREATE TABLE IF NOT EXISTS contract (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_code TEXT UNIQUE,
    client_id INTEGER REFERENCES client(id),
    bo_id INTEGER,
    title TEXT,
    package TEXT,
    services_json TEXT,
    amount INTEGER DEFAULT 0,
    headcount INTEGER DEFAULT 0,
    start_date TEXT,
    end_date TEXT,
    status TEXT DEFAULT 'ACTIVE',    -- ACTIVE / EXPIRING / ENDED / RENEWED
    end_reason TEXT,
    last_contact_at TEXT,
    usage_count INTEGER DEFAULT 0,   -- 승인된 서비스 이용 집계
    out_of_scope_count INTEGER DEFAULT 0,
    owner_id INTEGER REFERENCES user(id),
    is_virtual INTEGER DEFAULT 1,
    is_deleted INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_contract_end ON contract(end_date, status);

-- 통합 BO (BTB 신규 / BTG 입찰 / 기존 고객사 후속)
CREATE TABLE IF NOT EXISTS bo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bo_code TEXT UNIQUE,
    client_id INTEGER REFERENCES client(id),
    bo_type TEXT NOT NULL,           -- BTB / BTG / FOLLOWUP
    title TEXT NOT NULL,
    status TEXT DEFAULT 'ACTIVE',    -- DRAFT(임시 저장) / ACTIVE / CLOSED
    stage TEXT,
    source_channel TEXT,
    source_url TEXT,
    source_event TEXT,               -- 오프라인 행사명
    discovered_at TEXT,
    verified_at TEXT,
    purpose TEXT,
    target_groups TEXT,              -- JSON 목록
    headcount INTEGER,               -- NULL = 미확인
    headcount_conf TEXT,             -- CONFIRMED / ESTIMATED / UNVERIFIED
    entry_period TEXT,
    period_months INTEGER,
    period_conf TEXT,
    budget INTEGER,
    budget_conf TEXT,
    keywords TEXT,                   -- JSON 목록
    required_services TEXT,          -- JSON 목록
    requirements_text TEXT,
    evidence TEXT,                   -- 원문 발췌·발굴 근거
    consult_summary TEXT,            -- 기업 단위 상담 요약
    follow_up_date TEXT,
    owner_id INTEGER REFERENCES user(id),
    next_action TEXT,
    due_date TEXT,
    -- BTG
    notice_no TEXT,
    deadline TEXT,
    task_summary TEXT,
    eval_criteria TEXT,
    submit_docs TEXT,
    contract_method TEXT,
    notice_status TEXT,              -- OPEN / AMENDED / CANCELLED
    prep_days INTEGER,
    -- 후속 BO
    contract_id INTEGER REFERENCES contract(id),
    followup_kind TEXT,
    -- 평가
    score REAL,
    grade TEXT,                      -- S / A / B / C
    rank_status TEXT,                -- RANKED / HOLD / EXCLUDED / CLOSED
    confidence INTEGER,
    score_detail TEXT,
    rule_version INTEGER,
    manual_adjust REAL DEFAULT 0,
    adjust_reason TEXT,
    -- 사업성
    expected_revenue INTEGER,        -- 부가세 제외, NULL = 미확정
    win_prob INTEGER,                -- 담당자 입력 성사 확률(%), NULL = 미입력
    proposal_amount INTEGER,         -- BTG 예상 제안 금액
    analysis_updated_at TEXT,
    -- 결과
    result TEXT,                     -- WON / LOST / DROPPED
    result_reason TEXT,
    fail_reason TEXT,                -- 표준 실패 사유 코드
    winner TEXT,                     -- 낙찰·계약 업체 (경쟁사)
    win_amount INTEGER,              -- 낙찰가·계약 금액
    closed_at TEXT,
    is_virtual INTEGER DEFAULT 1,
    is_deleted INTEGER DEFAULT 0,
    created_by INTEGER,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_bo_type ON bo(bo_type, rank_status);
CREATE INDEX IF NOT EXISTS ix_bo_client ON bo(client_id);

-- 복수 출처 통합
CREATE TABLE IF NOT EXISTS bo_source (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bo_id INTEGER REFERENCES bo(id),
    channel TEXT,
    url TEXT,
    event_name TEXT,
    found_at TEXT,
    excerpt TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

-- BTG 참가 자격 조건
CREATE TABLE IF NOT EXISTS bo_requirement (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bo_id INTEGER REFERENCES bo(id),
    category TEXT,
    name TEXT,
    required INTEGER DEFAULT 1,
    status TEXT DEFAULT 'UNKNOWN',   -- MET / UNMET / UNKNOWN
    evidence TEXT,
    capability_id INTEGER,
    checked_by INTEGER,
    checked_at TEXT
);

-- 자사 역량 DB
CREATE TABLE IF NOT EXISTS company_capability (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT,                   -- QUAL / RECORD / STAFF / LANG / LICENSE / REGION
    name TEXT NOT NULL,
    detail TEXT,
    evidence_date TEXT,
    owner_id INTEGER,
    is_active INTEGER DEFAULT 1
);

-- 서비스 큐레이션 결과
CREATE TABLE IF NOT EXISTS bo_recommendation (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bo_id INTEGER REFERENCES bo(id),
    module_code TEXT,
    level TEXT,                      -- REQUIRED / OPTIONAL / EXCLUDED / CHECK
    rationale TEXT,
    headcount INTEGER,
    months INTEGER,
    qty INTEGER,
    scope_note TEXT,
    is_manual INTEGER DEFAULT 0,
    change_reason TEXT,
    updated_at TEXT
);

-- 고객용 견적 (버전 관리)
CREATE TABLE IF NOT EXISTS bo_estimate (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bo_id INTEGER REFERENCES bo(id),
    version INTEGER DEFAULT 1,
    lines_json TEXT,
    subtotal INTEGER,
    discount_rate REAL DEFAULT 0,
    discount_amount INTEGER DEFAULT 0,
    supply_amount INTEGER,
    vat_applied INTEGER DEFAULT 1,
    vat INTEGER,
    total INTEGER,
    unconfirmed_count INTEGER DEFAULT 0,
    valid_until TEXT,
    terms TEXT,
    note TEXT,
    created_by INTEGER,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

-- 사업성 원가 항목 (기본 시나리오)
CREATE TABLE IF NOT EXISTS cost_item (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bo_id INTEGER REFERENCES bo(id),
    category TEXT,                   -- LABOR / OUTSOURCE / DIRECT / INDIRECT
    name TEXT,
    amount INTEGER,                  -- NULL = 미확정
    hours REAL
);

-- 시나리오 (보수적·기본·낙관적)
CREATE TABLE IF NOT EXISTS bo_scenario (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bo_id INTEGER REFERENCES bo(id),
    scenario TEXT,                   -- CONSERVATIVE / BASE / OPTIMISTIC
    headcount INTEGER,
    months INTEGER,
    revenue INTEGER,
    cost INTEGER,
    hours REAL,
    UNIQUE (bo_id, scenario)
);

-- 타 사업부 연계
CREATE TABLE IF NOT EXISTS cross_sell (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bo_id INTEGER REFERENCES bo(id),
    division TEXT,                   -- MOVING / REALESTATE / OTHER
    direction TEXT DEFAULT 'OUT',    -- OUT: 릴로→타 사업부 / IN: 타 사업부 고객 역발굴
    rationale TEXT,
    expected_revenue INTEGER,
    collab_needs TEXT,
    status TEXT DEFAULT 'PROPOSED',  -- PROPOSED / REQUESTED / REPLIED / WON / LOST
    requested_at TEXT,
    replied_at TEXT,
    partner_owner TEXT,
    result TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

-- 영업 활동 (기업 단위)
CREATE TABLE IF NOT EXISTS sales_activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bo_id INTEGER REFERENCES bo(id),
    type TEXT,
    occurred_at TEXT,
    summary TEXT,
    feedback TEXT,
    next_action TEXT,
    next_due TEXT,
    created_by INTEGER,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

-- 영업 문서 (내부 보고서·품의 / 외부 제안서·견적서)
CREATE TABLE IF NOT EXISTS sales_doc (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_no TEXT UNIQUE,
    bo_id INTEGER REFERENCES bo(id),
    audience TEXT NOT NULL,          -- INTERNAL / EXTERNAL
    doc_type TEXT NOT NULL,
    title TEXT,
    status TEXT DEFAULT 'WRITING',
    version INTEGER DEFAULT 1,
    approved_version INTEGER,
    approval_required INTEGER DEFAULT 1,
    author_id INTEGER,
    reviewer_id INTEGER,
    approver_id INTEGER,
    needs_update INTEGER DEFAULT 0,
    update_reason TEXT,
    revision_note TEXT,
    internal_note TEXT,
    estimate_id INTEGER,
    compare_bo_ids TEXT,             -- 복수 BO 비교 자료
    requested_at TEXT,
    reviewed_at TEXT,
    submitted_at TEXT,
    approved_at TEXT,
    planned_send_at TEXT,
    sent_at TEXT,
    is_deleted INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_doc_bo ON sales_doc(bo_id, audience);

CREATE TABLE IF NOT EXISTS sales_doc_version (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id INTEGER REFERENCES sales_doc(id),
    version INTEGER,
    title TEXT,
    content_json TEXT,
    estimate_id INTEGER,
    analysis_stamp TEXT,             -- 작성 시점 BO 분석 시각
    is_approved INTEGER DEFAULT 0,
    created_by INTEGER,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS approval_event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id INTEGER REFERENCES sales_doc(id),
    version INTEGER,
    from_status TEXT,
    to_status TEXT,
    action TEXT,
    comment TEXT,
    user_id INTEGER,
    at TEXT DEFAULT (datetime('now','localtime'))
);

-- 점수 산정·수동 조정 이력
CREATE TABLE IF NOT EXISTS score_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bo_id INTEGER REFERENCES bo(id),
    score REAL,
    grade TEXT,
    rank_status TEXT,
    rule_version INTEGER,
    reason TEXT,
    user_id INTEGER,
    at TEXT DEFAULT (datetime('now','localtime'))
);

-- 발굴 채널 바로가기 (관리자 등록 URL)
CREATE TABLE IF NOT EXISTS source_link (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT,
    segment TEXT,                    -- BTB / BTG / ALL
    url TEXT,
    sort INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS task (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bo_id INTEGER,
    client_id INTEGER,
    contract_id INTEGER,
    doc_id INTEGER,
    title TEXT,
    due_date TEXT,
    assignee_id INTEGER,
    source TEXT DEFAULT 'MANUAL',    -- AUTO / MANUAL
    rule_code TEXT,
    status TEXT DEFAULT 'OPEN',      -- OPEN / DONE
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

CREATE TABLE IF NOT EXISTS job_state (
    job TEXT PRIMARY KEY,
    last_run TEXT,
    last_result TEXT
);

-- 과거 공고·영업·계약 이력 (예측·유사 사례 매칭 근거)
CREATE TABLE IF NOT EXISTS sales_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    segment TEXT,                    -- BTB / BTG
    client_name TEXT,
    client_norm TEXT,
    title TEXT,
    keywords TEXT,                   -- JSON 목록
    target_groups TEXT,              -- JSON 목록
    channel TEXT,
    published_at TEXT,               -- 공고 게시일·최초 발굴일
    deadline TEXT,
    budget INTEGER,
    headcount INTEGER,
    period_months INTEGER,
    services TEXT,                   -- JSON 목록 (계약·제안 서비스)
    amount INTEGER,                  -- 계약·낙찰 금액
    result TEXT,                     -- WON / LOST / NOBID
    fail_reason TEXT,
    winner TEXT,
    bo_id INTEGER,
    source TEXT DEFAULT 'IMPORT',    -- IMPORT / BO
    is_virtual INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_hist_client ON sales_history(client_norm);

-- 관심 키워드·기관 구독 (신규 영업기회 알림)
CREATE TABLE IF NOT EXISTS keyword_watch (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    keyword TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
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
