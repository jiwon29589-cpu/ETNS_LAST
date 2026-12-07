# 개발요청서 (PRD)

## 릴로사업팀 민간기업(BTB) BO 발굴 및 고객사 통합 관리 자동화 플랫폼

| 항목 | 내용 |
|---|---|
| 문서 버전 | v1.0 |
| 작성일 | 2026-12-07 |
| 요청 부서 | 릴로사업팀 |
| 시스템 성격 | 기존 ESRM 보완 시스템 (영업·고객사 관리 고도화) |
| 기술 스택 | Python 3.11+ / Flask 3.x / SQLite 3 |
| 데이터 원칙 | 개인정보 미보관 — 고객사 ID·계약 ID·케이스 ID 및 비식별 집계 데이터만 사용 |

---

## 목차

1. 개요
2. 목표 및 성공 지표
3. 범위 (In / Out of Scope)
4. 사용자 및 권한
5. 시스템 아키텍처
6. 기능 요구사항 (모듈 1 ~ 8)
7. 규칙 기반 알고리즘 명세
8. 데이터베이스 설계 (SQLite)
9. 화면 설계
10. URL / API 명세
11. 가상 데이터(Mock) 정책
12. 보안 및 비기능 요구사항
13. 검수 기준 (Acceptance Criteria)
14. 개발 일정 (안)
15. 부록 — 코드 테이블

---

## 1. 개요

### 1.1 배경

릴로사업팀은 외국인 임직원의 국내 입국·정착(Inbound)과 국내 임직원의 해외 파견(Outbound)을 지원하는 릴로케이션 서비스를 민간기업(BTB)에 제공한다. 현재 다음과 같은 문제가 있다.

- 잠재 고객사(BO, Business Opportunity) 발굴을 담당자가 수작업으로 하고 있어 누락·중복이 생긴다.
- 고객사 분석, 서비스 모듈 구성, 견적 산출, 제안서 작성이 담당자 개인의 역량에 의존한다.
- 영업 단계에서 확보한 요구사항이 운영 담당자에게 체계적으로 인계되지 않는다.
- ESRM에 쌓이는 운영 데이터가 영업(재계약, 업셀링, 크로스셀링)에 활용되지 않는다.
- 고객사 결과 리포트를 매번 수작업으로 만든다.

### 1.2 목적

BO 발굴부터 재계약까지 영업·고객사 관리의 전 과정을 하나의 플랫폼에서 관리하고, 규칙 기반 자동화로 영업 생산성과 고객 유지율을 높인다.

```
BO 발굴 → 고객사 분석 → 서비스 큐레이션 → 영업 제안/견적 → 계약 → 운영 인수인계
      → 고객사 사후 케어(ESRM 연동) → 결과 리포트 → 추가 영업/재계약 → (다시 분석)
```

### 1.3 시스템 포지셔닝

- **ESRM**: 서비스 요청·처리의 운영 원장 (System of Record). **대체하지 않는다.**
- **본 플랫폼**: 영업·고객사 관리 레이어. ESRM 데이터를 **읽어서** 분석하고, 계약 정보를 ESRM이 받을 수 있는 구조로 **내보낸다.**

---

## 2. 목표 및 성공 지표

| 구분 | 지표 | 목표 (도입 6개월 후) |
|---|---|---|
| 발굴 | 월 신규 BO 등록 수 | 기존 대비 +50% |
| 발굴 | 중복 BO 비율 | 5% 이하 |
| 영업 | 제안서 작성 소요 시간 | 건당 4시간 → 30분 이하 |
| 영업 | BO → 계약 전환율 | 가시화 및 분기별 추적 |
| 운영 | 인수인계 누락 건수 | 0건 |
| 케어 | 계약 만료 전 재계약 제안 착수율 | 만료 90일 전 100% |
| 리포트 | 월간 리포트 작성 소요 시간 | 고객사당 2시간 → 10분 이하 |

---

## 3. 범위

### 3.1 In Scope

- 모듈 1~8의 모든 기능 (6장 참조)
- 가상 데이터 기반 외부 데이터 수집 및 ESRM 연동 시뮬레이션
- 규칙 기반 점수·추천 엔진
- 제안서, 메일, 인수인계서, 결과 리포트 자동 생성 및 **검토·승인 워크플로**
- PDF 출력 및 다운로드
- 로그인, 역할 기반 권한, 감사 로그

### 3.2 Out of Scope (1차)

- 실제 채용 사이트·뉴스·ESRM API 연동 (승인된 API 확보 후 2차에서 어댑터만 교체)
- 메일 실제 발송 (초안 생성·복사·.eml 다운로드까지만)
- 머신러닝·생성형 AI 기반 추천 (1차는 규칙 기반)
- 외국인 임직원 개인 단위 정보 관리 (개인정보 미보관 원칙)
- 전자계약, 회계·청구 시스템 연동

---

## 4. 사용자 및 권한

| 역할 | 코드 | 주요 업무 | 권한 |
|---|---|---|---|
| 시스템 관리자 | `ADMIN` | 사용자·코드·단가·규칙 가중치 관리 | 전체 |
| 영업 팀장 | `SALES_LEAD` | 파이프라인 관리, 산출물 **승인**, 담당자 배정 | 전체 조회, 승인, 배정 |
| 영업 담당자 | `SALES` | BO 발굴, 분석, 제안, 견적, 계약 등록 | 담당 고객사 CRUD, 산출물 작성·승인 요청 |
| 운영 담당자 | `OPS` | 인수인계 확인, 케어, 리포트 작성 | 담당 고객사 조회, 인수인계 확인, 리포트 작성 |
| 조회자 | `VIEWER` | 대시보드 조회 | 읽기 전용 |

- 비밀번호는 `werkzeug.security`로 해시 저장한다.
- 초기 계정은 시드 스크립트로 생성하며, 계정 정보는 `README.md`에만 기록한다.

---

## 5. 시스템 아키텍처

### 5.1 기술 스택

| 계층 | 기술 |
|---|---|
| 백엔드 | Python 3.11+, Flask 3.x, Flask-SQLAlchemy, Flask-Login, Flask-WTF(CSRF) |
| DB | SQLite 3 (`instance/relo.db`), WAL 모드 |
| 프런트엔드 | Jinja2 템플릿, Bootstrap 5, Chart.js, 순수 JavaScript (SPA 사용 안 함) |
| PDF | WeasyPrint (Windows 설치가 어려우면 xhtml2pdf로 대체) — HTML 템플릿을 PDF로 변환 |
| 문서 생성 | Jinja2 텍스트 템플릿 (제안서, 메일, 인수인계서, 리포트) |
| 스케줄러 | APScheduler (알림 생성, ESRM 동기화 시뮬레이션, 일일 BO 수집) |
| 테스트 | pytest |

