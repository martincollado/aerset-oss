# SPDX-License-Identifier: AGPL-3.0-or-later
"""The operational checklist catalogue: whose it is, and what backs each line.

Issue #229, migration 0094. Against a REAL database and through the APP role, so
RLS is in force exactly as it is in the API — a double would prove that the code
does what the code does.

Five properties, and each one is a way this feature could silently stop working:

1. **The house templates are readable by every tenant and writable by none.** The
   `permit_rules` shape. If the write policy ever widened, one studio could edit
   the catalogue every other studio flies with, and nothing would raise.
2. **The ticks are isolated per tenant**, checked with TWO real tenants — an
   assertion made with one tenant proves nothing about isolation.
3. **A tenant can switch off ONE house line**, and a switched-off line is not
   copied into a shoot. A switch that leaves the line arriving anyway is a switch
   that switches nothing.
4. **No `SOURCED` line can enter without its `source_url` and its `reviewed_at`.**
   Enforced in the database, so it holds for a caller that never asks the enum.
5. **An engine row carries no backing**, because its provenance lives on the rule
   it came from — and the same `CHECK` refuses to let one be written.

The probes are the other half: each guard is exercised with the offending row, so
none of these can pass by finding nothing.

Requires the local stack: `docker compose up -d --build migrate`.
Skipped (never silently passed) when the database is unreachable.
"""

import os
import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from aerset_api.refusals import InvalidChecklist
from aerset_api.routes.checklists import (
    ChecklistTemplateIn,
    ChecklistTemplateItemIn,
    InstantiateIn,
    ItemToggle,
    OperationalItemIn,
    add_operational_item,
    create_template,
    instantiate_template,
    list_templates,
    toggle_item,
)
from aerset_domain.checklists import TENANT_KEY_PREFIX, summarise
from aerset_domain.enums import (
    ChecklistBacking,
    ChecklistState,
    Environment,
    MemberRole,
)
from aerset_domain.errors import NotFoundError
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


class _Principal:
    """A stand-in for `auth.Principal`.

    Deliberately fabricated, unlike the sessions `test_team_removals.py` builds:
    nothing here is about WHICH ROLE may act — these routes are open to any member
    on purpose — and everything is about the tenant boundary, which is set on the
    transaction and enforced by PostgreSQL, not by this object.
    """

    def __init__(self, tenant_id: str):
        self.tenant_id = tenant_id
        self.user_id = f"u-{tenant_id}"
        self.email = f"{tenant_id}@example.test"
        self.role = MemberRole.OWNER
        # What language to refuse in (issue #226). The real `Principal` carries
        # it and the routes read it, so the stand-in has to as well or a refusal
        # is untestable from here.
        self.locale = "es"


@pytest_asyncio.fixture
async def tenants():
    """TWO tenants, created by the owner role and dropped afterwards."""
    ids = [f"t-cl-{uuid.uuid4().hex[:8]}" for _ in range(2)]
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            for tid in ids:
                await conn.execute(
                    text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'),
                    {"id": tid},
                )
                await conn.execute(
                    text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"),
                    {"t": tid},
                )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield ids
    async with engine.begin() as conn:
        for tid in ids:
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


async def _house(session, kind: str) -> ChecklistTemplate:
    return (
        await session.execute(
            select(ChecklistTemplate).where(
                ChecklistTemplate.tenant_id.is_(None), ChecklistTemplate.kind == kind
            )
        )
    ).scalar_one()


# ---------------------------------------------------------------------------
# 1 · The house catalogue: everybody reads it, nobody edits it
# ---------------------------------------------------------------------------


async def test_the_house_templates_are_the_three_moments_and_carry_their_backing(
    session_factory, tenants
):
    async with session_factory() as session:
        await _bind(session, tenants[0])
        served = await list_templates(session, _Principal(tenants[0]))

    house = {t.kind: t for t in served if t.is_global}
    assert set(house) == {"PRESHOOT", "PREFLIGHT", "POSTFLIGHT"}
    for template in house.values():
        assert template.items, f"{template.kind} arrived empty"
        for item in template.items:
            assert item.key, "an item with no key cannot be disabled"
            # The owner's three lists are operating criteria end to end. A line
            # that claimed a source would have to carry it, and the database
            # would refuse it otherwise — see the guard further down.
            assert item.backing is ChecklistBacking.OPERATIONAL
            assert item.source_url is None and item.reviewed_at is None
            assert not item.disabled_by_tenant


