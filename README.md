# 릴로사업팀 BTB BO 발굴·고객사 통합관리 플랫폼

PRD: `../PRD_릴로사업팀_BTB_BO발굴_고객사통합관리_플랫폼.md`

ESRM을 **대체하지 않는 보완 시스템**입니다. 고객사 ID / 계약 ID / 케이스 ID와 비식별 집계 데이터만 다룹니다.
외부 연동(BO 수집원, ESRM)은 승인된 API를 확보할 때까지 **가상(Mock) 어댑터**로 동작합니다.

## 실행

```powershell
pip install -r requirements.txt
python scripts/seed_mock.py --reset   # 가상 데이터로 DB 초기화 (instance/relo.db)
python app.py                          # http://127.0.0.1:5000
python -m pytest -q                    # 인수 테스트 (AC-01 ~ AC-16)
```

- 화면은 Bootstrap 5, Bootstrap Icons, Chart.js를 jsdelivr CDN에서 불러옵니다. 인터넷이 차단된 환경이라면 `relo/static/`에 내려받아 `layout/base.html`의 경로를 바꿔야 합니다.
- 환경 변수
  - `RELO_SECRET_KEY`: 세션 서명 키. 운영 환경에서는 반드시 설정해야 합니다.
  - `RELO_SCHEDULER=0`: 내장 배치 스케줄러를 끕니다.

## 테스트 계정 (가상 데이터 전용)

모든 계정의 초기 비밀번호는 `scripts/seed_mock.py`의 `SEED_PASSWORD`입니다. 운영 전에 반드시 변경하세요.

| 아이디 | 역할 |
|---|---|
| admin | 관리자 |
| lead01 | 영업 팀장 |
| sales01 ~ sales04 | 영업 담당 |
| ops01 ~ ops03 | 운영(케어) 담당 |
| viewer01 | 조회 전용 |

## 구조

| 경로 | 내용 |
|---|---|
| `relo/services/` | 규칙 기반 엔진: BO 점수·중복, 큐레이션, 견적, 워크플로, 문서 생성, 케어·이상 감지, 리포트, 추가영업, 배치 |
| `relo/adapters/` | `MockBOSourceAdapter`, `MockESRMAdapter`, 실연동 스텁 (`config.py`의 `BO_SOURCE_ADAPTER`, `ESRM_ADAPTER`로 전환) |
| `relo/views/` | 화면별 Blueprint와 `/api/*` |
| `relo/schema.sql` | SQLite 스키마. 감사 로그는 트리거로 수정·삭제를 막습니다. |

## 운영 메모

- 자동 생성된 제안서·메일·견적·리포트는 **검토 요청 → 승인**을 거쳐야 확정됩니다. 승인 전 PDF에는 DRAFT 워터마크가 들어갑니다.
- 관리자 > 배치·연동 관리에서 각 배치를 수동으로 실행하고 `기준일(SIM_DATE)`을 바꿔 만료 알림 등을 시뮬레이션할 수 있습니다.
- 삭제는 소프트 삭제이며, 관리자가 휴지통에서 복구합니다. DB 백업은 관리자 메뉴에서 `backups/`에 생성됩니다.
