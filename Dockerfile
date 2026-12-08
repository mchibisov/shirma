# syntax=docker/dockerfile:1

# Этап 1: зависимости из uv.lock в виртуальное окружение /app/.venv.
FROM python:3.13-slim-trixie AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project

# Этап 2: итоговый образ без uv, без исходников тестов и документации.
FROM python:3.13-slim-trixie AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    HOME=/tmp \
    GIGACHAT_CA_BUNDLE_FILE=/app/certs/russian_trusted_root_ca.pem

RUN groupadd --system --gid 10001 shirma \
 && useradd --system --uid 10001 --gid shirma --home-dir /nonexistent --shell /usr/sbin/nologin shirma

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
# Код и certs/ принадлежат root и доступны на чтение: приложение их не меняет.
COPY . /app

USER shirma

EXPOSE 8000

ENTRYPOINT ["/bin/sh", "/app/docker/entrypoint.sh"]
CMD ["gunicorn", \
     "--bind", "0.0.0.0:8000", \
     "--worker-class", "gthread", \
     "--workers", "2", \
     "--threads", "8", \
     "--timeout", "60", \
     "shirma:create_app()"]