async def test_the_house_catalogue_is_not_the_tenants_to_write(session_factory, tenants):
    """The `permit_rules` shape, checked through the APP role.

    `checklist_templates` is `ENABLE`d and deliberately NOT `FORCE`d, so the owner
    maintains the global rows; what must hold is that `aerset_app` cannot touch
    them. An UPDATE that matched would put one studio's wording into every other
    studio's checklist.
    """
    async with session_factory() as session:
        await _bind(session, tenants[0])
        rewritten = await session.execute(
            text(
                "UPDATE checklist_templates SET title = 'secuestrada' "
                "WHERE tenant_id IS NULL RETURNING id"
            )
        )
        assert rewritten.fetchall() == [], "a tenant has rewritten the global catalogue"
        removed = await session.execute(
            text("DELETE FROM checklist_templates WHERE tenant_id IS NULL RETURNING id")
        )
        assert removed.fetchall() == [], "a tenant has deleted from the global catalogue"
        await session.rollback()


async def test_a_tenants_own_template_is_OPERATIONAL_and_gets_ITS_OWN_KEYS(
    session_factory, tenants
):
    """Neither `backing` nor `key` travel in the body, and both halves matter.

    A tenant that could declare its own line `SOURCED` would be asserting OUR
    review work — the `specs_source` bug. A tenant that could choose the key could
    write `preflight.safety.rth` and collide with the catalogue's own switch.
    """
    async with session_factory() as session:
        await _bind(session, tenants[0])
        created = await create_template(
            ChecklistTemplateIn(
                kind="PREFLIGHT",
                title="La mía",
                items=[
                    ChecklistTemplateItemIn(section="Entorno", label="Avisar al ayuntamiento"),
                    ChecklistTemplateItemIn(section="Entorno", label="Cerrar el acceso"),
                ],
            ),
            session,
            _Principal(tenants[0]),
        )
        assert not created.is_global
        for item in created.items:
            assert item.backing is ChecklistBacking.OPERATIONAL
            assert item.key.startswith(TENANT_KEY_PREFIX)
        assert len({i.key for i in created.items}) == 2
        await session.rollback()


async def test_a_tenant_does_not_see_another_tenants_template(session_factory, tenants):
    async with session_factory() as session:
        await _bind(session, tenants[0])
        await create_template(
            ChecklistTemplateIn(
                kind="POSTFLIGHT",
                title="Sólo de A",
                items=[ChecklistTemplateItemIn(section="X", label="Y")],
            ),
            session,
            _Principal(tenants[0]),
        )
        await session.commit()

    try:
        async with session_factory() as session:
            await _bind(session, tenants[1])
            served = await list_templates(session, _Principal(tenants[1]))
            assert [t.title for t in served if not t.is_global] == []
            assert len([t for t in served if t.is_global]) == 3
    finally:
        async with session_factory() as session:
            await _bind(session, tenants[0])
            await session.execute(
                text("DELETE FROM checklist_templates WHERE tenant_id = :t"), {"t": tenants[0]}
            )
            await session.commit()


# ---------------------------------------------------------------------------
# 2 · The ticks are one shoot's, and one tenant's
# ---------------------------------------------------------------------------


