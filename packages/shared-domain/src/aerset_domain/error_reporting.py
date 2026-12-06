# SPDX-License-Identifier: AGPL-3.0-or-later
"""Error reporting to Sentry, ERRORS ONLY, for the six Python services.

## The contract with the cluster

Each pod gets `SENTRY_DSN` (its own project's DSN) and `SENTRY_ENVIRONMENT`
(`pro` or `stg`). **The DSN only ever comes from the environment, at runtime**:
there is no default in code, so an image built once serves both environments and
a laptop, a test run or CI —where the variable is unset or empty— never
initialises the SDK at all. Nothing here reads `Settings`, on purpose: the
variable belongs to the deployment, not to an app's configuration surface.

## Errors only, and what that means option by option

- `traces_sample_rate=0.0` and `profile_session_sample_rate=0.0`: no
  transactions, no spans, no profiles. Requests and turns are already counted in
  the logs (`observability.py`) and the assistant's turns in LangSmith.
- `enable_logs=False`: the logs stay in the cluster, in VictoriaLogs.
- `send_default_pii=False`: no IPs, cookies, headers or user identity attached
  by the SDK, the same line `observability.py` draws for the logs.
- `include_local_variables=False`: a frame's locals can hold a token, a
  client's document or a question to the assistant.
- `max_request_body_size="never"`: request bodies never leave the process.

The default integrations stay: the framework ones (Starlette/FastAPI, asyncpg,
…) catch an unhandled exception in a request, and the `logging` one sees our
structlog lines because `setup_logging` routes them through the standard
library. Measured on 2026-11-25 with a capturing `before_send`: a structlog
`error`/`exception` becomes an event whose message is the line's event dict
(bound fields included), and earlier INFO lines ride along as breadcrumbs with
their fields. So what a log line carries can reach Sentry on an error; the
rules in `observability.py` about what is never logged are what keep that
clean.

## Only the integrations that catch errors (2026-11-25)

`auto_enabling_integrations=False`. With the SDK's default every process
IMPORTS each library it has an integration for (pydantic_ai, google-genai,
SQLAlchemy, asyncpg, httpx, …), installed or not yet loaded, to patch it for
spans this module never sends. Measured in an agent-admin pod of the stg wave
`a9a5f0b`: importing the app went from ~16 s to ~21 s per process with a
DSN, and on a busy 2-core node the agent and backoffice-api pods missed their
125 s startup probe. Without them it is back to ~14 s. What is kept: the
default ones (`logging` sees our structlog lines, `excepthook`, `threading`,
`atexit`, `dedupe`, …) and, in a process that serves HTTP, Starlette and
FastAPI, which turn an unhandled exception in a request into one event. They
are added only when the app has already imported them, so the worker and the
MCP server do not start importing a web framework because of this.

## Once per process

Called at import time next to `setup_logging`, like it, so it runs in every
granian worker process. `sentry_sdk.init` replaces the client if it is called
twice, so a reimport does no harm.
"""

from __future__ import annotations

import os
import sys

import sentry_sdk
from sentry_sdk.integrations import Integration


def _http_integrations() -> list[Integration]:
    """Starlette and FastAPI, only if the process already imported them."""
    found: list[Integration] = []
    if "starlette" in sys.modules:
        from sentry_sdk.integrations.starlette import StarletteIntegration

        found.append(StarletteIntegration())
    if "fastapi" in sys.modules:
        from sentry_sdk.integrations.fastapi import FastApiIntegration

        found.append(FastApiIntegration())
    return found


def init_error_reporting() -> bool:
    """Starts the Sentry SDK if `SENTRY_DSN` is set; returns whether it did.

    With the variable unset, empty or blank it returns `False` without touching
    the SDK, which is the path of every laptop, test run and CI job.
    """
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        return False
    sentry_sdk.init(
        dsn=dsn,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "").strip() or None,
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        enable_logs=False,
        traces_sample_rate=0.0,
        profile_session_sample_rate=0.0,
        auto_enabling_integrations=False,
        integrations=_http_integrations(),
    )
    return True
