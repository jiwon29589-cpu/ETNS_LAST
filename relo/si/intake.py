"""영업기회 등록 입력 처리 (PRD v2 1-1~1-4): 직접 등록 폼, 공고문 텍스트 규칙 기반 분석, CSV 일괄 업로드.

AI API가 설정되지 않았으므로 모든 추출은 키워드·정규표현식 규칙으로 한다(화면에 '규칙 기반'으로 표시).
확인되지 않은 인원·예산·자격은 비워 두고 '확인 필요'로 남긴다.
"""
import csv
import io
import re
from datetime import datetime

from ..constants import CHANNELS, REQ_CATEGORIES, TARGET_GROUPS
from ..db import q1
from . import bo as bo_svc

TYPE_ALIASES = {"BTB": "BTB", "민간": "BTB", "BTG": "BTG", "공공": "BTG", "FOLLOWUP": "FOLLOWUP", "후속": "FOLLOWUP",
                "기존": "FOLLOWUP"}
CSV_COLUMNS = {
    "유형": "bo_type", "고객사명": "client_name", "기관명": "client_name", "사업명": "title", "발굴경로": "source_channel",
    "출처URL": "source_url", "행사명": "source_event", "발굴일": "discovered_at", "산업군": "industry", "기업규모": "size",
    "국가": "country", "지원대상": "target_groups", "예상인원": "headcount", "기간(개월)": "period_months",
    "예산": "budget", "키워드": "keywords", "요구사항": "requirements_text", "마감일": "deadline", "공고번호": "notice_no",
    "담당자": "owner", "후속연락일": "follow_up_date", "발굴근거": "evidence",
}
CSV_TEMPLATE_HEADER = ["유형", "고객사명", "사업명", "발굴경로", "출처URL", "행사명", "발굴일", "산업군", "기업규모", "국가",
                       "지원대상", "예상인원", "기간(개월)", "예산", "키워드", "요구사항", "마감일", "공고번호", "담당자",
                       "후속연락일", "발굴근거"]


def to_int(v):
    if v in (None, ""):
        return None
    s = str(v).replace(",", "").replace("원", "").replace("명", "").strip()
    try:
        return int(float(s))
    except ValueError:
        raise ValueError(f"숫자가 아닙니다: {v}")


def to_date(v):
    if v in (None, ""):
        return None
    s = str(v).strip().replace(".", "-").replace("/", "-")
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"날짜 형식(YYYY-MM-DD)이 아닙니다: {v}")


def split_list(v):
    if isinstance(v, list):
        return [x for x in v if x]
    return [x.strip() for x in re.split(r"[,;/·\n]", v or "") if x.strip()]


def parse_money(num, unit):
    n = float(num.replace(",", ""))
    mult = {"원": 1, "천원": 1_000, "만원": 10_000, "백만원": 1_000_000, "억원": 100_000_000, "억": 100_000_000}.get(unit or "원", 1)
    return int(n * mult)


def parse_notice_text(text):
    """공고문·게시글 텍스트에서 공통 영업기회 필드를 규칙 기반으로 추출한다."""
    t = text or ""
    out, found = {}, {}

    def grab(key, pattern, group=1, conv=None):
        m = re.search(pattern, t)
        if m:
            v = m.group(group).strip()
            try:
                out[key] = conv(v) if conv else v
                found[key] = m.group(0).strip()[:120]
            except (ValueError, TypeError):
                pass
    grab("notice_no", r"(?:공고\s*번호|공고번호)\s*[:：]?\s*([A-Za-z0-9\-]+)")
    grab("title", r"(?:사업명|공고명|용역명|건\s*명)\s*[:：]\s*(.+)")
    grab("client_name", r"(?:발주\s*기관|수요\s*기관|기관명|공고\s*기관|회사명|기업명)\s*[:：]\s*(.+)")
    m = re.search(r"(?:예산|추정\s*가격|사업비|기초\s*금액|소요\s*예산)[^\d]{0,15}([\d,\.]+)\s*(억원|억|백만원|천원|만원|원)", t)
    if m:
        out["budget"] = parse_money(m.group(1), m.group(2))
        found["budget"] = m.group(0)[:120]
    m = re.search(r"([\d,]+)\s*(?:명|인)\s*(?:내외|이내|규모)?", t)
    if m:
        out["headcount"] = int(m.group(1).replace(",", ""))
        found["headcount"] = m.group(0)
    m = re.search(r"(\d+)\s*개월", t)
    if m:
        out["period_months"] = int(m.group(1))
        found["period_months"] = m.group(0)
    m = re.search(r"(?:마감|제출\s*마감|입찰\s*마감|접수\s*마감|마감\s*일시)[^\d]{0,15}(\d{4}[\.\-/]\s?\d{1,2}[\.\-/]\s?\d{1,2})", t)
    if m:
        try:
            out["deadline"] = to_date(re.sub(r"\s", "", m.group(1)))
            found["deadline"] = m.group(0)[:120]
        except ValueError:
            pass
    tg = [g for g in TARGET_GROUPS if g in t]
    if tg:
        out["target_groups"] = tg
    kws, negated = bo_svc.detect_keywords(t)
    out["keywords"] = kws
    # 참가 자격 줄
    quals = []
    in_q = False
    for line in t.split("\n"):
        s = line.strip(" -•·*\t")
        if re.search(r"참가\s*자격|입찰\s*참가\s*자격|자격\s*요건", s):
            in_q = True
            continue
        if in_q:
            if not s or re.match(r"^\d+\.\s|^[가-힣]+\s*[:：]$|^(과업|제출|평가|기타)", s):
                if s and re.match(r"^(과업|제출|평가|기타)", s):
                    in_q = False
                if not s:
                    continue
            if in_q and len(s) > 3:
                quals.append({"name": s[:80], "category": _req_category(s)})
    out["requirements"] = quals[:10]
    tasks = [line.strip(" -•·*\t") for line in t.split("\n")
             if re.search(r"지원|운영|안내|제공|체험|교류회|통역|숙소|비자|정착", line) and len(line.strip()) > 4][:12]
    if tasks:
        out["task_summary"] = "\n".join(tasks)
    out["evidence"] = t.strip()[:600]
    return out, found, negated