async def test_the_ticks_are_isolated_between_two_real_tenants(session_factory, tenants):
    """Two tenants, each with its own shoot and its own copy of the same house
    list. What must never happen is one seeing — or ticking — the other's."""
    shoots = {}
    for tid in tenants:
        async with session_factory() as session:
            await _bind(session, tid)
            shoot_id = await _make_shoot(session, tid)
            template = await _house(session, "PREFLIGHT")
            await instantiate_template(
                shoot_id, InstantiateIn(template_id=template.id), session, _Principal(tid)
            )
            await session.commit()
            shoots[tid] = shoot_id

    async with session_factory() as session:
        await _bind(session, tenants[0])
        mine = list(
            (
                await session.execute(
                    select(ChecklistItem).where(ChecklistItem.origin == ChecklistOrigin.OPERATIONAL)
                )
            ).scalars()
        )
        assert mine, "tenant A cannot see its own checklist"
        assert {i.shoot_id for i in mine} == {shoots[tenants[0]]}, (
            "a tenant sees another one's ticks: the database is not the one isolating them"
        )
        # Ticking one of A's lines must not reach B's identical copy.
        mine[0].state = ChecklistState.DONE
        await session.commit()

    async with session_factory() as session:
        await _bind(session, tenants[1])
        theirs = list(
            (
                await session.execute(
                    select(ChecklistItem).where(ChecklistItem.origin == ChecklistOrigin.OPERATIONAL)
                )
            ).scalars()
        )
        assert theirs
        assert all(i.state == ChecklistState.TODO for i in theirs)
        state = summarise(theirs)
        assert state.ticked == 0 and state.moments == ("PREFLIGHT",)


async def test_a_copied_line_carries_its_backing_and_the_key_it_came_from(session_factory, tenants):
    """Frozen on the row, so a list run in the field keeps saying what backed it
    even after the catalogue moves."""
    async with session_factory() as session:
        await _bind(session, tenants[0])
        shoot_id = await _make_shoot(session, tenants[0])
        template = await _house(session, "POSTFLIGHT")
        copied = await instantiate_template(
            shoot_id, InstantiateIn(template_id=template.id), session, _Principal(tenants[0])
        )
        assert len(copied) == len(template.items)
        for item in copied:
            assert item.backing == ChecklistBacking.OPERATIONAL
            assert item.item_key and item.item_key.startswith("postflight.")
        await session.rollback()


async def test_an_own_line_with_nothing_written_on_it_is_refused(session_factory, tenants):
    """A blank line is not a small mistake: it is the point of the line missing.

    Review #166. `label` was bounded only by `max_length`, so `""` and `"   "`
    both came back 201 and left a row that can be ticked and cannot be read —
    measured on a shoot whose screen said «0/2 MARCADOS» over two empty rows with
    their MARCAR and QUITAR buttons. Both shapes are asserted because the
    whitespace-only one is what a form actually posts.
    """
    async with session_factory() as session:
        await _bind(session, tenants[0])
        shoot_id = await _make_shoot(session, tenants[0])
        for blank in ("", "   "):
            with pytest.raises(InvalidChecklist) as refused:
                await add_operational_item(
                    shoot_id,
                    OperationalItemIn(section="Propio", label=blank),
                    session,
                    _Principal(tenants[0]),
                )
            assert refused.value.code == "checklist.item_needs_a_label"
        # And the probe in the other direction: a line WITH text still goes in,
        # so the guard is not simply refusing everything. The surrounding spaces
        # are dropped, which is why the label comes back trimmed.
        written = await add_operational_item(
            shoot_id,
            OperationalItemIn(section="Propio", label="  Avisar al vigilante del faro  "),
            session,
            _Principal(tenants[0]),
        )
        assert written.label == "Avisar al vigilante del faro"
        await session.rollback()


# ---------------------------------------------------------------------------
# 3 · Switching off ONE house line
# ---------------------------------------------------------------------------


