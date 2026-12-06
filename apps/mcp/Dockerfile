# Aerset public MCP server, Community edition (AGPL-3.0-or-later). Read-only, no database, no credential.
#
# Build context is the REPOSITORY ROOT:  docker build -f apps/mcp/Dockerfile -t aerset-mcp .
# Replaces apps/mcp/Dockerfile in the public cut (no dev stage, bases pinned by tag and digest).

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_NO_CACHE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

RUN pip install --no-cache-dir uv

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY packages/shared-domain ./packages/shared-domain
COPY apps/mcp ./apps/mcp

RUN uv sync --frozen --no-dev --package aerset-mcp

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN groupadd --gid 1001 app \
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

EXPOSE 8004

# `/healthz` and not `/mcp`: a probe against /mcp sends `Host: 127.0.0.1:8004`, which the transport's
# Host check refuses with a 421 unless it is on the allow list (see apps/mcp/tests/test_host_header.py).
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8004/healthz', timeout=3).status == 200 else 1)"

CMD ["granian", "--interface", "asgi", "--host", "0.0.0.0", "--port", "8004", \
     "--workers", "2", "--runtime-threads", "4", "aerset_mcp.main:app"]
