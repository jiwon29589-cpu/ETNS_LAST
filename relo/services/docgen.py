"""제안서·영업 메일·인수인계서·추가 제안서 자동 생성 (규칙 + 템플릿)."""
from ..constants import (ACTIVITY_TYPES, DIRECTIONS, EMAIL_TYPES, PACKAGES, UNIT_TYPES)
from ..db import insert, jdump, jload, now_str, q, q1, qv, today
from . import curation as cur_svc
from . import quote as quote_svc


def won(v):
    return f"{int(v or 0):,}원"


def _quote_text(qt):
    if not qt:
        return "견적이 아직 작성되지 않았습니다. 견적 편집기에서 견적을 생성하면 이 섹션이 채워집니다."
    lines = [f"견적 버전 v{qt['version']} · 지원 인원 {qt['headcount']}명 · 계약 기간 {qt['months']}개월"
             + (f" · 패키지: {PACKAGES.get(qt['package'], qt['package'])}" if qt.get("package") else ""), ""]
    for it in qt["items"]:
        lines.append(f"- {it['module_name']}: {won(it['unit_price'])} ({UNIT_TYPES.get(it['unit_type'])}) × "
                     f"{it['headcount']}명 × {it['qty']}"
                     + (f" × {it['months']}개월" if it["unit_type"] == "PER_MONTH" else "")
                     + f" = {won(it['line_amount'])}")
    lines += ["", f"소계 {won(qt['subtotal'])}",
              f"할인 {qt['discount_rate'] * 100:.0f}% (볼륨 {qt['volume_rate'] * 100:.0f}%, 패키지 "
              f"{qt['package_rate'] * 100:.0f}%, 장기계약 {qt['long_rate'] * 100:.0f}%)",
              f"공급가 {won(qt['supply_amount'])} / VAT {won(qt['vat'])} / 합계 {won(qt['total'])}"]
    return "\n".join(lines)


def _context(client_id, deal_id=None):
    client = q1("SELECT * FROM client WHERE id = ?", (client_id,))
    owner = q1("SELECT name FROM user WHERE id = ?", (client["owner_id"],)) if client["owner_id"] else None
    profile = q1("SELECT * FROM client_profile WHERE client_id = ? ORDER BY id DESC LIMIT 1", (client_id,))
    cur = cur_svc.latest_curation(client_id, confirmed_only=True) or cur_svc.latest_curation(client_id)
    items = q("SELECT ci.*, sm.name AS module_name FROM curation_item ci LEFT JOIN service_module sm "
              "ON sm.code = ci.module_code WHERE ci.curation_id = ? ORDER BY ci.score DESC",
              (cur["id"],)) if cur else []
    qt = quote_svc.latest_quote(deal_id) if deal_id else None
    return client, owner["name"] if owner else "담당자", profile, cur, items, qt


