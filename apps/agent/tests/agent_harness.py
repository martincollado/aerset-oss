# SPDX-License-Identifier: AGPL-3.0-or-later
"""The agent suite's shared doubles and factories, in a module of its OWN name.

**It is not `conftest.py`, and that is a measurement and not a style choice.**
`apps/api/tests/conftest.py` and this directory's are two files called `conftest`
with no package around either, and `testpaths` collects the API's first — so in a
full `uv run pytest` the name `conftest` is already bound to the API's module by
the time a test here says `from conftest import …`, and the import fails with
`cannot import name` on a helper that is right there. Measured on 2026-09-17: the
three files of this suite that imported by that name failed to collect in the full
run and passed when the directory was run alone, which is the worst shape of all —
green where somebody looks and red where it is gated.

A unique module name has no such problem, and it is what `apps/api/tests` already
does for the fixtures it shares between files (`harness.py`, `black_box.py`).
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from aerset_agent.deps import AgentDeps, TurnRequest

APP_URL = os.environ.get(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)
OWNER_URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)


class FakeSession:
    """Enough of an `AsyncSession` for a turn that reads no row.

    `begin_nested` is an async context manager that does nothing, which is
    honest for what these tests assert (events) and useless for what they do
    not (SAVEPOINT semantics) — that is measured against Postgres in
    `test_tools_against_the_database.py`, and a fake that pretended to roll back
    would make that test pass without a database.
    """

    def __init__(self) -> None:
        self.nested = 0

    @asynccontextmanager
    async def begin_nested(self) -> AsyncIterator[None]:
        self.nested += 1
        yield

    async def execute(self, *_: Any, **__: Any) -> Any:  # pragma: no cover - never reached
        raise AssertionError("this turn was not supposed to read a row")


def a_request(**overrides: Any) -> TurnRequest:
    """One turn as the API hands it over, with the fields a test does not care
    about already filled in."""
    fields: dict[str, Any] = {
        "tenant_id": "dev-tenant",
        "user_id": "dev-user",
        "role": "owner",
        "locale": "es",
        "model": "gemini-3.5-flash-lite",
        "fallback_model": "gemini-3.5-flash-lite",
        "show_citations": True,
        "question": "¿Qué necesito para volar?",
        "history": [],
        "request_id": "req-test",
        "session_id": "sess-test",
    }
    fields.update(overrides)
    return TurnRequest(**fields)


def a_deps(session: Any = None, **overrides: Any) -> AgentDeps:
    """The deps a turn runs with. `build_deps` is lane 89a's door and takes a
    real session; this is the same shape for a test that has none."""
    fields: dict[str, Any] = {
        "session": session if session is not None else FakeSession(),
        "tenant_id": "dev-tenant",
        "user_id": "dev-user",
        "role": "owner",
        "locale": "es",
        "show_citations": True,
        "request_id": "req-test",
        "embeddings_backend": "dev",
        "embeddings_url": "",
        "embeddings_api_key": "",
    }
    fields.update(overrides)
    return AgentDeps(**fields)


async def collect(events: Any) -> list[dict[str, Any]]:
    """Every event of a turn, as plain dicts, in the order they came out."""
    return [dict(event) async for event in events]


def kinds(events: list[dict[str, Any]]) -> list[str]:
    return [event["type"] for event in events]


async def app_engine():
    """A connection with the APPLICATION's role. Skips, never silently passes."""
    engine = create_async_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        await engine.dispose()
        pytest.skip("local Postgres unreachable")
    return engine
