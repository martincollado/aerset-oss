# NOTE (public cut): this file replaces apps/worker/Dockerfile of the private tree in the Community
# cut (scripts/oss/overlay). The only differences are the bases, pinned by tag AND digest of the
# multi-arch index, and the two storage directories created for the compose volumes.
# `test_oss_dockerfiles.py` keeps its COPY lines in step with the original.
# LOWLEVEL worker — Asyncz scheduler + ops dashboard.
#
# Build context is the REPO ROOT (uv workspace root):
#   docker build -f apps/worker/Dockerfile -t aerset-worker .
#
# The `embeddings` extra (fastembed + a ~2 GB model) is NOT installed here.
# Production embeds via an external TEI server (EMBEDDINGS_BACKEND=tei), so the
# image stays small; a batch-ingestion image that runs bge-m3 in process would
# add the extra explicitly.

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_NO_CACHE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# Python 3.15: pyyaml 6.0.3 (pulled in by `asyncz[dashboard]`) publishes no cp315 wheel, so `uv sync` builds it
# from the sdist and needs a compiler. In THIS stage only: the runtime stage
# copies `/app` and carries neither gcc nor its headers. Remove it once the
# wheel exists (issue #509); from then on this `uv sync` compiles nothing.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY packages/shared-domain ./packages/shared-domain
COPY apps/worker ./apps/worker

RUN uv sync --frozen --no-dev --package aerset-worker


# --- `dji-log`: the only binary in this image that is not Python -------------
#
# ## Why it is HERE and not in the API
#
# A DJI flight record is AES-encrypted (v13 of the format onwards; the owner's
# thirty-five real records are all v14), so reading one means asking DJI for a
# keychain and then decrypting locally. Measured: `open-dronelog` takes **6,4 s
# per flight** and the keychain request alone is **0,88 s of network** over 34
# real imports. That does not fit inside `POST /v1/flights/import` — it would
# turn a third party's bad minute into «the upload failed» — so the parse runs
# behind a row of `flight_import_jobs`, in this process. See ADR-026's amendment
# of 2026-09-08 and `apps/worker/src/aerset_worker/jobs/dji_import.py`.
#
# ## Why THIS program and why it may be shipped
#
# `dji-log-parser` is **MIT** (`lvauvillier/dji-log-parser`): permissive, no
# copyleft, no §13, so putting it in an image we distribute and serve to tenants
# costs nothing. `open-dronelog` — the web interface most people find first — is
# **AGPL-3.0**, and its §13 trips on remote interaction: serving its interface to
# a tenant would put the whole of LOWLEVEL under that licence. It stays out of
# the server and its source stays unread, and that refusal is free, because what
# it offered was the decryption and the thing underneath it is this.
#
# ## Why the CLI and not a binding
#
# A PyO3 binding puts a Rust toolchain and a compile step into a release that is
# `uv sync --frozen` over wheels, twice (the amd64 runner is a VM, the arm64 one
# is a Mac). A service of its own is a fourth deployment for a program that runs
# for two seconds a few times a day. This is one `curl` and no build step.
#
# ## MUSL, and that is a decision
#
# The release publishes `-gnu` and `-musl` for both architectures. The musl ones
# are **statically linked** (checked: no `PT_INTERP` in either ELF), so they
# depend on nothing in the runtime image and cannot break the day the base image
# moves from bookworm to trixie. The gnu ones would work today and would tie a
# third party's binary to this image's glibc.
#
# ## Pinned, and VERIFIED
#
# The version is pinned and each tarball's sha256 is checked before it is opened.
# Both were measured on 2026-09-08 by downloading the assets and hashing them;
# a release asset can be replaced upstream, and `curl | tar` with no check is how
# a supply chain becomes somebody else's.
FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS djilog

