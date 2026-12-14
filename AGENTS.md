# AGENTS.md

개인 저장소다. 큰 변경은 작업 브랜치와 PR로 나누고, 변경에 맞는 시험을 돌린 뒤 반영한다.
비밀값(`.env`, API 키, 카카오 키, 안드로이드 서명 키), 로컬 DB, `data/` 아래 수집·가공 자료, 빌드 결과는 커밋하지 않는다.

## Testing

- Data: from the root, run `uv run --locked pytest -q`.
- Backend: in `src/backend`, run `uv run --locked ruff check app tests`,
  `uv run --locked ruff format --check app tests`, and
  `RUN_DB_TESTS=1 uv run --locked pytest -q` against a test PostgreSQL database.
- Deployment helpers: from the root, run
  `uv run --project src/backend --locked pytest -q deploy/test_*.py`.
- Deployment integration: see `deploy/README.md`; run only against a fresh,
  disposable Compose project. Never target a shared or production database.

## Deploy

개인 서버(Oracle Cloud ARM, `linux/arm64`)에 배포되어 있다. 배포 폴더 `/home/ubuntu/AgeTech`,
Compose 프로젝트 `agetech-server`, API는 서버 `127.0.0.1:18081`이며 Cloudflare 터널로
`https://agetech-api.jaychoi.dev`에 공개한다(예전 주소 `agetech.jaychoi.dev`도 당분간 같은 API —
이미 설치된 앱용이며, 나중에 앱 소개·개인정보처리방침 페이지 자리로 쓴다). 같은 서버의 다른 서비스는 건드리지 않는다.

- 자동 배포: `backend-ci.yml`의 `deploy`(main 반영 시)와 자료 갱신 `data-refresh.yml`(매일 03:17 KST)은
  저장소 변수 `AGETECH_CD_ENABLED=true`일 때 실행되며 지금 켜져 있다. 배포 대상·SSH 키는 GitHub
  `development` 환경에 있고, 서버 `.env`는 서버에만 둔다. 설정을 바꿀 때는 `deploy/README.md`와
  `deploy/configure-github.py`(`--host`·`--user`·`--directory` 필수)를 따른다.
- 질문 임베딩 이미지 `agetech-embedding:local`은 서버에서 `deploy/embedding.Dockerfile`로 직접 빌드하며,
  자동 배포가 다시 빌드하지 않는다.
- 관리자 웹(`src/admin`)은 Cloudflare Workers(`https://agetech-admin.jaychoi.dev`, 앞에 Cloudflare Access)가 빌드·배포하고,
  `/api/v1/*`만 Worker가 위 주소로 넘긴다(`src/admin/wrangler.jsonc`, `src/admin/worker/index.js`).
- 배포 상태: `gh run list --workflow backend-ci.yml --branch main --limit 3`.
  서버 상태: 서버에서 `curl --fail http://127.0.0.1:18081/api/v1/health/ready`.
- DB 백업을 먼저 하고, API 실패 시 이전 이미지로만 되돌리며 DB를 자동으로 되돌리지 않는다.
