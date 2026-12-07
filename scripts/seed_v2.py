"""RELO Sales Intelligence 가상 데이터 생성 (PRD v2).

사용법:
    python scripts/seed_v2.py          # instance/relo.db 를 지우고 v2 스키마·기초코드·가상 BO를 새로 만든다

모든 기업·기관명은 '(가상)' 표기가 붙은 가상 데이터이며, 단가·원가도 가상 값이다.
"""
import os
import sys
from datetime import timedelta

os.environ["DATABASE_URL"] = ""  # 항상 로컬 SQLite에 생성 (Supabase 적재는 migrate_sqlite_to_pg.py)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from werkzeug.security import generate_password_hash  # noqa: E402

from relo import create_app  # noqa: E402
from relo.db import commit, init_schema, insert, now_str, q1, today, update  # noqa: E402
from relo.si import analysis, biz, docs, estimate, followup, scoring  # noqa: E402
from relo.si import bo as bo_svc  # noqa: E402

PW = "Relo!2026"
USERS = [("admin", "시스템관리자", "ADMIN"), ("approver01", "강승인", "APPROVER"), ("lead01", "한서윤", "SALES_LEAD"),
         ("sales01", "정민재", "SALES"), ("sales02", "윤하린", "SALES"), ("viewer01", "임조회", "VIEWER")]
MODULES = [  # code, name, unit_type, price(None=미확정), scope, for_btg, sort
    ("IMM", "Immigration (비자·체류)", "PER_PERSON", 800000, "비자 신청·체류 연장·외국인등록 대행", 0, 1),
    ("LFT", "Look & Feel Trip (사전 답사)", "PER_CASE", 1500000, "입국 전 주거·학교·생활환경 투어", 0, 2),
    ("HOU", "Housing (주거)", "PER_PERSON", 1200000, "주거 탐색·임대차 계약 지원", 0, 3),
    ("SET", "Settling-in (생활정착)", "PER_PERSON_MONTH", 150000, "계좌·통신·의료·교육 정착 지원", 0, 4),
    ("HOT", "24시간 핫라인", "PER_PERSON_MONTH", None, "24시간 다국어 응급·생활 상담 (단가 협의 중)", 0, 5),
    ("DEP", "Departure (귀국 지원)", "PER_PERSON", 600000, "퇴거·해지·귀국 행정 지원", 0, 6),
    ("OUT", "Outbound (해외 파견)", "PER_PERSON", 1800000, "해외 파견자 비자·초기정착", 0, 7),
    ("CUL", "문화체험 프로그램", "PER_TIMES", 3000000, "공공 과업형 문화체험 운영 (회차당)", 1, 8),
    ("EXC", "성과교류회 운영", "FIXED", 8000000, "공공 과업형 성과교류회·행사 운영", 1, 9),
]
DOC_RULES = [
    ("vat_rate", "0.1", "부가세율"), ("estimate_valid_days", "30", "견적 유효기간(일)"),
    ("estimate_terms", "계약 체결 후 월별 실적 정산, 익월 말 지급", "견적 결제 조건"),
    ("alert_days", "90,60,30", "계약 종료 알림 시점(일 전, 쉼표 구분)"),
    ("approval_required_INTERNAL", "1", "내부 문서 승인 필요 (1=예, 0=검토만)"),
    ("approval_required_EXTERNAL", "1", "외부 문서 승인 필요 (1=예)"),
    ("company_intro", "(가상 문구) 릴로사업팀은 외국인 임직원·연구원의 입국 전부터 귀국까지 출입국·주거·생활정착을 원스톱으로 지원합니다.", "외부 문서 회사 소개 문구 (승인된 문구만)"),
    ("doc_header", "RELO 릴로사업팀", "PDF 머리글"),
]
CAPS = [("QUAL", "직접생산확인증명", "사업지원서비스 (가상)", -120), ("RECORD", "외국인 정착 지원 용역 수행 실적 3건", "최근 3년 (가상)", -60),
        ("LANG", "영어·중국어·베트남어 코디네이터", "상주 인력 6명 (가상)", -30), ("REGION", "서울·대전 거점", "", -200),
        ("LICENSE", "여행업 등록", "국내외 여행업 (가상)", -400)]
