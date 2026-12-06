# SPDX-License-Identifier: AGPL-3.0-or-later
"""The retention of `history_export_jobs` (§7.2 of the deletion dossier).

What is pinned here is not «the job returned three numbers». It is the four
properties the retention exists for, and the third one is the one that decides the
whole shape of the job:

1. **A finished row past its period goes**, and that is the promise nothing kept:
   the object left at seven days and the row stayed for ever — «la única cola del
   producto sin plazo, y un plazo que nada ejecuta es una promesa» (#155, #216).
2. **A `queued` or `running` row NEVER goes**, whatever its age. That is work still
   owed to a person, not debris, and a retention sweep that took one would be
   deleting a promise.
3. **A plain owner `DELETE` on this table removes ZERO rows and raises nothing**,
   and the sweep's per-studio shape is what gets around it with no migration.
   `test_the_platform_switch_cannot_delete_a_single_row` is that measurement, and
   it runs under a role shaped like the cluster's (`NOSUPERUSER NOBYPASSRLS`,
   member of the owner) because on a laptop the connection role is a SUPERUSER and
   `FORCE ROW LEVEL SECURITY` is not enforced for it at all — probed as this
   process's own role it would prove nothing about production. Same reasoning and
   same shape as `test_empty_studios_screen.py`'s ordinary-role probe and
   `test_fleet_alerts.py::ordinary_reader`.
4. **A zero cannot mean two things.** «Nothing was due» and «the `DELETE` cannot
   see the rows» are the same line in a log, and on THIS table the second is
   exactly what a plain owner `DELETE` does — so «there were due ones and I took
   none» closes at ERROR.

## Against a real Postgres, and it skips if there is none

The whole subject is a policy: what the owner can and cannot delete under `FORCE`.
A fake session that returns whatever it is told cannot assert one word of it, which
is `test_recording_db.py`'s lesson.

## The rows are this file's own

Seeded with `app.tenant_id` set —a bare `INSERT` as the owner writes nothing on a
`FORCE` table, which is the same trap the sweep is built around— and removed in the
fixture's teardown by id. The local database's own seventeen rows are left exactly
where they were, and the assertions are all about the ids this file created.
"""

import os
import uuid

import pytest
import pytest_asyncio
from aerset_worker.jobs.history_export_sweep import sweep_history_exports
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from structlog.testing import capture_logs

from aerset_domain.flight_export import (
    ARCHIVE_LIFETIME_DAYS,
    HISTORY_EXPORT_FINISHED,
    HISTORY_EXPORT_ROW_KEPT_DAYS,
)

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: The studio the seeded rows hang off. `dev-tenant` and not one made up: the
#: column carries a foreign key to `organization`, and creating a studio to delete
#: three rows would leave an empty studio behind — the very thing the other half of
#: this wave counts.
STUDIO = "dev-tenant"

#: The probe role's password. It lives for the length of one test and never leaves
#: this file — `test_empty_studios_screen.py::PROBE_PASSWORD`'s arrangement.
PROBE_PASSWORD = "probe"

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1 FROM history_export_jobs LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos no disponible o sin migrar: {exc}")
    yield async_sessionmaker(bind=engine, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def ordinary(factory):
    """A connection as a role shaped like the CLUSTER's owner.

    `NOSUPERUSER NOBYPASSRLS`, member of the real owner so it inherits its grants.
    On a laptop the connection role is a SUPERUSER and `FORCE ROW LEVEL SECURITY`
    is not enforced for a superuser at all, so every probe of a policy run as this
    process's own role would prove exactly nothing about production. The password
    lives for the length of one test and the role is dropped in the teardown.

    The role name is INTERPOLATED and not bound: `CREATE ROLE` takes no parameters
    («syntax error at or near "$1"»), which is why `test_empty_studios_screen.py`
    writes it the same way. The name is a uuid of ours, not input.
    """
    name = f"probe_82a_{uuid.uuid4().hex[:8]}"
    async with factory() as session:
        owner = (await session.execute(text("SELECT current_user"))).scalar_one()
        await session.execute(
            text(
                f"CREATE ROLE \"{name}\" LOGIN PASSWORD '{PROBE_PASSWORD}' "
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT"
            )
        )
        await session.execute(text(f'GRANT "{owner}" TO "{name}"'))
        await session.commit()
    where = ADMIN_URL.split("://")[1].split("@")[1]
    engine = create_async_engine(f"postgresql+asyncpg://{name}:{PROBE_PASSWORD}@{where}")
    yield async_sessionmaker(bind=engine, expire_on_commit=False)
    await engine.dispose()
    async with factory() as session:
        await session.execute(text(f'DROP ROLE IF EXISTS "{name}"'))
        await session.commit()


@pytest_asyncio.fixture
async def owning_factory(factory):
    """`factory`, plus a teardown that removes exactly the rows this test wrote."""
    written: list[str] = []
    yield factory, written
    if written:
        async with factory() as session:
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": STUDIO}
            )
            await session.execute(
                text("DELETE FROM history_export_jobs WHERE id = ANY(CAST(:i AS uuid[]))"),
                {"i": written},
            )
            await session.commit()


