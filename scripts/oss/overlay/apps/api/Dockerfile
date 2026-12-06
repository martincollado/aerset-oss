# Aerset API, Community edition (AGPL-3.0-or-later). FastAPI + Granian.
#
# Build context is the REPOSITORY ROOT:  docker build -f apps/api/Dockerfile -t aerset-api .
#
# This file replaces apps/api/Dockerfile of the private tree in the public cut (scripts/oss_cut.py,
# scripts/oss/overlay): it has no `aerset_cloud` (billing, Stripe) and no dev stage, and the bases are
# pinned by tag AND digest of the multi-arch index. `test_oss_dockerfiles.py` (private tree) keeps its
# COPY lines in step with the original.

# ---------------------------------------------------------------- builder ---
FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_NO_CACHE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# zstandard (pulled in by `langsmith`) publishes no cp315 wheel yet, so `uv sync` compiles it. This
# stage only: the runtime stage copies /app and carries neither gcc nor its headers.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY packages/shared-domain ./packages/shared-domain
COPY apps/api ./apps/api

# --frozen: fail instead of re-resolving. --no-dev: no pytest/ruff. --package: only the API member.
RUN uv sync --frozen --no-dev --package aerset-api

# ---------------------------------------------------------------- runtime ---
FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS runtime

# This image carries no `aerset_cloud`: it must boot as the Community edition, and it refuses to start
# if the registry says anything else (ADR-065).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    AERSET_EDITION_EXPECTED=community

RUN groupadd --gid 1001 app \
    && useradd --uid 1001 --gid 1001 --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /var/lib/aerset/documents /var/lib/aerset/media \
    && chown 1001:1001 /var/lib/aerset/documents /var/lib/aerset/media

WORKDIR /app

# The venv holds editable installs pointing at /app/apps/api/src and /app/packages/shared-domain/src,
# so the whole tree is copied at the same path. alembic/ and alembic.ini stay for the migration job.
COPY --from=builder --chown=1001:1001 /app /app

# pip is not needed at run time (`uv sync` filled /app/.venv in the builder). The base image bundles pip
# with its own vendored copies: setuptools 70.3.0 (pkg_resources, HIGH CVE-2025-47273, fixed in 78.1.1),
# urllib3 2.7.0 (HIGH CVE-2026-97687/97689, fixed in 2.8.0) and msgpack 1.1.2 (HIGH). They are not in
# uv.lock (which pins urllib3 2.8.0 for the app), so there is nothing to bump: the package manager goes.
RUN rm -rf /usr/local/lib/python3.15/site-packages/pip /usr/local/lib/python3.15/site-packages/pip-*.dist-info \
        /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.15

USER 1001

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).status == 200 else 1)"

CMD ["granian", "--interface", "asgi", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "2", "--runtime-threads", "4", "aerset_api.main:app"]
