FROM ghcr.io/astral-sh/uv:0.13.7 AS uv
FROM python:3.12-slim-bookworm AS dependencies
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
WORKDIR /opt/agetech
COPY pyproject.toml uv.lock README.md ./
COPY src/data ./src/data
RUN uv sync --locked --extra embed --no-dev

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/models \
    PYTHONPATH=/opt/agetech/src/data PATH=/opt/agetech/.venv/bin:$PATH
WORKDIR /opt/agetech
RUN groupadd --gid 10001 agetech && useradd --uid 10001 --gid agetech --no-create-home agetech \
    && mkdir /models && chown 10001:10001 /models
COPY --from=dependencies /opt/agetech/.venv ./.venv
COPY src/data ./src/data
USER 10001:10001
CMD ["python", "-m", "agetech_data.rag.serve", "--host", "0.0.0.0"]