LINKS = [("나라장터", "공공 입찰", "BTG", "https://www.g2b.go.kr"), ("잡코리아 외국인 채용", "채용", "BTB", "https://www.jobkorea.co.kr"),
         ("KOTRA 해외진출", "기업", "BTB", "https://www.kotra.or.kr"), ("한국연구재단 공고", "기관 공고", "BTG", "https://www.nrf.re.kr")]


def d(n):
    return str(today() + timedelta(days=n))


def base():
    for u, n, r in USERS:
        insert("user", {"username": u, "password_hash": generate_password_hash(PW), "name": n, "role": r,
                        "team": "릴로사업팀", "is_active": 1})
    for c, n, ut, p, sc, btg, so in MODULES:
        insert("service_module", {"code": c, "name": n, "division": "RELO", "unit_type": ut, "unit_price": p, "scope": sc,
                                  "for_btg": btg, "is_virtual_price": 1, "sort": so, "is_active": 1})
    for k, v, grp, desc in scoring.DEFAULT_RULES:
        insert("rule_config", {"key": k, "value": v, "grp": grp, "description": desc})
    for k, v, desc in DOC_RULES:
        insert("rule_config", {"key": k, "value": v, "grp": "DOC", "description": desc})
    for i, (cat, name, det, ago) in enumerate(CAPS):
        insert("company_capability", {"category": cat, "name": name, "detail": det, "evidence_date": d(ago), "is_active": 1})
    for i, (n, c, s, u) in enumerate(LINKS):
        insert("source_link", {"name": n, "category": c, "segment": s, "url": u, "sort": i, "is_active": 1})
    for i, n in enumerate(["IT·소프트웨어", "반도체", "바이오", "제조", "연구기관", "대학", "공공기관"]):
        insert("code_table", {"grp": "INDUSTRY", "code": n, "name": n, "sort": i})
    commit()


def uid(name):
    return q1("SELECT id FROM user WHERE username = ?", (name,))["id"]


BTB = [
    dict(client_name="(가상) 한빛반도체", title="외국인 엔지니어 20명 채용 정착 지원", industry="반도체", size="대기업", country="한국",
         source_channel="JOB", source_url="https://example.com/job/1001", target_groups=["외국인 임직원", "동반 가족"],
         headcount=20, headcount_conf="ESTIMATED", period_months=12, period_conf="ESTIMATED",
         requirements_text="외국인 채용 엔지니어의 비자·숙소·생활정착 지원, 동반 가족 국제학교 안내",
         evidence="채용 공고: 외국인 엔지니어 채용, 사택 제공, 비자 지원", owner="sales01", win=60),
    dict(client_name="(가상) 그린바이오 연구소", title="외국인 연구원 초청 정착 지원", industry="바이오", size="중견기업",
         source_channel="FAIR", source_event="(가상) 2026 글로벌 HR 박람회", target_groups=["연구원"], headcount=8,
         period_months=6, requirements_text="연구원 초청, 비자·체류, 숙소 지원 필요", evidence="박람회 상담: 하반기 연구원 8명 초청 예정",
         owner="sales01", win=40),
    dict(client_name="(가상) 스카이로보틱스", title="한국 법인 설립 주재원 지원", industry="제조", size="외국계", country="독일",
         source_channel="REFERRAL", target_groups=["주재원", "동반 가족"], headcount=5, period_months=None,
         requirements_text="한국 법인 설립에 따른 주재원 입국, 주거·생활정착, 24시간 응급 지원",
         evidence="기존 고객사 소개", owner="sales02"),
    dict(client_name="(가상) 넥스트소프트", title="해외 파견 인력 Outbound 지원", industry="IT·소프트웨어", size="중견기업",
         source_channel="OTHER_DIVISION", target_groups=["해외 파견 인력"], headcount=12, period_months=3,
         requirements_text="베트남 법인 해외 파견 직원 비자·초기정착, 귀국 시 이사", evidence="무빙사업팀 고객사 — 해외 파견 계획 공유",
         owner="sales02", win=50),
    dict(client_name="(가상) 블루오션물류", title="외국인 채용 계획 확인 필요", industry="제조", size="중소기업",
         source_channel="NEWS", target_groups=[], headcount=None, period_months=None,
         requirements_text="외국인 채용 계획 없음. 국내 인력 위주.", evidence="기사: 물류센터 증설", owner=None),
    dict(client_name="(가상) 미래대학교 산학협력단", title="외국인 유학생 정착 프로그램", industry="대학", size="기관",
         source_channel="HR_COMMUNITY", target_groups=["유학생"], headcount=40, period_months=12,
         requirements_text="유학생 비자·체류, 숙소 안내, 생활정착 오리엔테이션", evidence="HR 커뮤니티 문의 글", owner="sales01"),
    dict(client_name="(가상) 오로라에너지", title="귀국 예정 임직원 Departure 지원", industry="제조", size="대기업",
         source_channel="INTERNAL_DB", target_groups=["귀국 예정자"], headcount=6, period_months=2,
         requirements_text="계약 종료 외국인 임직원 귀국 지원, 사택 관리 정리", evidence="내부 고객사 DB 재접촉", owner="sales02"),
    dict(client_name="(가상) 퀀텀랩스", title="연구원 사전 답사 및 주거 지원", industry="연구기관", size="중소기업",
         source_channel="LANDING", target_groups=["연구원", "동반 가족"], headcount=3, period_months=6,
         requirements_text="입국 전 사전 답사, 주거, 자녀 국제학교", evidence="릴로케이션 랜딩페이지 문의", owner="sales01", draft=True),
]

