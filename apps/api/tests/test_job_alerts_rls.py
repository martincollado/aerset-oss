# SPDX-License-Identifier: AGPL-3.0-or-later
"""Row-Level Security for the job-board alerts (`job_alerts`, migration 0101).

Sibling of `test_user_notifications_rls.py` and of `test_job_board_rls.py`: the
frontier is the AUTHOR (`app.user_id`), there is no `tenant_id`, and the two
properties that matter are

  - a person reads and edits their OWN alert and nobody else's; with no
    `app.user_id` at all, nothing — the read fails closed;
  - the WORKER's read path (`app_platform_job_alerts()`) sees every active alert
    when its switch is on, and returns ZERO when it is not — the FORCE trap on a
    READ, which is SILENT, so it is proved with an ordinary-owner clone whose
    only difference is the switch line removed.

Unlike `user_notifications`, the application role DOES insert and update here:
these are the person's own rows. So this file also pins that the database
`CHECK` refuses a criterion outside the board's vocabulary — the belt the `ast`
cross of `test_job_alert_vocabulary.py` cannot provide.

Requires the local stack (`docker compose up -d postgres` and
`alembic upgrade head`). Skips when a role is unreachable — never passes silently.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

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


async def _as(conn, user_id: str | None):
    await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": user_id or ""})


async def _upsert(conn, *, active=True, regions=None, types=None, night=True, notice=None):
    """The upsert the route makes, under the caller's `app.user_id`."""
    await conn.execute(
        text(
            """
            INSERT INTO job_alerts
                (user_id, active, email_channel, regions, operation_types,
                 include_night, min_notice_days)
            VALUES (app_current_user(), :active, true, :regions, :types, :night, :notice)
            ON CONFLICT (user_id) DO UPDATE SET
                active = EXCLUDED.active, regions = EXCLUDED.regions,
                operation_types = EXCLUDED.operation_types,
                include_night = EXCLUDED.include_night,
                min_notice_days = EXCLUDED.min_notice_days, updated_at = now()
            """
        ),
        {
            "active": active,
            "regions": regions or [],
            "types": types or [],
            "night": night,
            "notice": notice,
        },
    )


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
    """Two people with an account, cleaned up (their alerts cascade with them)."""
    suffix = uuid.uuid4().hex[:8]
    ana, luis = f"ja-ana-{suffix}", f"ja-luis-{suffix}"
    async with owner_engine.begin() as conn:
        for uid in (ana, luis):
            await conn.execute(
                text('INSERT INTO "user" (id, name, email) VALUES (:id, :id, :id || :dom)'),
                {"id": uid, "dom": "@example.test"},
            )
    yield ana, luis
    async with owner_engine.begin() as conn:
        await conn.execute(text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [ana, luis]})


# ─────────────────────────────────────────────────── the author frontier ──


async def test_person_reads_and_edits_only_their_own(app_engine, people):
    ana, luis = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        await _upsert(conn, regions=["Cantabria"])
        await _as(conn, luis)
        await _upsert(conn, regions=["Galicia"], types=["VLOS"])

    async with app_engine.begin() as conn:
        await _as(conn, ana)
        mine = (await conn.execute(text("SELECT regions FROM job_alerts"))).scalars().all()
    assert mine == [["Cantabria"]]

    async with app_engine.begin() as conn:
        await _as(conn, luis)
        theirs = (await conn.execute(text("SELECT regions FROM job_alerts"))).scalars().all()
    assert theirs == [["Galicia"]]


async def test_with_no_context_nothing_is_seen(app_engine, people):
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        await _upsert(conn, regions=["Cantabria"])
    async with app_engine.begin() as conn:
        await _as(conn, None)
        rows = (await conn.execute(text("SELECT count(*) FROM job_alerts"))).scalar_one()
    assert rows == 0


async def test_cannot_update_anothers_alert(app_engine, people):
    ana, luis = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        await _upsert(conn, active=True, regions=["Cantabria"])

    # Luis tries to switch Ana's alert off: the policy hides her row, so zero
    # rows and no error — a UPDATE that fails closed.
    async with app_engine.begin() as conn:
        await _as(conn, luis)
        touched = (await conn.execute(text("UPDATE job_alerts SET active = false"))).rowcount
    assert touched == 0

    async with app_engine.begin() as conn:
        await _as(conn, ana)
        still = (await conn.execute(text("SELECT active FROM job_alerts"))).scalar_one()
    assert still is True


