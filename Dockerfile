# syntax=docker/dockerfile:1
# ────────────────────────────  Stage 1 ─ Builder  ────────────────────────────
FROM python:3.14.11-slim-trixie@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76 AS builder

COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f /uv /bin/uv

ENV UV_CACHE_DIR=/cache/uv \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/app

WORKDIR /build
COPY pyproject.toml README.md ./
COPY appkit_vault ./appkit_vault

RUN --mount=type=cache,id=uv-cache-uid0,target=/cache/uv \
    uv venv /app \
    && uv pip install --python /app/bin/python .

# ───────────────────────────  Stage 2 ─ Runtime  ────────────────────────────
FROM python:3.14.11-slim-trixie@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76 AS final

ENV PATH="/app/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    VAULT_IN_CONTAINER=1 \
    VAULT_DATA_DIR=/data \
    VAULT_KEYS_DIR=/keys \
    VAULT_CERTS_DIR=/certs

# New named volumes take over the owner and mode of these folders.
RUN groupadd --system --gid 10001 vault \
    && useradd --system --uid 10001 --gid vault --no-create-home \
        --shell /usr/sbin/nologin vault \
    && mkdir /data /keys /certs \
    && chown vault:vault /data /keys /certs \
    && chmod 700 /data /keys \
    && chmod 755 /certs

COPY --from=builder /app /app

USER vault
EXPOSE 8443

HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=3 \
    CMD ["appkit-vault", "healthcheck"]

# 0.0.0.0 inside the container only; publish it with -p 127.0.0.1:8443:8443.
CMD ["appkit-vault", "serve", "--host", "0.0.0.0"]
