FROM ghcr.io/astral-sh/uv:0.13.7 AS uv

FROM python:3.12-slim-bookworm AS dependencies
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
WORKDIR /opt/agetech
COPY pyproject.toml README.md ./
WORKDIR /opt/agetech/src/backend
COPY src/backend/pyproject.toml src/backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-install-package agetech

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/opt/agetech/src/data \
    PATH=/opt/agetech/src/backend/.venv/bin:$PATH
WORKDIR /opt/agetech/src/backend
RUN groupadd --gid 10001 agetech \
    && useradd --uid 10001 --gid agetech --no-create-home agetech
COPY --from=dependencies /opt/agetech/src/backend/.venv ./.venv
COPY src/backend/app ./app
COPY docs/data/sql/rag_search.sql /opt/agetech/docs/data/sql/rag_search.sql
COPY src/backend/alembic ./alembic
COPY src/backend/alembic.ini ./alembic.ini
COPY src/data/agetech_data /opt/agetech/src/data/agetech_data
COPY src/frontend/assets/data/recipe_corrections.json /opt/agetech/src/frontend/assets/data/recipe_corrections.json
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=10s --start-period=15s --retries=6 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready', timeout=8).close()"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--no-access-log"]