async def test_a_region_outside_the_vocabulary_is_refused_by_the_check(app_engine, people):
    """The belt the `ast` cross cannot provide: the database itself refuses a
    criterion no posting can carry, so the API's validator and the `CHECK` cannot
    silently disagree about what is a region."""
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        with pytest.raises((IntegrityError, ProgrammingError, DBAPIError)):
            await _upsert(conn, regions=["Baviera"])


# ─────────────────────────────── the FORCE trap on the worker's READ path ──


@pytest_asyncio.fixture
async def ordinary_owner(owner_engine):
    """A `NOSUPERUSER NOBYPASSRLS` role, member of the owner, that OWNS two clones
    of the reader: one verbatim (with the switch) and one with the
    `set_config('app.platform', 'on', …)` line removed.

    The clones come out of `pg_get_functiondef()` — the deployed body. Cloning
    under an ordinary owner is the only way to reproduce stg/pro, where the owner
    is not a superuser: from the local superuser owner the switch would look
    load-bearing whether it is or not. `GRANT owner TO probe` is what makes the
    `TO owner` platform SELECT policy apply to the member for a READ (the
    asymmetry `user_notifications` documents for WRITE does not touch USING)."""
    mark = uuid.uuid4().hex[:8]
    role = f"ja_probe_{mark}"
    switched = f"clon_alerts_switched_{mark}"
    switchless = f"clon_alerts_switchless_{mark}"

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
                    "WHERE n.nspname = 'public' AND p.proname = 'app_platform_job_alerts'"
                )
            )
        ).scalar_one()

        clone_switched = body.replace(
            "FUNCTION public.app_platform_job_alerts(",
            f"FUNCTION public.{switched}(",
            1,
        )
        clone_switchless = clone_switched.replace(
            f"FUNCTION public.{switched}(", f"FUNCTION public.{switchless}(", 1
        )
        assert "set_config('app.platform', 'on', true)" in clone_switchless
        clone_switchless = clone_switchless.replace(
            "PERFORM set_config('app.platform', 'on', true);", ""
        )
        for clone in (clone_switched, clone_switchless):
            await conn.execute(text(clone))
        for name in (switched, switchless):
            await conn.execute(text(f'ALTER FUNCTION public.{name}() OWNER TO "{role}"'))

    yield {"role": role, "switched": switched, "switchless": switchless}

    async with owner_engine.begin() as conn:
        for name in (switched, switchless):
            await conn.execute(text(f"DROP FUNCTION IF EXISTS public.{name}() CASCADE"))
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


async def test_switchless_reader_sees_nothing(app_engine, owner_engine, ordinary_owner, people):
    """Without the switch, `app_platform_read()` is false, the platform SELECT
    policy does not grant, and only the author policy is left —with no
    `app.user_id`, it matches nobody— so the reader returns ZERO. Silent, which
    is the bad side of the trap and exactly why the switch has to be proved."""
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        await _upsert(conn, regions=["Cantabria"])

    async with owner_engine.begin() as conn:
        seen = (
            await conn.execute(
                text(f"SELECT count(*) FROM public.{ordinary_owner['switchless']}()")
            )
        ).scalar_one()
    assert seen == 0


async def test_switched_reader_sees_the_alert(app_engine, owner_engine, ordinary_owner, people):
    """The SAME clone WITH the switch reads the row: the only difference between
    seeing it and not is the one line removed above."""
    ana, _ = people
    async with app_engine.begin() as conn:
        await _as(conn, ana)
        await _upsert(conn, regions=["Cantabria"])

    async with owner_engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    f"SELECT user_id, regions FROM public.{ordinary_owner['switched']}() "
                    "WHERE user_id = :u"
                ),
                {"u": ana},
            )
        ).all()
    assert len(rows) == 1
    assert rows[0].regions == ["Cantabria"]
