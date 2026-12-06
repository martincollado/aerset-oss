# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aerset MCP server — entry point.

The fifth process (ADR-056, amending ADR-001's «still no MCP»). It is the only one
that holds no credential of any kind: no database URL, no provider key, no session
secret. What it serves it asks our own API for, over HTTP, through `/v1/public/*`.

`python -m aerset_mcp.main` runs it. The image's `CMD` is granian, the same as the
API's and the back office's, because the app is a plain ASGI Starlette app and three
HTTP services on two servers would be two sets of flags to remember.

## `setup_logging` at import time, like the other three

The module-level `structlog.get_logger()` calls are lazy proxies that resolve on
first use, so configuring here — before anything writes a line — is enough. It is
ADR-019's single setup, with the same `service`/`environment`/`level`/`fmt` the
other three pass.
"""

from __future__ import annotations

import structlog

from aerset_domain.error_reporting import init_error_reporting
from aerset_domain.observability import RequestLogMiddleware, setup_logging
from aerset_mcp.api import Api
from aerset_mcp.config import get_settings
from aerset_mcp.server import build_app, build_server
from aerset_mcp.studio import build_studio_app, build_studio_server, combine

_settings = get_settings()
setup_logging(
    service="mcp",
    environment=_settings.environment,
    level=_settings.log_level,
    fmt=_settings.log_format,
)
# Sentry, errors only, and only where the cluster sets SENTRY_DSN.
init_error_reporting()

log = structlog.get_logger()


def create_app():
    """The ASGI app, built once at import.

    **The `Api` client is closed by the MCP app's own lifespan, not by ours.** The
    Starlette app the SDK returns brings its own lifespan (it is what starts and
    stops the session manager), and wrapping it in a second one risks the two running
    in an order neither of us chose. What this costs is that the `AsyncClient` is
    released when the process exits rather than a moment earlier — which is what
    `terminationGracePeriodSeconds` already covers, and an HTTP client with no
    in-flight request has nothing to flush.
    """
    api = Api(_settings.api_url, timeout_s=_settings.api_timeout_s)
    server = build_server(api)
    public = build_app(server, allowed_hosts=_settings.allowed_hosts)
    # The authenticated studio server (#295), at /studio/mcp. The public one is untouched.
    studio = build_studio_app(build_studio_server(api), allowed_hosts=_settings.allowed_hosts)
    app = combine(public, studio)

    # `hosts` is logged and it is the one setting whose being wrong is invisible: a
    # bad list is a 421 on every call, and this line is what says so before anybody
    # goes looking at the Gateway. See `build_app`'s table.
    log.info(
        "mcp_starting",
        environment=_settings.environment,
        api_url=_settings.api_url,
        hosts=_settings.allowed_hosts,
        tools=5,
        studio_tools=5,
    )

    # One line per request, the same as the API and the back office. The probe is
    # quiet: a cluster that checks every ten seconds would otherwise be most of this
    # service's log.
    return RequestLogMiddleware(app, quiet_prefixes=("/healthz",))


app = create_app()


def main() -> None:
    """Run it without granian, for a laptop and for the end-to-end check.

    The image does not use this path — its `CMD` is granian, like the other two HTTP
    services — and it is here because `python -m aerset_mcp.main` is what somebody
    reaches for first, and because the end-to-end run in ADR-056 was driven through
    it.
    """
    import uvicorn

    uvicorn.run(
        app,
        # It binds inside a pod, or on a laptop. The edge is the Gateway, not this
        # bind address, and 127.0.0.1 here would make the container unreachable.
        host="0.0.0.0",
        port=_settings.port,
        log_config=None,
    )


if __name__ == "__main__":
    main()