### 5.2 구조도

```
┌──────────────────────── 웹 브라우저 (Bootstrap + Chart.js) ────────────────────────┐
└───────────────────────────────────────┬────────────────────────────────────────────┘
                                        │ HTTP
┌───────────────────────────────────────▼────────────────────────────────────────────┐
│ Flask App                                                                          │
│  Blueprints: auth / dashboard / bo / client / curation / sales / contract /        │
│              care / report / opportunity / admin / api                             │
│  Services : scoring · dedup · curation · quote · docgen · anomaly · upsell ·       │
│             alert · report · pdf                                                   │
│  Adapters : BOSourceAdapter (Mock ↔ Real)   ESRMAdapter (Mock ↔ Real)               │
│  Scheduler: APScheduler                                                            │
└───────────────────────────────────────┬────────────────────────────────────────────┘
                                        │ SQLAlchemy
                              ┌─────────▼─────────┐
                              │ SQLite (relo.db)  │
                              └───────────────────┘
```

**어댑터 패턴**: 외부 연동은 `adapters/` 아래 인터페이스로 추상화한다. 1차는 `MockBOSourceAdapter`, `MockESRMAdapter`를 쓰고, 설정값 `ESRM_ADAPTER=mock|real` 하나로 교체할 수 있게 한다.

### 5.3 디렉터리 구조

```
relo_platform/
├── app.py                   # 실행 진입점
├── config.py                # 환경설정 (DB 경로, 어댑터 선택, SECRET_KEY)
├── requirements.txt
├── README.md
├── instance/relo.db
├── relo/
│   ├── __init__.py          # create_app()
│   ├── models/              # SQLAlchemy 모델
│   ├── blueprints/          # 화면·API 라우트
│   ├── services/            # 비즈니스 로직 (규칙 엔진)
│   ├── adapters/            # 외부 연동 (mock/real)
│   ├── templates/
│   │   ├── layout/          # base.html, sidebar
│   │   ├── pages/           # 화면별 템플릿
│   │   └── docs/            # 제안서·메일·인수인계·리포트 문서 템플릿
│   ├── static/              # css, js, img
│   └── scheduler.py
├── scripts/
│   ├── init_db.py           # 스키마 생성
│   └── seed_mock.py         # 가상 데이터 생성
└── tests/
```

---

## 6. 기능 요구사항

> 요구사항 ID: `FR-[모듈번호]-[순번]`, 우선순위: **P1** (필수) / **P2** (권장)

### 모듈 1. 잠재 고객사 BO 자동 발굴

| ID | 요구사항 | 우선순위 |
|---|---|---|
| FR-1-01 | 수요 신호 수집: ① 외국인 채용 공고 ② 외국계 기업 국내 진출 ③ 국내 기업 해외 진출 ④ 주재원 파견 공고. 1차는 `MockBOSourceAdapter`가 가상 신호를 만든다. 「수집 실행」 버튼과 스케줄러(매일 09:00)로 실행한다. | P1 |
| FR-1-02 | 수집한 신호에서 기업명, 산업군, 기업 규모, 예상 지원 인원, 수요 발생 배경, 정보 출처, 수집일시를 추출해 **자동 분류**(키워드 사전 기반)하고 저장한다. | P1 |
| FR-1-03 | 수동 BO 등록·수정·삭제 화면과 CSV 일괄 업로드(템플릿 다운로드 제공)를 지원한다. | P1 |
| FR-1-04 | **중복 식별**: 사업자등록번호 일치, 또는 정규화한 기업명 일치(법인격 표기·공백·영문 대소문자 제거), 또는 유사도 0.85 이상(`difflib.SequenceMatcher`)이면 중복 후보로 표시한다. | P1 |
| FR-1-05 | 중복 후보는 「병합」 또는 「별개 기업」으로 처리한다. 병합하면 신호 이력이 대표 고객사(`client`) 하나로 통합되고 발굴 이력 타임라인에 남는다. | P1 |
| FR-1-06 | **BO 점수 산정**: 서비스 적합성(40) + 수요 가능성(35) + 영업 시급성(25) = 100점. 등급 A(80↑) / B(60↑) / C(40↑) / D. 세부 규칙은 7.1 참조. | P1 |
| FR-1-07 | 영업 우선순위 추천: 점수 내림차순에 최근 신호 가중을 더한 순위, 그리고 추천 사유(점수 기여 상위 3개 항목)를 표시한다. | P1 |
| FR-1-08 | BO 상태: `NEW → REVIEWING → QUALIFIED → (고객사 전환) / DROPPED`. 담당자를 배정한다. | P1 |
| FR-1-09 | 점수 규칙 가중치는 관리자 화면에서 수정할 수 있고, 수정하면 전체 재계산한다. | P2 |

### 모듈 2. 고객사 분석 및 맞춤형 서비스 큐레이션

| ID | 요구사항 | 우선순위 |
|---|---|---|
| FR-2-01 | 고객사 프로필 입력: 외국인 임직원 규모(구간), 평균 체류 기간, 입국 목적 분포(취업/주재/연수/가족동반), 국적 권역 분포, 1인당 예산 범위, 예상 요구사항(체크리스트), 방향(Inbound/Outbound/양방향). **개인 단위 정보는 받지 않는다.** | P1 |
| FR-2-02 | 분석 결과 카드: 인원 규모 등급, 체류 유형(단기 1년 미만 / 장기), 예산 등급, 핵심 니즈 Top 3 | P1 |
| FR-2-03 | **서비스 모듈 자동 추천**: Immigration, Look & Feel Trip, Housing, Settle-in, Departure, Outbound, Hotline. 모듈별 적합도 점수(0~100)와 추천 근거 문장을 생성한다 (7.2 참조). | P1 |
| FR-2-04 | **패키지 비교·추천**: ① 초기정착 3개월 집중 케어 ② 1년 생활지원 ③ 맞춤형 모듈 패키지를 나란히 비교한다 (포함 모듈, 예상 금액, 적합도). 최적안 1개에 「추천」 배지를 붙인다. | P1 |
| FR-2-05 | **타 사업부 연계 추천**: 무빙(이사), 부동산케어. 발동 조건과 근거를 표시한다. | P1 |
| FR-2-06 | 담당자가 추천 결과를 조정(모듈 추가·제외)하면 조정 이력을 남기고, 그 결과를 「큐레이션 확정안」으로 저장한다. 제안·견적 모듈의 입력값이 된다. | P1 |

### 모듈 3. 영업 제안 및 견적 자동화