BTG = [
    dict(client_name="(가상) 한국과학기술진흥원", title="해외 우수연구자 초청 정착지원 용역", notice_no="R26BK00101", deadline=30, prep_days=14,
         budget=180000000, headcount=60, period_months=10, proposal_amount=150000000, win=35,
         task_summary="초청 연구자 비자·체류 지원\n숙소 제공 및 관리\n생활정착 오리엔테이션\n문화체험 프로그램 2회\n성과교류회 1회 운영",
         reqs=[("직접생산확인증명", "BIZ", "MET", "직접생산확인증명 (증빙 확인)"), ("유사 용역 수행 실적", "RECORD", "MET", "실적 3건 확인"),
               ("영어 통역 인력", "STAFF", "UNKNOWN", None)], owner="sales02"),
    dict(client_name="(가상) 지역혁신재단", title="외국인 유학생 지역정착 지원사업", notice_no="R26BK00102", deadline=5, prep_days=10,
         budget=90000000, headcount=80, period_months=8, proposal_amount=None,
         task_summary="유학생 생활 상담 및 통역\n숙소 연계\n문화 체험 행사", reqs=[("지역 소재 사업자", "REGION", "UNKNOWN", None)],
         owner="sales01"),
    dict(client_name="(가상) 국제협력청", title="초청 연수생 숙소·생활지원 용역", notice_no="R26BK00103", deadline=20, prep_days=7,
         budget=50000000, headcount=30, period_months=4, proposal_amount=42000000, win=50,
         task_summary="초청 연수생 숙소 제공\n공항 픽업 및 생활 안내\n긴급 상담 핫라인",
         reqs=[("여행업 등록", "LICENSE", "MET", "여행업 등록증"), ("직접생산확인증명", "BIZ", "MET", "증빙 확인")], owner="sales02"),
    dict(client_name="(가상) 한국문화교류원", title="외국인 문화교류 행사 및 청사 이전 공사", notice_no="R26BK00104", deadline=25, prep_days=10,
         budget=300000000, headcount=None, period_months=6,
         task_summary="외국인 문화교류 행사 운영\n청사 이전 공사 및 시스템 구축", reqs=[("건설업 면허", "LICENSE", "UNMET", "건설업 면허 미보유")],
         owner="sales01"),
    dict(client_name="(가상) 바이오클러스터진흥원", title="외국인 연구인력 정착 지원 (정정공고)", notice_no="R26BK00105", deadline=45, prep_days=15,
         budget=120000000, headcount=25, period_months=12, notice_status="AMENDED",
         task_summary="연구인력 비자·체류\n주거 지원\n성과교류회 운영", reqs=[], owner="sales02"),
    dict(client_name="(가상) 마감된공단", title="외국인 근로자 생활지원 (마감)", notice_no="R26BK00099", deadline=-3, prep_days=7,
         budget=40000000, headcount=20, period_months=6, task_summary="생활지원 상담", reqs=[("직접생산확인증명", "BIZ", "MET", "확인")],
         owner="sales01"),
]

