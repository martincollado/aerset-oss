# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operational checklists survive a re-evaluation.

This is the trap this feature exists to avoid. `evaluate_shoot` DELETES and
recreates every checklist row it owns on each evaluation — that is correct for
the regulatory checklist, which is derived from the rules. The operational
checklists (preflight / postflight / preshoot) live in the same table, and
without the `origin` discriminator the next evaluation would silently destroy
the pilot's work: the items, and the ticks on them.

So these tests assert the property against a REAL database, through the same app
role and the same RLS the API runs under, not against a mock:

- an operational item keeps its id and its DONE state across two evaluations;
- the regulatory items are still regenerated, so nothing was fixed by turning
  the regeneration off;
- the platform's three templates are readable by any tenant, and a tenant cannot
  write the global catalog.

Requires the local stack: `docker compose up -d --build migrate`.
Skipped (never silently passed) when the database is unreachable.
"""

import os
import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import selectinload

from aerset_api.services import evaluate_shoot
from aerset_domain.enums import ChecklistBacking, ChecklistState, Environment
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.persistence.models import (
    ChecklistItem,
    ChecklistOrigin,
    ChecklistTemplate,
    Location,
    Project,
    Shoot,
)

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def tenant():
    """One tenant, created by the owner role, dropped afterwards."""
    tid = f"t-ops-{uuid.uuid4().hex[:8]}"
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tid}
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield tid
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
    await engine.dispose()


@pytest_asyncio.fixture
async def session_factory():
    """Sessions through the APP role, so RLS is in force exactly as in the API."""
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


async def _bind(session, tenant_id: str) -> None:
    """What auth.py does per request: bind the transaction to the tenant."""
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


async def _make_shoot(session, tenant_id: str) -> uuid.UUID:
    project = Project(tenant_id=tenant_id, title="P", slug=f"p-{uuid.uuid4().hex[:6]}")
    location = Location(tenant_id=tenant_id, name="L", environment=Environment.URBAN)
    session.add_all([project, location])
    await session.flush()
    shoot = Shoot(
        tenant_id=tenant_id,
        project_id=project.id,
        location_id=location.id,
        scheduled_date=date.today() + timedelta(days=30),
    )
    session.add(shoot)
    await session.flush()
    return shoot.id


async def _load(session, shoot_id: uuid.UUID) -> Shoot:
    return (
        await session.execute(
            select(Shoot)
            .options(
                selectinload(Shoot.checklist_items),
                selectinload(Shoot.permit_requests),
                selectinload(Shoot.equipment),
                selectinload(Shoot.location),
            )
            .where(Shoot.id == shoot_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _items(session, shoot_id: uuid.UUID, origin: ChecklistOrigin) -> list[ChecklistItem]:
    rows = await session.execute(
        select(ChecklistItem)
        .where(ChecklistItem.shoot_id == shoot_id, ChecklistItem.origin == origin)
        .order_by(ChecklistItem.sort)
    )
    return list(rows.scalars())


async def test_reevaluating_does_not_destroy_operational_items(session_factory, tenant):
    """THE regression test. Re-evaluating a shoot must leave the pilot's field
    checklist exactly as it was — same rows, same ids, same ticks."""
    async with session_factory() as session:
        await _bind(session, tenant)
        shoot_id = await _make_shoot(session, tenant)

        # First evaluation: the regulatory checklist is generated.
        await evaluate_shoot(session, await _load(session, shoot_id))
        engine_first = await _items(session, shoot_id, ChecklistOrigin.ENGINE)
        assert engine_first, "the engine must generate its own checklist"

        # The pilot instantiates a preflight and ticks part of it.
        template = (
            await session.execute(
                select(ChecklistTemplate).where(
                    ChecklistTemplate.tenant_id.is_(None), ChecklistTemplate.kind == "PREFLIGHT"
                )
            )
        ).scalar_one()
        for i, raw in enumerate(template.items):
            session.add(
                ChecklistItem(
                    tenant_id=tenant,
                    shoot_id=shoot_id,
                    label=raw["label"],
                    section=raw["section"],
                    state=ChecklistState.TODO,
                    sort=1000 + i,
                    origin=ChecklistOrigin.OPERATIONAL,
                    # Since migration 0094 an operational row must say what backs
                    # it, and the CHECK refuses NULL — see test_checklist_backing.
                    backing=ChecklistBacking.OPERATIONAL,
                    item_key=raw["key"],
                )
            )
        # One extra item of the operator's own, on top of the template.
        session.add(
            ChecklistItem(
                tenant_id=tenant,
                shoot_id=shoot_id,
                label="Aviso al ayuntamiento entregado en mano",
                section="Entorno",
                state=ChecklistState.TODO,
                sort=2000,
                origin=ChecklistOrigin.OPERATIONAL,
                backing=ChecklistBacking.OPERATIONAL,
            )
        )
        await session.flush()

        before = await _items(session, shoot_id, ChecklistOrigin.OPERATIONAL)
        assert len(before) == len(template.items) + 1
        before[0].state = ChecklistState.DONE
        before[1].state = ChecklistState.N_A
        await session.flush()
        snapshot = {(i.id, i.section, i.label, i.state, i.sort) for i in before}

        # Two more evaluations — the second one on a reloaded shoot, which is
        # how it happens in production (equipment change, date change, manual
        # re-evaluation).
        await evaluate_shoot(session, await _load(session, shoot_id))
        await evaluate_shoot(session, await _load(session, shoot_id))

        after = await _items(session, shoot_id, ChecklistOrigin.OPERATIONAL)
        assert {(i.id, i.section, i.label, i.state, i.sort) for i in after} == snapshot, (
            "re-evaluating a shoot destroyed or altered the operational checklist"
        )
        assert sum(1 for i in after if i.state == ChecklistState.DONE) == 1
        assert sum(1 for i in after if i.state == ChecklistState.N_A) == 1

        # And the engine checklist is still regenerated — the fix must not be
        # "stop regenerating".
        engine_after = await _items(session, shoot_id, ChecklistOrigin.ENGINE)
        assert [i.label for i in engine_after] == [i.label for i in engine_first]
        assert {i.id for i in engine_after}.isdisjoint({i.id for i in engine_first})

        await session.rollback()


async def test_engine_state_still_survives_reevaluation(session_factory, tenant):
    """The pre-existing guarantee, unchanged: a ticked regulatory item keeps its
    state across evaluations even though the row itself is recreated."""
    async with session_factory() as session:
        await _bind(session, tenant)
        shoot_id = await _make_shoot(session, tenant)
        await evaluate_shoot(session, await _load(session, shoot_id))

        items = await _items(session, shoot_id, ChecklistOrigin.ENGINE)
        items[0].state = ChecklistState.DONE
        label = items[0].label
        await session.flush()

        await evaluate_shoot(session, await _load(session, shoot_id))
        after = {i.label: i.state for i in await _items(session, shoot_id, ChecklistOrigin.ENGINE)}
        assert after[label] == ChecklistState.DONE

        await session.rollback()


async def test_existing_rows_default_to_engine(session_factory, tenant):
    """The column's server_default is what makes every pre-0011 row correct: a
    row written without `origin` belongs to the engine, and is regenerated."""
    async with session_factory() as session:
        await _bind(session, tenant)
        shoot_id = await _make_shoot(session, tenant)
        await session.execute(
            text(
                "INSERT INTO checklist_items (id,tenant_id,shoot_id,label,section,state,sort) "
                "VALUES (gen_random_uuid(),:t,:s,'Legacy row','GEAR','TODO',0)"
            ),
            {"t": tenant, "s": shoot_id},
        )
        row = (
            await session.execute(
                text("SELECT origin FROM checklist_items WHERE shoot_id = :s"), {"s": shoot_id}
            )
        ).scalar_one()
        assert row == ChecklistOrigin.ENGINE

        await evaluate_shoot(session, await _load(session, shoot_id))
        labels = [i.label for i in await _items(session, shoot_id, ChecklistOrigin.ENGINE)]
        assert "Legacy row" not in labels

        await session.rollback()


async def test_platform_templates_are_readable_by_any_tenant(session_factory, tenant):
    """The three default templates ship as global rows, like permit_rules."""
    async with session_factory() as session:
        await _bind(session, tenant)
        rows = (
            (
                await session.execute(
                    select(ChecklistTemplate).where(ChecklistTemplate.tenant_id.is_(None))
                )
            )
            .scalars()
            .all()
        )
        assert {r.kind for r in rows} == {"PREFLIGHT", "POSTFLIGHT", "PRESHOOT"}
        assert all(len(r.items) > 0 for r in rows)
        await session.rollback()


async def test_tenant_cannot_write_the_global_template_catalog(session_factory, tenant):
    """A tenant may add its own templates, never touch the platform's."""
    async with session_factory() as session:
        await _bind(session, tenant)
        with pytest.raises(ProgrammingError, match="row-level security"):
            await session.execute(
                text(
                    "INSERT INTO checklist_templates (tenant_id,kind,title,items) "
                    "VALUES (NULL,'PREFLIGHT','EVIL','[]'::jsonb)"
                )
            )
        await session.rollback()

    async with session_factory() as session:
        await _bind(session, tenant)
        result = await session.execute(
            text("UPDATE checklist_templates SET title='HACKED' WHERE tenant_id IS NULL")
        )
        assert result.rowcount == 0
        await session.rollback()


async def test_tenant_template_is_private_to_that_tenant(session_factory, tenant):
    """And a tenant's own template is not visible to anyone else."""
    async with session_factory() as session:
        await _bind(session, tenant)
        own = ChecklistTemplate(
            tenant_id=tenant,
            kind="PREFLIGHT",
            title="Mi preflight",
            items=[
                {
                    "key": "own.0",
                    "section": "Entorno",
                    "label": "Avisar al cliente",
                    "sort": 0,
                    "backing": "OPERATIONAL",
                }
            ],
        )
        session.add(own)
        await session.flush()
        await session.commit()

    try:
        async with session_factory() as session:
            await _bind(session, f"t-other-{uuid.uuid4().hex[:8]}")
            rows = (
                (
                    await session.execute(
                        select(ChecklistTemplate).where(ChecklistTemplate.tenant_id.is_not(None))
                    )
                )
                .scalars()
                .all()
            )
            assert rows == []
            await session.rollback()
    finally:
        async with session_factory() as session:
            await _bind(session, tenant)
            await session.execute(
                text("DELETE FROM checklist_templates WHERE tenant_id = :t"), {"t": tenant}
            )
            await session.commit()