def _req_category(s):
    rules = [("BIZ", ["사업자", "업종", "입찰", "등록"]), ("SIZE", ["중소기업", "기업 규모", "소기업"]),
             ("RECORD", ["실적", "수행 경험"]), ("LICENSE", ["면허", "인증", "허가"]), ("STAFF", ["인력", "인원", "자격증"]),
             ("REGION", ["지역", "소재"]), ("JV", ["공동수급", "공동 수급", "컨소시엄"]), ("DOCS", ["서류", "제출"])]
    for k, words in rules:
        if any(w in s for w in words):
            return k
    return "BIZ"


def parse_csv(raw_bytes):
    """CSV를 읽어 행별 검증 결과를 돌려준다. [{row, data, errors, duplicate}]"""
    from ..views._util import find_pii, pii_headers
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.reader(io.StringIO(text))
    try:
        header = [h.strip() for h in next(reader)]
    except StopIteration:
        raise ValueError("빈 파일입니다.")
    bad = pii_headers(header)
    if bad:
        raise ValueError(f"개인정보로 의심되는 컬럼이 있어 업로드를 차단했습니다: {', '.join(bad)}")
    unknown = [h for h in header if h and h not in CSV_COLUMNS]
    keys = [CSV_COLUMNS.get(h) for h in header]
    if "client_name" not in keys or "title" not in keys or "bo_type" not in keys:
        raise ValueError("필수 컬럼(유형, 고객사명, 사업명)이 없습니다. 양식 파일을 내려받아 사용하세요.")
    rows, seen = [], set()
    for i, rec in enumerate(reader, start=2):
        if not any(c.strip() for c in rec):
            continue
        raw = {keys[j]: (rec[j].strip() if j < len(rec) else "") for j in range(len(keys)) if keys[j]}
        errors, data = [], {}
        t = TYPE_ALIASES.get(raw.get("bo_type", "").upper(), TYPE_ALIASES.get(raw.get("bo_type", "")))
        if not t:
            errors.append(f"유형 값이 올바르지 않습니다({raw.get('bo_type') or '빈 값'}) — BTB/BTG/후속")
        data["bo_type"] = t
        for f in ("client_name", "title"):
            if not raw.get(f):
                errors.append(f"{'고객사명' if f == 'client_name' else '사업명'}이 비어 있습니다")
            data[f] = raw.get(f)
        for f in ("headcount", "period_months", "budget"):
            try:
                data[f] = to_int(raw.get(f))
            except ValueError as e:
                errors.append(str(e))
        for f in ("discovered_at", "deadline", "follow_up_date"):
            try:
                data[f] = to_date(raw.get(f))
            except ValueError as e:
                errors.append(str(e))
        ch = raw.get("source_channel") or ""
        code = next((k for k, v in CHANNELS.items() if v == ch or k == ch.upper()), None)
        if ch and not code:
            errors.append(f"발굴경로 값을 알 수 없습니다: {ch}")
        data["source_channel"] = code or "OTHER"
        for f in ("source_url", "source_event", "industry", "size", "country", "requirements_text", "notice_no", "evidence"):
            data[f] = raw.get(f) or None
        if data.get("source_url") and not re.match(r"^https?://", data["source_url"]):
            errors.append("출처URL은 http(s):// 로 시작해야 합니다")
        data["target_groups"] = split_list(raw.get("target_groups"))
        data["keywords"] = split_list(raw.get("keywords"))
        if raw.get("owner"):
            u = q1("SELECT id FROM user WHERE username = ? AND is_active = 1", (raw["owner"],))
            if u:
                data["owner_id"] = u["id"]
            else:
                errors.append(f"담당자 아이디를 찾을 수 없습니다: {raw['owner']}")
        pii = find_pii(*[str(v) for v in raw.values()])
        if pii:
            errors.append(f"개인정보({pii})로 의심되는 값이 있습니다")
        for f, conf in (("headcount", "headcount_conf"), ("period_months", "period_conf"), ("budget", "budget_conf")):
            data[conf] = "ESTIMATED" if data.get(f) is not None else "UNVERIFIED"
        dup = []
        if not errors:
            key = (bo_svc.normalize_name(data["client_name"]), bo_svc.normalize_name(data["title"]), t)
            if key in seen:
                dup.append("파일 안에서 중복된 행")
            seen.add(key)
            dup += [f"기존 {d['bo_code']} ({d['title']}, 유사도 {d['similarity']})"
                    for d in bo_svc.find_duplicates(data["client_name"], data["title"], t, notice_no=data.get("notice_no"))]
        rows.append({"row": i, "data": data, "errors": errors, "duplicate": dup})
    return rows, unknown


def req_lines_from_form(names, cats, required, statuses, evidences):
    out = []
    for i, n in enumerate(names):
        if not (n or "").strip():
            continue
        out.append({"name": n.strip(), "category": cats[i] if i < len(cats) and cats[i] in REQ_CATEGORIES else "BIZ",
                    "required": 1 if str(i) in required else 0,
                    "status": statuses[i] if i < len(statuses) and statuses[i] in ("MET", "UNMET", "UNKNOWN") else "UNKNOWN",
                    "evidence": evidences[i] if i < len(evidences) else None})
    return out
