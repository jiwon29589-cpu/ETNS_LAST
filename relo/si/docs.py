"""영업 문서 (PRD v2 6·7장): 내부 보고서·품의 / 외부 제안서·견적서, 버전, 모의 결재, 발송 준비 검증.

외부 문서는 서버 측 허용 필드 목록(EXTERNAL_FIELDS)에 있는 값만으로 만든다. 내부 등급·순위·성사 확률·원가·
인건비·이익률·내부 평가·결재 이력은 외부 문서 컨텍스트에 들어가지 않는다.
실제 전자결재 연동 전이므로 모든 결재는 '모의 결재'로 표시한다.
"""
from ..constants import (AUDIENCE, BO_TYPES, CHANNELS, COST_CATEGORIES, CROSS_STATUS, DIVISIONS, DOC_STATUS,
                         DOC_TYPES, EXTERNAL_DOC_TYPES, FOLLOWUP_KINDS, INTERNAL_DOC_TYPES, RANK_STATUS,
                         REC_LEVELS, REQ_STATUS, SCENARIOS, UNIT_TYPES)
from ..db import audit, cfg, cfgf, insert, jdump, jload, now_str, q, q1, qv, today, update
from . import bo as bo_svc
from . import biz, curation, estimate
from .common import next_code, notify, notify_role

ESTIMATE_DOCS = {"PROPOSAL", "ESTIMATE", "RENEWAL_PROPOSAL", "INTEGRATED_PROPOSAL"}
# 외부 문서에 넣을 수 있는 필드 (서버 측 허용 목록)
EXTERNAL_FIELDS = {"doc_no", "today", "client_name", "title", "purpose", "target_groups", "headcount", "period_months",
                   "entry_period", "requirements", "modules", "packages", "estimate", "cross_services",
                   "company_intro", "schedule", "task_matrix", "notice_no", "bo_type"}
# 외부 문서 본문에 있으면 발송을 막는 내부 기밀 표현
CONFIDENTIAL_TERMS = ["등급", "순위", "성사 확률", "원가", "인건비", "이익률", "영업이익", "내부 평가", "결재", "적합도 점수",
                      "가중 예상", "투입 시간", "품의", "신뢰도"]


def won(v):
    return "확인 필요" if v is None else f"{int(v):,}원"


def _n(v, unit=""):
    return "확인 필요" if v in (None, "") else f"{v:,}{unit}" if isinstance(v, int) else f"{v}{unit}"


# ---------------------------------------------------------------- 컨텍스트
def internal_context(bo_id):
    b = bo_svc.get(bo_id)
    recs = curation.items(bo_id)
    est = estimate.latest(bo_id)
    a = biz.analyze(b)
    reqs = q("SELECT * FROM bo_requirement WHERE bo_id = ? ORDER BY id", (bo_id,))
    cross = q("SELECT * FROM cross_sell WHERE bo_id = ? ORDER BY id", (bo_id,))
    acts = q("SELECT * FROM sales_activity WHERE bo_id = ? ORDER BY occurred_at DESC LIMIT 5", (bo_id,))
    ct = q1("SELECT * FROM contract WHERE id = ?", (b["contract_id"],)) if b.get("contract_id") else None
    return {"b": b, "recs": recs, "est": est, "biz": a, "reqs": reqs, "cross": cross, "acts": acts, "ct": ct,
            "scen": biz.scenarios(b), "tasks": curation.task_matrix(b) if b["bo_type"] == "BTG" else [],
            "packages": curation.packages(b, recs)}


def external_context(bo_id, doc_no=None):
    """외부 문서용 컨텍스트. 허용 필드만 남긴다."""
    ic = internal_context(bo_id)
    b, est = ic["b"], ic["est"]
    ctx = {
        "doc_no": doc_no, "today": str(today()), "client_name": b["client_name"], "title": b["title"],
        "purpose": b.get("purpose"), "target_groups": b.get("target_groups") or [], "headcount": b.get("headcount"),
        "period_months": b.get("period_months"), "entry_period": b.get("entry_period"),
        "requirements": b.get("requirements_text") or b.get("task_summary"), "bo_type": b["bo_type"],
        "notice_no": b.get("notice_no"),
        "modules": [{"name": r["module_name"], "scope": r["scope"], "level": REC_LEVELS[r["level"]],
                     "headcount": r["headcount"], "months": r["months"]}
                    for r in ic["recs"] if r["level"] in ("REQUIRED", "OPTIONAL")],
        "packages": [(name, mods, desc) for _k, name, mods, desc in ic["packages"]],
        "estimate": None if not est else {
            "no": f"{doc_no or 'EST'}-v{est['version']}", "lines": [
                {k: ln.get(k) for k in ("module_name", "unit_label", "unit_price", "headcount", "months", "qty",
                                        "amount", "missing")} for ln in est["lines"]],
            "subtotal": est["subtotal"], "discount_amount": est["discount_amount"],
            "supply_amount": est["supply_amount"], "vat": est["vat"], "total": est["total"],
            "vat_applied": est["vat_applied"], "valid_until": est["valid_until"], "terms": est["terms"],
            "unconfirmed": est["unconfirmed_count"]},
        "cross_services": [DIVISIONS.get(c["division"], c["division"]) for c in ic["cross"] if c["status"] != "LOST"],
        "company_intro": cfg("company_intro", "[승인된 회사 소개 문구를 환경설정 > 문서 양식에서 등록하세요]"),
        "schedule": "계약 체결 → 킥오프(1주) → 대상자 입국·정착 지원 → 정기 진행 공유 → 종료 보고",
        "task_matrix": [{"req": t["req"], "status": t["status"], "output": t["output"]}
                        for t in ic["tasks"] if t["status"] in ("수행 가능", "연계 필요")],
    }
    assert set(ctx) <= EXTERNAL_FIELDS
    return {k: v for k, v in ctx.items() if k in EXTERNAL_FIELDS}


