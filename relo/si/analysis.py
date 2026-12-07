"""영업기회 분석 일괄 실행: 큐레이션 → (기본 견적) → 평가 → 문서 수정 필요 표시 → 다음 업무."""
from ..db import q1
from . import bo as bo_svc
from . import curation, estimate, nba, scoring


def run(bo_id, user_id=None, reason="분석 실행", recurate=True, mark_docs=True):
    before = q1("SELECT score, rank_status, expected_revenue FROM bo WHERE id = ?", (bo_id,))
    if recurate:
        curation.recommend(bo_id)
    b = bo_svc.get(bo_id)
    if b["bo_type"] != "BTG" and not estimate.latest(bo_id):
        estimate.save(bo_id, estimate.default_lines(bo_id), user_id=user_id, note="추천 결과 기반 자동 견적")
    if b["bo_type"] == "BTG":
        scoring.match_capabilities(bo_id)
    score, rank, _detail = scoring.evaluate(bo_id, user_id, reason)
    after = q1("SELECT score, rank_status, expected_revenue FROM bo WHERE id = ?", (bo_id,))
    if mark_docs and before and dict(before) != dict(after):
        bo_svc.mark_docs_outdated(bo_id, reason)
    nba.refresh_next_action(bo_svc.get(bo_id))
    return score, rank