CONTRACTS = [  # client, title, package, services, amount, headcount, start(ago), end(+), end_reason, oos, usage, seg
    ("(가상) 테크노바", "초기정착 3개월 집중 케어", "P3M", ["IMM", "HOU", "SET"], 36000000, 10, -70, 25, None, 1, 25, "BTB"),
    ("(가상) 대한모빌리티", "외국인 임직원 1년 생활지원", "P1Y", ["IMM", "HOU", "SET", "HOT"], 96000000, 15, -300, 55, None, 4, 70, "BTB"),
    ("(가상) 세종연구원", "외국인 연구원 생활지원", "CUSTOM", ["IMM", "SET"], 24000000, 8, -330, 85, None, 0, 10, "BTB"),
    ("(가상) 서울시글로벌센터", "외국인 주민 정착지원 위탁", "CUSTOM", ["SET", "CUL"], 70000000, 100, -360, -20, "사업 종료(공공)", 0, 40, "BTG"),
    ("(가상) 한양정밀", "주재원 생활지원", "P1Y", ["IMM", "HOU", "SET"], 48000000, 6, -500, -100, "예산 축소", 0, 15, "BTB"),
    ("(가상) 코스모제약", "연구원 정착 지원", "P1Y", ["IMM", "SET"], 30000000, 5, -100, 260, None, 0, 5, "BTB"),
]