| ID | 요구사항 | 우선순위 |
|---|---|---|
| FR-3-01 | 큐레이션 확정안을 기반으로 **맞춤형 제안서**를 자동 생성한다. 구성: 표지 / 고객사 현황 분석 / 제안 서비스 및 근거 / 패키지 비교 / 견적 / 운영 체계 / 기대 효과. 웹 편집기(textarea 섹션 단위)에서 수정할 수 있다. | P1 |
| FR-3-02 | **견적 자동 산출**: 모듈 단가 × 지원 인원 × 수량(회/월) × 기간, 볼륨 할인, 패키지 할인, VAT. 7.3 참조. 견적은 버전으로 관리한다 (v1, v2…). | P1 |
| FR-3-03 | **영업 메일·후속 연락 문안** 생성: 첫 접촉 / 제안서 송부 / 미팅 후 감사 / 미회신 리마인드 / 계약 협의. 고객사명·추천 모듈·담당자명이 자동으로 들어간다. 복사 버튼과 .eml 다운로드를 제공한다. | P1 |
| FR-3-04 | **영업 활동 이력**: 상담(미팅/전화/메일), 고객 피드백, 제안서 제출, 계약 협의 이력을 일시·유형·내용·다음 액션과 함께 타임라인으로 기록한다. | P1 |
| FR-3-05 | **영업 단계**: `리드 → 컨택 → 니즈분석 → 제안 → 협상 → 수주 / 실주`. 칸반 보드에서 드래그 앤 드롭으로 단계를 바꾼다. | P1 |
| FR-3-06 | **후속 업무 자동 추천**: 단계 변경이나 활동 등록 시 규칙에 따라 할 일·일정을 자동 생성한다 (예: 제안서 제출 + 5영업일 → 「피드백 확인 연락」). 7.4 참조. | P1 |
| FR-3-07 | **검토·승인 워크플로**: 제안서·메일·견적은 `DRAFT → REVIEW_REQUESTED → APPROVED / REJECTED`. **APPROVED 상태만** PDF 최종본 다운로드와 「제출 완료」 처리가 가능하다. 미승인 PDF에는 "DRAFT" 워터마크를 넣는다. | P1 |

### 모듈 4. 계약 관리 및 운영 인수인계 자동화

| ID | 요구사항 | 우선순위 |
|---|---|---|
| FR-4-01 | 계약 정보 통합 관리: 계약 ID, 고객사 ID, 계약 기간, 계약 금액, 서비스 범위(모듈·수량), 지원 인원, 영업 담당자, 운영 담당자, 고객사 담당 부서(직함 수준, 개인 실명 미보관), 결제 조건, 상태(`DRAFT/ACTIVE/EXPIRING/EXPIRED/TERMINATED/RENEWED`) | P1 |
| FR-4-02 | 수주 처리 시 승인된 최종 견적에서 계약 초안을 자동으로 만든다. | P1 |
| FR-4-03 | **인수인계 문서 자동 생성**: 고객사 개요, 계약 범위, 범위 외 서비스와 추가 비용 조건, 영업 단계 요구사항·특이사항(활동 이력의 피드백 요약), 핵심 KPI·보고 주기, 주요 일정. 운영 담당자가 「확인」해야 인수인계 완료로 처리된다. | P1 |
| FR-4-04 | **범위 내·외 관리**: 모듈별 계약 수량과 포함 항목을 정의한다. 범위 외 항목은 추가 단가와 발생 조건(예: "Housing 투어 3회 초과 시 회당 ○원")으로 등록한다. | P1 |
| FR-4-05 | **ESRM 연계 데이터 구조**: 계약을 ESRM 표준 페이로드(JSON) 구조로 변환하는 `/api/esrm/contracts/<id>` 내보내기 엔드포인트와 JSON 다운로드 버튼. 스키마는 8.3 참조. 1차는 `MockESRMAdapter`가 수신을 시뮬레이션하고 전송 로그를 저장한다. | P1 |
| FR-4-06 | 계약 변경 이력(금액·범위·기간 변경)을 버전으로 보관한다. | P2 |

### 모듈 5. 고객사 사후 케어 및 상황 업데이트 자동화

| ID | 요구사항 | 우선순위 |
|---|---|---|
| FR-5-01 | **ESRM 동기화**: `MockESRMAdapter`가 케이스(case_id, contract_id, 모듈, 요청일, 처리 상태, 완료일, 범위 내외 여부, 만족도)를 생성·갱신한다. 「지금 동기화」 버튼과 스케줄러(매시)로 실행하고, 동기화 로그를 저장한다. | P1 |
| FR-5-02 | 고객사별 케어 화면: 요청 건수, 처리 중/완료, 완료율, 평균 처리 시간, 업무 이력 타임라인 | P1 |
| FR-5-03 | **계약 대비 이용량 분석**: 모듈별 계약 수량 대비 사용량(%)을 게이지로 표시한다. 80% 이상 주의, 100% 초과 경고. | P1 |
| FR-5-04 | **특이사항 자동 감지** (7.5 참조): 처리 지연, 반복 요청, 범위 외 요청, 이용량 급증, 만족도 하락, 장기 미이용 | P1 |
| FR-5-05 | 특이사항마다 **선제적 케어 방안**을 추천한다 (규칙별 권장 조치 문구). 담당자가 「조치 완료」를 처리하고 메모를 남긴다. | P1 |
| FR-5-06 | **알림**: 계약 만료 D-90/60/30, 후속 연락 예정일, 정기 리포트 제출일(월간: 익월 5영업일, 분기: 분기 종료 후 10영업일), 특이사항 발생. 상단 종 아이콘과 알림 센터에서 확인하고 읽음 처리한다. | P1 |

### 모듈 6. 고객사 성과 및 결과 리포트 자동 생성

| ID | 요구사항 | 우선순위 |
|---|---|---|
| FR-6-01 | 리포트 유형: 월간 / 분기 / 계약 종료. 고객사·기간을 선택하고 「생성」을 누른다. 월간 리포트는 스케줄러가 매월 1일 초안을 자동으로 만든다. | P1 |
| FR-6-02 | KPI 시각화: 서비스 이용 건수, 처리 완료율, 평균 처리 시간, 고객 만족도(5점 척도 평균), 범위 외 요청 비율 | P1 |
| FR-6-03 | 모듈별 이용 추이(최근 12개월 선형 차트)와 **전월(전분기) 대비 증감**(값·%·화살표) | P1 |
| FR-6-04 | **자동 인사이트 도출**: 주요 요청사항 Top 5, 개선 필요 사항(지연·저만족 모듈), 향후 운영 방향(규칙 기반 문장). 담당자가 편집할 수 있다. | P1 |
| FR-6-05 | **PDF 출력·다운로드**: 표지, KPI 요약, 차트(서버 측 이미지 렌더링 또는 차트 PNG 임베드), 인사이트, 부록. 검토·승인 워크플로를 적용한다 (FR-3-07과 동일). | P1 |
| FR-6-06 | 생성한 리포트 목록과 버전, 제출일 기록 | P1 |