async def test_a_tenant_switches_off_one_house_line_and_it_stops_being_copied(
    session_factory, tenants
):
    async with session_factory() as session:
        await _bind(session, tenants[0])
        template = await _house(session, "PREFLIGHT")
        victim = template.items[0]["key"]

        await toggle_item(victim, ItemToggle(disabled=True), session, _Principal(tenants[0]))

        served = {t.kind: t for t in await list_templates(session, _Principal(tenants[0]))}
        off = [i for i in served["PREFLIGHT"].items if i.disabled_by_tenant]
        assert [i.key for i in off] == [victim]

        shoot_id = await _make_shoot(session, tenants[0])
        copied = await instantiate_template(
            shoot_id, InstantiateIn(template_id=template.id), session, _Principal(tenants[0])
        )
        assert victim not in {i.item_key for i in copied}, (
            "a disabled item was copied anyway: the switch turns nothing off"
        )
        assert len(copied) == len(template.items) - 1

        # And it comes back on, which is the half a one-way switch would miss.
        await toggle_item(victim, ItemToggle(disabled=False), session, _Principal(tenants[0]))
        served = {t.kind: t for t in await list_templates(session, _Principal(tenants[0]))}
        assert not any(i.disabled_by_tenant for i in served["PREFLIGHT"].items)
        await session.rollback()


async def test_one_tenants_switch_does_not_reach_another(session_factory, tenants):
    async with session_factory() as session:
        await _bind(session, tenants[0])
        template = await _house(session, "PRESHOOT")
        victim = template.items[0]["key"]
        await toggle_item(victim, ItemToggle(disabled=True), session, _Principal(tenants[0]))
        await session.commit()

    try:
        async with session_factory() as session:
            await _bind(session, tenants[1])
            served = {t.kind: t for t in await list_templates(session, _Principal(tenants[1]))}
            assert not any(i.disabled_by_tenant for i in served["PRESHOOT"].items)
    finally:
        async with session_factory() as session:
            await _bind(session, tenants[0])
            await session.execute(
                text("DELETE FROM tenant_checklist_item_overrides WHERE tenant_id = :t"),
                {"t": tenants[0]},
            )
            await session.commit()


async def test_only_a_HOUSE_line_can_be_switched_off(session_factory, tenants):
    """A key nobody publishes is a 404, not a row.

    Two reasons in one: an override on a key that does not exist switches nothing
    off and nothing ever cleans it up, and answering anything other than 404 would
    turn this endpoint into a way to probe for keys.
    """
    async with session_factory() as session:
        await _bind(session, tenants[0])
        with pytest.raises(NotFoundError):
            await toggle_item(
                "preflight.inventado", ItemToggle(disabled=True), session, _Principal(tenants[0])
            )
        own = await create_template(
            ChecklistTemplateIn(
                kind="PREFLIGHT",
                title="La mía",
                items=[ChecklistTemplateItemIn(section="X", label="Y")],
            ),
            session,
            _Principal(tenants[0]),
        )
        with pytest.raises(NotFoundError):
            await toggle_item(
                own.items[0].key, ItemToggle(disabled=True), session, _Principal(tenants[0])
            )
        await session.rollback()


# ---------------------------------------------------------------------------
# 4 · The guard: a SOURCED line without its source cannot be written
# ---------------------------------------------------------------------------


async def test_a_sourced_item_cannot_be_written_without_its_source_and_its_date(
    session_factory, tenants
):
    """The database refuses it, so a caller that never asks the enum still cannot.

    Written straight against the table with the app role rather than through a
    route: what has to hold is that the rejection survives a caller nobody wrote.
    """
    async with session_factory() as session:
        await _bind(session, tenants[0])
        shoot_id = await _make_shoot(session, tenants[0])
        await session.commit()

    async def _write(**extra):
        async with session_factory() as session:
            await _bind(session, tenants[0])
            session.add(
                ChecklistItem(
                    tenant_id=tenants[0],
                    shoot_id=shoot_id,
                    label="Con fuente",
                    section="Meteorología",
                    state=ChecklistState.TODO,
                    sort=5000,
                    origin=ChecklistOrigin.OPERATIONAL,
                    **extra,
                )
            )
            await session.flush()

    with pytest.raises((IntegrityError, DBAPIError), match="ck_checklist_items_sourced_is_backed"):
        await _write(backing=ChecklistBacking.SOURCED)
    with pytest.raises((IntegrityError, DBAPIError), match="ck_checklist_items_sourced_is_backed"):
        await _write(backing=ChecklistBacking.SOURCED, source_url="https://www.boe.es/x")
    with pytest.raises((IntegrityError, DBAPIError), match="ck_checklist_items_sourced_is_backed"):
        await _write(backing=ChecklistBacking.SOURCED, reviewed_at=date(2026, 8, 20))

    # The probe from the other side: WITH both, it goes in. Without this the
    # three rejections above could be passing for the wrong reason.
    await _write(
        backing=ChecklistBacking.SOURCED,
        source_url="https://www.boe.es/x",
        reviewed_at=date(2026, 8, 20),
    )


