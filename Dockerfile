# syntax=docker/dockerfile:1
# Mercant API / worker image. One image, two entry points (API default; worker via command).

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --no-install-project
COPY app ./app
COPY workers ./workers
COPY migrations ./migrations
COPY scripts ./scripts
COPY alembic.ini ./

FROM python:3.12-slim AS runtime
RUN groupadd --system --gid 10001 mercant && useradd --system --uid 10001 --gid mercant mercant
WORKDIR /srv
COPY --from=build --chown=mercant:mercant /srv /srv
ENV PATH="/srv/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER mercant
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz')" || exit 1
# Bounded keep-alive and graceful shutdown (ECS stopTimeout should exceed this).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", \
     "--timeout-keep-alive", "5", "--timeout-graceful-shutdown", "25"]
