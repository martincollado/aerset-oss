# SPDX-License-Identifier: AGPL-3.0-or-later
"""Without the auto-enabling integrations, an unhandled exception in a FastAPI
route still reaches Sentry as exactly ONE event (`error_reporting.py`).

It runs in a subprocess: `sentry_sdk.init` patches Starlette for the rest of the
process, and nothing else in this pytest run should inherit that. No HTTP
client either: the route is called through the bare ASGI interface, and the
events land in a capturing transport, so nothing is sent anywhere.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

SCRIPT = r"""
import asyncio
import json

import sentry_sdk
from fastapi import FastAPI

from aerset_domain import error_reporting

events = []


class Capture(sentry_sdk.transport.Transport):
    def capture_envelope(self, envelope):
        for item in envelope.items:
            if item.type == "event":
                events.append(item.payload.json)


real_init = sentry_sdk.init
sentry_sdk.init = lambda **kwargs: real_init(transport=Capture(), **kwargs)

app = FastAPI()


@app.get("/boom")
async def boom():
    raise RuntimeError("boom")


assert error_reporting.init_error_reporting()


async def call():
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "GET", "scheme": "http", "path": "/boom", "raw_path": b"/boom",
        "query_string": b"", "root_path": "", "headers": [],
        "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80),
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        pass

    try:
        await app(scope, receive, send)
    except RuntimeError:
        pass


asyncio.run(call())
sentry_sdk.flush()
client = sentry_sdk.get_client()
print(json.dumps({
    "integrations": sorted(client.integrations),
    "types": [e["exception"]["values"][-1]["type"] for e in events],
}))
"""


def test_an_unhandled_route_exception_is_one_event() -> None:
    pytest.importorskip("fastapi")
    env = {**os.environ, "SENTRY_DSN": "https://public@sentry.invalid/1"}
    out = subprocess.run(
        [sys.executable, "-c", SCRIPT], env=env, capture_output=True, text=True, check=True
    )
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["types"] == ["RuntimeError"]
    assert {"starlette", "fastapi"} <= set(result["integrations"])
    # The auto-enabling ones (pydantic_ai, sqlalchemy, asyncpg, httpx, …) stay off.
    assert not {"pydantic_ai", "sqlalchemy", "asyncpg", "httpx", "google_genai"} & set(
        result["integrations"]
    )
