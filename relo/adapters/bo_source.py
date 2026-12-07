"""BO 신호 수집 어댑터.

1차: MockBOSourceAdapter — 채용 공고·뉴스·공시 형식의 가상 원문을 생성한다.
2차: 승인된 API가 확보되면 RealBOSourceAdapter.fetch()만 구현해 교체한다 (config BO_SOURCE_ADAPTER).
모든 기업명에는 '(가상)'을 붙여 실존 기업과 구분한다.
"""
import random
from datetime import timedelta

KR_PREFIX = ["한빛", "누리", "세움", "다온", "미래로", "하람", "가온", "새솔", "온누리", "청운", "대양", "태평양",
             "동방", "금강", "백두", "한결", "푸른별", "이음", "라온", "에이스"]
KR_SUFFIX = [("테크놀로지", "IT/SW", "중견기업"), ("반도체", "반도체·전자", "대기업"),
             ("모빌리티", "자동차·모빌리티", "대기업"), ("바이오텍", "제약·바이오", "중견기업"),
             ("파이낸셜", "금융", "대기업"), ("컨설팅", "컨설팅·전문서비스", "중소기업"),
             ("에너지", "에너지·화학", "대기업"), ("머티리얼즈", "제조", "중견기업"),
             ("로보틱스", "IT/SW", "스타트업"), ("일렉트로닉스", "반도체·전자", "중견기업"),
             ("제약", "제약·바이오", "중견기업"), ("리테일", "유통·소비재", "대기업"),
             ("화학", "에너지·화학", "대기업"), ("중공업", "제조", "대기업"), ("소프트", "IT/SW", "스타트업")]
FX_PREFIX = ["Nordwind", "Helix", "Arcadia", "Bluepeak", "Solenne", "Veridian", "Kestrel", "Lumina", "Orbis",
             "Tessera", "Zenith", "Altamira", "Corvane", "Eldwin", "Fjordline"]
FX_SUFFIX = [("Korea", "컨설팅·전문서비스"), ("Semiconductor Korea", "반도체·전자"), ("Pharma Korea", "제약·바이오"),
             ("Capital Korea", "금융"), ("Systems Korea", "IT/SW"), ("Mobility Korea", "자동차·모빌리티"),
             ("Energy Korea", "에너지·화학")]
COUNTRIES = ["독일", "미국", "네덜란드", "프랑스", "스웨덴", "싱가포르", "일본", "영국"]
DEST = ["베트남", "미국", "폴란드", "헝가리", "인도", "멕시코", "인도네시아", "독일"]
ROLES = ["AI 엔지니어", "반도체 공정 엔지니어", "연구원", "배터리 셀 엔지니어", "글로벌 마케터", "데이터 사이언티스트",
         "임상 연구원", "소프트웨어 개발자"]


def company_pool(rng=None):
    rng = rng or random.Random(7)
    pool = []
    for p in KR_PREFIX:
        for s, ind, size in rng.sample(KR_SUFFIX, 4):
            pool.append({"company": f"{p}{s}(가상)", "industry": ind, "size": size, "foreign": False})
    for p in FX_PREFIX:
        for s, ind in rng.sample(FX_SUFFIX, 3):
            pool.append({"company": f"{p} {s}(가상)", "industry": ind, "size": "외국계 지사", "foreign": True,
                         "country": rng.choice(COUNTRIES)})
    return pool


def biz_no(name):
    h = sum(ord(c) * (i + 7) for i, c in enumerate(name))  # 이름 기반 고정 가상 번호
    return f"{100 + h % 800:03d}-{10 + h % 89:02d}-{10000 + h % 89999:05d}"


def variant_name(name, rng):
    """중복 식별 테스트용 표기 변형: 법인격 표기 추가(정규화 일치) 또는 한 글자 누락(유사명)."""
    base = name.replace("(가상)", "")
    if rng.random() < 0.5:
        return ("(주)" + base if rng.random() < 0.5 else base + " Co., Ltd.") + "(가상)"
    if len(base) >= 6:
        i = rng.randint(2, len(base) - 2)
        return base[:i] + base[i + 1:] + "(가상)"
    return name