async def test_an_operational_row_must_declare_its_backing_and_an_engine_row_must_not(
    session_factory, tenants
):
    """The two halves of the same `CHECK`.

    An operational line with no backing would be a line whose provenance nobody
    stated; an engine line WITH one would be claiming as our criterion something
    derived from a rule that already carries its source.
    """
    async with session_factory() as session:
        await _bind(session, tenants[0])
        shoot_id = await _make_shoot(session, tenants[0])
        await session.commit()

    async def _write(**extra):
        async with session_factory() as session:
            await _bind(session, tenants[0])
            session.add(
                ChecklistItem(
                    tenant_id=tenants[0],
                    shoot_id=shoot_id,
                    label="X",
                    section="Y",
                    state=ChecklistState.TODO,
                    sort=6000,
                    **extra,
                )
            )
            await session.flush()

    with pytest.raises((IntegrityError, DBAPIError), match="ck_checklist_items_backing"):
        await _write(origin=ChecklistOrigin.OPERATIONAL, backing=None)
    with pytest.raises((IntegrityError, DBAPIError), match="ck_checklist_items_backing"):
        await _write(origin=ChecklistOrigin.ENGINE, backing=ChecklistBacking.OPERATIONAL)

    # Both legal shapes still go in.
    await _write(origin=ChecklistOrigin.ENGINE, backing=None)
    await _write(origin=ChecklistOrigin.OPERATIONAL, backing=ChecklistBacking.OPERATIONAL)


async def test_a_template_cannot_carry_a_sourced_item_with_no_source(session_factory, tenants):
    """The same rule one table over, where the items are JSONB.

    A `CHECK` may not hold a subquery, so it is a jsonpath — and the case that
    three-valued logic gets wrong is exactly this one: the key ABSENT, not a key
    with the wrong value.
    """
    async with session_factory() as session:
        await _bind(session, tenants[0])
        with pytest.raises(
            (IntegrityError, DBAPIError), match="ck_checklist_template_items_backed"
        ):
            await session.execute(
                text(
                    "INSERT INTO checklist_templates (tenant_id, kind, title, items) "
                    "VALUES (:t, 'PREFLIGHT', 'x', "
                    """CAST('[{"key":"k","section":"s","label":"l","backing":"SOURCED"}]' """
                    "AS jsonb))"
                ),
                {"t": tenants[0]},
            )
        await session.rollback()

    async with session_factory() as session:
        await _bind(session, tenants[0])
        with pytest.raises(
            (IntegrityError, DBAPIError), match="ck_checklist_template_items_backed"
        ):
            await session.execute(
                text(
                    "INSERT INTO checklist_templates (tenant_id, kind, title, items) "
                    "VALUES (:t, 'PREFLIGHT', 'x', "
                    """CAST('[{"section":"s","label":"l","backing":"OPERATIONAL"}]' """
                    "AS jsonb))"
                ),
                {"t": tenants[0]},
            )
        await session.rollback()

    # And the well-formed one goes in, so the two rejections are not vacuous.
    async with session_factory() as session:
        await _bind(session, tenants[0])
        await session.execute(
            text(
                "INSERT INTO checklist_templates (tenant_id, kind, title, items) "
                "VALUES (:t, 'PREFLIGHT', 'buena', "
                """CAST('[{"key":"own.0","section":"s","label":"l","backing":"SOURCED","""
                """"source_url":"https://www.boe.es/x","reviewed_at":"2026-08-20"}]' """
                "AS jsonb))"
            ),
            {"t": tenants[0]},
        )
        await session.rollback()