### 모듈 7. 추가 영업 및 재계약 기회 자동 발굴

| ID | 요구사항 | 우선순위 |
|---|---|---|
| FR-7-01 | 이용 이력 기반 추가 수요 분석: 미계약 모듈 중 관련 요청이 들어오는 모듈을 찾아낸다. | P1 |
| FR-7-02 | **업셀링**: 같은 범위 외 요청이 최근 3개월에 3회 이상, 또는 모듈 이용률 90% 이상이면 → 모듈 추가나 수량 증액 기회를 생성한다. | P1 |
| FR-7-03 | **크로스셀링**: 무빙(Housing 계약 + 입국·귀임 이벤트), 부동산케어(장기 체류 비중 높음 + Housing 이용). 규칙은 7.6 참조. | P1 |
| FR-7-04 | **재계약 추천**: 만료 D-120부터 재계약 기회를 생성한다. 성과 점수(완료율·만족도·이용률)에 따라 제안 방향(유지 / 확대 / 축소·재구성)을 추천한다. | P1 |
| FR-7-05 | 기회 상세에서 「추가 제안서 생성」을 누르면 모듈 3의 제안서 생성기를 재사용해 추가 제안서·견적을 만든다. | P1 |
| FR-7-06 | 기회 상태: `OPEN → IN_PROGRESS → WON / LOST`. 예상 금액을 집계한다. | P1 |

### 모듈 8. 통합 대시보드

| ID | 요구사항 | 우선순위 |
|---|---|---|
| FR-8-01 | **전 과정 파이프라인 뷰**: BO → 분석 → 큐레이션 → 제안 → 계약 → 케어 → 리포트 → 재계약. 단계별 고객사 수를 표시하고, 클릭하면 해당 목록으로 이동한다. | P1 |
| FR-8-02 | **핵심 지표 카드**: 이번 달 신규 BO 수, 진행 중 영업 건수, 계약 전환율, 누적·이번 분기 계약 금액, 추가 영업 기회 수·예상 금액, 만료 예정 계약 수. 전월 대비 증감도 표시한다. | P1 |
| FR-8-03 | 차트: 월별 신규 BO·계약 추이, 단계별 퍼널, 산업군별 계약 금액, 모듈별 이용 비중 | P1 |
| FR-8-04 | **고객사 360° 뷰**: 한 화면 탭으로 개요 / 발굴 이력 / 분석·큐레이션 / 영업 활동 / 견적·제안 / 계약 / 케어·특이사항 / 리포트 / 기회 | P1 |
| FR-8-05 | **내 업무 패널**: 로그인 사용자의 오늘·이번 주 할 일, 승인 대기 문서, 우선순위 상위 BO. 팀장에게는 담당자별 업무 현황표를 보여준다. | P1 |
| FR-8-06 | **통합 검색·필터**: 고객사명, 산업군, 영업 단계, 계약 상태, 서비스 모듈, 담당자, BO 등급. 조합 필터, 정렬, 페이지네이션, CSV 내보내기 | P1 |

### 공통 기능

| ID | 요구사항 | 우선순위 |
|---|---|---|
| FR-C-01 | 로그인·로그아웃, 역할 기반 메뉴와 버튼 노출 제어 | P1 |
| FR-C-02 | **감사 로그**: 생성·수정·삭제·승인·다운로드 이벤트(사용자, 시각, 대상, 변경 전후 요약) | P1 |
| FR-C-03 | 관리자: 사용자 관리, 서비스 모듈·단가 관리, 산업군·코드 관리, 점수 가중치, 알림 규칙 | P1 |
| FR-C-04 | 모든 목록 화면에 검색, 정렬, 페이지네이션(20건) 적용 | P1 |
| FR-C-05 | 삭제는 소프트 삭제(`is_deleted`)를 기본으로 한다. 관리자만 복구할 수 있다. | P1 |

---

## 7. 규칙 기반 알고리즘 명세

> 모든 가중치와 임계값은 `rule_config` 테이블에 저장해 관리자가 조정할 수 있게 한다. 아래 값은 초기값이다.

### 7.1 BO 점수 (100점)

**A. 서비스 적합성 (40점)**

| 조건 | 점수 |
|---|---|
| 산업군 적합도: IT·반도체·자동차·제약바이오·금융·컨설팅 15 / 제조·유통·에너지 10 / 기타 5 | 0~15 |
| 기업 규모: 대기업 10 / 외국계 지사 10 / 중견 7 / 중소 4 | 0~10 |
| 수요 유형: 외국계 국내 진출 15 / 주재원 파견 13 / 외국인 채용 10 / 해외 진출 8 | 0~15 |

**B. 수요 가능성 (35점)**

| 조건 | 점수 |
|---|---|
| 예상 지원 인원: 50+ 20 / 20~49 15 / 10~19 10 / 5~9 6 / 1~4 3 | 0~20 |
| 최근 6개월 신호 건수: 3건+ 10 / 2건 7 / 1건 4 | 0~10 |
| 기존 거래 이력 없음 5 (신규 개척) / 과거 거래 후 휴면 3 | 0~5 |

**C. 영업 시급성 (25점)**

| 조건 | 점수 |
|---|---|
| 최근 신호 경과일: ≤7일 15 / ≤30일 10 / ≤90일 5 / 그 외 0 | 0~15 |
| 예정 시점(진출일·채용 마감·파견 예정일) ≤3개월 10 / ≤6개월 6 / 그 외 2 | 0~10 |

- 등급: A ≥ 80, B ≥ 60, C ≥ 40, D < 40
- 추천 사유: 항목별 득점률(득점/배점) 상위 3개를 문장으로 표시. 예) "외국계 기업 국내 진출 신호(15/15)"

### 7.2 서비스 모듈 추천 (모듈별 0~100)

| 모듈 | 가산 규칙 (예시) |
|---|---|
| Immigration | Inbound +50, 취업·주재 목적 비중 50%↑ +30, 신규 입국 예정 인원 10↑ +20 |
| Look & Feel Trip | 장기 체류(1년↑) +40, 가족 동반 비중 30%↑ +30, 1인당 예산 상위 +30 |
| Housing | 장기 체류 +40, 「주거 지원」 요구 체크 +40, 인원 10↑ +20 |
| Settle-in | Inbound +40, 가족 동반 +30, 「생활 정착」 요구 +30 |
| Departure | 체류 종료 예정 인원 있음 +50, 계약 기간 내 귀임 예상 +30, 「귀임 지원」 요구 +20 |
| Outbound | Outbound/양방향 +70, 해외 진출·주재원 신호 +30 |
| Hotline | 인원 20↑ +40, 국적 권역 3개↑ +30, 「24시간 지원」 요구 +30 |

