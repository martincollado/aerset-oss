# SPDX-License-Identifier: AGPL-3.0-or-later
"""Row-Level Security of the SUPPORT TICKETS, with the application role.

A sibling of `test_community_isolation.py`, for the same third class of data:
the border is the AUTHOR and not the organisation. Here that matters more than
on a spot — what somebody writes to support is usually what they would tell
nobody else, sometimes about their own invoice.

What is pinned, and why each thing:

  - a user does NOT see another one's ticket (issue #74's «done» criterion)
  - nor their messages, which is the half that gets forgotten: protecting the
    header and leaving the thread open would be protecting nothing
  - with no session NOTHING is seen, because `NULL = NULL` does not match (it
    fails closed)
  - the support voice cannot be forged: the application role cannot write a
    message with `sender = 'staff'`
  - the application role can neither move the status nor delete a thread

**It runs against `aerset_app`, never against the owner.** The owner of the
local image is a superuser and skips the whole RLS, so the same queries would go
green without having tested anything — it is the trap documented by 0021 and
0052.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade
head`. It skips (it never passes in silence) when the application role does not
answer.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from aerset_domain.persistence.database import build_engine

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
async def people():
    """Two people, each with an open ticket and its first message.

    They are created by the OWNER role, which locally is a superuser: seeding
    with the application role would require setting the context in order to
    write, and then the setup would be testing the same thing as the test. The
    setup has to be unconditional so that what gets measured is the read.
    """
    suffix = uuid.uuid4().hex[:8]
    ana, luis = f"u-ana-{suffix}", f"u-luis-{suffix}"
    engine = build_engine(ADMIN_URL)
    tickets: dict[str, str] = {}
    async with engine.begin() as conn:
        for uid in (ana, luis):
            await conn.execute(
                text(
                    'INSERT INTO "user" (id, name, email) '
                    "VALUES (:id, :id, :id || '@example.test')"
                ),
                {"id": uid},
            )
            ticket = (
                await conn.execute(
                    text(
                        "INSERT INTO support_tickets (user_id, subject, kind, plan, path) "
                        "VALUES (:id, :asunto, 'problema', 'FREE', '/studio/rodajes') "
                        "RETURNING id"
                    ),
                    {"id": uid, "asunto": f"Lo de {uid}"},
                )
            ).scalar_one()
            tickets[uid] = str(ticket)
            await conn.execute(
                text(
                    "INSERT INTO support_messages (ticket_id, sender, body) "
                    "VALUES (:t, 'user', :cuerpo)"
                ),
                {"t": ticket, "cuerpo": f"Secreto de {uid}"},
            )
    yield ana, luis, tickets
    async with engine.begin() as conn:
        # The tickets FIRST and by hand: `user_id` is ON DELETE SET NULL —so that
        # what somebody told us survives their account— so deleting the user
        # would leave the ticket orphaned in the development database. The
        # messages go with the ticket by CASCADE.
        await conn.execute(
            text("DELETE FROM support_tickets WHERE user_id = ANY(:ids)"), {"ids": [ana, luis]}
        )
        await conn.execute(text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [ana, luis]})
    await engine.dispose()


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


async def _as(conn, user_id: str | None):
    """Binds the transaction to one person, or to nobody."""
    await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": user_id or ""})


# ────────────────────────────────────────────────── what cannot be seen ──


async def test_a_user_does_not_see_another_ones_ticket(app_engine, people):
    """Issue #74's «done» criterion, checked as the application role and not as
    the owner, which skips the RLS."""
    ana, luis, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, luis)
        asuntos = (
            (
                await conn.execute(
                    text("SELECT subject FROM support_tickets WHERE user_id = :u"), {"u": ana}
                )
            )
            .scalars()
            .all()
        )
    assert asuntos == []


async def test_a_user_does_not_see_another_ones_messages(app_engine, people):
    """The half that gets forgotten.

    Protecting the ticket header and leaving the thread readable would be
    protecting nothing: what gets told is in the messages, not in the subject.
    """
    ana, luis, tickets = people
    async with app_engine.begin() as conn:
        await _as(conn, luis)
        bodies = (
            (
                await conn.execute(
                    text("SELECT body FROM support_messages WHERE ticket_id = :t"),
                    {"t": tickets[ana]},
                )
            )
            .scalars()
            .all()
        )
    assert bodies == []


async def test_with_no_session_nothing_is_seen(app_engine, people):
    """It fails closed: with no `app.user_id`, `app_current_user()` is NULL and
    `NULL = NULL` is NULL, so no row matches."""
    ana, _, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, None)
        rows = (
            await conn.execute(
                text("SELECT count(*) FROM support_tickets WHERE user_id = :u"), {"u": ana}
            )
        ).scalar_one()
        messages = (await conn.execute(text("SELECT count(*) FROM support_messages"))).scalar_one()
    assert rows == 0
    assert messages == 0


async def test_each_one_sees_their_own(app_engine, people):
    """The counterpart. A policy that lets nobody see their own tickets would
    also pass the tests above."""
    ana, _, tickets = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        asuntos = (
            (
                await conn.execute(
                    text("SELECT subject FROM support_tickets WHERE user_id = :u"), {"u": ana}
                )
            )
            .scalars()
            .all()
        )
        bodies = (
            (
                await conn.execute(
                    text("SELECT body FROM support_messages WHERE ticket_id = :t"),
                    {"t": tickets[ana]},
                )
            )
            .scalars()
            .all()
        )
    assert asuntos == [f"Lo de {ana}"]
    assert bodies == [f"Secreto de {ana}"]


# ───────────────────────────────────────────────── what cannot be done ──


async def test_a_ticket_cannot_be_opened_in_somebody_elses_name(app_engine, people):
    ana, luis, _ = people
    with pytest.raises(ProgrammingError, match="row-level security"):
        async with app_engine.begin() as conn:
            await _as(conn, luis)
            await conn.execute(
                text(
                    "INSERT INTO support_tickets (user_id, subject, kind) "
                    "VALUES (:otro, 'suplantado', 'problema')"
                ),
                {"otro": ana},
            )


async def test_you_cannot_write_in_somebody_elses_thread(app_engine, people):
    ana, luis, tickets = people
    with pytest.raises(ProgrammingError, match="row-level security"):
        async with app_engine.begin() as conn:
            await _as(conn, luis)
            await conn.execute(
                text(
                    "INSERT INTO support_messages (ticket_id, sender, body) "
                    "VALUES (:t, 'user', 'me cuelo')"
                ),
                {"t": tickets[ana]},
            )


async def test_the_support_voice_cannot_be_forged(app_engine, people):
    """The property that matters most about 0054.

    A `staff` message is painted as ours in the user's thread. If the
    application role could write it, a bug in any studio endpoint —or whoever
    found the way to reach it— could make us say things. Not even in one's OWN
    thread can it be done.
    """
    ana, _, tickets = people
    with pytest.raises(ProgrammingError, match="row-level security"):
        async with app_engine.begin() as conn:
            await _as(conn, ana)
            await conn.execute(
                text(
                    "INSERT INTO support_messages (ticket_id, sender, body) "
                    "VALUES (:t, 'staff', 'Hola, somos LOWLEVEL')"
                ),
                {"t": tickets[ana]},
            )


async def test_the_application_role_does_not_move_the_status(app_engine, people):
    """Resolving is an act of the panel. And this is a `permission denied`, not
    zero rows: the UPDATE is revoked on the whole table, which is the form that
    works — `REVOKE UPDATE (column)` runs with no error and no effect while
    there is still a table-level UPDATE (measured in 0029)."""
    ana, _, tickets = people
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with app_engine.begin() as conn:
            await _as(conn, ana)
            await conn.execute(
                text("UPDATE support_tickets SET status = 'resolved' WHERE id = :t"),
                {"t": tickets[ana]},
            )


async def test_the_application_role_does_not_delete_a_thread(app_engine, people):
    """A support record that can be deleted is not a record."""
    ana, _, tickets = people
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with app_engine.begin() as conn:
            await _as(conn, ana)
            await conn.execute(
                text("DELETE FROM support_messages WHERE ticket_id = :t"), {"t": tickets[ana]}
            )


async def test_the_application_role_cannot_turn_on_the_switch(app_engine, people):
    """`app.platform` belongs to the OWNER role, and the panel's policies are
    bound `TO` that role: `aerset_app` can set it to whatever it likes and
    nothing changes.

    It is checked because it is the guarantee the whole of 0052 rests on — if
    one day those policies were written to PUBLIC by mistake, this test says so.
    """
    ana, luis, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, luis)
        await conn.execute(text("SELECT set_config('app.platform', 'on', true)"))
        rows = (
            await conn.execute(
                text("SELECT count(*) FROM support_tickets WHERE user_id = :u"), {"u": ana}
            )
        ).scalar_one()
    assert rows == 0
