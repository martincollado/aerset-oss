# PostgreSQL 18 with the extensions LOWLEVEL needs, for local development.
#
# Built rather than pulled because `postgis/postgis:18-*` publishes no arm64
# manifest, so it does not run on Apple Silicon. Building from the official
# postgres image keeps the base identical to production and adds only what is
# actually used:
#
#   postgis  — point-in-polygon against the MITECO protected-area geometry
#   vector   — embeddings, not used yet but provisioned with the same migration
#              so enabling it later is not a database change under load
#
# uuidv7() needs nothing: PostgreSQL 18 ships it natively.
#
# This is a LOCAL-DEV convenience only for the private cluster: production does not use it: CNPG's
# standard image already ships pgvector, and PostGIS is added declaratively via
# spec.postgresql.extensions (CNPG 1.27+, image volumes). See
# infra/kustomize/base/README.md — do not copy this Dockerfile into the cluster.
#
# It is ALSO the source of the public `aerset-postgres` image of the Community edition
# (deploy/compose.yml), which is why the base is pinned by tag AND by the digest of the multi-arch
# INDEX (Dependabot bumps both). The image carries no data and no credential: roles and passwords
# come from the environment of the container that runs it (deploy/postgres/init-roles.sh).
#
# gosu is REBUILT here. The official image copies the upstream gosu binary, which (1.19 and 1.20, the
# latest) is compiled with Go 1.24.6: Trivy reports CVE-2025-68121 (crypto/tls, CRITICAL, fixed in Go
# 1.24.13 / 1.25.7 / 1.26.0) on its stdlib. gosu does no TLS, so it is not reachable, but a public image
# should not ship a known-fixed CRITICAL. The first stage compiles the SAME tagged source with a current
# toolchain (pinned by digest, module sums checked by the Go checksum database); the final stage only
# replaces /usr/local/bin/gosu. Drop this stage when the official image ships a gosu built on Go >= 1.24.13.
FROM golang:1.27-trixie@sha256:0265811751813d84b20ece57dc7af6c2f9832595c5e8dc3d138f05aca9f9bf28 AS gosu
ENV CGO_ENABLED=0 GOTOOLCHAIN=local GOFLAGS=-trimpath
RUN go install -ldflags '-s -w' github.com/tianon/gosu@1.20

FROM postgres:19@sha256:4ea94de574c17f0372722806c949757050fbb1cd7648410fe45d6bba275cc00e

COPY --from=gosu /go/bin/gosu /usr/local/bin/gosu
RUN chmod 0755 /usr/local/bin/gosu && gosu --version && gosu nobody true

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        "postgresql-${PG_MAJOR}-postgis-3" \
        "postgresql-${PG_MAJOR}-postgis-3-scripts" \
        "postgresql-${PG_MAJOR}-pgvector" \
    && rm -rf /var/lib/apt/lists/*
