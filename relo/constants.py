"""코드값과 화면 표시용 라벨."""

ROLES = {
    "ADMIN": "시스템 관리자",
    "SALES_LEAD": "영업 팀장",
    "SALES": "영업 담당자",
    "OPS": "운영 담당자",
    "VIEWER": "조회자",
}

SIGNAL_TYPES = {
    "FOREIGN_HIRING": "외국인 채용",
    "FOREIGN_ENTRY": "외국계 국내 진출",
    "OVERSEAS_EXPANSION": "국내기업 해외 진출",
    "EXPAT_DISPATCH": "주재원 파견",
    "EXISTING_DEMAND": "기존 고객 추가 수요",
}

# 제안서 03장: 수요 신호별 추천 접근 / 서비스 (예시)
SIGNAL_APPROACH = {
    "FOREIGN_HIRING": ("인사팀 대상 초기정착 패키지", ["IMM", "HOU", "SET"]),
    "FOREIGN_ENTRY": ("법인 설립·확장 맞춤 패키지", ["LFT", "HOU", "SET", "HOT"]),
    "OVERSEAS_EXPANSION": ("해외 파견 지원 (필요 시 무빙 연계)", ["OUT", "DEP", "MOV"]),
    "EXPAT_DISPATCH": ("해외 파견 지원 (필요 시 무빙 연계)", ["OUT", "DEP", "MOV"]),
    "EXISTING_DEMAND": ("Hotline 또는 추가 모듈 검토 — 계약 범위 확인 후 제안", ["HOT"]),
}

SEGMENTS = {"BTB": "BTB 민간기업", "BTG": "BTG 공공기관"}

# BTB 점수 구분 (가설, 100점)
BTB_SECTIONS = {"S": "수요 신호", "F": "서비스 적합성", "U": "시급성", "A": "접근 가능성"}
# BTG 적합도 구분 (가설, 100점)
BTG_SECTIONS = {"T": "과업 적합성", "O": "운영 역량", "P": "수익성 검토", "R": "준비 가능성"}

QUAL_STATUS = {"MET": "확인", "UNKNOWN": "미확인", "UNMET": "미충족"}

BID_STATUS = {
    "NEW": "신규 공고",
    "REVIEWING": "참여 검토",
    "GO": "참여 확정",
    "NO_GO": "검토 보류",
    "SUBMITTED": "제안 제출(기록)",
    "WON": "낙찰(가상)",
    "LOST": "미선정",
    "WATCH": "차기 공고 확인 예정",
}

BID_CATEGORIES = ["외국인 초청", "국제교류", "생활정착", "출입국 지원", "문화체험", "성과교류회"]

# 공공 과업 → 실제 수행 항목 (과업 큐레이션 매핑 대상)
BTG_TASK_ITEMS = {
    "IMM": "출입국·체류 행정 지원",
    "HOU": "숙소·주거 지원",
    "SET": "생활정착 지원 (계좌·통신·의료)",
    "HOT": "다국어 상담·긴급 지원",
    "CUL": "문화체험 프로그램 운영",
    "EXC": "성과교류회·행사 운영",
    "EDU": "한국어·적응 교육",
    "RPT": "결과보고·증빙 관리",
}

BO_STATUS = {
    "NEW": "신규",
    "REVIEWING": "검토중",
    "QUALIFIED": "적격",
    "CONVERTED": "영업전환",
    "DROPPED": "보류/제외",
}

CLIENT_STATUS = {
    "PROSPECT": "잠재고객",
    "SALES": "영업중",
    "ACTIVE": "계약중",
    "CHURNED": "이탈",
}

JOURNEY = [
    ("BO", "BO 발굴"),
    ("ANALYSIS", "고객사 분석"),
    ("CURATION", "서비스 큐레이션"),
    ("PROPOSAL", "영업 제안"),
    ("CONTRACT", "계약"),
    ("CARE", "고객사 케어"),
    ("REPORT", "결과 리포트"),
    ("RENEWAL", "재계약"),
]
JOURNEY_LABEL = dict(JOURNEY)

DEAL_STAGES = [
    ("LEAD", "리드"),
    ("CONTACT", "컨택"),
    ("NEEDS", "니즈분석"),
    ("PROPOSAL", "제안"),
    ("NEGOTIATION", "협상"),
    ("WON", "수주"),
    ("LOST", "실주"),
]
DEAL_STAGE_LABEL = dict(DEAL_STAGES)
DEAL_STAGE_PROB = {"LEAD": 10, "CONTACT": 20, "NEEDS": 35, "PROPOSAL": 50,
                   "NEGOTIATION": 75, "WON": 100, "LOST": 0}

ACTIVITY_TYPES = {
    "MEETING": "미팅",
    "CALL": "전화",
    "EMAIL": "메일",
    "FEEDBACK": "고객 피드백",
    "PROPOSAL_SUBMIT": "제안서 제출",
    "NEGOTIATION": "계약 협의",
}

APPROVAL = {
    "DRAFT": "초안",
    "REVIEW_REQUESTED": "검토요청",
    "APPROVED": "승인",
    "REJECTED": "반려",
}