# 과거 영업·공고 이력 (가상) — 예측·유사 사례 근거
# (기관, 사업명, 게시 월 목록[(연, 월, 일)], 예산, 인원, 기간, 서비스, 결과 목록, 키워드)
HIST_BTG = [
    ("(가상) 한국과학기술진흥원", "해외 우수연구자 초청 정착지원 용역", [(2023, 2, 6), (2024, 2, 13), (2025, 2, 10)],
     [160000000, 170000000, 175000000], [50, 55, 58], 10, ["IMM", "HOU", "SET", "CUL", "EXC"], ["LOST", "WON", "WON"],
     ["연구원", "초청", "정착"]),
    ("(가상) 지역혁신재단", "외국인 유학생 지역정착 지원사업", [(2024, 3, 4), (2025, 3, 11)], [80000000, 85000000], [70, 75], 8,
     ["SET", "CUL"], ["LOST", "WON"], ["유학생", "정착"]),
    ("(가상) 국제협력청", "초청 연수생 숙소·생활지원 용역", [(2022, 9, 1), (2023, 3, 2), (2023, 9, 4), (2024, 3, 5), (2024, 9, 2), (2025, 3, 4), (2025, 9, 1), (2026, 3, 3)],
     [45000000, 46000000, 48000000, 48000000, 50000000, 50000000, 52000000, 52000000], [28, 30, 30, 30, 32, 30, 30, 30], 4,
     ["HOU", "SET", "HOT"], ["WON", "LOST", "WON", "WON", "LOST", "WON", "WON", "LOST"], ["연수생", "숙소"]),
    ("(가상) 바이오클러스터진흥원", "외국인 연구인력 정착 지원", [(2024, 5, 20), (2025, 5, 19)], [110000000, 115000000], [22, 24], 12,
     ["IMM", "HOU", "SET", "EXC"], ["LOST", "LOST"], ["연구원", "정착"]),
    ("(가상) 한국문화교류원", "외국인 문화교류 행사 운영", [(2024, 4, 1), (2025, 4, 7)], [60000000, 65000000], [None, None], 6,
     ["CUL", "EXC"], ["NOBID", "NOBID"], ["문화교류"]),
    ("(가상) 서울시글로벌센터", "외국인 주민 정착지원 위탁", [(2023, 12, 4), (2024, 12, 2), (2025, 12, 1)], [65000000, 68000000, 70000000],
     [90, 95, 100], 12, ["SET", "CUL"], ["WON", "WON", "WON"], ["외국인 주민", "정착"]),
    ("(가상) 해양과학기술원", "외국인 연구원 생활정착 지원 용역", [(2024, 1, 15), (2025, 1, 20), (2026, 1, 19)],
     [90000000, 95000000, 98000000], [30, 32, 35], 12, ["IMM", "HOU", "SET"], ["WON", "LOST", "WON"], ["연구원", "정착"]),
    ("(가상) 국립대학교 국제처", "외국인 교원·연구원 정착지원", [(2023, 7, 3), (2024, 7, 1), (2025, 7, 7)],
     [55000000, 58000000, 60000000], [20, 22, 25], 12, ["IMM", "HOU", "SET"], ["LOST", "WON", "WON"], ["연구원", "교원"]),
    ("(가상) 산업인력공단", "외국인 근로자 생활지원 상담", [(2023, 10, 10), (2024, 10, 14), (2025, 10, 13)],
     [40000000, 42000000, 45000000], [200, 220, 240], 10, ["SET", "HOT"], ["LOST", "LOST", "WON"], ["근로자", "상담"]),
]
FAILS = ["PRICE", "SCORE", "COMPETITOR", "PRICE", "QUAL"]
WINNERS = ["(가상) 글로벌정착서비스", "(가상) 코리아웰컴", "(가상) 한마음리로케이션"]
HIST_BTB = [  # 고객, 사업명, 시점, 인원, 기간, 서비스, 금액, 결과, 실패 사유, 지원 대상
    ("(가상) 한빛반도체", "외국인 엔지니어 채용 정착 지원", "2025-04-10", 12, 3, ["IMM", "HOU", "SET"], 43000000, "WON", None, ["외국인 임직원"]),
    ("(가상) 대한모빌리티", "외국인 임직원 1년 생활지원", "2025-09-01", 15, 12, ["IMM", "HOU", "SET", "HOT"], 96000000, "WON", None, ["외국인 임직원", "동반 가족"]),
    ("(가상) 테크노바", "초기정착 3개월 집중 케어", "2026-08-20", 10, 3, ["IMM", "HOU", "SET"], 36000000, "WON", None, ["외국인 임직원"]),
    ("(가상) 에이펙스제약", "외국인 연구원 주거·정착 지원", "2025-06-15", 6, 6, ["HOU", "SET"], 18000000, "WON", None, ["연구원"]),
    ("(가상) 스타트글로벌", "외국인 임직원 비자 대행", "2025-02-03", 8, 1, ["IMM"], 6400000, "WON", None, ["외국인 임직원"]),
    ("(가상) 코어엔지니어링", "주재원 초기 정착 지원", "2025-11-12", 4, 3, ["LFT", "HOU", "SET"], 14000000, "LOST", "PRICE", ["주재원", "동반 가족"]),
    ("(가상) 누리게임즈", "외국인 개발자 채용 정착 지원", "2026-01-08", 15, 3, ["IMM", "HOU", "SET"], 52000000, "LOST", "COMPETITOR", ["외국인 임직원"]),
    ("(가상) 블루칩전자", "해외 파견 인력 Outbound 지원", "2025-08-05", 10, 2, ["OUT"], 18000000, "WON", None, ["해외 파견 인력"]),
    ("(가상) 다온화학", "귀국 예정 임직원 Departure 지원", "2025-12-01", 5, 2, ["DEP"], 3000000, "LOST", "NEED", ["귀국 예정자"]),
    ("(가상) 미래연구원", "연구원 사전 답사 및 주거 지원", "2026-03-02", 4, 6, ["LFT", "HOU"], 10800000, "WON", None, ["연구원", "동반 가족"]),
    ("(가상) 한결대학교", "외국인 유학생 정착 프로그램", "2025-08-25", 35, 12, ["SET", "CUL"], 30000000, "LOST", "BUDGET", ["유학생"]),
    ("(가상) 씨앤씨물산", "외국인 임직원 생활정착", "2026-05-11", 7, 6, ["IMM", "SET"], 12000000, "LOST", "NO_RESPONSE", ["외국인 임직원"]),
]


