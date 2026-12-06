# SPDX-License-Identifier: AGPL-3.0-or-later
"""This service's own connection, with the RLS context set on every transaction.

## Why there is a session factory here at all

The API has one and this is not it. `apps/agent` connects as a DIFFERENT role
(`aerset_agent`, migration 0129) with a different privilege (`SELECT` and
nothing else) over a different, smaller set of tables — so sharing the API's
factory would mean sharing its credential, and the credential IS the boundary
ADR-057 draws. The engine is built once per process and the pool belongs to this
pod.

## The one thing in this file that cannot be got wrong

**Every tenant table is `ENABLE` + `FORCE ROW LEVEL SECURITY` with a policy
`tenant_id = app_current_tenant()`, and `app_current_tenant()` reads
`current_setting('app.tenant_id', true)`. With no context set, that is NULL, no
row matches, and the query returns ZERO ROWS AND NO ERROR.** A tool that forgot
this would not raise: it would tell the pilot their studio has no shoots, no
equipment and no documents, in fluent Spanish, with citations.

So `session_for` sets BOTH frontiers this repository has, before handing the
session over:

* `app.tenant_id` — the tenant's, the same call `apps/api/src/aerset_api/auth.py::set_tenant_context`
  makes at `current_principal`.
* `app.user_id` — the author's, the same call `apps/api/src/aerset_api/community/context.py::set_user_context`
  makes. `agent_sessions`/`agent_messages` carry BOTH frontiers since migration
  0076, and this service reads neither of them today — but the second frontier
  costs one statement and its absence is the failure mode that says nothing.

`set_config(…, is_local => true)` is the parameterizable form of `SET LOCAL`: it
resets when the transaction ends, which is exactly the lifetime wanted over a
POOLED connection. Setting it non-locally would leave one pilot's tenant on a
connection the next request picks up.

## The identity is the API's, never the model's

`TurnRequest.tenant_id` and `.user_id` come from the principal the API
authenticated. They are read HERE, once, and never travel as a tool argument —
the same property `ToolContext` had in `aerset_api/agent/tools.py`, and the
reason the model cannot point a tool at somebody else's data.

## And nothing is committed

`SELECT` is all this role can do (migration 0129), so there is nothing to commit.
The transaction is rolled back on the way out, which returns the connection to the
pool with `app.tenant_id` and `app.user_id` already cleared by `SET LOCAL`'s own
lifetime.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from aerset_agent.config import get_settings
from aerset_agent.deps import TurnRequest

_engine: AsyncEngine | None = None
_factory: async_sessionmaker[AsyncSession] | None = None


def session_factory() -> async_sessionmaker[AsyncSession]:
    """The pool, built once. `pool_pre_ping` like `aerset_domain.persistence.database`.

    Lazy rather than at import: the module is imported by the guard test and by
    anything that reads the contract, and building an engine there would open a
    pool against whatever `DATABASE_URL` happened to be in the environment.
    """
    global _engine, _factory
    if _factory is None:
        settings = get_settings()
        _engine = create_async_engine(settings.database_url, pool_pre_ping=True)
        _factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _factory


async def dispose_engine() -> None:
    """Close the pool on shutdown. Called from the app's lifespan."""
    global _engine, _factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _factory = None


async def set_turn_context(session: AsyncSession, tenant_id: str, user_id: str) -> None:
    """Bind this transaction to the tenant AND to the author.

    Two statements and not one: the two frontiers are different questions and
    this repository has both (CLAUDE.md, «How isolation works»). Parameterised,
    never interpolated — `set_config` takes values, and a tenant id that arrived
    over HTTP is not something to paste into SQL.
    """
    await session.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": tenant_id},
    )
    await session.execute(
        text("SELECT set_config('app.user_id', :user_id, true)"),
        {"user_id": user_id or ""},
    )


@asynccontextmanager
async def session_for(request: TurnRequest) -> AsyncGenerator[AsyncSession]:
    """One turn's session, with the context already set. The only way in.

    It is a context manager and not a bare factory so that «open a session» and
    «set the context» cannot be done separately — which is the shape in which one
    of them gets forgotten.
    """
    async with session_factory()() as session:
        try:
            await set_turn_context(session, request.tenant_id, request.user_id)
            yield session
        finally:
            # Never a commit: this role holds `SELECT` and nothing else, so there
            # is nothing to write, and a rollback is what releases the connection
            # with no transaction state left on it.
            await session.rollback()
