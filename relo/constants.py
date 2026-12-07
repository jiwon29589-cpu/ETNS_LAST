"""코드값과 화면 표시용 라벨 (RELO Sales Intelligence)."""

PLATFORM_NAME = "RELO Sales Intelligence"

ROLES = {
    "ADMIN": "시스템 관리자",
    "APPROVER": "승인권자",
    "SALES_LEAD": "영업 팀장(검토자)",
    "SALES": "영업 담당자(작성자)",
    "VIEWER": "조회자",
}

# ---------------------------------------------------------------- BO 유형·단계
BO_TYPES = {"BTB": "BTB 신규 영업", "BTG": "BTG 입찰 공고", "FOLLOWUP": "기존 고객 후속 영업"}
BO_TYPE_SHORT = {"BTB": "BTB", "BTG": "BTG", "FOLLOWUP": "후속"}

STAGES = {
    "BTB": [("DISCOVERED", "발굴"), ("EVALUATED", "평가"), ("TARGETED", "대상 선정"), ("CONTACTED", "접촉"),
            ("CONSULTING", "상담"), ("CURATED", "큐레이션"), ("PROPOSED", "제안·견적"), ("NEGOTIATING", "협의"),
            ("WON", "계약"), ("CLOSED", "종료")],
    "BTG": [("DISCOVERED", "공고 발굴"), ("QUALIFYING", "자격 검토"), ("EVALUATED", "사업성 평가"),
            ("GO", "참가 결정"), ("PREPARING", "제안 준비"), ("SUBMITTED", "제출"), ("PRESENTING", "PT·평가"),
            ("WON", "낙찰"), ("LOST", "미낙찰")],
    "FOLLOWUP": [("CONFIRMED", "계약 확인"), ("ANALYZING", "수요 분석"), ("PRIORITIZED", "우선순위"),
                 ("CONTACTED", "접촉"), ("PROPOSED", "추가 제안"), ("WON", "재계약"), ("CLOSED", "종료")],
}
STAGE_LABEL = {t: dict(v) for t, v in STAGES.items()}
TERMINAL_STAGES = {"WON", "LOST", "CLOSED"}

BO_STATUS = {"DRAFT": "임시 저장", "ACTIVE": "진행", "CLOSED": "종료"}
RANK_STATUS = {"RANKED": "진행", "HOLD": "보류", "EXCLUDED": "참여 불가", "CLOSED": "마감·종료"}
GRADES = ["S", "A", "B", "C"]
GRADE_COLOR = {"S": "danger", "A": "warning", "B": "primary", "C": "secondary"}
CONF_LEVEL = {"CONFIRMED": "확정", "ESTIMATED": "추정", "UNVERIFIED": "확인 필요"}
CONF_COLOR = {"CONFIRMED": "success", "ESTIMATED": "info", "UNVERIFIED": "warning"}

RESULTS = {"WON": "성사", "LOST": "실패·미낙찰", "DROPPED": "보류·종료"}
HIST_RESULTS = {"WON": "수주·계약", "LOST": "실패·미낙찰", "NOBID": "미참여"}
FAIL_REASONS = {"PRICE": "가격 경쟁력", "QUAL": "참가 자격 미달", "SCORE": "기술·평가 점수", "COMPETITOR": "경쟁사 선정",
                "BUDGET": "고객 예산 축소·취소", "TIMING": "일정·준비 부족", "NEED": "수요 소멸", "NO_RESPONSE": "고객 무응답",
                "OTHER": "기타"}
NEW_DAYS = 7  # 최초 발굴일 기준 NEW 표시 기간(일)

