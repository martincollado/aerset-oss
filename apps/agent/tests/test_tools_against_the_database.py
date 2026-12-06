# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the tools do to a REAL Postgres: the SAVEPOINT and the tenant frontier.

Against the database and with the APPLICATION's role, never a double: what has to
be assertable here is that the RLS policies apply and that a rolled-back tool
leaves the transaction usable — and a fake session that pretended to do both
would make this file pass with neither in place.

**The role is `aerset_app`.** Migration 0129, which mints this service's own
`SELECT`-only `aerset_agent`, is lane 89a's and has not landed in this database
yet; both are `NOSUPERUSER NOBYPASSRLS`, which is the property these tests rest
on. Lane 89b reports it rather than testing against the owner, which is a
superuser locally and would pass with the policies switched off.

It SKIPS with a reason when there is no database. It never silently passes.
"""

from __future__ import annotations

from typing import Any

import pytest
from agent_harness import OWNER_URL, a_deps, app_engine
from pydantic_ai import Agent, RunContext
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from pydantic_ai.toolsets import FunctionToolset, WrapperToolset
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aerset_agent.deps import AgentDeps
from aerset_agent.tools import TENANT_TOOLSET, SavepointPerTool, list_projects

#: A second tenant with a project of its own, seeded as the owner. The same one
#: `apps/api/tests/test_agent_isolation.py` uses, on purpose: it is a permanent
#: fixture of the local database and creating a second would leave another empty
#: studio behind (CLAUDE.md, «El borrado, medido»).
OTHER_TENANT = "isolation-probe"
SECRET = "SECRETO AJENO"


async def _seed_the_other_tenant() -> None:
    engine = create_async_engine(OWNER_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO organization (id, name, slug) VALUES (:t, :t, :t) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {"t": OTHER_TENANT},
            )
            await conn.execute(
                text(
                    # `projects.id` has no column default — the ORM supplies it —
                    # so raw SQL calls uuidv7() itself (native in PG18).
                    "INSERT INTO projects (id, tenant_id, title, slug, status) "
                    "VALUES (uuidv7(), :t, :title, 'secreto-ajeno', 'IDEA') "
                    "ON CONFLICT DO NOTHING"
                ),
                {"t": OTHER_TENANT, "title": SECRET},
            )
    except Exception:  # pragma: no cover - the owner role is not reachable
        pytest.skip("owner role unreachable; cannot seed the second tenant")
    finally:
        await engine.dispose()


async def _session(tenant: str | None):
    """A session with the turn's context set, exactly as `db.session_for` sets it.

    `set_config(..., true)` is a `SET LOCAL`, so it lives inside the transaction
    the first statement opens — which is also the transaction the SAVEPOINT nests
    inside.
    """
    engine = await app_engine()
    session = async_sessionmaker(engine, expire_on_commit=False)()
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant or ""})
    await session.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": "dev-user"})
    return engine, session


# ---------------------------------------------------------------------------
# The SAVEPOINT
# ---------------------------------------------------------------------------

_boom = FunctionToolset[AgentDeps](docstring_format="google")


@_boom.tool
async def explode(ctx: RunContext[AgentDeps]) -> dict:
    """Runs a query Postgres refuses, to see what it does to the turn."""
    await ctx.deps.session.execute(text("SELECT 1 / 0"))
    return {"unreachable": True}


async def _breaks_then_asks(messages: list[ModelMessage], info: AgentInfo):
    """Round 1 calls the failing tool, round 2 a real one, round 3 answers."""
    rounds = sum(1 for m in messages if isinstance(m, ModelResponse))
    if rounds == 0:
        yield {0: DeltaToolCall(name="explode", json_args="{}")}
    elif rounds == 1:
        yield {0: DeltaToolCall(name="list_equipment", json_args="{}")}
    else:
        yield "El régimen que aplica es A3."


async def _drive(toolsets: list[Any], session: Any) -> Any:
    agent = Agent[AgentDeps, str](
        FunctionModel(stream_function=_breaks_then_asks, model_name="m"),
        name="probe",
        deps_type=AgentDeps,
    )
    result: dict[str, Any] = {"calls": [], "error": None}
    try:
        with Agent.parallel_tool_call_execution_mode("sequential"):
            async with agent.run_stream_events(
                user_prompt="x", deps=a_deps(session), toolsets=toolsets
            ) as events:
                async for event in events:
                    part = getattr(event, "part", None)
                    named = part is not None and getattr(part, "tool_name", None) is not None
                    if named and hasattr(part, "content"):
                        result["calls"].append((part.tool_name, part.content))
    except Exception as exc:
        result["error"] = exc
    return result


class TestOneFailingToolDoesNotTakeTheTURNDown:
    async def test_the_failure_is_data_and_the_next_tool_still_works(self) -> None:
        """Without a SAVEPOINT the failed query aborts the whole transaction and
        every later tool in the same turn dies with «current transaction is
        aborted» — so one bad argument from the model takes down the entire
        answer instead of one lookup."""
        engine, session = await _session("dev-tenant")
        try:
            run = await _drive([SavepointPerTool(_boom), TENANT_TOOLSET], session)
        finally:
            await session.rollback()
            await session.close()
            await engine.dispose()

        assert run["error"] is None
        names = [name for name, _ in run["calls"]]
        assert names == ["explode", "list_equipment"]
        # The failure came back as something the model can read, not as a crash.
        assert "falló" in str(dict(run["calls"])["explode"])
        # And the session survived it: the next tool answered from the database.
        assert "equipment" in dict(run["calls"])["list_equipment"]

    async def test_THE_PROBE_without_the_savepoint_the_transaction_is_lost(self) -> None:
        """The red half. A wrapper with no `begin_nested` is the code this rule
        replaces; if this passed too, the SAVEPOINT would be decoration."""
        engine, session = await _session("dev-tenant")
        try:
            run = await _drive([WrapperToolset(_boom), TENANT_TOOLSET], session)
        finally:
            await session.rollback()
            await session.close()
            await engine.dispose()

        assert run["error"] is not None
        assert "division by zero" in str(run["error"]).lower()


# ---------------------------------------------------------------------------
# The tenant frontier
# ---------------------------------------------------------------------------


class _Ctx:
    """The narrowest thing `list_projects` reads: a `RunContext` with our deps.

    Built by hand rather than driven through the agent because what is asserted
    here is the QUERY plus the policy behind it, and a model in the middle would
    only add a way for the test to fail for a reason that is not the frontier.
    """

    def __init__(self, deps: AgentDeps) -> None:
        self.deps = deps


class TestATenantNeverSeesAnotherTenants:
    async def test_the_secret_project_of_another_studio_does_not_come_back(self) -> None:
        await _seed_the_other_tenant()
        engine, session = await _session("dev-tenant")
        try:
            out = await list_projects(_Ctx(a_deps(session)))  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        finally:
            await session.rollback()
            await session.close()
            await engine.dispose()

        assert SECRET not in str(out)

    async def test_with_NO_context_it_is_zero_rows_and_not_everything(self) -> None:
        """Fail closed: unset context is zero rows, which is the property the
        whole RLS design rests on. If this ever returned the other tenant's
        project, the frontier would be the `WHERE` alone."""
        engine, session = await _session(None)
        try:
            out = await list_projects(_Ctx(a_deps(session, tenant_id="")))  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        finally:
            await session.rollback()
            await session.close()
            await engine.dispose()

        assert out["count"] == 0
        assert SECRET not in str(out)

    async def test_THE_PROBE_the_other_tenant_really_has_that_project(self) -> None:
        """A frontier test whose fixture is empty passes while proving nothing.
        This reads the row as the OWNER, so «not visible» means «hidden» rather
        than «never written»."""
        await _seed_the_other_tenant()
        engine = create_async_engine(OWNER_URL)
        try:
            async with engine.connect() as conn:
                found = (
                    await conn.execute(
                        text("SELECT count(*) FROM projects WHERE tenant_id = :t AND title = :x"),
                        {"t": OTHER_TENANT, "x": SECRET},
                    )
                ).scalar()
        finally:
            await engine.dispose()

        assert found and found >= 1