async def seed(owning_factory, *, status: str, days: int) -> str:
    """One export row of this studio, aged by `days`.

    **With `app.tenant_id` set**, because a bare `INSERT` as the owner on a `FORCE`
    table writes nothing and raises nothing — the test would then pass by never
    having had a row, which is the exact failure
    `test_panel_screens_answer.py::TestTheContactScreen` documents for
    `contact_message`.
    """
    factory, written = owning_factory
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": STUDIO})
        row = (
            await session.execute(
                text(
                    "INSERT INTO history_export_jobs "
                    "  (tenant_id, status, error_code, created_at, updated_at) "
                    "VALUES (:t, :s, :e, now() - make_interval(days => :d), now()) "
                    "RETURNING id"
                ),
                {
                    "t": STUDIO,
                    "s": status,
                    "d": days,
                    # The 0110 CHECK binds a failure to a key, so a `failed` row
                    # with no `error_code` cannot be written at all.
                    "e": "flight_export.failed" if status == "failed" else None,
                },
            )
        ).scalar_one()
        await session.commit()
    written.append(str(row))
    return str(row)


async def still_there(factory: async_sessionmaker, job_id: str) -> bool:
    """Is that row still in the table, read through the PLATFORM switch?

    Through the switch because `platform_select` is what lets the owner see this
    table at all (0113). Asked without it, every assertion below would read
    «already gone».
    """
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform', 'on', true)"))
        found = (
            await session.execute(
                text("SELECT 1 FROM history_export_jobs WHERE id = CAST(:i AS uuid)"),
                {"i": job_id},
            )
        ).scalar_one_or_none()
    return found is not None


class TestThePeriod:
    """The number itself. `async` although nothing is awaited: the module carries a
    single `pytestmark`, and a sync test under it is collected with a warning."""

    async def test_it_is_the_objects_lifetime_plus_the_sweeps_own_day(self):
        """Derived and never typed, so the two numbers cannot drift apart.

        Shorter than the archive's lifetime and the row would be taken while the
        object is still there — a 404 on a link somebody was promised seven days
        of. Equal to it and the row could still predecease its object by up to a
        day, because `ARCHIVE_LIFETIME` is a CEILING: `storage_sweep` runs once a
        day, so an archive lives between seven and eight.
        """
        assert HISTORY_EXPORT_ROW_KEPT_DAYS == ARCHIVE_LIFETIME_DAYS + 1
        assert HISTORY_EXPORT_ROW_KEPT_DAYS > ARCHIVE_LIFETIME_DAYS

    async def test_only_finished_states_are_swept(self):
        """`queued` and `running` are absent and that absence is the decision."""
        assert set(HISTORY_EXPORT_FINISHED) == {"done", "failed"}
        assert "queued" not in HISTORY_EXPORT_FINISHED
        assert "running" not in HISTORY_EXPORT_FINISHED


class TestWhatGoes:
    async def test_a_done_row_past_its_period(self, owning_factory):
        factory, _ = owning_factory
        old = await seed(owning_factory, status="done", days=HISTORY_EXPORT_ROW_KEPT_DAYS + 1)

        result = await sweep_history_exports(factory)

        assert not await still_there(factory, old)
        assert result["borradas"] >= 1

    async def test_a_failed_row_too(self, owning_factory):
        """A failure is a leftover just the same: the archive was never built, so
        there is not even a link for the row to be the key to."""
        factory, _ = owning_factory
        old = await seed(owning_factory, status="failed", days=30)

        await sweep_history_exports(factory)

        assert not await still_there(factory, old)


class TestWhatStays:
    async def test_a_done_row_INSIDE_its_period(self, owning_factory):
        """One day short of the period, which is the boundary that matters: this is
        a row whose archive may still be in the bucket."""
        factory, _ = owning_factory
        recent = await seed(owning_factory, status="done", days=HISTORY_EXPORT_ROW_KEPT_DAYS - 1)

        await sweep_history_exports(factory)

        assert await still_there(factory, recent)

    async def test_a_queued_row_however_old(self, owning_factory):
        """Work still owed to a person, and age does not turn it into debris.

        Forty days old on purpose: if the period were the only condition this row
        would be the first to go.
        """
        factory, _ = owning_factory
        waiting = await seed(owning_factory, status="queued", days=40)

        await sweep_history_exports(factory)

        assert await still_there(factory, waiting)

    async def test_a_running_row_however_old(self, owning_factory):
        factory, _ = owning_factory
        working = await seed(owning_factory, status="running", days=40)

        await sweep_history_exports(factory)

        assert await still_there(factory, working)