# 발굴 경로 (검색·필터용 속성)
CHANNELS = {
    "G2B": "나라장터", "AGENCY": "기관 자체 공고", "JOB": "채용 플랫폼", "HR_COMMUNITY": "HR 커뮤니티",
    "FAIR": "박람회·채용행사", "NETWORKING": "HR 네트워킹", "LANDING": "릴로케이션 랜딩페이지",
    "REFERRAL": "기존 고객사 소개", "INTERNAL_DB": "내부 고객사 DB", "OTHER_DIVISION": "타 사업부 거래 고객사",
    "NEWS": "기사·보도", "CONTRACT": "기존 계약", "OTHER": "기타",
}
OFFLINE_CHANNELS = {"FAIR", "NETWORKING", "REFERRAL", "OTHER_DIVISION"}

TARGET_GROUPS = ["외국인 임직원", "유학생", "연구원", "주재원", "초청 대상자", "해외 파견 인력", "동반 가족", "귀국 예정자"]

DEMAND_KEYWORDS = ["외국인 채용", "외국인 임직원", "유학생", "연구원", "주재원", "해외 파견", "파견", "비자", "체류",
                   "정착", "초청", "한국 법인 설립", "법인 설립", "해외 진출", "숙소", "주거", "사택", "귀국",
                   "동반 가족", "국제교류", "연수", "생활정착", "문화체험", "성과교류회"]
NEGATION_WORDS = ["없음", "없다", "없으며", "않음", "않는다", "않으며", "제외", "해당 없", "계획 없", "미해당", "불필요"]

# ---------------------------------------------------------------- BTG 자격
REQ_CATEGORIES = {
    "BIZ": "사업자·업종·입찰 등록", "SIZE": "기업 규모", "RECORD": "수행 실적", "LICENSE": "면허·인증",
    "STAFF": "필수 인력", "REGION": "지역 제한", "JV": "공동수급", "SCHEDULE": "사업 일정", "DOCS": "제출 서류",
}
REQ_STATUS = {"MET": "충족", "UNMET": "미충족", "UNKNOWN": "확인 필요"}
REQ_COLOR = {"MET": "success", "UNMET": "danger", "UNKNOWN": "warning"}
NOTICE_STATUS = {"OPEN": "공고 중", "AMENDED": "정정 공고", "CANCELLED": "취소 공고"}
CAPABILITY_CATEGORIES = {"QUAL": "보유 자격", "RECORD": "수행 실적", "STAFF": "인력", "LANG": "언어 역량",
                         "LICENSE": "면허·인증", "REGION": "지역 거점"}

# ---------------------------------------------------------------- 서비스·견적
UNIT_TYPES = {"PER_PERSON": "인당", "PER_PERSON_MONTH": "인·월당", "PER_CASE": "건당",
              "PER_TIMES": "횟수당", "FIXED": "고정금액"}
REC_LEVELS = {"REQUIRED": "필수", "OPTIONAL": "선택", "CHECK": "확인 필요", "EXCLUDED": "제외"}
REC_COLOR = {"REQUIRED": "primary", "OPTIONAL": "info", "CHECK": "warning", "EXCLUDED": "secondary"}
PACKAGES = {
    "P3M": "초기정착 3개월 집중 케어",
    "P1Y": "1년 생활지원",
    "CUSTOM": "모듈별 맞춤형 패키지",
}
BTG_PACKAGES = {"BASIC": "기본형", "RECOMMENDED": "권장형", "FULL": "종합형"}

DIVISIONS = {"MOVING": "무빙사업팀", "REALESTATE": "부동산케어사업팀", "OTHER": "기타 사업부"}
CROSS_STATUS = {"PROPOSED": "연계 제안", "REQUESTED": "연계 요청", "REPLIED": "회신", "WON": "성사", "LOST": "미성사"}

COST_CATEGORIES = {"LABOR": "인건비", "OUTSOURCE": "외주비", "DIRECT": "기타 직접비", "INDIRECT": "간접비"}
SCENARIOS = {"CONSERVATIVE": "보수적", "BASE": "기본", "OPTIMISTIC": "낙관적"}

ACTIVITY_TYPES = {"CALL": "전화", "MEETING": "미팅", "EMAIL": "메일", "FEEDBACK": "고객 피드백",
                  "SUBMIT": "제안서·견적 제출", "NEGOTIATION": "협의", "INTERNAL": "내부 회의"}