def make_raw(c, rng, when):
    n = rng.choice([3, 5, 8, 10, 12, 15, 20, 25, 30, 40, 60, 80])
    future = when + timedelta(days=rng.randint(20, 240))
    ym = f"{future.year}년 {future.month}월"
    info = ("외국계 " if c["foreign"] else "") + f"{c['size']} · {c['industry']}"
    if c["foreign"]:
        kind = rng.choice(["FOREIGN_ENTRY", "FOREIGN_HIRING", "FOREIGN_ENTRY"])
    else:
        kind = rng.choice(["FOREIGN_HIRING", "OVERSEAS_EXPANSION", "EXPAT_DISPATCH", "FOREIGN_HIRING"])
    co = c["company"]
    if kind == "FOREIGN_HIRING":
        role = rng.choice(ROLES)
        title = f"[채용공고] {co} 외국인 {role} {n}명 채용"
        body = (f"{co}이(가) {c['industry']} 분야 외국인 {role} {n}명을 채용합니다. 입사 예정 {ym}. "
                f"비자 스폰서십 및 국내 정착 지원 제공 예정.")
        src = "글로벌 잡보드(가상)"
    elif kind == "FOREIGN_ENTRY":
        title = f"[뉴스] {co}, 한국 법인 설립하고 국내 진출 본격화"
        body = (f"{c.get('country', '해외')} 본사의 {co}이(가) 한국 법인을 설립한다. 본사 임직원 {n}명이 "
                f"{ym}부터 순차적으로 한국에 부임할 예정이다.")
        src = "경제신문(가상)"
    elif kind == "OVERSEAS_EXPANSION":
        dest = rng.choice(DEST)
        title = f"[뉴스] {co}, {dest} 해외 법인 설립·현지 공장 착공"
        body = f"{co}이(가) {dest}에 해외 법인을 설립한다. 국내 인력 {n}명을 현지에 파견하며 {ym} 가동 목표."
        src = "산업일보(가상)"
    else:
        dest = rng.choice(DEST)
        title = f"[공시] {co} 주재원 {n}명 {dest} 파견 계획"
        body = f"{co}이(가) {dest} 법인에 주재원 {n}명을 {ym} 파견할 예정이다. 가족 동반 파견 포함."
        src = "기업 공시(가상)"
    return {"company": co, "company_info": info, "title": title, "body": body, "source": src,
            "url": f"https://example.invalid/{src[:2]}/{abs(hash(title)) % 10 ** 8}",
            "published_at": str(when), "origin_country": c.get("country"),
            "biz_reg_no": biz_no(c["company"].replace("(가상)", "")) if rng.random() < 0.6 else None}


class MockBOSourceAdapter:
    name = "mock"

    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.pool = company_pool()

    def fetch(self, today, count=None, existing_names=None):
        """수집 원문 목록을 반환한다 (실제 API 응답과 같은 dict 리스트 형식)."""
        count = count or self.rng.randint(6, 12)
        out = []
        existing_names = existing_names or []
        for _ in range(count):
            r = self.rng.random()
            if existing_names and r < 0.25:
                name = self.rng.choice(existing_names)
                base = next((c for c in self.pool if c["company"] == name), None) or \
                    {"company": name, "industry": "기타", "size": "중소기업", "foreign": "Korea" in name}
                c = dict(base)
                if self.rng.random() < 0.4:
                    c["company"] = variant_name(name, self.rng)
            else:
                c = dict(self.rng.choice(self.pool))
            when = today - timedelta(days=self.rng.randint(0, 3))
            out.append(make_raw(c, self.rng, when))
        return out


class RealBOSourceAdapter:
    name = "real"

    def fetch(self, today, count=None, existing_names=None):
        raise NotImplementedError("승인된 외부 데이터 API 확보 후 구현합니다.")


def get_adapter(kind="mock", seed=None):
    return RealBOSourceAdapter() if kind == "real" else MockBOSourceAdapter(seed)