def proposal_sections(client_id, deal_id):
    client, owner, profile, cur, items, qt = _context(client_id, deal_id)
    selected = [i for i in items if i["is_selected"] and not i["is_cross_sell"]]
    cross = [i for i in items if i["is_cross_sell"] and i["level"] == "RECOMMEND"]
    s = []
    s.append({"title": "표지",
              "body": f"{client['name']} 귀중\n\n외국인 임직원 릴로케이션 서비스 맞춤형 제안서\n\n"
                      f"제안일: {today():%Y년 %m월 %d일}\n제안사: 릴로사업팀 / 담당: {owner}"})
    if profile:
        an = cur_svc.analyze(profile)
        s.append({"title": "1. 고객사 현황 분석",
                  "body": f"- 산업군/규모: {client['industry'] or '-'} / {client['size'] or '-'}\n"
                          f"- 서비스 방향: {DIRECTIONS.get(profile['direction'], '-')}\n"
                          f"- 외국인 임직원 규모: {profile['foreign_headcount']}명 ({an['headcount_band']})\n"
                          f"- 신규 입국 예정 {profile['new_entry_count']}명 / 귀임 예정 {profile['departing_count']}명"
                          f" / 해외 파견 {profile['outbound_count']}명\n"
                          f"- 체류 유형: {an['stay_type']} (평균 {profile['avg_stay_months']}개월)\n"
                          f"- 가족 동반 비중 {profile['family_ratio']}%, 국적 권역 {profile['region_count']}개\n"
                          f"- 예산 등급: {an['budget_grade']}\n"
                          f"- 핵심 니즈: {', '.join(an['top_needs'])}"})
    else:
        s.append({"title": "1. 고객사 현황 분석", "body": "고객사 프로필이 입력되지 않았습니다."})
    if selected:
        body = "\n".join(f"■ {i['module_name']} (적합도 {i['score']}점)\n   근거: {i['rationale']}" for i in selected)
    else:
        body = "확정된 서비스 큐레이션이 없습니다."
    s.append({"title": "2. 제안 서비스 및 추천 근거", "body": body})
    if cur:
        pk = jload(cur["packages_json"], [])
        body = "\n".join(
            f"{'★ ' if p['code'] == cur['recommended_package'] else '- '}{p['name']}: "
            f"구성 {', '.join(p['modules']) or '-'} / 적합도 {p['fit']}점 / 예상 {won(p['total'])} (VAT 포함)"
            for p in pk)
        body += f"\n\n추천 패키지: {PACKAGES.get(cur['recommended_package'], '-')}"
    else:
        body = "-"
    s.append({"title": "3. 서비스 패키지 비교", "body": body})
    if cross:
        s.append({"title": "4. 연계 서비스 제안 (타 사업부)",
                  "body": "\n".join(f"■ {i['module_name']}: {i['rationale']}" for i in cross)})
    s.append({"title": "5. 예상 견적", "body": _quote_text(qt)})
    s.append({"title": "6. 운영 체계",
              "body": "- 전담 운영 담당자 배정 및 고객사 전용 요청 채널 운영\n"
                      "- 서비스 요청은 ESRM을 통해 접수·처리되며 처리 현황을 실시간 공유\n"
                      "- 월간 결과 리포트(이용 건수, 완료율, 처리 시간, 만족도) 정기 제출\n"
                      "- 계약 범위 외 요청은 사전 안내 후 추가 비용 기준에 따라 처리"})
    s.append({"title": "7. 기대 효과",
              "body": "- 외국인 임직원의 조기 정착으로 업무 투입 시점 단축\n"
                      "- 인사팀의 입국·정착 행정 업무 부담 경감\n"
                      "- 표준화된 서비스와 정기 리포트로 비용 대비 효과 가시화"})
    return s, qt


def email_sections(client_id, deal_id, sub_type):
    client, owner, profile, cur, items, qt = _context(client_id, deal_id)
    selected = [i["module_name"] for i in items if i["is_selected"] and not i["is_cross_sell"]]
    mods = ", ".join(selected[:4]) or "Immigration, Housing, Settle-in"
    name = client["name"]
    signal = q1("SELECT title FROM bo_signal WHERE client_id = ? ORDER BY collected_at DESC LIMIT 1", (client_id,))
    hook = f"최근 '{signal['title']}' 소식을 접하고" if signal else "귀사의 글로벌 인재 운영과 관련하여"
    T = {
        "FIRST_CONTACT": (f"[릴로사업팀] {name} 외국인 임직원 정착 지원 서비스 소개",
                          f"안녕하세요, {name} 인사 담당자님.\n릴로사업팀 {owner}입니다.\n\n"
                          f"{hook} 연락드립니다. 저희는 외국인 임직원의 비자·주거·초기 정착부터 귀임까지 "
                          f"전 과정을 지원하는 릴로케이션 서비스를 제공하고 있습니다.\n\n"
                          f"귀사 상황에는 {mods} 서비스가 특히 도움이 될 것으로 보입니다.\n"
                          f"편하신 시간에 20분 정도 온라인 미팅으로 자세히 설명드려도 될까요?\n\n감사합니다.\n{owner} 드림"),
        "PROPOSAL_SEND": (f"[릴로사업팀] {name} 맞춤형 릴로케이션 서비스 제안서 송부",
                          f"안녕하세요, {name} 담당자님.\n릴로사업팀 {owner}입니다.\n\n"
                          f"지난 상담 내용을 바탕으로 맞춤형 제안서를 첨부드립니다.\n"
                          f"- 제안 서비스: {mods}\n"
                          + (f"- 예상 견적: {won(qt['total'])} (VAT 포함, {qt['headcount']}명·{qt['months']}개월 기준)\n" if qt else "")
                          + "\n검토 후 궁금하신 점은 언제든 말씀 부탁드립니다.\n감사합니다.\n" + owner + " 드림"),
        "THANKS": (f"[릴로사업팀] 미팅 감사드립니다 — {name}",
                   f"안녕하세요, {name} 담당자님.\n오늘 귀한 시간 내어 주셔서 감사합니다.\n\n"
                   f"말씀해 주신 요구사항을 정리하여 {mods} 중심의 맞춤 구성안을 준비하겠습니다.\n"
                   f"추가로 공유해 주실 자료(입국 예정 인원, 일정 등 집계 정보)가 있으면 회신 부탁드립니다.\n\n"
                   f"감사합니다.\n{owner} 드림"),
        "REMIND": (f"[릴로사업팀] 제안 관련 검토 현황 문의 — {name}",
                   f"안녕하세요, {name} 담당자님.\n릴로사업팀 {owner}입니다.\n\n"
                   f"앞서 전달드린 제안 내용을 검토하시는 데 필요한 자료가 있는지 여쭙고자 연락드립니다.\n"
                   f"일정이나 예산 조건에 맞춰 구성 조정도 가능하니 편하게 말씀 부탁드립니다.\n\n감사합니다.\n{owner} 드림"),
        "NEGOTIATION": (f"[릴로사업팀] 계약 조건 협의 사항 정리 — {name}",
                        f"안녕하세요, {name} 담당자님.\n협의하신 계약 조건을 정리하여 공유드립니다.\n\n"
                        + (f"- 지원 인원: {qt['headcount']}명\n- 계약 기간: {qt['months']}개월\n"
                           f"- 서비스 범위: {mods}\n- 계약 금액: {won(qt['supply_amount'])} (VAT 별도)\n" if qt else f"- 서비스 범위: {mods}\n")
                        + "- 계약 범위 외 요청: 사전 안내 후 추가 단가 적용\n\n"
                        f"확인 후 회신 주시면 계약서 초안을 송부드리겠습니다.\n감사합니다.\n{owner} 드림"),
    }
    subject, body = T.get(sub_type, T["FIRST_CONTACT"])
    return [{"title": "제목", "body": subject}, {"title": "본문", "body": body}]