def seed_history():
    import json as _j
    from relo.si.bo import normalize_name
    n = 0
    for cn, title, dates, budgets, hcs, period, svcs, results, kws in HIST_BTG:
        for i, ((y, m, dd), bud, hc, res) in enumerate(zip(dates, budgets, hcs, results)):
            amt = int(bud * 0.88) if res == "WON" else None
            insert("sales_history", {
                "segment": "BTG", "client_name": cn, "client_norm": normalize_name(cn), "title": f"{y}년 {title}",
                "keywords": _j.dumps(kws, ensure_ascii=False), "target_groups": "[]", "channel": "G2B",
                "published_at": f"{y}-{m:02d}-{dd:02d}", "deadline": f"{y}-{m:02d}-{min(dd + 20, 28):02d}", "budget": bud,
                "headcount": hc, "period_months": period, "services": _j.dumps(svcs), "amount": amt, "result": res,
                "fail_reason": FAILS[(n + i) % len(FAILS)] if res == "LOST" else ("TIMING" if res == "NOBID" else None),
                "winner": "이트너스(자사)" if res == "WON" else (WINNERS[(n + i) % 3] if res == "LOST" else None),
                "source": "IMPORT", "is_virtual": 1})
            n += 1
    for cn, title, dt, hc, per, svcs, amt, res, fr, tg in HIST_BTB:
        insert("sales_history", {
            "segment": "BTB", "client_name": cn, "client_norm": normalize_name(cn), "title": title, "keywords": "[]",
            "target_groups": _j.dumps(tg, ensure_ascii=False), "channel": "REFERRAL", "published_at": dt, "budget": None,
            "headcount": hc, "period_months": per, "services": _j.dumps(svcs), "amount": amt, "result": res,
            "fail_reason": fr, "winner": None if res == "WON" else ("(가상) 코리아웰컴" if fr == "COMPETITOR" else None),
            "source": "IMPORT", "is_virtual": 1})
    commit()


def make_bo(spec, bo_type, admin):
    s = dict(spec)
    owner = s.pop("owner", None)
    win = s.pop("win", None)
    reqs = s.pop("reqs", [])
    draft = s.pop("draft", False)
    if bo_type == "BTG":
        s["deadline"] = d(s["deadline"])
        s.setdefault("source_channel", "G2B")
        s["source_url"] = f"https://example.com/g2b/{s['notice_no']}"
        s.setdefault("notice_status", "OPEN")
        s["budget_conf"] = "CONFIRMED"
        s["requirements_text"] = s["task_summary"]
    s.update(bo_type=bo_type, owner_id=uid(owner) if owner else None, discovered_at=d(-10), is_virtual=1,
             status="DRAFT" if draft else "ACTIVE")
    for f, c in (("headcount", "headcount_conf"), ("period_months", "period_conf"), ("budget", "budget_conf")):
        s.setdefault(c, "ESTIMATED" if s.get(f) is not None else "UNVERIFIED")
    bid = bo_svc.create(s, admin)
    for name, cat, st, ev in reqs:
        insert("bo_requirement", {"bo_id": bid, "category": cat, "name": name, "required": 1, "status": st, "evidence": ev,
                                  "checked_by": admin if st != "UNKNOWN" else None, "checked_at": now_str() if st != "UNKNOWN" else None})
    analysis.run(bid, admin, "가상 데이터 생성")
    b = bo_svc.get(bid)
    biz.save_costs(bid, biz.default_costs(b))
    if win is not None:
        update("bo", bid, {"win_prob": win})
    analysis.run(bid, admin, "가상 원가 입력", recurate=False)
    return bid


def flow(did, steps, users_):
    """문서 상태를 단계별로 진행 (모의 결재)."""
    for act, who, comment in steps:
        d_ = docs.get(did)
        docs.transition(d_, act, users_[who], comment)


