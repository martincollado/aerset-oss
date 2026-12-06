# SPDX-License-Identifier: AGPL-3.0-or-later
"""`/healthz` for the worker's panel, answered before the panel sees the request.

The Kubernetes probes used to call `/login`, which `RequestLogMiddleware` logs at
INFO: about 720 lines an hour in pro, every one of them a probe. Its quiet list
already held `/healthz`, but the panel had no such route, so the filter never
applied.

This answers `ok` and nothing else, outside the panel's login: the kubelet has no
credentials, and the answer must not say anything about the worker beyond "the
process accepts connections". It cannot prove the scheduler is still scheduling,
because uvicorn and the scheduler share a process and one can outlive the other.
`worker_heartbeat`, which the back office reads, answers that.
"""

from typing import Any

HEALTHZ_PATH = "/healthz"

_HEADERS = [
    (b"content-type", b"text/plain; charset=utf-8"),
    (b"cache-control", b"no-store"),
]


class Healthz:
    """Pure ASGI: `/healthz` gets a 200, everything else goes to the wrapped app."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope["path"] == HEALTHZ_PATH:
            await send({"type": "http.response.start", "status": 200, "headers": _HEADERS})
            await send({"type": "http.response.body", "body": b"ok"})
            return
        await self.app(scope, receive, send)
