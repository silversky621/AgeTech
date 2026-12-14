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

아직 개인 서버를 연결하지 않았다. GitHub Actions의 배포(`backend-ci.yml`의 `deploy`)와
자료 갱신(`data-refresh.yml`)은 저장소 변수 `AGETECH_CD_ENABLED=true`일 때만 실행된다.
서버를 붙일 때는 `deploy/README.md`와 `deploy/configure-github.py`(`--host`·`--user`·`--directory` 필수)를 따른다.
DB 백업을 먼저 하고, API 실패 시 이전 이미지로만 되돌리며 DB를 자동으로 되돌리지 않는다.