# ---------------------------------------------------------------- 템플릿
def _sec(title, body):
    return {"title": title, "body": body or "-"}


def _estimate_table(e):
    if not e:
        return "견적이 아직 없습니다. 영업기회 워크스페이스의 '사업성·매출' 탭에서 견적을 먼저 산출하세요."
    rows = ["서비스 | 과금 단위 | 단가 | 인원 | 기간(개월) | 횟수·건수 | 금액"]
    for ln in e["lines"]:
        rows.append(" | ".join([ln["module_name"], ln.get("unit_label") or "", won(ln["unit_price"]),
                                _n(ln.get("headcount")) if ln.get("headcount") is not None else "-",
                                _n(ln.get("months")) if ln.get("months") is not None else "-",
                                _n(ln.get("qty")) if ln.get("qty") is not None else "-",
                                won(ln["amount"]) if ln["amount"] is not None else (ln.get("missing") or "확인 필요")]))
    tail = [f"공급가액(할인 전): {won(e['subtotal'])}", f"할인: -{won(e['discount_amount'])}",
            f"공급가액: {won(e['supply_amount'])}",
            f"부가세: {won(e['vat']) if e['vat_applied'] else '별도'}", f"합계: {won(e['total'])}",
            f"견적 유효기간: {e['valid_until']}까지"]
    if e.get("unconfirmed") or e.get("unconfirmed_count"):
        tail.append(f"※ 단가·수량 확인 필요 항목 {e.get('unconfirmed') or e.get('unconfirmed_count')}건은 합계에서 제외되어 있습니다.")
    return "\n".join(rows) + "\n" + "\n".join(tail)


def external_sections(doc_type, x):
    tg = ", ".join(x["target_groups"]) or "확인 필요"
    period = f"{x['period_months']}개월" if x.get("period_months") else "확인 필요"
    mods = "\n".join(f"- {m['name']} ({m['level']}): {m['scope'] or ''}" for m in x["modules"]) or "- 상담 후 확정"
    cross = ", ".join(x["cross_services"]) or "해당 없음"
    if doc_type == "ESTIMATE":
        e = x["estimate"]
        return [_sec("견적 정보", f"견적 번호: {e['no'] if e else '-'}\n작성일: {x['today']}\n고객사: {x['client_name']}\n건명: {x['title']}"),
                _sec("견적 내역", _estimate_table(e)),
                _sec("계약·지급 조건", e["terms"] if e else "-"),
                _sec("범위 및 제외 사항", "견적 범위: 위 표에 기재된 서비스\n제외: 표에 없는 서비스, 실비(항공·숙박 등) 및 별도 합의 항목")]
    if doc_type == "PACKAGE_INTRO":
        rows = ["패키지 | 구성 모듈 | 설명"] + [f"{n} | {', '.join(m)} | {d}" for n, m, d in x["packages"]]
        return [_sec("회사 소개", x["company_intro"]), _sec("서비스 모듈", mods), _sec("패키지 비교", "\n".join(rows)),
                _sec("문의", "자세한 구성과 견적은 담당자와 협의해 주십시오.")]
    if doc_type == "BID_PROPOSAL":
        rows = ["요구 과업 | 수행 방식 | 산출물"] + [f"{t['req']} | {t['status']} | {t['output']}" for t in x["task_matrix"]]
        return [_sec("사업 개요", f"공고 번호: {x.get('notice_no') or '-'}\n사업명: {x['title']}\n지원 대상: {tg}\n대상 인원: {_n(x['headcount'], '명')}\n사업 기간: {period}"),
                _sec("과업 이해", x.get("requirements") or "-"),
                _sec("과업 대응표", "\n".join(rows) if len(rows) > 1 else "과업 대응 정보가 없습니다."),
                _sec("수행 방안", mods), _sec("수행 조직 및 회사 소개", x["company_intro"]),
                _sec("추진 일정", x["schedule"]), _sec("정량·정성 제안서 준비 항목", "회사 일반현황, 유사 수행 실적, 투입 인력, 수행 방법론 (실적·자격은 증빙 확인 후 기재)")]
    intro = {"PROPOSAL": "외국인 인재의 입국부터 정착까지 원스톱 지원을 제안드립니다.",
             "RENEWAL_PROPOSAL": "현재 계약의 성과를 바탕으로 재계약 및 추가 서비스를 제안드립니다.",
             "INTEGRATED_PROPOSAL": "릴로케이션 서비스와 그룹 내 연계 서비스를 한 번에 제안드립니다."}.get(doc_type, "")
    secs = [_sec("제안 제목", f"{x['client_name']} — {x['title']}"),
            _sec("제안 배경 및 목적", f"{intro}\n{x.get('purpose') or ''}"),
            _sec("회사 소개", x["company_intro"]),
            _sec("고객 요구사항", x.get("requirements") or "상담을 통해 확인한 요구사항을 기재합니다."),
            _sec("서비스 구성 및 가치", mods),
            _sec("제공 범위 · 지원 인원 · 기간", f"지원 대상: {tg}\n지원 인원: {_n(x['headcount'], '명')}\n기간: {period}"
                 + (f"\n입출국 시기: {x['entry_period']}" if x.get("entry_period") else "")),
            _sec("수행 절차", "요청 접수 → 담당 코디네이터 배정 → 서비스 수행 → 진행 공유 → 완료 확인"),
            _sec("연계 서비스", cross),
            _sec("견적", _estimate_table(x["estimate"])),
            _sec("기대 효과", "입국·정착 기간 단축, 인사팀 행정 부담 감소, 임직원 조기 적응"),
            _sec("추진 일정", x["schedule"]),
            _sec("협의 사항", "세부 범위·일정·지급 조건은 협의 후 확정합니다.")]
    return secs


