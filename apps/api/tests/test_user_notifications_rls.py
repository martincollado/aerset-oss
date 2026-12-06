# SPDX-License-Identifier: AGPL-3.0-or-later
"""Row-Level Security for the PERSON notifications (`user_notifications`, 0099).

Sibling of `test_community_isolation.py` (the author is the frontier, not the
tenant) and of `test_definer_under_force.py` (what a `SECURITY DEFINER` sees when
its owner is an ordinary role). The properties worth pinning here are:

  - a person reads their OWN notifications and nobody else's; with no
    `app.user_id` at all, nothing;
  - a person can MARK one read, and cannot touch another person's row;
  - the application role can NEITHER insert NOR delete — the platform writes
    these, on the person's behalf, through ONE door;
  - that door (`app_platform_notify_user`) only writes when its switch is on,
    and the proof needs an ORDINARY owner because the local owner is a superuser
    that skips RLS entirely (the trap that 0021/0048/0052/0085 all measured).

Requires the local stack (`docker compose up -d postgres` and
`alembic upgrade head`). Skips when a role is unreachable — never passes silently.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from aerset_domain.persistence.database import build_engine

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

PROBE_PASSWORD = "probe"

pytestmark = pytest.mark.asyncio


async def _notify(conn, user_id, *, key, kind="JOB_ALERT", title="Nuevo rodaje"):
    """Write through the ONE door, exactly as the F3 sweep will."""
    return (
        await conn.execute(
            text(
                "SELECT app_platform_notify_user("
                ":u, :kind, 'INFO', :title, NULL, '/studio/bolsa', :key)"
            ),
            {"u": user_id, "kind": kind, "title": title, "key": key},
        )
    ).scalar_one()


async def _as(conn, user_id: str | None):
    await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": user_id or ""})


@pytest_asyncio.fixture
async def owner_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    yield engine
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


@pytest_asyncio.fixture
async def people(owner_engine):
    """Two people with an account. Their notifications are written by the platform
    door (like the sweep) and cleaned up on the way out."""
    suffix = uuid.uuid4().hex[:8]
    ana, luis = f"un-ana-{suffix}", f"un-luis-{suffix}"
    async with owner_engine.begin() as conn:
        for uid in (ana, luis):
            await conn.execute(
                text(
                    'INSERT INTO "user" (id, name, email) '
                    "VALUES (:id, :id, :id || '@example.test')"
                ),
                {"id": uid},
            )
    yield ana, luis
    async with owner_engine.begin() as conn:
        # `user_notifications.user_id` is ON DELETE CASCADE, so removing the
        # accounts takes their notifications with them.
        await conn.execute(text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [ana, luis]})


# ─────────────────────────────────────────────────── the author frontier ──


async def test_person_reads_only_their_own(app_engine, owner_engine, people):
    ana, luis = people
    async with owner_engine.begin() as conn:
        await _notify(conn, ana, key="job:a1")
        await _notify(conn, luis, key="job:l1")

    async with app_engine.begin() as conn:
        await _as(conn, ana)
        mine = (
            (await conn.execute(text("SELECT dedupe_key FROM user_notifications"))).scalars().all()
        )
    assert mine == ["job:a1"]

    async with app_engine.begin() as conn:
        await _as(conn, luis)
        theirs = (
            (await conn.execute(text("SELECT dedupe_key FROM user_notifications"))).scalars().all()
        )
    assert theirs == ["job:l1"]


async def test_with_no_context_nothing_is_seen(app_engine, owner_engine, people):
    ana, _ = people
    async with owner_engine.begin() as conn:
        await _notify(conn, ana, key="job:a2")
    async with app_engine.begin() as conn:
        await _as(conn, None)
        rows = (await conn.execute(text("SELECT count(*) FROM user_notifications"))).scalar_one()
    assert rows == 0


async def test_person_marks_own_read_and_cannot_touch_anothers(app_engine, owner_engine, people):
    ana, luis = people
    async with owner_engine.begin() as conn:
        await _notify(conn, ana, key="job:a3")

    # Ana marks hers read: one row.
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        mine = (
            await conn.execute(
                text("UPDATE user_notifications SET read_at = now() WHERE read_at IS NULL")
            )
        ).rowcount
    assert mine == 1

    # Luis tries to mark Ana's row read: the policy hides it, so zero rows and no
    # error — the shape of a UPDATE that fails closed.
    async with app_engine.begin() as conn:
        await _as(conn, luis)
        theirs = (
            await conn.execute(text("UPDATE user_notifications SET read_at = now()"))
        ).rowcount
    assert theirs == 0


async def test_app_role_cannot_insert_or_delete(app_engine, people):
    """A person does not fabricate or destroy their own notices: the grant is
    revoked, so both fail before any policy is even consulted."""
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        with pytest.raises((ProgrammingError, DBAPIError)):
            await conn.execute(
                text(
                    "INSERT INTO user_notifications (user_id, kind, title, dedupe_key) "
                    "VALUES (:u, 'JOB_ALERT', 'x', 'job:hack')"
                ),
                {"u": ana},
            )
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        with pytest.raises((ProgrammingError, DBAPIError)):
            await conn.execute(text("DELETE FROM user_notifications"))


async def test_the_door_is_idempotent(app_engine, owner_engine, people):
    """One notice per (person, subject): the second call hits `ON CONFLICT` and
    reports 0 rows written, which is what lets the sweep mail only what it made."""
    ana, _ = people
    async with owner_engine.begin() as conn:
        first = await _notify(conn, ana, key="job:dup")
        second = await _notify(conn, ana, key="job:dup")
    assert first == 1
    assert second == 0


# ─────────────────────────────────── the FORCE trap, with an ordinary owner ──


@pytest_asyncio.fixture
async def ordinary_owner(owner_engine):
    """A `NOSUPERUSER NOBYPASSRLS` role, member of the owner, that OWNS two clones
    of the door: one verbatim (with the switch) and one with the
    `set_config('app.platform', 'on', …)` line removed.

    The clones come out of `pg_get_functiondef()` — the deployed body — so a
    hand-written copy cannot drift from the migration. Cloning under an ordinary
    owner is the only way to reproduce stg/pro, where the owner is not a
    superuser: called from the local superuser owner, the switch would look
    load-bearing whether it is or not.
    """
    mark = uuid.uuid4().hex[:8]
    role = f"un_probe_{mark}"
    switched = f"clon_notify_switched_{mark}"
    switchless = f"clon_notify_switchless_{mark}"
    args = "text, text, text, text, text, text, text"

    async with owner_engine.begin() as conn:
        owner_role = (await conn.execute(text("SELECT current_user"))).scalar_one()
        await conn.execute(
            text(
                f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{PROBE_PASSWORD}' "
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT"
            )
        )
        await conn.execute(text(f'GRANT "{owner_role}" TO "{role}"'))

        body = (
            await conn.execute(
                text(
                    "SELECT pg_get_functiondef(p.oid) FROM pg_proc p "
                    "JOIN pg_namespace n ON n.oid = p.pronamespace "
                    "WHERE n.nspname = 'public' AND p.proname = 'app_platform_notify_user'"
                )
            )
        ).scalar_one()

        clone_switched = body.replace(
            "FUNCTION public.app_platform_notify_user(",
            f"FUNCTION public.{switched}(",
            1,
        )
        clone_switchless = clone_switched.replace(
            f"FUNCTION public.{switched}(", f"FUNCTION public.{switchless}(", 1
        )
        # Remove ONLY the switch. Everything else — the INSERT, the ON CONFLICT,
        # the RETURNING — is identical, so a difference in behaviour can only be
        # the switch.
        assert "set_config('app.platform', 'on', true)" in clone_switchless
        clone_switchless = clone_switchless.replace(
            "PERFORM set_config('app.platform', 'on', true);", ""
        )

        for clone in (clone_switched, clone_switchless):
            await conn.execute(text(clone))
        for name in (switched, switchless):
            await conn.execute(text(f'ALTER FUNCTION public.{name}({args}) OWNER TO "{role}"'))

    yield {"role": role, "switched": switched, "switchless": switchless}

    async with owner_engine.begin() as conn:
        for name in (switched, switchless):
            await conn.execute(text(f"DROP FUNCTION IF EXISTS public.{name}({args}) CASCADE"))
        await conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))


async def test_the_clone_owner_is_not_a_superuser(owner_engine, ordinary_owner):
    """If this fails, the trap tests below are measuring the laptop, not prod."""
    async with owner_engine.begin() as conn:
        attrs = (
            await conn.execute(
                text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = :r"),
                {"r": ordinary_owner["role"]},
            )
        ).one()
    assert tuple(attrs) == (False, False)


async def test_switchless_door_is_rejected_loudly(owner_engine, ordinary_owner, people):
    """Without the switch, `app_platform_read()` is false, the INSERT matches no
    policy under FORCE, and PostgreSQL raises. Loud, which is the good side."""
    ana, _ = people
    args = "text, text, text, text, text, text, text"  # noqa: F841 (documents shape)
    with pytest.raises((ProgrammingError, DBAPIError)):
        async with owner_engine.begin() as conn:
            await conn.execute(
                text(
                    f"SELECT public.{ordinary_owner['switchless']}"
                    "(:u, 'JOB_ALERT', 'INFO', 'x', NULL, NULL, 'job:switchless')"
                ),
                {"u": ana},
            )


async def test_switched_clone_inserts(owner_engine, ordinary_owner, people):
    """The SAME clone WITH the switch writes the row: the only difference between
    passing and raising is the one line removed above."""
    ana, _ = people
    async with owner_engine.begin() as conn:
        written = (
            await conn.execute(
                text(
                    f"SELECT public.{ordinary_owner['switched']}"
                    "(:u, 'JOB_ALERT', 'INFO', 'x', NULL, NULL, 'job:switched')"
                ),
                {"u": ana},
            )
        ).scalar_one()
    assert written == 1
