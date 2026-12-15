# 오늘동행 — 혼자 사는 어르신의 식단·복지 도우미

오늘동행은 혼자 사는 어르신이 매일의 식사와 필요한 복지를 한 앱에서 확인하도록 돕는 Android 앱입니다. 공공데이터를 그대로 보여 주지 않고 서로 연결·검증해서 근거로 답하고, 큰 글씨와 읽어주기로 혼자서도 쓸 수 있게 했습니다.

## 주요 기능

| 기능 | 내용 |
| --- | --- |
| 식단 추천 | 건강 상태·피해야 할 재료에 맞춘 하루 식단과 추천 이유, 끼니 하나만 바꾸기, 장보기 목록 |
| 식사 기록 | 사진으로 음식 후보를 찾고 이용자가 음식·양을 확인한 뒤, 식품영양성분DB로 영양 계산 |
| AI 도우미 | 복지·요리 질문에 공공자료를 검색(RAG)해 출처 번호와 함께 답하고, 근거가 부족하면 확인하기 어렵다고 안내 |
| 복지·급식소 | 지역 복지 사업 추천·저장, 무료급식소·경로식당 찾기, 안내문 사진 글자 읽어주기 |
| 놀이터 | 기억력·순서 맞추기 게임, 공식기관 건강 영상 |
| 관리자 웹 | 자료 품질 검수·수집 재시도·게시 관리·이용 현황 |

## 설치

Android 휴대폰에서 [최신 릴리스](https://github.com/silversky621/AgeTech/releases/latest)의 `agetech.apk`를 내려받아 설치합니다. 플레이 스토어를 거치지 않는 앱이라 설치할 때 '출처를 알 수 없는 앱' 허용이 필요합니다. 자세한 순서는 릴리스 설명에 있습니다.

## 사용하는 공공데이터

식품안전나라 조리식품 레시피, 농식품정보누리(EPIS) 한식 레시피, 식품영양성분DB, 복지로 중앙부처·지자체 복지서비스, 전국 무료급식소, 농촌진흥청 이달의 식재료. 정기적으로 다시 받아 검증한 뒤에만 반영하고, 실패하면 이전 자료를 유지합니다.

## 평가 (2026-12-06 운영 서버 기준)

- 복지·요리 질문 38개를 서버와 같은 방식으로 검색: 모든 질문에서 정답 자료가 상위 5개 안
- 운영 서버 AI의 복지 설명 16건: 모두 정답 사업 인용, 맞음 12 · 일부 맞음 4 · 틀림 0
- 식단 추천 42회 요청·210개 추천: 알레르기·제외 재료 위반 0건, 고혈압 조건 추천의 나트륨 밀도 중앙값이 전체 레시피보다 약 30% 낮음
- 식약처 레시피 88건의 원천 열량이 2배 이상 어긋나서, 재료를 식품영양성분DB에 연결해 1,381건의 영양을 직접 계산

자세한 방법과 한계는 [데이터·추천·RAG·영양 평가](docs/평가/데이터_추천_RAG_영양_평가.md)에 있습니다.

## 기술 스택

| 영역 | 기술 |
| --- | --- |
| 앱 | Flutter (Android) · 카카오 로그인 · 기기 TTS |
| 백엔드 | Python 3.12 · FastAPI · PostgreSQL 16 + pgvector · Alembic |
| 데이터·RAG | Python · uv · KURE-v1 임베딩 · 공공데이터 수집·검증·영양 매핑 파이프라인 |
| AI | Google Gemini API(대화·사진·서류 글자 읽기) |
| 관리자 웹 | React · TypeScript · Vite |
| 배포 | Docker Compose · GitHub Actions · Cloudflare(터널·Workers·Access) |

## 폴더 구조

```text
AgeTech/
├── src/
│   ├── frontend/          # Flutter Android 앱
│   ├── backend/           # FastAPI 서버·DB 적재·AI·RAG 검색
│   ├── data/agetech_data/ # 공공데이터 수집·검증·영양 매핑·RAG 색인·평가
│   └── admin/             # 관리자 웹
├── deploy/                # Docker Compose 배포·백업·롤백·자료 갱신 스크립트
├── docs/                  # 설계·데이터 계약·평가 보고서
├── tests/                 # 데이터 파이프라인 시험
└── data/                  # 수집·가공 데이터 (Git 제외)
```

## 시작하기

```bash
git clone https://github.com/silversky621/AgeTech.git
cd AgeTech
cp .env.example .env      # 공공데이터 인증키는 .env에만 넣고 커밋하지 않습니다
uv sync
uv run pytest
uv run python -m agetech_data.refresh
```

- 백엔드·DB: [src/backend/README.md](src/backend/README.md)
- 앱: [src/frontend/README.md](src/frontend/README.md)
- 관리자 웹: [src/admin/README.md](src/admin/README.md)
- 배포: [deploy/README.md](deploy/README.md) — 개인 서버에서 운영합니다. main에 합치면 자동으로 배포하고, 공공데이터는 매일 새벽 다시 받습니다.

## 앞으로

- 앱 소개·개인정보처리방침 페이지
- 복지 나이 조건 검수 마치기. 애매한 지원 대상 글은 매일 밤 AI가 나이 조건을 정리하고(하루 최대 250건), 관리자 웹에서 승인한 것만 추천에 씁니다. 승인 전에는 지금처럼 나이가 분명히 안 맞을 때만 빼고, 애매하면 확인 안내를 붙여 보여 줍니다.
- 실제 어르신 사용 검증 확대