def internal_sections(doc_type, ic, compare=None):
    b, a, e = ic["b"], ic["biz"], ic["est"]
    sd = b["sd"] or {}
    purpose = {"BO_ANALYSIS": "신규 영업기회의 수요·적합도·사업성을 분석하고 영업 착수 여부를 결정한다.",
               "TARGET_REVIEW": "영업 대상 선정 여부를 검토한다.",
               "PROFITABILITY": "예상 매출·원가·영업이익률을 검토해 수주 시 수익성을 판단한다.",
               "BTG_REVIEW": "공고의 참가 자격·과업 적합도·사업성을 검토해 입찰 참여 여부를 결정한다.",
               "MEETING": "영업 회의에서 우선순위와 다음 행동을 결정한다.",
               "APPROVAL_REQ": "영업 진행(제안·견적 제출)에 대한 승인을 요청한다.",
               "COLLAB_REQ": "타 사업부와의 연계 영업 협업을 요청한다.",
               "RENEWAL_REVIEW": "기존 고객사의 재계약·추가 서비스 제안 여부를 검토한다."}[doc_type]
    if doc_type == "MEETING" and compare:
        rows = ["BO | 유형 | 등급·점수 | 예상 매출 | 영업이익률 | 리스크 | 준비 기간 | 연계"]
        for c in compare:
            cb, ca = c["b"], c["biz"]
            risk = "; ".join((cb["sd"] or {}).get("hold", []) + (cb["sd"] or {}).get("exclude", [])) or "-"
            rows.append(" | ".join([f"{cb['bo_code']} {cb['client_name']}", BO_TYPES[cb['bo_type']],
                                    f"{cb['grade']} / {cb['score']}", won(biz.revenue_of(cb)),
                                    f"{ca['margin']}%" if ca["margin"] is not None else "산정 불가", risk,
                                    f"D-{cb['d_day']}" if cb["d_day"] is not None else "-",
                                    ", ".join(DIVISIONS[x["division"]] for x in c["cross"]) or "-"]))
        best = max(compare, key=lambda c: c["b"]["score"] or 0)["b"]
        return [_sec("보고 목적", purpose), _sec("작성자·일자", f"{{author}} · {today()}"),
                _sec("복수 영업기회 비교", "\n".join(rows)),
                _sec("종합 의견", f"점수 기준 최우선 영업기회는 {best['bo_code']} ({best['client_name']})입니다. 자격·사업성 확인 필요 항목을 해소한 뒤 착수하는 것을 권고합니다."),
                _sec("의사결정 요청 사항", "1) 우선 착수 영업기회 확정 2) 담당자·일정 확정 3) 보류 영업기회 재검토 시점 결정")]
    score_rows = ["평가 항목 | 점수 | 배점 | 근거"] + [
        f"{i['label']} | {i['points']} | {i['max']} | {i['note']}" for i in sd.get("items", [])]
    rec_rows = ["서비스 | 구분 | 근거"] + [f"{r['module_name']} | {REC_LEVELS[r['level']]} | {r['rationale'] or ''}"
                                        for r in ic["recs"] if r["level"] != "EXCLUDED"]
    req_rows = ["조건 | 필수 | 상태 | 근거"] + [f"{r['name']} | {'필수' if r['required'] else '선택'} | {REQ_STATUS[r['status']]} | {r['evidence'] or ''}"
                                          for r in ic["reqs"]]
    cost_rows = ["원가 항목 | 구분 | 금액 | 투입 시간"] + [
        f"{r['name']} | {COST_CATEGORIES.get(r['category'], r['category'])} | {won(r['amount'])} | {r['hours'] or '-'}"
        for r in a["rows"]]
    scen_rows = ["시나리오 | 인원 | 기간 | 매출 | 비용 | 이익 | 이익률"] + [
        f"{SCENARIOS[s['scenario']]} | {_n(s['headcount'])} | {_n(s['months'])} | {won(s['revenue'])} | {won(s['cost'])} | "
        f"{won(s['profit'])} | {str(s['margin']) + '%' if s['margin'] is not None else '산정 불가'}" for s in ic["scen"]]
    cross_rows = ["사업부 | 근거 | 예상 매출(별도 집계) | 상태"] + [
        f"{DIVISIONS[c['division']]} | {c['rationale'] or ''} | {won(c['expected_revenue'])} | {CROSS_STATUS[c['status']]}" for c in ic["cross"]]
    money = (f"예상 매출(부가세 제외): {won(a['revenue'])}\n예상 원가: {won(a['cost'])}\n"
             f"예상 영업이익: {won(a['profit'])}\n영업이익률: {str(a['margin']) + '%' if a['margin'] is not None else '산정 불가'}"
             + (f" ({a['note']})" if a["note"] else "")
             + f"\n투입 시간: {a['hours'] or '확인 필요'}시간"
             + f"\n성사 확률(담당자 입력): {str(b['win_prob']) + '%' if b.get('win_prob') is not None else '미입력'}"
             + f"\n가중 예상 매출: {won(a['weighted']) if a['weighted'] is not None else '성사 확률 미입력'}"
             + f"\n타 사업부 연계 예상 매출(별도): {won(a['cross_revenue'])}")
    if b["bo_type"] == "BTG":
        money += f"\n공고 예산(참고, 릴로 매출 아님): {won(b.get('budget'))}"
    risks = sd.get("hold", []) + sd.get("exclude", [])
    secs = [_sec("보고 목적", purpose),
            _sec("작성자·일자", f"{{author}} · {today()}"),
            _sec("고객사/기관 개요", f"{b['client_name']} · {b.get('industry') or '-'} · {b.get('size') or '-'} · {b.get('country') or '-'}\nBO: {b['bo_code']} {b['title']} ({BO_TYPES[b['bo_type']]})"),
            _sec("발굴 배경·출처", f"발굴 경로: {b['channel_label']}" + (f"\n행사명: {b['source_event']}" if b.get("source_event") else "")
                 + (f"\n원문: {b['source_url']}" if b.get("source_url") else "") + f"\n발굴일: {b.get('discovered_at') or '-'} · 확인일: {b.get('verified_at') or '미확인'}"
                 + (f"\n근거: {b['evidence']}" if b.get("evidence") else "")),
            _sec("요구사항", b.get("requirements_text") or b.get("task_summary") or "-"),
            _sec("지원 대상·인원·기간", f"지원 대상: {', '.join(b['target_groups']) or '확인 필요'}\n인원: {_n(b.get('headcount'), '명')}\n기간: {_n(b.get('period_months'), '개월')}"),
            _sec("영업 등급·근거", f"등급 {b['grade']} · {b['score']}점 · {RANK_STATUS.get(b['rank_status'], '-')} · 신뢰도 {b['confidence']}%\n" + "\n".join(score_rows))]
    if b["bo_type"] == "BTG" or doc_type == "BTG_REVIEW":
        secs.append(_sec("자격 검토 결과", "\n".join(req_rows) if len(req_rows) > 1 else "자격 조건 미입력"))
        if ic["tasks"]:
            secs.append(_sec("과업 대응", "\n".join(["요구 과업 | 판단 | 근거 | 산출물"] + [f"{t['req']} | {t['status']} | {t['why']} | {t['output']}" for t in ic["tasks"]])))
    secs.append(_sec("추천 서비스", "\n".join(rec_rows)))
    secs.append(_sec("예상 매출·원가·투입 인력·영업이익률", money + ("\n" + "\n".join(cost_rows) if a["rows"] else "")))
    if doc_type in ("PROFITABILITY", "APPROVAL_REQ", "BTG_REVIEW"):
        secs.append(_sec("시나리오 비교", "\n".join(scen_rows)))
    if e:
        secs.append(_sec("견적 요약", f"견적 v{e['version']} · 공급가액 {won(e['supply_amount'])} · 합계 {won(e['total'])} · 유효기간 {e['valid_until']}"
                         + (f" · 확인 필요 {e['unconfirmed_count']}건" if e["unconfirmed_count"] else "")))
    secs.append(_sec("타 사업부 연계", "\n".join(cross_rows) if len(cross_rows) > 1 else "연계 수요 없음"))
    if b["bo_type"] == "FOLLOWUP" and ic["ct"]:
        ct = ic["ct"]
        secs.append(_sec("기존 계약 현황", f"계약 {ct['contract_code']} · {ct['start_date']} ~ {ct['end_date']} · {won(ct['amount'])} · {ct['headcount']}명"
                         f"\n후속 유형: {FOLLOWUP_KINDS.get(b.get('followup_kind'), '-')}\n서비스 이용 집계 {ct['usage_count']}건 · 범위 외 요청 {ct['out_of_scope_count']}건"))
    secs += [_sec("리스크 및 대응", "\n".join(f"- {r}" for r in risks) or "- 특이 리스크 없음"),
             _sec("확인 필요 사항", "\n".join(f"- {c}" for c in sd.get("checks", [])) or "- 없음"),
             _sec("추진 일정", f"다음 업무: {b.get('next_action') or '-'} (기한 {b.get('due_date') or '-'})"),
             _sec("종합 의견", "{opinion}"),
             _sec("의사결정 및 승인 요청 사항", {"APPROVAL_REQ": "제안서·견적서 고객사 제출 승인 요청",
                                           "BTG_REVIEW": "입찰 참여(GO) 여부 결정 요청",
                                           "COLLAB_REQ": "연계 사업부 담당자 지정 및 공동 제안 여부 회신 요청",
                                           "RENEWAL_REVIEW": "재계약·추가 제안 진행 승인 요청"}.get(doc_type, "영업 착수 및 담당자 배정 승인 요청"))]
    if doc_type == "COLLAB_REQ":
        secs = [s for s in secs if s["title"] in ("보고 목적", "작성자·일자", "고객사/기관 개요", "지원 대상·인원·기간",
                                                    "추천 서비스", "타 사업부 연계", "확인 필요 사항", "의사결정 및 승인 요청 사항")]
        secs.insert(6, _sec("협업 필요 사항", "\n".join(f"- {DIVISIONS[c['division']]}: {c['collab_needs'] or c['rationale']}" for c in ic["cross"]) or "-"))
    return secs