def main():
    app = create_app("config.Config", start_scheduler=False)
    path = app.config["DATABASE"]
    for suf in ("", "-wal", "-shm"):
        if os.path.exists(path + suf):
            os.remove(path + suf)
    with app.app_context():
        init_schema()
        base()
        seed_history()
        U = {u: uid(u) for u, _, _ in USERS}
        admin = U["admin"]
        btb = [make_bo(s, "BTB", admin) for s in BTB]
        btg = [make_bo(s, "BTG", admin) for s in BTG]
        for cn, title, pkg, svcs, amt, hc, st, en, reason, oos, usage, seg in CONTRACTS:
            cid, _ = bo_svc.find_or_create_client(cn, seg, None, None, "한국", U["sales01"], 1)
            insert("contract", {"contract_code": f"CT-{len(cn)}{abs(en):03d}", "client_id": cid, "title": title, "package": pkg,
                                "services_json": __import__("json").dumps(svcs), "amount": amt, "headcount": hc,
                                "start_date": d(st), "end_date": d(en), "status": "ACTIVE", "end_reason": reason,
                                "last_contact_at": d(-120 if reason else -20), "usage_count": usage, "out_of_scope_count": oos,
                                "owner_id": U["sales01"] if en % 2 else U["sales02"], "is_virtual": 1})
        commit()
        insert("keyword_watch", {"user_id": U["sales02"], "keyword": "연구원"})
        insert("keyword_watch", {"user_id": U["sales01"], "keyword": "유학생"})
        commit()
        followup.scan(admin)
        followup.deadline_scan(admin)
        # 문서 — 상태별 시나리오
        b0, b3 = btb[0], btb[3]
        d1 = docs.create(b0, "BO_ANALYSIS", U["sales01"], "정민재")
        flow(d1, [("complete", "sales01", None), ("request_review", "sales01", None), ("start_review", "lead01", None),
                  ("pass_review", "lead01", "검토 완료"), ("submit", "sales01", None), ("approve", "approver01", "진행 승인")], U)
        d2 = docs.create(b0, "PROPOSAL", U["sales01"], "정민재")
        flow(d2, [("complete", "sales01", None), ("request_review", "sales01", None), ("start_review", "lead01", None),
                  ("request_revision", "lead01", "패키지 비교 표를 앞쪽으로 옮기고 일정 보완")], U)
        d3 = docs.create(b0, "ESTIMATE", U["sales01"], "정민재")
        flow(d3, [("complete", "sales01", None), ("request_review", "sales01", None)], U)
        d4 = docs.create(b3, "BO_ANALYSIS", U["sales02"], "윤하린")
        flow(d4, [("complete", "sales02", None), ("request_review", "sales02", None), ("start_review", "lead01", None),
                  ("pass_review", "lead01", None)], U)
        d5 = docs.create(btg[2], "BTG_REVIEW", U["sales02"], "윤하린")
        flow(d5, [("complete", "sales02", None), ("request_review", "sales02", None), ("start_review", "lead01", None),
                  ("pass_review", "lead01", None), ("submit", "sales02", None)], U)
        docs.create(btg[0], "BTG_REVIEW", U["sales02"], "윤하린")
        docs.create(b0, "MEETING", U["lead01"], "한서윤", [b0, b3, btb[1]])
        # 승인 후 BO 변경 → 수정 필요 표시 시연
        bo_svc.mark_docs_outdated(b3, "견적 수량 변경 (가상 시나리오)")
        insert("sales_activity", {"bo_id": b0, "type": "MEETING", "occurred_at": d(-3), "summary": "인사팀과 1차 미팅 — 20명 입국 일정 확인",
                                  "feedback": "사택 제공 범위 확인 요청", "next_action": "제안서 수정본 공유", "next_due": d(2),
                                  "created_by": U["sales01"], "created_at": now_str()})
        update("bo", b0, {"stage": "PROPOSED"})
        update("bo", btb[1], {"stage": "CONTACTED"})
        update("bo", btg[2], {"stage": "GO"})
        commit()
        from relo.db import qv
        print("BO", qv("SELECT COUNT(*) FROM bo"), "· 문서", qv("SELECT COUNT(*) FROM sales_doc"),
              "· 계약", qv("SELECT COUNT(*) FROM contract"))


if __name__ == "__main__":
    main()
