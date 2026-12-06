# SPDX-License-Identifier: AGPL-3.0-or-later
"""`operator_profile` reads WHO the operator is, as the agent's own role (#313).

The owner asked the assistant to fill the letter for Ucieda and it answered that
his name, phone and AESA number «no constan en nuestras fuentes» — while all of
them were on his `tenant_settings` row. Migration 0146 grants the agent role a
COLUMN subset of that table; this pins the three things that make it safe:

1. the tool reads the row of the turn's tenant, AS `aerset_agent` and under its
   policy (a session built as the owner would pass with the grant missing);
2. another tenant's row is invisible with the context set to ours;
3. the withheld columns — the plan, the Stripe ids, identity-document numbers —
   answer «permission denied», read back from the role and not assumed.
"""

from __future__ import annotations

import pytest
from agent_harness import OWNER_URL, a_deps
from pydantic_ai import RunContext
from pydantic_ai.usage import RunUsage
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from aerset_agent.tools import operator_profile

pytestmark = pytest.mark.asyncio

TENANT = "opprof-a"
OTHER = "opprof-b"


@pytest.fixture
async def owner_engine():
    engine = create_async_engine(OWNER_URL)
    try:
        async with engine.begin() as conn:
            for tenant, name, reg in (
                (TENANT, "Aerial Uno SL", "ESP-OWN-1"),
                (OTHER, "Ajena SL", "ESP-OTHER"),
            ):
                await conn.execute(
                    text(
                        "INSERT INTO organization (id, name, slug) VALUES (:t, :t, :t) "
                        "ON CONFLICT (id) DO NOTHING"
                    ),
                    {"t": tenant},
                )
                await conn.execute(
                    text(
                        "INSERT INTO tenant_settings (tenant_id, op_legal_name, "
                        "op_registration_number, op_phone, pil_first_name, pil_first_surname, "
                        "pil_email, op_doc_number) VALUES (:t, :n, :r, '600000000', 'Ana', "
                        "'Ruiz', 'ana@example.test', '00000000T') ON CONFLICT (tenant_id) DO NOTHING"
                    ),
                    {"t": tenant, "n": name, "r": reg},
                )
    except Exception:  # pragma: no cover - owner unreachable
        await engine.dispose()
        pytest.skip("owner role unreachable")
    yield engine
    async with engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM organization WHERE id IN (:a, :b)"), {"a": TENANT, "b": OTHER}
        )
    await engine.dispose()


async def _as_agent(engine, tenant: str) -> AsyncSession:
    """A session that holds `aerset_agent`'s privileges and policies.

    `SET ROLE` from the owner: in a laptop the owner is a superuser and may assume
    any role, and once assumed the role's grants and RLS are what apply.
    """
    session = AsyncSession(engine, expire_on_commit=False)
    await session.execute(text("SET LOCAL ROLE aerset_agent"))
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
    await session.execute(text("SELECT set_config('app.user_id', 'u', true)"))
    return session


def _ctx(session, tenant):
    return RunContext(deps=a_deps(session, tenant_id=tenant), model=None, usage=RunUsage())


async def test_it_reads_the_turns_own_operator_as_the_agent_role(owner_engine):
    session = await _as_agent(owner_engine, TENANT)
    try:
        answer = await operator_profile(_ctx(session, TENANT))
    finally:
        await session.rollback()
        await session.close()
    assert answer["available"] is True
    assert answer["operator"]["name"] == "Aerial Uno SL"
    assert answer["operator"]["aesa_registration_number"] == "ESP-OWN-1"
    assert answer["pilot"]["name"] == "Ana Ruiz"
    assert "00000000T" not in str(answer), "an identity-document number reached the model"


async def test_another_studios_operator_is_not_there(owner_engine):
    session = await _as_agent(owner_engine, "opprof-nobody")
    try:
        answer = await operator_profile(_ctx(session, OTHER))
    finally:
        await session.rollback()
        await session.close()
    # The context says a third tenant; the WHERE says OTHER: RLS answers nothing.
    assert answer == {"available": False, "reason": "no_settings"}


@pytest.mark.parametrize(
    "column", ["plan", "stripe_customer_id", "op_doc_number", "pil_doc_number"]
)
async def test_the_withheld_columns_are_denied(owner_engine, column):
    session = await _as_agent(owner_engine, TENANT)
    try:
        with pytest.raises(DBAPIError, match="permission denied"):
            await session.execute(text(f"SELECT {column} FROM tenant_settings"))
    finally:
        await session.rollback()
        await session.close()


def test_the_aircraft_categories_are_the_domains():
    """`list_shoots` names the aircraft by the SAME categories the domain calls a
    drone — a literal «AIRCRAFT» matched nothing and the list came back empty."""
    from aerset_agent.tools import AIRCRAFT_CATEGORIES
    from aerset_domain.enums import DRONE_CATEGORIES

    assert set(AIRCRAFT_CATEGORIES) == {c.value for c in DRONE_CATEGORIES}