def _opinion(ic):
    b = ic["b"]
    sd = b["sd"] or {}
    if b["rank_status"] == "EXCLUDED":
        return "필수 자격 미충족으로 활성 순위에서 제외됨. 참여를 권고하지 않음."
    if b["rank_status"] == "HOLD":
        return "확인 필요 사항 해소 전까지 보류. 확인 후 재평가 권고."
    return f"{b['grade']}등급 영업기회로 {'우선 착수' if b['grade'] in ('S', 'A') else '일정 여유 시 착수'}를 권고함. 확인 필요 사항: {', '.join(sd.get('checks', [])) or '없음'}"


def generate(doc_type, bo_id, user_name="", doc_no=None, compare_ids=None):
    if doc_type in EXTERNAL_DOC_TYPES:
        x = external_context(bo_id, doc_no)
        return f"{EXTERNAL_DOC_TYPES[doc_type]} — {x['client_name']}", external_sections(doc_type, x)
    ic = internal_context(bo_id)
    compare = [internal_context(i) for i in (compare_ids or [])] or None
    secs = internal_sections(doc_type, ic, compare)
    for s in secs:
        s["body"] = s["body"].replace("{author}", user_name).replace("{opinion}", _opinion(ic))
    return f"{INTERNAL_DOC_TYPES[doc_type]} — {ic['b']['client_name']}", secs