def handover_sections(contract_id):
    ct = q1("SELECT * FROM contract WHERE id = ?", (contract_id,))
    client = q1("SELECT * FROM client WHERE id = ?", (ct["client_id"],))
    users = {u["id"]: u["name"] for u in q("SELECT id, name FROM user")}
    scopes = q("SELECT cs.*, sm.name AS module_name FROM contract_scope cs LEFT JOIN service_module sm "
               "ON sm.code = cs.module_code WHERE cs.contract_id = ?", (contract_id,))
    profile = q1("SELECT * FROM client_profile WHERE client_id = ? ORDER BY id DESC LIMIT 1", (ct["client_id"],))
    acts = q("SELECT * FROM activity WHERE client_id = ? AND type IN ('FEEDBACK','MEETING','NEGOTIATION') "
             "ORDER BY occurred_at DESC LIMIT 8", (ct["client_id"],))
    s = [{"title": "1. 고객사 개요",
          "body": f"- 고객사: {client['name']} ({client['client_code']})\n- 산업군/규모: {client['industry']} / {client['size']}\n"
                  f"- 고객사 담당 부서: {ct['client_dept'] or '-'}\n"
                  f"- 영업 담당: {users.get(ct['sales_owner_id'], '-')} / 운영 담당: {users.get(ct['ops_owner_id'], '-')}"
                  + (f"\n- 외국인 임직원 {profile['foreign_headcount']}명, 평균 체류 {profile['avg_stay_months']}개월, "
                     f"가족 동반 {profile['family_ratio']}%" if profile else "")},
         {"title": "2. 계약 개요",
          "body": f"- 계약번호: {ct['contract_code']}\n- 기간: {ct['start_date']} ~ {ct['end_date']}\n"
                  f"- 금액: {won(ct['amount'])} (VAT 별도)\n- 지원 인원: {ct['headcount']}명\n- 결제 조건: {ct['payment_terms'] or '-'}"},
         {"title": "3. 계약 범위 (In-Scope)",
          "body": "\n".join(f"- {s_['module_name']}: 계약 수량 {s_['contracted_qty']} ({UNIT_TYPES.get(s_['unit'], s_['unit'])})"
                            for s_ in scopes if s_["in_scope"]) or "-"},
         {"title": "4. 범위 외 서비스 및 추가 비용 조건",
          "body": "\n".join(
              [f"- {s_['module_name']}: 수량 초과 시 {won(s_['extra_unit_price'])} / {s_['extra_condition'] or ''}"
               for s_ in scopes if s_["in_scope"]] +
              [f"- [범위 외] {s_['module_name']}: {won(s_['extra_unit_price'])} / {s_['extra_condition'] or ''}"
               for s_ in scopes if not s_["in_scope"]]) or "-"},
         {"title": "5. 영업 단계 요구사항 및 특이사항",
          "body": "\n".join(f"- [{a['occurred_at'][:10]} {ACTIVITY_TYPES.get(a['type'], a['type'])}] {a['summary']}"
                            for a in acts) or "기록된 요구사항이 없습니다."},
         {"title": "6. 핵심 KPI 및 보고 주기",
          "body": "- KPI: 처리 완료율 95% 이상, 평균 처리 시간 SLA 이내, 고객 만족도 4.0 이상\n"
                  "- 월간 리포트: 익월 5영업일 이내 제출\n- 분기 리포트: 분기 종료 후 10영업일 이내 제출"},
         {"title": "7. 주요 일정",
          "body": f"- 킥오프 미팅: 계약 활성화 후 7영업일 이내\n- 서비스 개시: {ct['start_date']}\n"
                  f"- 재계약 검토 착수: 만료 120일 전\n- 계약 만료: {ct['end_date']}"}]
    return s