class TestTheThreeNumbers:
    async def test_they_describe_the_same_pass(self, owning_factory):
        """`total`, `vencidas` and `borradas`, counted in ONE transaction with the
        SAME condition the `DELETE` uses. Two copies of a period drift apart, and
        then the number that denounces stops describing what was removed."""
        factory, _ = owning_factory
        await seed(owning_factory, status="done", days=40)
        await seed(owning_factory, status="done", days=40)
        await seed(owning_factory, status="queued", days=40)

        with capture_logs() as lines:
            result = await sweep_history_exports(factory)

        assert result["vencidas"] >= 2
        assert result["borradas"] == result["vencidas"]
        assert result["estudios"] == 1
        done = [x for x in lines if x["event"] == "history_export_sweep"]
        assert done and done[0]["dias"] == HISTORY_EXPORT_ROW_KEPT_DAYS
        assert not [x for x in lines if x["event"] == "history_export_sweep_sin_efecto"]

    async def test_nothing_due_is_a_quiet_pass_and_not_an_error(self, owning_factory):
        """A sweep with nothing to do closes green. It is the common case — in the
        local database on 2026-09-13 all seventeen rows were four days old."""
        factory, _ = owning_factory
        await seed(owning_factory, status="done", days=1)

        with capture_logs() as lines:
            result = await sweep_history_exports(factory)

        assert result["borradas"] == 0
        assert not [x for x in lines if x["event"] == "history_export_sweep_sin_efecto"]

    async def test_due_rows_and_none_taken_closes_at_ERROR(
        self, owning_factory, ordinary, monkeypatch
    ):
        """The signal, and on this table it is not hypothetical.

        The failure being reproduced is the real one: the `DELETE` loses its tenant
        scope, so under `FORCE` it matches nothing and raises nothing. Two things
        are needed to produce it and BOTH are the production shape — the ordinary
        role (as a superuser there is no policy to fall foul of, which is why the
        first version of this test could not fail) and the setting emptied.
        """
        await seed(owning_factory, status="done", days=40)

        import aerset_worker.jobs.history_export_sweep as job

        real = job.text

        def blinded(sql: str):
            # The one statement that arms the `DELETE`, neutered.
            if "app.tenant_id" in sql:
                return real("SELECT set_config('app.tenant_id', '', true)")
            return real(sql)

        monkeypatch.setattr(job, "text", blinded)

        with capture_logs() as lines:
            result = await sweep_history_exports(ordinary)

        assert result["vencidas"] >= 1
        assert result["borradas"] == 0, (
            "a DELETE with no tenant in scope takes nothing and says nothing — "
            "which is exactly why the three numbers exist"
        )
        silent = [x for x in lines if x["event"] == "history_export_sweep_sin_efecto"]
        assert len(silent) == 1
        assert silent[0]["log_level"] == "error"


class TestTheTrapItself:
    """Why this job deletes as the STUDIO, measured under a production-shaped role."""

    async def test_the_platform_switch_cannot_delete_a_single_row(self, owning_factory, ordinary):
        """**The finding.** `app.platform = on` opens `SELECT` on this table and
        `UPDATE`, and there is NO platform policy for `DELETE` (migrations 0105 and
        0113): the owner sees the rows, deletes none and is told nothing.

        That is the silent zero `CLAUDE.md` documents a dozen times, and here it
        would have been a published retention promise that never happened.
        """
        factory, _ = owning_factory
        old = await seed(owning_factory, status="done", days=40)

        async with ordinary() as session:
            await session.execute(text("SELECT set_config('app.platform', 'on', true)"))
            seen = (
                await session.execute(
                    text("SELECT count(*) FROM history_export_jobs WHERE id = CAST(:i AS uuid)"),
                    {"i": old},
                )
            ).scalar_one()
            removed = (
                await session.execute(
                    text(
                        "WITH ido AS (DELETE FROM history_export_jobs "
                        "WHERE id = CAST(:i AS uuid) RETURNING 1) SELECT count(*) FROM ido"
                    ),
                    {"i": old},
                )
            ).scalar_one()
            await session.commit()

        assert seen == 1, "the platform switch DOES open the read"
        assert removed == 0, "and it opens no DELETE at all — hence the per-studio shape"
        assert await still_there(factory, old)

    async def test_naming_the_studio_is_what_deletes_it(self, owning_factory, ordinary):
        """`tenant_isolation` is `FOR ALL` and `TO public`, so it covers `DELETE`
        for whoever can name the tenant — and it scopes it to that tenant, which is
        the property a definer would have thrown away: the widest thing this job can
        possibly delete is ONE studio's rows, whatever its `WHERE` says.
        """
        factory, _ = owning_factory
        old = await seed(owning_factory, status="done", days=40)

        async with ordinary() as session:
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": STUDIO}
            )
            removed = (
                await session.execute(
                    text(
                        "WITH ido AS (DELETE FROM history_export_jobs "
                        "WHERE id = CAST(:i AS uuid) RETURNING 1) SELECT count(*) FROM ido"
                    ),
                    {"i": old},
                )
            ).scalar_one()
            await session.commit()

        assert removed == 1
        assert not await still_there(factory, old)