# ---------------------------------------------------------------- 문서 CRUD·버전
def get(doc_id):
    d = q1("SELECT d.*, b.bo_code, b.title AS bo_title, b.bo_type, b.owner_id AS bo_owner_id, b.client_id, "
           "c.name AS client_name, ua.name AS author_name, ur.name AS reviewer_name, up.name AS approver_name "
           "FROM sales_doc d JOIN bo b ON b.id = d.bo_id LEFT JOIN client c ON c.id = b.client_id "
           "LEFT JOIN user ua ON ua.id = d.author_id LEFT JOIN user ur ON ur.id = d.reviewer_id "
           "LEFT JOIN user up ON up.id = d.approver_id WHERE d.id = ? AND d.is_deleted = 0", (doc_id,))
    if d:
        v = q1("SELECT * FROM sales_doc_version WHERE doc_id = ? AND version = ?", (doc_id, d["version"]))
        d["sections"] = jload(v["content_json"], []) if v else []
        d["version_row"] = v
        d["type_label"] = DOC_TYPES.get(d["doc_type"], d["doc_type"])
        d["status_label"] = DOC_STATUS.get(d["status"], d["status"])
        d["audience_label"] = AUDIENCE[d["audience"]]
    return d


def create(bo_id, doc_type, user_id, user_name="", compare_ids=None):
    audience = "EXTERNAL" if doc_type in EXTERNAL_DOC_TYPES else "INTERNAL"
    doc_no = next_code("DOC", "sales_doc", "doc_no")
    title, secs = generate(doc_type, bo_id, user_name, doc_no, compare_ids)
    est = estimate.latest(bo_id) if doc_type in ESTIMATE_DOCS else None
    did = insert("sales_doc", {
        "doc_no": doc_no, "bo_id": bo_id, "audience": audience, "doc_type": doc_type, "title": title,
        "status": "WRITING", "version": 1, "approval_required": 1 if cfgf(f"approval_required_{audience}", 1) else 0,
        "author_id": user_id, "estimate_id": est["id"] if est else None,
        "compare_bo_ids": jdump(compare_ids) if compare_ids else None, "created_at": now_str(), "updated_at": now_str()})
    _new_version(did, 1, title, secs, est["id"] if est else None, bo_id, user_id)
    _event(did, 1, None, "WRITING", "CREATE", "자동 입력으로 초안 생성", user_id)
    audit("CREATE", "sales_doc", did, {"type": doc_type, "bo": bo_id})
    return did