ARG DJI_LOG_VERSION=0.5.7
ARG DJI_LOG_SHA256_AMD64=6ce9a1d63f28850a4c81a89c846de58c691f1bf40cb9a761ac8dae90b6992301
ARG DJI_LOG_SHA256_ARM64=d840f66e86e1b186d9115e45377edc45f1a14dd968f08788f699766ae1bfd48a
# Set by BuildKit from `--platform`; the release builds each architecture
# NATIVELY on a runner of that architecture, so this resolves on its own.
ARG TARGETARCH

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends curl ca-certificates; \
    case "${TARGETARCH}" in \
        amd64) triple="x86_64-unknown-linux-musl"; sha="${DJI_LOG_SHA256_AMD64}" ;; \
        arm64) triple="aarch64-unknown-linux-musl"; sha="${DJI_LOG_SHA256_ARM64}" ;; \
        # A third architecture is a decision and not a default: falling back to
        # amd64 here would ship a binary that dies with `exec format error` on
        # every import, which is the failure `release-worker.yaml` opens by
        # describing.
        *) echo "dji-log: arquitectura no contemplada: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /tmp/dji-log.tar.gz \
        "https://github.com/lvauvillier/dji-log-parser/releases/download/v${DJI_LOG_VERSION}/dji-log-${triple}.tar.gz"; \
    echo "${sha}  /tmp/dji-log.tar.gz" | sha256sum -c -; \
    tar -xzf /tmp/dji-log.tar.gz -C /usr/local/bin dji-log; \
    chmod 0755 /usr/local/bin/dji-log; \
    # It has to RUN, and `--version` is the cheapest proof that the right
    # architecture landed. A binary that only gets exercised the first time a
    # customer uploads a record is a binary nobody checked.
    /usr/local/bin/dji-log --version; \
    rm -f /tmp/dji-log.tar.gz; \
    rm -rf /var/lib/apt/lists/*



# ── gltf-transform: the glTF optimiser for the catalogue's 3D models (#273) ──
#
# Node inside a Python image, and that is the price of the decision written in
# `jobs/catalog_models.py`: the optimisation is CPU-bound Node work (the
# meshopt encoder is WebAssembly, the textures go through `sharp`), it belongs
# in the process built to wait, and this is the process built to wait. What
# lands in the runtime is the `node` binary and ONE directory, `/opt/gltf`,
# with the CLI and its dependencies resolved by pnpm from a pinned version —
# never a global install and never npm (the repository's rule, and the same
# reason: what a lockfile-less `npm i` resolves is nobody's decision).
#
# `node:26-bookworm-slim`'s node runs on trixie's glibc (2.36 ≤ 2.41) and needs
# `libstdc++6`, which the runtime installs; `sharp` brings its own libvips as a
# prebuilt optional dependency, so no apt package is needed for it.
FROM node:26-bookworm-slim@sha256:c54438ba7af5c051f986abcbd084d07111a0c442343f3c27941806a4dddcb57c AS gltf
ARG GLTF_TRANSFORM_VERSION=4.5.1
ARG SHARP_VERSION=0.35.5
RUN set -eux; \
    # Node 25+ ships no corepack: the one global install is corepack itself,
    # pinned, and it still prepares pnpm (re-measured 2026-10-30).
    npm install -g corepack@0.36.0; \
    corepack enable; \
    mkdir -p /opt/gltf; \
    cd /opt/gltf; \
    printf '{"name":"aerset-gltf","private":true}\n' > package.json; \
    # `sharp` is the CLI's own dependency; it is added as a DIRECT one too so
    # that it is pinned here (the same 0.35.5 the web pins) and hoisted to the
    # top of `node_modules`, where a plain `require` — and this check — find
    # it. pnpm keeps one copy: the CLI's `~0.35.3` resolves to the same build.
    pnpm add "@gltf-transform/cli@${GLTF_TRANSFORM_VERSION}" "sharp@${SHARP_VERSION}"; \
    # It has to RUN: a CLI whose first run is the owner's first upload is a CLI
    # nobody checked. `--version` loads the package; the second line loads the
    # texture encoder, which is the half that ships native code.
    ./node_modules/.bin/gltf-transform --version; \
    node -e "require('sharp')"; \
    pnpm store prune; \
    rm -rf /root/.cache /root/.local/share/pnpm

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# uid 1001 matches the cluster convention.
RUN groupadd --gid 1001 app \
    && useradd --uid 1001 --gid 1001 --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /var/log/aerset-worker /var/lib/aerset/documents /var/lib/aerset/media \
    && chown 1001:1001 /var/log/aerset-worker /var/lib/aerset/documents /var/lib/aerset/media

WORKDIR /app
COPY --from=builder --chown=1001:1001 /app /app

# pip is not needed at run time (`uv sync` filled /app/.venv in the builder). The base image bundles pip
# with its own vendored copies: setuptools 70.3.0 (pkg_resources, HIGH CVE-2025-47273, fixed in 78.1.1),
# urllib3 2.7.0 (HIGH CVE-2026-97687/97689, fixed in 2.8.0) and msgpack 1.1.2 (HIGH). They are not in
# uv.lock (which pins urllib3 2.8.0 for the app), so there is nothing to bump: the package manager goes.
RUN rm -rf /usr/local/lib/python3.15/site-packages/pip /usr/local/lib/python3.15/site-packages/pip-*.dist-info \
        /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.15

# Static, so nothing else comes with it: no curl, no ca-certificates and no apt
# lists in the image that faces the cluster. Owned by root and world-executable
# — uid 1001 runs it and must not be able to replace it.
COPY --from=djilog --chown=0:0 /usr/local/bin/dji-log /usr/local/bin/dji-log

# The glTF optimiser: node and its one directory, root-owned, world-readable.
# `libstdc++6` is what the node binary links against and `python:3.15-slim`
# does not carry; the apt lists go in the same layer they came in. Node 26 also
# links `libatomic.so.1` (Node 24 did not): without `libatomic1` the binary dies
# at load with «error while loading shared libraries», measured 2026-10-30.
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends libstdc++6 libatomic1; \
    rm -rf /var/lib/apt/lists/*
COPY --from=gltf --chown=0:0 /usr/local/bin/node /usr/local/bin/node
COPY --from=gltf --chown=0:0 /opt/gltf /opt/gltf
ENV GLTF_TRANSFORM_BINARY=/opt/gltf/node_modules/.bin/gltf-transform

USER 1001

# The read-only ops dashboard.
EXPOSE 8002

CMD ["python", "-m", "aerset_worker.main"]