- 60점 이상 **추천**, 40~59 **선택 검토**, 40 미만 제외
- 근거 문장은 발동한 규칙의 설명 템플릿을 조합해 만든다.

**패키지 추천 규칙**

| 패키지 | 구성 | 추천 조건 |
|---|---|---|
| 초기정착 3개월 집중 케어 | Immigration + Settle-in + Housing + Hotline(3개월) | 신규 입국 비중 70%↑ 또는 단기 체류 위주 |
| 1년 생활지원 | 3개월 패키지 + Hotline(12개월) + Departure | 장기 체류 비중 50%↑ 그리고 예산 중 이상 |
| 맞춤형 모듈 | 추천 모듈 자유 조합 | 위 조건에 해당하지 않거나 Outbound 위주 |

**타 사업부 연계**

| 서비스 | 조건 |
|---|---|
| 무빙 | Housing 추천 + (Inbound 입국 또는 Departure/Outbound 포함) |
| 부동산케어 | 장기 체류 비중 50%↑ + Housing 추천 + 인원 10↑ |

### 7.3 견적 산출

```
라인 금액 = 단가 × 지원 인원 × 수량 × (월 단위 모듈이면 개월 수)
소계 = Σ 라인 금액
볼륨 할인 = 인원 20↑ 5% / 50↑ 10% / 100↑ 15%
패키지 할인 = 표준 패키지 선택 시 5%
장기 계약 할인 = 24개월↑ 5%
총 할인율 상한 = 25%
공급가 = 소계 × (1 − 총 할인율)
VAT = 공급가 × 10%
합계 = 공급가 + VAT
```

- 단가는 `service_module.unit_price`, 단위는 `unit_type`(`PER_CASE`/`PER_MONTH`/`PER_PERSON`)
- 초기 단가는 가상값으로 시드하고, 관리자가 수정한다.

### 7.4 후속 업무 자동 추천 규칙

| 트리거 | 생성되는 할 일 | 기한 |
|---|---|---|
| BO → QUALIFIED | 첫 접촉 메일 발송 | +2영업일 |
| 단계 → 컨택 | 니즈 파악 미팅 일정 확정 | +5영업일 |
| 단계 → 니즈분석 | 고객사 프로필 입력, 큐레이션 실행 | +3영업일 |
| 제안서 제출 | 피드백 확인 연락 | +5영업일 |
| 활동 후 회신 없음 10일 | 리마인드 메일 | 즉시 |
| 단계 → 협상 | 최종 견적 승인 요청 | +3영업일 |
| 단계 → 수주 | 계약 등록, 인수인계서 생성 | +2영업일 |
| 계약 ACTIVE | 킥오프 미팅, 첫 월간 리포트 일정 | +7영업일 |

### 7.5 특이사항 감지 규칙

| 코드 | 조건 | 심각도 | 권장 조치 |
|---|---|---|---|
| `DELAY` | 처리 중 케이스가 모듈별 SLA(기본 5영업일) 초과 | 높음 | 운영 담당자 확인 요청, 고객사에 진행 상황 안내 |
| `REPEAT` | 같은 고객사·모듈·요청 유형이 30일 내 3회↑ | 중간 | 근본 원인 점검, FAQ·가이드 제공 |
| `OUT_OF_SCOPE` | 범위 외 요청 발생 | 중간 | 추가 비용 안내, 업셀 기회 등록 검토 |
| `USAGE_SURGE` | 이번 달 이용량이 직전 3개월 평균의 150%↑ | 낮음 | 수량 증액 제안 검토 |
| `CSAT_DROP` | 월 만족도 3.5 미만 또는 전월 대비 0.5↓ | 높음 | 팀장 보고, 개선 미팅 |
| `NO_USAGE` | 계약 모듈 60일간 이용 0건 | 낮음 | 이용 안내, 활용 독려 |

### 7.6 업셀·크로스셀·재계약 규칙

- **업셀**: `OUT_OF_SCOPE` 같은 항목 90일 내 3회↑ → "해당 항목 계약 범위 편입" 기회, 예상 금액 = 추가 단가 × 연환산 건수
- **수량 증액**: 모듈 이용률 ≥ 90% → "수량 증액" 기회
- **크로스셀(무빙)**: 최근 90일 내 입국·귀임 케이스 5건↑, 무빙 미계약
- **크로스셀(부동산케어)**: Housing 이용 10건↑, 장기 체류 비중 50%↑, 부동산케어 미계약
- **재계약 성과 점수** = 완료율 × 0.4 + (만족도/5) × 0.4 + min(이용률, 1) × 0.2
  - ≥ 0.85 → **확대 제안** (추천 모듈 추가)
  - 0.65 ~ 0.85 → **유지 제안** (조건 동일, 개선사항 반영)
  - < 0.65 → **재구성 제안** (저이용 모듈 축소, 문제 모듈 개선 계획 포함)

---

## 8. 데이터베이스 설계 (SQLite)

### 8.1 ERD 개요

```
user ─┬─< bo_signal >── client ──< client_profile
      │                   │
      │                   ├──< curation ──< curation_item
      │                   ├──< deal ──< activity
      │                   │       ├──< quote ──< quote_item
      │                   │       └──< document (proposal/email)
      │                   ├──< contract ──< contract_scope
      │                   │          ├──< handover
      │                   │          ├──< esrm_case
      │                   │          └──< report
      │                   ├──< anomaly
      │                   ├──< opportunity
      │                   └──< task
      └──< notification, audit_log
service_module, rule_config, code_table, esrm_sync_log
```

### 8.2 주요 테이블

> 공통 컬럼: `id INTEGER PK`, `created_at`, `updated_at`, `created_by`, `is_deleted`