def _new_version(doc_id, version, title, sections, estimate_id, bo_id, user_id):
    stamp = q1("SELECT analysis_updated_at FROM bo WHERE id = ?", (bo_id,))
    insert("sales_doc_version", {"doc_id": doc_id, "version": version, "title": title, "content_json": jdump(sections),
                                 "estimate_id": estimate_id, "analysis_stamp": stamp["analysis_updated_at"] if stamp else None,
                                 "is_approved": 0, "created_by": user_id, "created_at": now_str()})


def _event(doc_id, version, frm, to, action, comment, user_id):
    insert("approval_event", {"doc_id": doc_id, "version": version, "from_status": frm, "to_status": to,
                              "action": action, "comment": comment, "user_id": user_id, "at": now_str()})


def confidential_hits(sections):
    text = "\n".join(f"{s.get('title', '')}\n{s.get('body', '')}" for s in sections)
    return [t for t in CONFIDENTIAL_TERMS if t in text]


def save_content(d, title, sections, user_id):
    """편집 저장. 승인된 버전 이후 수정이면 새 버전을 만들고 재검토·재승인을 요청하는 상태로 돌린다."""
    if d["status"] in DOC_EDITABLE_STATES:
        update("sales_doc_version", d["version_row"]["id"], {"title": title, "content_json": jdump(sections)})
        update("sales_doc", d["id"], {"title": title, "updated_at": now_str()})
        audit("UPDATE", "sales_doc", d["id"], {"version": d["version"]})
        return d["version"], False
    if d["status"] in ("APPROVED", "READY_TO_SEND"):
        nv = d["version"] + 1
        _new_version(d["id"], nv, title, sections, d["estimate_id"], d["bo_id"], user_id)
        update("sales_doc", d["id"], {"version": nv, "title": title, "status": "WRITING", "updated_at": now_str()})
        _event(d["id"], nv, d["status"], "WRITING", "NEW_VERSION", f"승인본 v{d['approved_version']} 이후 수정 → 새 버전 v{nv} (재승인 필요)", user_id)
        audit("NEW_VERSION", "sales_doc", d["id"], {"version": nv})
        return nv, True
    raise ValueError(f"'{DOC_STATUS[d['status']]}' 상태에서는 수정할 수 없습니다.")


DOC_EDITABLE_STATES = {"WRITING", "WRITTEN", "REVISION_REQUESTED", "REVISED"}


def refresh(d, user_id, user_name=""):
    """최신 영업기회 분석으로 다시 채운다 (수정 필요 해소). 승인본은 보존하고 새 버전을 만든다."""
    compare = jload(d["compare_bo_ids"], None)
    title, secs = generate(d["doc_type"], d["bo_id"], user_name, d["doc_no"], compare)
    est = estimate.latest(d["bo_id"]) if d["doc_type"] in ESTIMATE_DOCS else None
    if d["status"] in DOC_EDITABLE_STATES:
        update("sales_doc_version", d["version_row"]["id"], {"title": title, "content_json": jdump(secs),
                                                             "estimate_id": est["id"] if est else None})
        nv = d["version"]
        status = d["status"]
    else:
        nv = d["version"] + 1
        _new_version(d["id"], nv, title, secs, est["id"] if est else None, d["bo_id"], user_id)
        status = "WRITING"
    update("sales_doc", d["id"], {"version": nv, "title": title, "status": status, "needs_update": 0,
                                  "update_reason": None, "estimate_id": est["id"] if est else d["estimate_id"],
                                  "updated_at": now_str()})
    _event(d["id"], nv, d["status"], status, "REFRESH", "최신 영업기회 분석 반영", user_id)
    return nv


# ---------------------------------------------------------------- 모의 결재 상태 전이
# action: (허용 현재 상태, 다음 상태, 수행 역할 그룹, 라벨)
TRANSITIONS = {
    "complete": ({"WRITING", "REVISED"}, "WRITTEN", "author", "작성 완료"),
    "request_review": ({"WRITTEN", "REVISED"}, "REVIEW_REQUESTED", "author", "내부 검토 요청"),
    "start_review": ({"REVIEW_REQUESTED"}, "IN_REVIEW", "reviewer", "검토 시작"),
    "request_revision": ({"REVIEW_REQUESTED", "IN_REVIEW", "PENDING_APPROVAL"}, "REVISION_REQUESTED", "reviewer_or_approver", "수정 요청"),
    "mark_revised": ({"REVISION_REQUESTED"}, "REVISED", "author", "수정 완료"),
    "pass_review": ({"IN_REVIEW"}, "SUBMIT_NEEDED", "reviewer", "검토 완료"),
    "submit": ({"SUBMIT_NEEDED"}, "PENDING_APPROVAL", "author", "상신"),
    "approve": ({"PENDING_APPROVAL"}, "APPROVED", "approver", "승인"),
    "prepare_send": ({"APPROVED"}, "READY_TO_SEND", "author", "발송 준비 완료"),
    "record_sent": ({"READY_TO_SEND"}, "SENT", "author", "발송 완료 기록"),
}


