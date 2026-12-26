FROM python:3.12-slim-bookworm AS builder

WORKDIR /build

COPY pyproject.toml README.md ./
COPY app ./app

RUN python -m venv /opt/venv \
    && /opt/venv/bin/python -m pip install --no-cache-dir .


FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    TRUSTED_PROXY_COUNT=1 \
    HYRIVER_CACHE_NAME=/tmp/hyriver/aiohttp_cache.sqlite \
    HYRIVER_CACHE_NAME_HTTP=/tmp/hyriver/http_cache.sqlite

RUN apt-get update \
    && apt-get install --yes --no-install-recommends libexpat1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app \
    && install --directory --owner=app /tmp/hyriver

WORKDIR /service

COPY --from=builder /opt/venv /opt/venv
COPY app ./app
COPY notebooks ./notebooks

USER app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header", "--no-access-log"]
