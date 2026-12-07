"""BTG 공고 수집 어댑터.

1차: MockBidSourceAdapter — 가상 공고(나라장터 형식)를 만든다. 실제 공고·기관이 아니다.
2차: 승인된 공고 API(예: 조달청 공공데이터 API) 확보 시 RealBidSourceAdapter.fetch만 구현한다.
"""
import random
from datetime import timedelta

AGENCIES = ["가온국제교류원(가상)", "누리글로벌인재재단(가상)", "한빛산업진흥원(가상)", "다온과학기술원(가상)",
            "미르문화교류재단(가상)", "솔빛지방자치연구원(가상)", "푸른해양수산진흥원(가상)"]

TEMPLATES = [
    ("외국인 초청", "{y}년 해외 우수인재 초청 연수 운영 용역",
     ["입국 전 비자 발급 안내 및 출입국 지원", "연수생 숙소 확보 및 입주 지원", "계좌 개설·휴대폰 개통 등 생활정착 지원",
      "다국어 생활 상담 운영", "결과보고서 및 증빙 제출"]),
    ("국제교류", "{y}년 국제 청년교류 프로그램 운영 대행",
     ["참가자 출입국 지원", "숙박 운영", "문화체험 프로그램 기획·운영", "성과교류회 개최", "만족도 조사 및 결과보고"]),
    ("생활정착", "외국인 연구자 정착 지원 서비스 위탁 운영",
     ["외국인등록·체류 연장 지원", "주거 탐색 및 임대차 지원", "의료·은행 등 생활정착 지원", "24시간 긴급 상담",
      "가족 동반자 한국어 교육"]),
    ("문화체험", "외국인 유학생 한국문화 체험 및 네트워킹 행사 운영",
     ["문화체험 투어 운영", "네트워킹 행사 운영", "안전관리 계획 수립", "결과보고서 제출"]),
    ("성과교류회", "국제공동연구 성과교류회 및 초청 운영 용역",
     ["해외 연구자 초청 출입국 지원", "숙박·이동 지원", "성과교류회 행사 운영", "동시통역 운영", "결과보고"]),
]

QUALS = [("중소기업 확인서", "MET"), ("직접생산확인증명", "MET"), ("유사 사업 수행 실적 (최근 3년 2건 이상)", "UNKNOWN"),
         ("여행업 등록증", "UNKNOWN"), ("신용평가 등급 B 이상", "MET"), ("지역 제한 (본사 소재지)", "UNMET")]


class MockBidSourceAdapter:
    name = "mock"

    def __init__(self, seed=None):
        self.rng = random.Random(seed)

    def fetch(self, today, count=None, existing_titles=()):
        count = count or self.rng.randint(1, 2)
        out = []
        for _ in range(count):
            cat, title, tasks = self.rng.choice(TEMPLATES)
            agency = self.rng.choice(AGENCIES)
            hc = self.rng.choice([15, 20, 30, 40, 60, 120])
            months = self.rng.choice([6, 8, 10, 12])
            per = self.rng.choice([40, 60, 80, 120]) * 10000
            quals = [QUALS[0], QUALS[1]] + self.rng.sample(QUALS[2:], self.rng.randint(1, 2))
            seq = self.rng.randint(100000, 999999)
            out.append({
                "notice_no": f"BID-MOCK-{today:%Y%m}-{seq}", "agency": agency,
                "title": f"{agency.replace('(가상)', '')} {title.format(y=today.year)} (가상)", "category": cat,
                "budget": int(hc * months * per / 10_000_000) * 10_000_000 or 50_000_000,
                "period_months": months, "headcount": hc,
                "deadline": str(today + timedelta(days=self.rng.randint(2, 25))),
                "url": f"https://example.invalid/bid/{seq}", "source": "가상 나라장터 공고",
                "tasks": tasks, "quals": quals,
            })
        return out


class RealBidSourceAdapter:
    name = "real"

    def fetch(self, *a, **kw):
        raise NotImplementedError("승인된 공고 API 확보 후 구현합니다.")


def get_adapter(kind="mock", seed=None):
    return RealBidSourceAdapter() if kind == "real" else MockBidSourceAdapter(seed)