def transition(d, action, user_id, comment=None, sent_at=None):
    if action not in TRANSITIONS:
        raise ValueError("알 수 없는 처리입니다.")
    allowed, nxt, _who, label = TRANSITIONS[action]
    if d["status"] not in allowed:
        raise ValueError(f"'{DOC_STATUS[d['status']]}' 상태에서는 '{label}'을(를) 할 수 없습니다.")
    if action == "request_revision" and not (comment or "").strip():
        raise ValueError("수정 요청 내용을 입력하세요.")
    if action in ("prepare_send", "record_sent") and d["audience"] != "EXTERNAL":
        raise ValueError("내부 문서는 발송 대상이 아닙니다.")
    if action == "pass_review" and not d["approval_required"]:
        nxt = "APPROVED"
    if action == "prepare_send":
        problems = [c for c in send_checks(d) if not c["ok"]]
        if problems:
            raise ValueError("발송 준비 검증 실패: " + " / ".join(c["label"] + (f" ({c['detail']})" if c["detail"] else "") for c in problems))
    data = {"status": nxt, "updated_at": now_str()}
    if action == "request_review":
        data["requested_at"] = now_str()
    if action in ("start_review", "pass_review"):
        data.update(reviewer_id=user_id, reviewed_at=now_str())
    if action == "request_revision":
        data["revision_note"] = comment
    if action == "submit":
        data["submitted_at"] = now_str()
    if nxt == "APPROVED":
        data.update(approved_version=d["version"], approved_at=now_str())
        if action == "approve":
            data["approver_id"] = user_id
        ex_ver = q1("SELECT id FROM sales_doc_version WHERE doc_id = ? AND version = ?", (d["id"], d["version"]))
        update("sales_doc_version", ex_ver["id"], {"is_approved": 1})
    if action == "prepare_send":
        data["planned_send_at"] = comment or str(today())
    if action == "record_sent":
        data["sent_at"] = sent_at or str(today())
    update("sales_doc", d["id"], data)
    if action == "submit":
        _event(d["id"], d["version"], "SUBMIT_NEEDED", "SUBMITTED", "submit", "상신 완료 (모의 결재)", user_id)
        _event(d["id"], d["version"], "SUBMITTED", "PENDING_APPROVAL", "submit", "승인 대기", user_id)
    else:
        _event(d["id"], d["version"], d["status"], nxt, action, comment, user_id)
    audit(action.upper(), "sales_doc", d["id"], {"from": d["status"], "to": nxt, "comment": comment})
    link = f"/docs/{d['id']}"
    name = f"{d['type_label']} {d['doc_no']}"
    if action == "request_review":
        notify_role(["SALES_LEAD"], "APPROVAL", f"[검토 요청] {name} — {d['client_name']}", link)
    elif action == "submit":
        notify_role(["APPROVER"], "APPROVAL", f"[상신] {name} — {d['client_name']} 승인 요청 (모의 결재)", link)
    elif action in ("request_revision", "approve", "pass_review"):
        notify(d["author_id"], "APPROVAL", f"[{label}] {name}" + (f" — {comment}" if comment else ""), link)
    if action == "record_sent":
        insert("sales_activity", {"bo_id": d["bo_id"], "type": "SUBMIT", "occurred_at": sent_at or str(today()),
                                  "summary": f"{d['type_label']} v{d['version']} 발송(수동) 기록", "created_by": user_id,
                                  "created_at": now_str()})
    return nxt