def upsell_sections(opp_id, deal_id):
    from ..constants import OPP_DIRECTION, OPP_TYPES
    opp = q1("SELECT * FROM opportunity WHERE id = ?", (opp_id,))
    client, owner, profile, cur, items, qt = _context(opp["client_id"], deal_id)
    ct = q1("SELECT * FROM contract WHERE id = ?", (opp["contract_id"],)) if opp["contract_id"] else None
    s = [{"title": "표지", "body": f"{client['name']} 귀중\n\n추가 서비스 제안서 ({OPP_TYPES.get(opp['opp_type'])})\n\n"
                                  f"제안일: {today():%Y년 %m월 %d일}\n담당: {owner}"},
         {"title": "1. 현재 계약 및 이용 현황",
          "body": (f"- 계약 {ct['contract_code']} ({ct['start_date']} ~ {ct['end_date']}), {won(ct['amount'])}\n" if ct else "")
                  + f"- 제안 배경: {opp['rationale']}"},
         {"title": "2. 제안 내용",
          "body": f"- {opp['title']}"
                  + (f"\n- 제안 방향: {OPP_DIRECTION.get(opp['direction'])}" if opp["direction"] else "")},
         {"title": "3. 예상 견적", "body": _quote_text(qt)},
         {"title": "4. 기대 효과",
          "body": "- 반복되는 범위 외 요청을 계약 범위로 편입하여 처리 속도와 비용 예측성 향상\n"
                  "- 임직원 만족도 제고 및 인사팀 업무 부담 경감"}]
    return s, qt


def create_document(doc_type, sub_type, client_id, sections, title, user_id, deal_id=None,
                    contract_id=None, quote_id=None, opportunity_id=None):
    ver = qv("SELECT MAX(version) FROM document WHERE client_id = ? AND doc_type = ? AND IFNULL(sub_type,'') = ?",
             (client_id, doc_type, sub_type or ""), 0) + 1
    return insert("document", {
        "client_id": client_id, "deal_id": deal_id, "contract_id": contract_id, "quote_id": quote_id,
        "opportunity_id": opportunity_id, "doc_type": doc_type, "sub_type": sub_type, "title": title,
        "content_json": jdump(sections), "version": ver, "approval_status": "DRAFT",
        "created_by": user_id, "created_at": now_str(), "updated_at": now_str(),
    })


def generate_proposal(deal_id, user_id):
    deal = q1("SELECT * FROM deal WHERE id = ?", (deal_id,))
    client = q1("SELECT name FROM client WHERE id = ?", (deal["client_id"],))
    sections, qt = proposal_sections(deal["client_id"], deal_id)
    return create_document("PROPOSAL", None, deal["client_id"], sections,
                           f"{client['name']} 맞춤형 릴로케이션 서비스 제안서", user_id, deal_id=deal_id,
                           quote_id=qt["id"] if qt else None)


def generate_email(deal_id, sub_type, user_id):
    deal = q1("SELECT * FROM deal WHERE id = ?", (deal_id,))
    client = q1("SELECT name FROM client WHERE id = ?", (deal["client_id"],))
    sections = email_sections(deal["client_id"], deal_id, sub_type)
    return create_document("EMAIL", sub_type, deal["client_id"], sections,
                           f"{client['name']} — {EMAIL_TYPES.get(sub_type)} 메일", user_id, deal_id=deal_id)


def generate_handover(contract_id, user_id):
    ct = q1("SELECT * FROM contract WHERE id = ?", (contract_id,))
    client = q1("SELECT name FROM client WHERE id = ?", (ct["client_id"],))
    did = create_document("HANDOVER", None, ct["client_id"], handover_sections(contract_id),
                          f"{client['name']} 운영 인수인계서 ({ct['contract_code']})", user_id,
                          deal_id=ct["deal_id"], contract_id=contract_id)
    hid = insert("handover", {"contract_id": contract_id, "document_id": did, "ops_owner_id": ct["ops_owner_id"],
                              "created_at": now_str()})
    from .workflow import notify
    notify(ct["ops_owner_id"], "HANDOVER", f"[인수인계] {client['name']} 인수인계서를 확인해 주세요.",
           f"/handovers/{hid}")
    return did, hid
