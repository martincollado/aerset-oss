# Aerset assistant, Community edition (AGPL-3.0-or-later): the model's tool loop as its own service
# (ADR-057). It reads with a SELECT-only database role and calls a model provider.
#
# Build context is the REPOSITORY ROOT:  docker build -f apps/agent/Dockerfile -t aerset-agent .
# Replaces apps/agent/Dockerfile in the public cut (no dev stage, bases pinned by tag and digest).

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_NO_CACHE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# zstandard (via `langsmith`) has no cp315 wheel yet: compiled in this stage only.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY packages/shared-domain ./packages/shared-domain
COPY apps/agent ./apps/agent

RUN uv sync --frozen --no-dev --package aerset-agent

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# ca-certificates: this process calls a model provider over TLS.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1001 app \
    && useradd --uid 1001 --gid 1001 --create-home --shell /usr/sbin/nologin app

WORKDIR /app

COPY --from=builder --chown=1001:1001 /app /app

# pip is not needed at run time (`uv sync` filled /app/.venv in the builder). The base image bundles pip
# with its own vendored copies: setuptools 70.3.0 (pkg_resources, HIGH CVE-2025-47273, fixed in 78.1.1),
# urllib3 2.7.0 (HIGH CVE-2026-97687/97689, fixed in 2.8.0) and msgpack 1.1.2 (HIGH). They are not in
# uv.lock (which pins urllib3 2.8.0 for the app), so there is nothing to bump: the package manager goes.
RUN rm -rf /usr/local/lib/python3.15/site-packages/pip /usr/local/lib/python3.15/site-packages/pip-*.dist-info \
        /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.15

USER 1001

EXPOSE 8005

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8005/healthz', timeout=3).status == 200 else 1)"

CMD ["granian", "--interface", "asgi", "--host", "0.0.0.0", "--port", "8005", \
     "--workers", "2", "--runtime-threads", "4", "aerset_agent.main:app"]