| 테이블 | 주요 컬럼 |
|---|---|
| `user` | username, password_hash, name, role, team, is_active |
| `client` | client_code(예: `CL-000123`), name, name_normalized, biz_reg_no, industry, size, origin_country, direction, status(`PROSPECT/ACTIVE/CHURNED`), owner_id, bo_score, bo_grade, bo_status, merged_into_id |
| `bo_signal` | client_id, signal_type(`FOREIGN_HIRING/FOREIGN_ENTRY/OVERSEAS_EXPANSION/EXPAT_DISPATCH`), title, background, expected_headcount, expected_date, source_name, source_url, collected_at, raw_json |
| `client_profile` | client_id, headcount_band, avg_stay_months, purpose_mix_json, region_mix_json, budget_band, needs_json, long_stay_ratio, family_ratio, version |
| `service_module` | code(`IMM/LFT/HOU/SET/DEP/OUT/HOT/MOV/REC`), name, division(`RELO/MOVING/REALESTATE`), unit_type, unit_price, sla_days, is_active |
| `curation` | client_id, profile_id, recommended_package, status(`DRAFT/CONFIRMED`), adjust_note |
| `curation_item` | curation_id, module_code, score, level(`RECOMMEND/CONSIDER/EXCLUDE`), rationale, is_selected, is_cross_sell |
| `deal` | deal_code, client_id, stage, expected_amount, probability, owner_id, close_date, lost_reason |
| `activity` | deal_id, client_id, type(`MEETING/CALL/EMAIL/FEEDBACK/PROPOSAL_SUBMIT/NEGOTIATION`), occurred_at, summary, next_action, next_action_date |
| `quote` | deal_id, version, headcount, months, subtotal, discount_rate, supply_amount, vat, total, approval_status |
| `quote_item` | quote_id, module_code, unit_price, qty, headcount, months, line_amount |
| `document` | client_id, deal_id, contract_id, doc_type(`PROPOSAL/EMAIL/HANDOVER/REPORT/UPSELL_PROPOSAL`), sub_type, title, content_json, version, approval_status, reviewer_id, reviewed_at, review_comment |
| `contract` | contract_code(예: `CT-2026-0012`), client_id, deal_id, start_date, end_date, amount, headcount, sales_owner_id, ops_owner_id, client_dept, payment_terms, status, esrm_synced_at |
| `contract_scope` | contract_id, module_code, in_scope, contracted_qty, unit, extra_unit_price, extra_condition |
| `handover` | contract_id, document_id, ops_owner_id, confirmed, confirmed_at |
| `esrm_case` | case_id(예: `CS-...`), contract_id, client_id, module_code, request_type, requested_at, status(`OPEN/IN_PROGRESS/DONE/CANCELLED`), completed_at, in_scope, csat |
| `esrm_sync_log` | direction(`IN/OUT`), entity, count, status, message, synced_at |
| `anomaly` | client_id, contract_id, rule_code, severity, detail, recommendation, status(`OPEN/RESOLVED`), resolved_note |
| `report` | client_id, contract_id, period_type(`MONTHLY/QUARTERLY/FINAL`), period_start, period_end, kpi_json, insight_json, document_id, submitted_at |
| `opportunity` | client_id, contract_id, opp_type(`UPSELL/CROSS_SELL/RENEWAL/ADD_ON`), module_code, rationale, expected_amount, direction(`EXPAND/KEEP/RESTRUCTURE`), status, owner_id |
| `task` | client_id, deal_id, contract_id, title, due_date, assignee_id, source(`AUTO/MANUAL`), rule_code, status |
| `notification` | user_id, type, title, link, is_read, scheduled_for |
| `rule_config` | key, value, description |
| `audit_log` | user_id, action, entity, entity_id, diff_json, ip, at |

- 인덱스: `client(name_normalized)`, `client(biz_reg_no)`, `esrm_case(contract_id, requested_at)`, `deal(stage, owner_id)`, `contract(end_date, status)`
- 외래키 활성화: `PRAGMA foreign_keys=ON`

### 8.3 ESRM 연계 페이로드 (내보내기 표준)

```json
{
  "schema_version": "1.0",
  "contract_id": "CT-2026-0012",
  "client_id": "CL-000123",
  "period": {"start": "2027-01-01", "end": "2027-12-31"},
  "headcount": 25,
  "amount": {"supply": 120000000, "vat": 12000000, "currency": "KRW"},
  "owners": {"sales_user_id": "U-003", "ops_user_id": "U-011"},
  "scope": [
    {"module": "IMM", "in_scope": true, "qty": 25, "unit": "PER_PERSON"},
    {"module": "HOU", "in_scope": true, "qty": 75, "unit": "PER_CASE",
     "extra": {"unit_price": 300000, "condition": "인당 3회 초과 시"}}
  ],
  "sla": {"default_days": 5},
  "exported_at": "2026-12-07T10:00:00+09:00"
}
```

- 개인 식별 정보(성명, 연락처, 여권번호 등) 필드는 **두지 않는다.**
- 수신 케이스 데이터도 `case_id`, `contract_id`, 모듈, 상태, 일시, 만족도 등 비식별 항목만 받는다.

---

## 9. 화면 설계

### 9.1 공통 레이아웃

