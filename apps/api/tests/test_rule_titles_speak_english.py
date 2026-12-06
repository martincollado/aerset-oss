# SPDX-License-Identifier: AGPL-3.0-or-later
"""A permit rule's TITLE reaches an English reader in English; everything else does not move.

Migration 0164 / issue #521. Against a real database, with the roles of production: the
global titles are read by `aerset_app`, a tenant's own rule and a title frozen under an
older wording are left as they are, and the stored (Spanish) copy that the PDFs and the
authority mails print is never rewritten.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api import rule_titles
from aerset_api.routes.checklists import _template_out
from aerset_api.routes.permits import list_rules
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.persistence.models import ChecklistTemplate

APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)
ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)

pytestmark = pytest.mark.asyncio

NIGHT_ES = "Operación nocturna"
NIGHT_EN = "Night operation"


class _Principal:
    def __init__(self, tenant_id: str, locale: str) -> None:
        self.tenant_id = tenant_id
        self.user_id = "u"
        self.locale = locale


@pytest_asyncio.fixture
async def studio():
    admin = build_engine(ADMIN_URL)
    try:
        async with admin.connect() as conn:
            has = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_name = 'permit_rules' AND column_name = 'title_i18n'"
                    )
                )
            ).scalar_one()
            seeded = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM permit_rules WHERE tenant_id IS NULL AND code = 'NIGHT_OPS'"
                    )
                )
            ).scalar_one()
    except Exception as exc:  # pragma: no cover
        await admin.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    if not has or not seeded:
        await admin.dispose()
        pytest.skip("database is not migrated and seeded to head")

    tenant = f"rt-{uuid.uuid4().hex[:8]}"
    async with admin.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": tenant},
        )
        # The tenant's OWN rule, typed in English by somebody: it must come out as typed.
        await conn.execute(
            text(
                "INSERT INTO permit_rules (id, tenant_id, code, title, checklist_label) "
                "VALUES (gen_random_uuid(), :t, 'MY_OWN', 'My own English title', 'tick')"
            ),
            {"t": tenant},
        )
    app = build_engine(APP_URL)
    factory = build_session_factory(app)
    try:
        yield tenant, factory
    finally:
        async with admin.begin() as conn:
            await conn.execute(text("DELETE FROM permit_rules WHERE tenant_id = :t"), {"t": tenant})
            await conn.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": tenant})
        await app.dispose()
        await admin.dispose()


async def _session(factory, tenant):
    session = factory()
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
    return session


async def test_the_listing_speaks_the_account_language_and_leaves_the_rest(studio) -> None:
    tenant, factory = studio
    async with await _session(factory, tenant) as session:
        english_rules = await list_rules(
            session,
            _Principal(tenant, "en"),  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        )
        english = {r.code: r for r in english_rules}
        spanish_rules = await list_rules(
            session,
            _Principal(tenant, "es"),  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        )
        spanish = {r.code: r for r in spanish_rules}
    assert english["NIGHT_OPS"].title == NIGHT_EN
    assert spanish["NIGHT_OPS"].title == NIGHT_ES
    # The tenant's own rule is shown as typed, in both languages.
    assert english["MY_OWN"].title == spanish["MY_OWN"].title == "My own English title"
    # And the rule's TEXT, line and authority are the regulation: identical in both.
    for code in ("NIGHT_OPS", "CTR_COORDINATION", "AESA_OPERATOR"):
        assert english[code].description_md == spanish[code].description_md
        assert english[code].checklist_label == spanish[code].checklist_label
        assert english[code].authority == spanish[code].authority
        assert english[code].source_url == spanish[code].source_url


async def test_a_frozen_copy_is_translated_only_while_it_is_the_platforms_title(studio) -> None:
    tenant, factory = studio
    async with await _session(factory, tenant) as session:
        titles = await rule_titles.translations(session, "en")
        assert await rule_titles.translations(session, "es") == {}
    assert rule_titles.title_for("NIGHT_OPS", NIGHT_ES, titles) == NIGHT_EN
    # A copy frozen under an older wording, or a title the tenant typed over a global
    # code, is NOT replaced: a Spanish screen, never a wrong English one.
    assert rule_titles.title_for("NIGHT_OPS", "Vuelo de noche (antiguo)", titles) == (
        "Vuelo de noche (antiguo)"
    )
    assert rule_titles.title_for("NO_SUCH_RULE", "Lo que sea", titles) == "Lo que sea"


async def test_the_house_templates_are_translated_and_a_tenants_own_is_not(studio) -> None:
    tenant, factory = studio
    async with await _session(factory, tenant) as session:
        mine = ChecklistTemplate(
            id=uuid.uuid4(),
            tenant_id=tenant,
            kind="PREFLIGHT",
            title="Mi lista",
            description="Mía",
            items=[],
        )
        rows = (
            await session.execute(
                text("SELECT id FROM checklist_templates WHERE tenant_id IS NULL")
            )
        ).all()
        assert len(rows) == 3
        from sqlalchemy import select

        globals_ = (
            (
                await session.execute(
                    select(ChecklistTemplate).where(ChecklistTemplate.tenant_id.is_(None))
                )
            )
            .scalars()
            .all()
        )
        english = {t.kind: _template_out(t, set(), "en") for t in globals_}
        spanish = {t.kind: _template_out(t, set(), "es") for t in globals_}
        own_en = _template_out(mine, set(), "en")
    assert english["PRESHOOT"].title == "The day before"
    assert spanish["PRESHOOT"].title == "El día antes"
    assert (
        english["PREFLIGHT"].description
        == "The check at the location, with the drone in front of you."
    )
    assert spanish["PREFLIGHT"].description == "El repaso en la localización, con el dron delante."
    assert own_en.title == "Mi lista" and own_en.description == "Mía"