FOLLOWUP_KINDS = {
    "CONVERT_1Y": "3개월 패키지 → 1년 생활지원 전환", "EXPAND": "신규 채용에 따른 인원 확대",
    "ADD_SERVICE": "추가 서비스", "OUTBOUND": "해외 파견 Outbound·무빙 연계", "RENEWAL": "재계약",
    "REBID": "유사 후속 공고(BTG)",
}
CONTRACT_STATUS = {"ACTIVE": "계약 중", "EXPIRING": "종료 예정", "ENDED": "종료", "RENEWED": "재계약 완료"}
END_REASON_STRATEGY = {
    "예산 축소": "인원·모듈을 줄인 실속형 패키지로 재접근",
    "서비스 불만족": "개선 사항을 정리한 뒤 팀장 동행 방문으로 재접근",
    "수요 종료": "신규 채용·파견 계획 확인 후 수요 발생 시 재접근",
    "경쟁사 전환": "계약 만료 시점에 비교 제안서로 재접근",
    "사업 종료(공공)": "차기 유사 공고 예상 시기에 맞춰 자격·실적 준비",
}

# ---------------------------------------------------------------- 문서
INTERNAL_DOC_TYPES = {
    "BO_ANALYSIS": "신규 영업기회 분석 보고서", "TARGET_REVIEW": "영업 대상 검토서", "PROFITABILITY": "사업성·수익성 보고서",
    "BTG_REVIEW": "BTG 입찰 참여 검토서", "MEETING": "영업 회의 자료", "APPROVAL_REQ": "영업 품의서",
    "COLLAB_REQ": "타 사업부 협업 요청서", "RENEWAL_REVIEW": "재계약 검토서",
}
EXTERNAL_DOC_TYPES = {
    "PROPOSAL": "고객 맞춤 영업 제안서", "ESTIMATE": "서비스 견적서", "PACKAGE_INTRO": "모듈·패키지 소개서",
    "BID_PROPOSAL": "입찰 제안서 초안", "RENEWAL_PROPOSAL": "재계약·추가 서비스 제안서",
    "INTEGRATED_PROPOSAL": "연계 통합 제안서",
}
DOC_TYPES = {**INTERNAL_DOC_TYPES, **EXTERNAL_DOC_TYPES}
AUDIENCE = {"INTERNAL": "내부", "EXTERNAL": "외부"}

DOC_STATUS = {
    "WRITING": "작성 중", "WRITTEN": "작성 완료", "REVIEW_REQUESTED": "내부 검토 요청", "IN_REVIEW": "검토 중",
    "REVISION_REQUESTED": "수정 요청", "REVISED": "수정 완료", "SUBMIT_NEEDED": "상신 필요",
    "PENDING_APPROVAL": "상신 완료·승인 대기", "APPROVED": "승인 완료", "READY_TO_SEND": "발송 준비 완료",
    "SENT": "발송 완료",
}
DOC_STATUS_COLOR = {
    "WRITING": "secondary", "WRITTEN": "secondary", "REVIEW_REQUESTED": "info", "IN_REVIEW": "info",
    "REVISION_REQUESTED": "danger", "REVISED": "secondary", "SUBMIT_NEEDED": "warning",
    "PENDING_APPROVAL": "warning", "APPROVED": "success", "READY_TO_SEND": "primary", "SENT": "dark",
}
DOC_EDITABLE = {"WRITING", "WRITTEN", "REVISION_REQUESTED", "REVISED"}

# 개인정보 의심 컬럼명 (CSV 업로드 차단)
PII_HEADER_KEYWORDS = ["성명", "이름", "연락처", "전화", "휴대", "이메일", "여권", "외국인등록",
                       "주민", "주소", "생년월일", "name_of", "phone", "mobile", "email",
                       "passport", "address", "birth"]