def send_checks(d):
    """발송 전 검증 (PRD 7-1, 7-2)."""
    out = []

    def chk(ok, label, detail=""):
        out.append({"ok": bool(ok), "label": label, "detail": detail})
    chk(d["status"] in ("APPROVED", "READY_TO_SEND", "SENT") or not d["approval_required"], "필요 승인 완료",
        "" if d["status"] == "APPROVED" else DOC_STATUS.get(d["status"]))
    chk(d["approved_version"] == d["version"], "최신 승인 버전 발송",
        f"현재 v{d['version']}, 승인 v{d['approved_version'] or '-'}")
    chk(not d["needs_update"], "영업기회 분석 변경 반영", d.get("update_reason") or "")
    chk(d["status"] != "REVISION_REQUESTED", "수정 요청 없음")
    hits = confidential_hits(d["sections"])
    chk(not hits, "내부 기밀정보 미포함", ", ".join(hits))
    if d["doc_type"] in ESTIMATE_DOCS:
        e = estimate.get(d["estimate_id"]) if d["estimate_id"] else None
        chk(e is not None, "견적 연결", "" if e else "연결된 견적 없음")
        if e:
            chk(not e["expired"], "견적 유효기간", f"{e['valid_until']}까지")
            chk(e["unconfirmed_count"] == 0, "단가·수량 확정", f"확인 필요 {e['unconfirmed_count']}건" if e["unconfirmed_count"] else "")
            latest = estimate.latest(d["bo_id"])
            chk(latest and latest["id"] == e["id"], "최신 견적 기준", f"문서 견적 v{e['version']}, 최신 v{latest['version'] if latest else '-'}")
            # 제안서와 견적서의 범위·금액 일치
            sib = q("SELECT d.doc_no, d.doc_type, d.estimate_id FROM sales_doc d WHERE d.bo_id = ? AND d.id != ? AND "
                    "d.is_deleted = 0 AND d.audience = 'EXTERNAL' AND d.estimate_id IS NOT NULL", (d["bo_id"], d["id"]))
            bad = [s["doc_no"] for s in sib if s["estimate_id"] != e["id"]]
            chk(not bad, "제안서·견적서 금액·범위 일치", ("다른 견적을 쓰는 문서: " + ", ".join(bad)) if bad else "")
    return out


def history(doc_id):
    return q("SELECT e.*, u.name AS user_name FROM approval_event e LEFT JOIN user u ON u.id = e.user_id "
             "WHERE e.doc_id = ? ORDER BY e.id", (doc_id,))


def versions(doc_id):
    return q("SELECT v.*, u.name AS user_name FROM sales_doc_version v LEFT JOIN user u ON u.id = v.created_by "
             "WHERE v.doc_id = ? ORDER BY v.version DESC", (doc_id,))


def as_text(d):
    """품의용 텍스트 복사."""
    lines = [d["title"], f"문서번호 {d['doc_no']} · v{d['version']} · {d['status_label']}", ""]
    for s in d["sections"]:
        lines += [f"■ {s['title']}", s["body"], ""]
    return "\n".join(lines)


def docx_bytes(d, version_row=None):
    from ..services.docx import build
    secs = jload(version_row["content_json"], []) if version_row else d["sections"]
    ver = version_row["version"] if version_row else d["version"]
    wm = None if d["approved_version"] == ver else "DRAFT · 승인 전"
    footer = "고객 제출용" if d["audience"] == "EXTERNAL" else "대외비 · 내부 검토용"
    meta = (f"문서번호 {d['doc_no']} · v{ver} · {today()}" if d["audience"] == "EXTERNAL" else
            f"문서번호 {d['doc_no']} · v{ver} · {DOC_STATUS.get(d['status'])} · 작성 {d['author_name'] or '-'} · {today()}")
    return build(version_row["title"] if version_row else d["title"], meta, secs, wm,
                 f"{cfg('doc_header', 'RELO 릴로사업팀')} · {footer}")


def compare_versions(doc_id, va, vb):
    """두 버전을 섹션 단위로 비교한다."""
    import difflib
    rows = {v["version"]: v for v in q("SELECT * FROM sales_doc_version WHERE doc_id = ? AND version IN (?, ?)",
                                       (doc_id, va, vb))}
    if va not in rows or vb not in rows:
        return None
    a = {s["title"]: s["body"] for s in jload(rows[va]["content_json"], [])}
    b = {s["title"]: s["body"] for s in jload(rows[vb]["content_json"], [])}
    out = []
    for title in list(dict.fromkeys(list(a) + list(b))):
        old, new = a.get(title), b.get(title)
        if old == new:
            out.append({"title": title, "state": "same", "diff": []})
            continue
        state = "added" if old is None else "removed" if new is None else "changed"
        diff = [ln for ln in difflib.ndiff((old or "").split("\n"), (new or "").split("\n")) if ln[:1] in "+-"]
        out.append({"title": title, "state": state, "diff": diff})
    return {"a": rows[va], "b": rows[vb], "sections": out,
            "title_changed": rows[va]["title"] != rows[vb]["title"]}


def pdf_bytes(d, version_row=None):
    from ..services.pdf import sales_doc_pdf
    secs = jload(version_row["content_json"], []) if version_row else d["sections"]
    ver = version_row["version"] if version_row else d["version"]
    approved = (d["approved_version"] == ver)
    wm = None if approved else "DRAFT · 승인 전"
    footer = "고객 제출용" if d["audience"] == "EXTERNAL" else "대외비 · 내부 검토용"
    meta = f"문서번호 {d['doc_no']} · v{ver} · {DOC_STATUS.get(d['status'])} · 작성 {d['author_name'] or '-'} · {today()}"
    if d["audience"] == "EXTERNAL":
        meta = f"문서번호 {d['doc_no']} · v{ver} · {today()}"
    return sales_doc_pdf(version_row["title"] if version_row else d["title"], meta, secs, wm, footer,
                         cfg("doc_header", "RELO 릴로사업팀"))