- 좌측 사이드바(접기 가능): 대시보드 / BO 발굴 / 고객사 / 큐레이션 / 영업 파이프라인 / 계약 / 고객사 케어 / 리포트 / 추가 영업 기회 / 관리자
- 상단 바: 통합 검색, 알림 종(미읽음 배지), 사용자 메뉴
- 디자인: 화이트 배경, 네이비(#1F3A5F) 계열 포인트 컬러, 카드형 레이아웃, 상태 배지 색상 통일
- 저장, 승인, 삭제 등 모든 액션 후 토스트 메시지. 삭제·승인은 확인 모달을 거친다.
- 해상도 1366px 이상 기준 반응형

### 9.2 화면 목록

| ID | 화면 | 주요 구성 요소 |
|---|---|---|
| SCR-01 | 로그인 | 아이디, 비밀번호 |
| SCR-02 | 통합 대시보드 | KPI 카드 6~8개, 파이프라인 바, 차트 4종, 내 업무, 우선순위 BO Top 10 |
| SCR-03 | BO 목록 | 필터(유형·산업·등급·상태·담당), 점수 정렬, 「수집 실행」, CSV 업로드·다운로드, 중복 후보 배지 |
| SCR-04 | BO 상세 | 점수 분해 차트, 추천 사유, 신호 이력 타임라인, 상태 변경, 담당자 배정, 「고객사로 전환」 |
| SCR-05 | 중복 관리 | 후보 쌍 비교 테이블, 병합 / 별개 처리 |
| SCR-06 | 고객사 360° | 탭 9개 (FR-8-04) |
| SCR-07 | 고객사 프로필·분석 | 입력 폼, 분석 결과 카드 |
| SCR-08 | 서비스 큐레이션 | 모듈별 점수 바·근거, 패키지 3종 비교표, 타 사업부 연계 카드, 선택 조정, 「확정」 |
| SCR-09 | 영업 파이프라인 | 칸반(드래그 앤 드롭), 리스트 전환 |
| SCR-10 | 딜 상세 | 활동 타임라인·등록, 할 일, 견적 버전, 문서 목록 |
| SCR-11 | 견적 편집기 | 모듈 라인 편집, 실시간 합계 계산, 버전 저장, 승인 요청 |
| SCR-12 | 문서 편집기 (제안서·메일) | 섹션별 편집, 미리보기, 승인 요청·승인·반려, PDF·.eml 다운로드 |
| SCR-13 | 승인 대기함 | 팀장용 검토 목록, 일괄 처리 |
| SCR-14 | 계약 목록·상세 | 계약 정보, 범위 내외 테이블, 변경 이력, ESRM 내보내기 |
| SCR-15 | 인수인계서 | 자동 생성 문서, 운영 담당자 확인 버튼 |
| SCR-16 | 고객사 케어 | 동기화 버튼, KPI, 이용량 게이지, 케이스 목록, 특이사항 리스트·조치 |
| SCR-17 | 리포트 | 생성 폼, 목록, 미리보기(차트), 인사이트 편집, PDF 다운로드 |
| SCR-18 | 추가 영업 기회 | 유형별 목록, 상세 근거, 「추가 제안서 생성」 |
| SCR-19 | 알림 센터 | 목록, 읽음 처리, 링크 이동 |
| SCR-20 | 관리자 | 사용자, 서비스 모듈·단가, 규칙 가중치, 코드, 감사 로그 조회 |

---

## 10. URL / API 명세 (주요)

| Method | URL | 설명 |
|---|---|---|
| GET/POST | `/login`, `/logout` | 인증 |
| GET | `/` | 대시보드 |
| GET | `/bo` | BO 목록 (쿼리: q, type, industry, grade, status, owner, page) |
| POST | `/bo/collect` | Mock 수집 실행 |
| POST | `/bo/upload` | CSV 업로드 |
| GET/POST | `/bo/<id>`, `/bo/<id>/edit` | 상세·수정 |
| POST | `/bo/<id>/convert` | 고객사 전환 |
| GET | `/bo/duplicates` | 중복 후보 |
| POST | `/bo/duplicates/merge` | 병합 |
| POST | `/bo/rescore` | 전체 재계산 |
| GET | `/clients/<id>` | 고객사 360° |
| GET/POST | `/clients/<id>/profile` | 프로필 입력·분석 |
| POST | `/clients/<id>/curation/run` | 큐레이션 실행 |
| POST | `/curations/<id>/confirm` | 확정 |
| GET | `/deals` | 파이프라인 |
| POST | `/api/deals/<id>/stage` | 단계 변경 (칸반, JSON) |
| POST | `/deals/<id>/activities` | 활동 등록 |
| POST | `/deals/<id>/quotes` | 견적 생성 |
| POST | `/api/quotes/calc` | 견적 실시간 계산 (JSON) |
| POST | `/deals/<id>/documents/generate` | 제안서·메일 생성 (type 파라미터) |
| POST | `/documents/<id>/request-review`, `/approve`, `/reject` | 승인 워크플로 |
| GET | `/documents/<id>/pdf`, `/documents/<id>/eml` | 다운로드 |
| POST | `/deals/<id>/win` | 수주 → 계약 초안 |
| GET/POST | `/contracts`, `/contracts/<id>` | 계약 |
| POST | `/contracts/<id>/handover` | 인수인계서 생성 |
| POST | `/handovers/<id>/confirm` | 인수인계 확인 |
| GET | `/api/esrm/contracts/<id>` | ESRM 페이로드 (JSON) |
| POST | `/esrm/sync` | ESRM 동기화 실행 |
| GET | `/care/<client_id>` | 케어 화면 |
| POST | `/anomalies/<id>/resolve` | 조치 완료 |
| POST | `/reports/generate` | 리포트 생성 |
| GET | `/reports/<id>/pdf` | PDF |
| POST | `/opportunities/scan` | 기회 스캔 실행 |
| POST | `/opportunities/<id>/proposal` | 추가 제안서 생성 |
| GET | `/api/dashboard/metrics` | 대시보드 지표 (JSON) |
| GET | `/search` | 통합 검색 |
| GET | `/export/<entity>.csv` | CSV 내보내기 |
| GET/POST | `/admin/...` | 관리자 기능 |

- JSON API 응답 형식: `{"ok": true, "data": {...}}` / `{"ok": false, "error": "메시지"}`
- 모든 POST에 CSRF 토큰을 적용한다.

---

## 11. 가상 데이터(Mock) 정책

| 항목 | 시드 규모 |
|---|---|
| 사용자 | 관리자 1, 팀장 1, 영업 4, 운영 3, 조회 1 |
| BO 신호 | 300건 (4개 유형 분포, 일부 의도적 중복 30건) |
| 고객사 | 120개 (잠재 90, 계약 25, 이탈 5) |
| 딜 | 60건 (전 단계 분포) |
| 계약 | 30건 (만료 임박 5건 포함) |
| ESRM 케이스 | 최근 18개월 약 4,000건 (지연·반복·범위 외·만족도 하락 시나리오 포함) |
| 서비스 모듈 | 9종 (릴로 7 + 무빙 + 부동산케어), 가상 단가 |

- 기업명은 **가상 기업명**(예: "한빛테크놀로지(가상)", "Nordwind Korea(가상)")으로 만들고, 실존 기업명은 쓰지 않는다.
- `scripts/seed_mock.py --reset`으로 언제든 초기화할 수 있다. 난수 시드를 고정해 결과를 재현할 수 있게 한다.
- Mock 어댑터는 실제 API 응답 형식을 흉내 낸 JSON을 반환해, 2차에서 어댑터만 교체하면 되도록 한다.

---

## 12. 보안 및 비기능 요구사항

### 12.1 보안·개인정보

| ID | 요구사항 |
|---|---|
| NFR-S-01 | 개인정보(임직원 성명, 연락처, 여권·외국인등록번호, 주소 등)를 저장하는 필드를 만들지 않는다. 입력 폼과 CSV 업로드에서도 해당 컬럼은 거부한다. |
| NFR-S-02 | 식별자는 고객사 ID, 계약 ID, 케이스 ID만 사용한다. 인원 관련 값은 집계(수·비율·구간)로만 다룬다. |
| NFR-S-03 | 비밀번호 해시, 세션 쿠키 `HttpOnly`·`SameSite=Lax`, CSRF 보호, 로그인 5회 실패 시 10분 잠금 |
| NFR-S-04 | 역할 기반 접근 제어를 서버 측 데코레이터로 강제한다 (화면 숨김만으로 처리하지 않는다). |
| NFR-S-05 | 모든 SQL은 ORM 또는 파라미터 바인딩을 쓴다. Jinja2 자동 이스케이프를 유지한다. |
| NFR-S-06 | 자동 생성 산출물은 승인 전 외부 활용(최종 PDF, 제출 처리)을 시스템에서 차단한다. |
| NFR-S-07 | 감사 로그는 수정·삭제할 수 없다 (관리자도 조회만 가능). |
| NFR-S-08 | `SECRET_KEY` 등 비밀값은 환경변수나 `.env`로 관리하고, 저장소에 커밋하지 않는다. |

### 12.2 성능·품질

| ID | 요구사항 |
|---|---|
| NFR-P-01 | 목록·대시보드 응답 2초 이내 (시드 데이터 기준) |
| NFR-P-02 | PDF 생성 10초 이내 |
| NFR-Q-01 | 핵심 서비스(점수, 중복, 큐레이션, 견적, 감지, 기회)의 단위 테스트 커버리지 80% 이상 |
| NFR-Q-02 | 모든 버튼과 폼이 실제로 동작하고, 입력·수정 데이터가 SQLite에 저장된다 (더미 버튼 금지). |
| NFR-Q-03 | 오류 시 사용자 친화 메시지를 보여주고, 서버에는 스택트레이스를 로그로 남긴다 (`logs/app.log`, 일 단위 로테이션). |
| NFR-O-01 | 설치·실행: `pip install -r requirements.txt` → `python scripts/init_db.py` → `python scripts/seed_mock.py` → `python app.py` |
| NFR-O-02 | DB 백업: 관리자 화면의 「DB 백업」 버튼으로 `backups/relo_YYYYMMDD_HHMM.db`를 만든다. |

---

## 13. 검수 기준 (Acceptance Criteria)

| # | 시나리오 | 기대 결과 |
|---|---|---|
| AC-01 | 「수집 실행」 클릭 | 신규 신호가 저장되고, 점수·등급이 계산되며, 중복 후보가 표시된다. |
| AC-02 | 중복 후보 병합 | 신호 이력이 대표 고객사로 합쳐지고, 원본은 `merged_into_id`로 연결된다. |
| AC-03 | 가중치 변경 후 재계산 | 모든 BO 점수와 순위가 바뀐다. |
| AC-04 | 고객사 프로필 입력 → 큐레이션 실행 | 7개 모듈 점수와 근거, 패키지 3종 비교, 연계 서비스가 표시된다. |
| AC-05 | 견적 편집기에서 인원·기간 변경 | 합계가 즉시 다시 계산되고, 저장하면 새 버전이 생긴다. |
| AC-06 | 제안서 생성 → 승인 요청 → 팀장 승인 | 승인 전에는 워터마크가 있는 PDF만 받을 수 있고, 승인 후 최종 PDF를 받을 수 있다. |
| AC-07 | 칸반에서 「제안」으로 이동 | 단계가 저장되고, 후속 할 일이 자동으로 생성된다. |
| AC-08 | 수주 처리 | 계약 초안과 인수인계서가 생성되고, 운영 담당자에게 알림이 간다. |
| AC-09 | ESRM 내보내기 | 8.3 스키마의 JSON이 반환되고 전송 로그가 저장된다. |
| AC-10 | ESRM 동기화 | 케이스가 갱신되고, 특이사항 규칙 6종이 감지되며 권장 조치가 표시된다. |
| AC-11 | 계약 만료 D-90 도달 (날짜 시뮬레이션) | 알림과 재계약 기회가 생성된다. |
| AC-12 | 월간 리포트 생성 | KPI·차트·전월 대비·인사이트가 포함된 PDF를 받을 수 있다. |
| AC-13 | 기회 스캔 | 업셀·크로스셀·재계약 기회가 근거·예상 금액과 함께 생성되고, 추가 제안서를 만들 수 있다. |
| AC-14 | 대시보드 필터 (산업군 + 계약 상태 + 모듈) | 결과가 정확히 필터링되고 CSV로 내보낼 수 있다. |
| AC-15 | VIEWER 계정으로 수정 URL 직접 호출 | 403이 반환된다. |
| AC-16 | 개인정보 컬럼이 포함된 CSV 업로드 | 업로드가 거부되고 안내 메시지가 나온다. |

---

## 14. 개발 일정 (안)

| 단계 | 기간 | 산출물 |
|---|---|---|
| 1. 설계 확정 | 1주 | 상세 화면 정의, DB 스키마 확정, 규칙 값 확정 |
| 2. 기반 구축 | 1주 | 프로젝트 골격, 인증·권한, 공통 레이아웃, 시드 스크립트 |
| 3. 모듈 1·2 | 2주 | BO 발굴·점수·중복, 프로필·큐레이션 |
| 4. 모듈 3·4 | 2주 | 파이프라인, 견적, 문서 생성·승인, 계약, 인수인계, ESRM 내보내기 |
| 5. 모듈 5·6 | 2주 | ESRM Mock 동기화, 특이사항, 알림, 리포트·PDF |
| 6. 모듈 7·8 | 1.5주 | 기회 발굴, 통합 대시보드, 검색·필터 |
| 7. 테스트·안정화 | 1.5주 | 검수 시나리오 수행, 버그 수정, 사용자 매뉴얼 |
| **합계** | **약 11주** | |

**2차 고도화 (별도)**: 승인된 채용·뉴스 API와 실제 ESRM API 어댑터 교체, 메일 발송 연동, PostgreSQL 이전 검토, 생성형 AI 기반 문안 고도화

---

## 15. 부록 — 코드 테이블

**서비스 모듈**

| 코드 | 명칭 | 사업부 | 기본 단위 |
|---|---|---|---|
| IMM | Immigration (비자·체류 행정) | 릴로 | PER_PERSON |
| LFT | Look & Feel Trip (사전 답사) | 릴로 | PER_CASE |
| HOU | Housing (주거 탐색) | 릴로 | PER_CASE |
| SET | Settle-in (초기 정착) | 릴로 | PER_PERSON |
| DEP | Departure (귀임·출국 정리) | 릴로 | PER_PERSON |
| OUT | Outbound (해외 파견 지원) | 릴로 | PER_PERSON |
| HOT | Hotline (생활 상담) | 릴로 | PER_MONTH |
| MOV | 무빙 (이사) | 무빙사업부 | PER_CASE |
| REC | 부동산케어 | 부동산사업부 | PER_CASE |

**영업 단계**: `LEAD`(리드) → `CONTACT`(컨택) → `NEEDS`(니즈분석) → `PROPOSAL`(제안) → `NEGOTIATION`(협상) → `WON`(수주) / `LOST`(실주)

**BO 신호 유형**: `FOREIGN_HIRING`(외국인 채용), `FOREIGN_ENTRY`(외국계 국내 진출), `OVERSEAS_EXPANSION`(국내기업 해외 진출), `EXPAT_DISPATCH`(주재원 파견)

**산업군**: IT/SW, 반도체·전자, 자동차·모빌리티, 제약·바이오, 금융, 컨설팅·전문서비스, 제조, 유통·소비재, 에너지·화학, 기타

**기업 규모**: 대기업, 중견기업, 중소기업, 외국계 지사, 스타트업

---

*본 문서의 단가, 가중치, 임계값은 모두 초기 가정값이며 설계 확정 단계에서 릴로사업팀과 협의해 조정한다.*