DOC_TYPES = {
    "PROPOSAL": "영업 제안서",
    "EMAIL": "영업 메일",
    "HANDOVER": "운영 인수인계서",
    "UPSELL_PROPOSAL": "추가 영업 제안서",
    "BID_PROPOSAL": "BTG 제안 지원 초안",
    "BID_REPORT": "BTG 결과보고 초안",
}

EMAIL_TYPES = {
    "FIRST_CONTACT": "첫 접촉",
    "PROPOSAL_SEND": "제안서 송부",
    "THANKS": "미팅 후 감사",
    "REMIND": "미회신 리마인드",
    "NEGOTIATION": "계약 협의",
}

CONTRACT_STATUS = {
    "DRAFT": "초안",
    "ACTIVE": "진행중",
    "EXPIRING": "만료임박",
    "EXPIRED": "만료",
    "TERMINATED": "해지",
    "RENEWED": "재계약완료",
}

CASE_STATUS = {
    "OPEN": "접수",
    "IN_PROGRESS": "처리중",
    "DONE": "완료",
    "CANCELLED": "취소",
}

ANOMALY_RULES = {
    "DELAY": ("처리 지연", "HIGH", "운영 담당자에게 확인을 요청하고 고객사에 진행 상황을 안내하세요."),
    "REPEAT": ("반복 요청", "MEDIUM", "반복 원인을 점검하고 고객사 임직원용 FAQ·가이드를 제공하세요."),
    "OUT_OF_SCOPE": ("계약 범위 외 요청", "MEDIUM", "추가 비용 조건을 안내하고 업셀링 기회 등록을 검토하세요."),
    "USAGE_SURGE": ("이용량 급증", "LOW", "계약 수량 증액 제안을 검토하세요."),
    "CSAT_DROP": ("만족도 하락", "HIGH", "팀장에게 보고하고 고객사와 개선 미팅을 잡으세요."),
    "NO_USAGE": ("장기 미이용", "LOW", "고객사 담당 부서에 서비스 이용 방법을 안내하고 활용을 독려하세요."),
}
SEVERITY = {"HIGH": "높음", "MEDIUM": "중간", "LOW": "낮음"}

OPP_TYPES = {
    "UPSELL": "업셀링",
    "CROSS_SELL": "크로스셀링",
    "RENEWAL": "재계약",
    "ADD_ON": "추가 수요",
}
OPP_STATUS = {"OPEN": "신규", "IN_PROGRESS": "진행중", "WON": "성사", "LOST": "실패"}
OPP_DIRECTION = {"EXPAND": "확대 제안", "KEEP": "유지 제안", "RESTRUCTURE": "재구성 제안"}

PERIOD_TYPES = {"MONTHLY": "월간", "QUARTERLY": "분기", "FINAL": "계약 종료"}

DIRECTIONS = {"INBOUND": "Inbound (국내 입국)", "OUTBOUND": "Outbound (해외 파견)", "BOTH": "양방향"}
BUDGET_BANDS = {"LOW": "하 (1인 300만원 미만)", "MID": "중 (300~800만원)", "HIGH": "상 (800만원 이상)"}

UNIT_TYPES = {"PER_PERSON": "인당", "PER_CASE": "건당", "PER_MONTH": "인·월당"}
DIVISIONS = {"RELO": "릴로사업팀", "MOVING": "무빙사업부", "REALESTATE": "부동산사업부"}

PACKAGES = {
    "P3M": "초기정착 3개월 집중 케어",
    "P1Y": "1년 생활지원",
    "CUSTOM": "맞춤형 모듈 패키지",
}

NEEDS = {
    "VISA": "비자·체류 행정",
    "PRETRIP": "사전 답사",
    "HOUSING": "주거 지원",
    "SETTLE": "생활 정착 지원",
    "SCHOOL": "자녀 학교",
    "HOTLINE24": "24시간 상담",
    "DEPARTURE": "귀임·출국 지원",
    "OVERSEAS": "해외 파견 지원",
}

REQUEST_TYPES = {
    "IMM": ["비자 신청", "체류 연장", "외국인등록", "가족 비자"],
    "LFT": ["사전 답사 일정", "지역 투어"],
    "HOU": ["주거 투어", "임대차 계약 지원", "주거 하자 문의", "추가 주거 투어"],
    "SET": ["은행 계좌 개설", "휴대폰 개통", "운전면허 전환", "병원 안내", "자녀 학교 상담"],
    "DEP": ["귀임 지원", "임대차 해지", "공과금 정산"],
    "OUT": ["해외 파견 비자", "현지 주거", "현지 정착"],
    "HOT": ["생활 상담", "긴급 통역", "야간 긴급 지원"],
}

# 개인정보 의심 컬럼명 (CSV 업로드 차단)
PII_HEADER_KEYWORDS = ["성명", "이름", "연락처", "전화", "휴대", "이메일", "여권", "외국인등록",
                       "주민", "주소", "생년월일", "name_of", "phone", "mobile", "email",
                       "passport", "address", "birth"]
