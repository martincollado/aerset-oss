# SPDX-License-Identifier: AGPL-3.0-or-later
"""«No sugerir» has a row of its own, and it is one PERSON's (wave 64c).

Wave 64c wrote no migration and said so: the silence was the `read_at` of the
person's own notice, which is durable and free and which has one asymmetry — a
field the weekly sweep has not announced yet has no row to mark, so the screen
could not offer to silence it and said so in a sentence. Migration 0117 is the
table that wave could not write.

Four properties, and each one is a different way of getting this wrong:

- **the silence works with nothing announced**, which is the whole debt;
- **it is one PERSON's**, not the studio's — the policy asks for
  `app_current_user()` and a colleague of the same studio reads nothing of it.
  A cross-tenant test would pass here for the wrong reason: the tenant half
  refuses everybody, and what has to be measured is the half that does not;
- **it cannot be edited or deleted by the application role**, because a silence
  is written once and read for ever, and un-silencing is a product decision
  nobody has taken;
- **a second press changes nothing and says so**, because the write is an
  `INSERT … ON CONFLICT DO NOTHING` and not an `UPDATE`.

## It skips, it never passes silently

Asserted of the live database, with the application role where the product uses
the application role — a privilege can only be asserted against a role built
like production's.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from aerset_domain.enums import MemberRole
from aerset_domain.persistence.database import build_engine
from aerset_domain.spot_suggestions import site_key

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

#: A key of the family, built by the function that writes them rather than typed:
#: the route refuses anything `is_site_key` does not recognise, and a literal here
#: would be a second, weaker copy of that format.
A_FIELD = site_key(43.46963, -3.76573)
ANOTHER_FIELD = site_key(43.12345, -4.01234)


@pytest_asyncio.fixture
async def app_engine():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def studio(black_box_admin_engine):
    """One studio and TWO people inside it. That second person is the whole point."""
    async with black_box_admin_engine.connect() as conn:
        present = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' "
                    "AND table_name = 'spot_suggestion_dismissals'"
                )
            )
        ).scalar_one()
    if not present:
        pytest.skip("migration 0117 is not applied: run `alembic upgrade head`")

    mark = uuid.uuid4().hex[:8]
    tenant = f"sil-{mark}"
    mine, theirs = f"sil-{mark}-mine", f"sil-{mark}-theirs"
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:id,:id,:id,now())'),
            {"id": tenant},
        )
        await conn.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tenant}
        )
        for uid in (mine, theirs):
            await conn.execute(
                text(
                    'INSERT INTO "user"(id,name,email,"emailVerified","createdAt","updatedAt") '
                    "VALUES (:u,:u,:e,true,now(),now())"
                ),
                {"u": uid, "e": f"{uid}@example.test"},
            )
            await conn.execute(
                text(
                    'INSERT INTO "member"(id,"organizationId","userId",role,"createdAt") '
                    "VALUES (:i,:t,:u,'member',now())"
                ),
                {"i": uuid.uuid4().hex, "t": tenant, "u": uid},
            )
    yield {"tenant": tenant, "mine": mine, "theirs": theirs}
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tenant})
        for uid in (mine, theirs):
            await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": uid})


async def _silences(engine, tenant: str, user: str) -> list[str]:
    """What THIS person sees of the table, under the two contexts the route sets."""
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": tenant})
        await conn.execute(text("SELECT set_config('app.user_id', :u, false)"), {"u": user})
        rows = (
            await conn.execute(text("SELECT key FROM spot_suggestion_dismissals ORDER BY key"))
        ).all()
    return [row[0] for row in rows]


async def test_a_field_that_was_never_announced_can_be_silenced(black_box_engine, studio):
    """The debt of 64c, closed: `announced: false` no longer stops anything.

    Nothing has written a notice for this field — the weekly sweep has not run —
    and the answer is still `dismissed: true`, because the silence has a row of
    its own. Before 0117 this same call answered `false` on both counts and the
    screen had to explain why in a sentence.
    """
    async with as_(
        black_box_engine, studio["tenant"], studio["mine"], role=MemberRole.MEMBER
    ) as http:
        answer = await http.post(f"/spots/suggestions/{A_FIELD}/dismiss")
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"dismissed": True, "announced": False}
    assert await _silences(black_box_engine, studio["tenant"], studio["mine"]) == [A_FIELD]


async def test_the_silence_is_one_persons_and_a_COLLEAGUE_reads_none_of_it(
    black_box_engine, studio
):
    """Two people of the SAME studio, which is the only pair that measures this.

    A colleague is not shown what somebody else does not want to hear about: the
    policy asks for `app_current_user()`, so the row is invisible to them and
    their own strip goes on suggesting that field. And it is zero rows and no
    error — the frontier fails closed, as every `FORCE` table in this repository
    does.
    """
    async with as_(
        black_box_engine, studio["tenant"], studio["mine"], role=MemberRole.MEMBER
    ) as http:
        await http.post(f"/spots/suggestions/{A_FIELD}/dismiss")
    async with as_(
        black_box_engine, studio["tenant"], studio["theirs"], role=MemberRole.MEMBER
    ) as http:
        await http.post(f"/spots/suggestions/{ANOTHER_FIELD}/dismiss")

    assert await _silences(black_box_engine, studio["tenant"], studio["mine"]) == [A_FIELD]
    assert await _silences(black_box_engine, studio["tenant"], studio["theirs"]) == [ANOTHER_FIELD]


async def test_with_no_person_in_the_context_nothing_is_seen(black_box_engine, studio):
    """Fail closed: `app_current_user()` is NULL, `NULL = NULL` is NULL, no row
    matches. Zero rows and no error, which is what the boundary is for."""
    async with as_(
        black_box_engine, studio["tenant"], studio["mine"], role=MemberRole.MEMBER
    ) as http:
        await http.post(f"/spots/suggestions/{A_FIELD}/dismiss")

    engine = black_box_engine
    async with engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, false)"), {"t": studio["tenant"]}
        )
        seen = (
            await conn.execute(text("SELECT count(*) FROM spot_suggestion_dismissals"))
        ).scalar_one()
    assert seen == 0


async def test_a_second_press_writes_nothing_and_still_answers_the_truth(black_box_engine, studio):
    """Idempotent by the primary key, not by an `UPDATE`.

    Pressing again does not move a timestamp and does not fail: what the caller
    asked for is true, and it was true already. One row after two presses.
    """
    async with as_(
        black_box_engine, studio["tenant"], studio["mine"], role=MemberRole.MEMBER
    ) as http:
        first = await http.post(f"/spots/suggestions/{A_FIELD}/dismiss")
        second = await http.post(f"/spots/suggestions/{A_FIELD}/dismiss")
    assert first.json() == second.json() == {"dismissed": True, "announced": False}
    assert await _silences(black_box_engine, studio["tenant"], studio["mine"]) == [A_FIELD]


async def test_the_application_role_can_neither_edit_nor_delete_a_silence(app_engine, studio):
    """A silence is written once and read for ever.

    Both are `permission denied` and not a silent zero, which is the direction
    migration 0100 chose for every grant no path uses: the four commands arrive
    by the default privileges of 0026, and the two nobody needs are revoked so
    the day somebody writes that path it fails loudly instead of answering
    `UPDATE 0`.
    """
    for statement in (
        "UPDATE spot_suggestion_dismissals SET dismissed_at = now()",
        "DELETE FROM spot_suggestion_dismissals",
    ):
        with pytest.raises(ProgrammingError, match="permission denied"):
            async with app_engine.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["tenant"]}
                )
                await conn.execute(
                    text("SELECT set_config('app.user_id', :u, true)"), {"u": studio["mine"]}
                )
                await conn.execute(text(statement))
