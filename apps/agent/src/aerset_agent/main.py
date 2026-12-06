# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aerset agent — entry point. The SEVENTH process (ADR-057).

`python -m aerset_agent.main` runs it on a laptop; the image's `CMD` is granian,
the same server as the api, the back office and the mcp, because the app is a
plain ASGI Starlette app and four HTTP services on two servers would be two sets
of flags to remember.

**This service holds no identity of its own.** Everything it knows about who is
asking arrives in the body the API signed — see `server.py`'s module docstring,
which is where that contract is written down, and `infra/kustomize/base/agent/`
for the two things that make it safe: a ClusterIP `Service` with no `HTTPRoute`,
and a `NetworkPolicy` that admits 8005 from the API's pods alone.

## `setup_logging` at import time, like the other four

The module-level `structlog.get_logger()` calls are lazy proxies that resolve on
first use, so configuring here — before anything writes a line — is enough. It is
ADR-019's single setup, with the same `service`/`environment`/`level`/`fmt` the
other four pass, and it is what makes a line from SQLAlchemy or from granian come
out in the same JSON with the same `request_id`.
"""

from __future__ import annotations

import structlog

from aerset_agent.config import get_settings
from aerset_agent.server import build_app
from aerset_agent.tracing import setup_tracing
from aerset_domain.error_reporting import init_error_reporting
from aerset_domain.observability import RequestLogMiddleware, setup_logging

_settings = get_settings()
setup_logging(
    service="agent",
    environment=_settings.environment,
    level=_settings.log_level,
    fmt=_settings.log_format,
)
# Sentry, errors only, and only where the cluster sets SENTRY_DSN.
init_error_reporting()

# Tracing, AFTER the logging and once per process (lane 89d). It sets the global
# `TracerProvider`, which can only be set once; doing it per turn would leave a
# span processor behind on every request.
#
# **It returns a bool and never raises**, so this line cannot be what keeps the
# service from starting — with no key nothing is mounted and the turn runs
# identically. And the KEY ALONE is not enough on purpose: measured in langsmith,
# `configure()` takes no URL and its exporter falls back to
# `https://api.smith.langchain.com`, the US region, so a key without an endpoint
# would send a European product's turns there with no error at all. The endpoint
# is where the region is named.
_tracing_on = setup_tracing(
    environment=_settings.environment,
    api_key=_settings.langsmith_api_key,
    project_name=_settings.langsmith_project,
    endpoint=_settings.otel_exporter_otlp_endpoint,
)

log = structlog.get_logger()


def create_app():
    """The ASGI app, built once at import."""
    app = build_app(_settings)

    # What is logged at startup and what is NOT. The backend and the embedder are
    # the two settings whose being wrong is invisible — a query embedded with a
    # different backend from the corpus returns plausible nonsense with no error
    # — so they are named here, before anybody goes looking at a bad answer.
    #
    # **No key, no URL and no database string is logged, ever.** A database URL
    # carries a password; `censor_sensitive` would catch a field CALLED like a
    # credential, and the rule is not to write them rather than to rely on that
    # net. Booleans say whether they are set, which is the whole question.
    log.info(
        "agent_starting",
        environment=_settings.environment,
        port=_settings.port,
        embeddings_backend=_settings.embeddings_backend,
        has_model_key=bool(_settings.gemini_api_key),
        # What `setup_tracing` really did, not what the settings suggest it
        # should have done: it can decline for reasons the settings do not show.
        tracing=_tracing_on,
    )

    # One line per request, the same as the other four. `/healthz` is quiet: the
    # kubelet probes it on three timers per replica and at INFO it would be most
    # of this service's log.
    return RequestLogMiddleware(app, quiet_prefixes=("/healthz",))


app = create_app()


def main() -> None:
    """Run it from the module, for a laptop and for the end-to-end check.

    **granian and not uvicorn**, which is where this file differs from
    `apps/mcp`'s: that one can reach for uvicorn because the MCP SDK brings it,
    and this package declares neither it nor a reason to. Running the image's own
    server here means `python -m aerset_agent.main` and the container exercise
    the same one.

    `log_enabled=False`: `setup_logging` above already owns stdout, and granian's
    own configuration would put a second format in the same stream — the mixed
    stream ADR-019 was written to end.
    """
    from granian import Granian
    from granian.constants import Interfaces

    Granian(
        "aerset_agent.main:app",
        # It binds inside a pod, or on a laptop. `127.0.0.1` here would make the
        # container unreachable from the API's pod, which is its only caller.
        address="0.0.0.0",
        port=_settings.port,
        interface=Interfaces.ASGI,
        workers=1,
        log_enabled=False,
    ).serve()


if __name__ == "__main__":
    main()
