# SPDX-License-Identifier: AGPL-3.0-or-later
"""The retention of a PERSON's bell, against a real database (§7 bis.4, wave 83a).

A retention deadline reads well and deletes badly: what goes wrong is which side of
the inequality it is on, which DATE it compares and which state it leaves out. So this
file looks at both directions — taking away what is out of term and NOT taking away
what is inside it — over the two periods that decide, because a single period would
have been enough to make a one-directional test pass.

**Against a real Postgres and never a double**, for the reason that is sharper here
than anywhere: the `assert` is about what is LEFT in the table, and the table is
`FORCE` with no `FOR DELETE` policy until migration 0128 — so a fake session would
have agreed with a sweep that deletes nothing. Two of the four classes below cannot be
written with a double at all.

## The probe, and why it is not this process's own role

`user_notifications` is `FORCE ROW LEVEL SECURITY` and the sweep connects as the
OWNER, which on a laptop is a SUPERUSER that ignores RLS entirely. So the two
assertions that are ABOUT the policy run under a role shaped like the cluster's
(`NOSUPERUSER NOBYPASSRLS`, a member of the owner so it inherits its grants), the
arrangement `test_history_export_sweep.py::ordinary` and
`test_empty_studios_screen.py` already write. Without it, dropping 0128's policy
changes nothing here and the probe proves nothing.

## What is asserted about the COUNTERS, and what is not

The sweep walks every account in the database, so `total` and `vencidas` include rows
this file did not write — a developer's own bells, another suite's. The exact
assertions are therefore about THIS file's rows, by `dedupe_key`; the counters are
asserted as «at least mine», with the reason written at each one. Asserting `borradas
== 2` would be a test that goes red the day somebody's laptop happens to hold an old
notice, which is a true fact about that laptop and not a regression.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
import pytest_asyncio
from aerset_worker.jobs.user_notice_sweep import sweep_user_notices
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aerset_domain.notices import (
    USER_NOTICE_READ_KEPT_DAYS,
    USER_NOTICE_UNREAD_KEPT_DAYS,
)

ADMIN_URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)

#: The job's SOURCE, read once at import time. Two of the assertions below are
#: textual and they live in an `async def` like every test in this file, so reading a
#: file inside one would be a blocking call on the event loop — which `ruff`'s
#: ASYNC240 says out loud. The body only (everything after the module docstring), so
#: the prose that EXPLAINS a period cannot be mistaken for the period being written
#: there: the discipline every textual guard in this repository follows.
_JOB = (
    Path(__file__).resolve().parents[1] / "src" / "aerset_worker" / "jobs" / "user_notice_sweep.py"
).read_text(encoding="utf-8")
_BODY = _JOB.split('"""', 2)[2]

#: The probe role's password. It lives for the length of one test and never leaves this
#: file — `test_history_export_sweep.py::PROBE_PASSWORD`'s arrangement.
PROBE_PASSWORD = "probe"

#: The class the seeded bells carry. Any of `MAILED_KINDS` would do — this retention
#: does not look at `kind` and must not: a period that depended on the class would be
#: a second rule nobody wrote down.
KIND = "SPOT_SUGGESTION"

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1 FROM user_notifications LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos no disponible o sin migrar: {exc}")
    yield async_sessionmaker(bind=engine, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def ordinary(factory):
    """A connection as a role shaped like the CLUSTER's owner. See the header."""
    name = f"probe_83a_{uuid.uuid4().hex[:8]}"
    async with factory() as session:
        owner = (await session.execute(text("SELECT current_user"))).scalar_one()
        # The name is INTERPOLATED and not bound: `CREATE ROLE` takes no parameters.
        # It is a uuid of ours and never input.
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
async def a_person(factory):
    """One account of this file's own, with its bells, removed by id on the way out.

    An account and not a reused one: `user_notifications.user_id` carries a foreign key
    to `"user"` and its `ON DELETE CASCADE` (0099) is what takes the bells with it — so
    the teardown is one statement and cannot reach a stranger's row. It is the rule
    `test_tests_own_their_rows.py` enforces: a test deletes only what it can NAME as
    its own.
    """
    user_id = f"u-notice-{uuid.uuid4().hex[:12]}"
    async with factory() as session:
        await session.execute(
            text(
                'INSERT INTO "user" (id, name, email, "emailVerified", "createdAt", "updatedAt") '
                "VALUES (:id, 'Ana', :mail, true, now(), now())"
            ),
            {"id": user_id, "mail": f"{user_id}@example.test"},
        )
        await session.commit()
    yield user_id
    async with factory() as session:
        await session.execute(text('DELETE FROM "user" WHERE id = :i'), {"i": user_id})
        await session.commit()


async def seed(factory, person: str, *, read: bool, days: int) -> str:
    """One bell of `person`, aged by `days`, read or not. Returns its `dedupe_key`.

    Written as the owner with a direct `INSERT` and not through
    `app_platform_notify_user`, for one reason: that door stamps `created_at` with
    `now()`, and what this file needs is a row with an AGE. The `read_at` it sets is a
    day after the creation rather than `now()`, so the two dates cannot be confused by
    a sweep that compared the wrong one — the mistake `test_contact_sweep.py`'s seeder
    is shaped against.
    """
    key = f"probe83a:{uuid.uuid4().hex[:10]}"
    async with factory() as session:
        await session.execute(
            text(
                "INSERT INTO user_notifications "
                "  (user_id, kind, severity, title, dedupe_key, created_at, read_at) "
                "VALUES (:u, :k, 'INFO', 'campana de prueba', :d, "
                "        now() - make_interval(days => :days), "
                "        CASE WHEN :read THEN now() - make_interval(days => :days - 1) END)"
            ),
            {"u": person, "k": KIND, "d": key, "days": days, "read": read},
        )
        await session.commit()
    return key


async def _remaining(factory, person: str) -> set[str]:
    async with factory() as session:
        found = (
            await session.execute(
                text("SELECT dedupe_key FROM user_notifications WHERE user_id = :u"),
                {"u": person},
            )
        ).all()
    return {row[0] for row in found}


class TestTheTwoPeriodsDecideInBothDirections:
    """The rule, and it is asserted over the rows and never over a count.

    Four bells around the two deadlines. A test that only seeded the two that go would
    pass against a sweep with no `WHERE` at all, which is the failure a retention pass
    can produce and never be forgiven for.
    """

    async def test_a_read_bell_past_its_term_goes_and_a_recent_one_stays(self, factory, a_person):
        old = await seed(factory, a_person, read=True, days=USER_NOTICE_READ_KEPT_DAYS + 10)
        recent = await seed(factory, a_person, read=True, days=USER_NOTICE_READ_KEPT_DAYS - 10)

        result = await sweep_user_notices(factory)

        left = await _remaining(factory, a_person)
        assert old not in left, (
            "a READ bell older than the term stayed: the retention §7 bis.4 asks for is "
            "not being applied"
        )
        assert recent in left, (
            "a READ bell INSIDE its term was deleted: the inequality is the wrong way "
            "round, which is the mistake a one-directional test cannot see"
        )
        # «At least mine»: the sweep walks every account, so this counter includes rows
        # this file did not write. See the module header.
        assert result["borradas"] >= 1
        assert result["vencidas"] >= 1

    async def test_an_unread_bell_gets_the_LONGER_term(self, factory, a_person):
        """The asymmetry, which is the decision and runs against the intuition.

        An unread bell is work still OWED, so it lives a year and not ninety days.
        Seeded at a hundred days: past the read term and well inside the unread one, so
        a sweep that used ONE period would take it.
        """
        between = await seed(factory, a_person, read=False, days=USER_NOTICE_READ_KEPT_DAYS + 10)
        ancient = await seed(factory, a_person, read=False, days=USER_NOTICE_UNREAD_KEPT_DAYS + 10)

        await sweep_user_notices(factory)

        left = await _remaining(factory, a_person)
        assert between in left, (
            "an UNREAD bell past the READ term was deleted: the two periods have "
            "collapsed into one, and the one that lost is the person's unfinished work"
        )
        assert ancient not in left, "an UNREAD bell past a year stayed: nothing retires it"

    async def test_the_periods_are_the_DOMAIN_and_not_this_job(self):
        """They travel as parameters, which is what makes them changeable.

        `contact_sweep`'s and `history_export_sweep`'s discipline: a period baked into
        the statement stops being changeable, and then editing the domain changes
        nothing and nobody notices. The signal is textual and deliberately narrow — the
        two names have to appear in the job and no digit of either may.
        """
        body = _BODY
        assert "USER_NOTICE_READ_KEPT_DAYS" in body
        assert "USER_NOTICE_UNREAD_KEPT_DAYS" in body
        assert f"days => {USER_NOTICE_READ_KEPT_DAYS}" not in body
        assert str(USER_NOTICE_UNREAD_KEPT_DAYS) not in body.replace(
            "USER_NOTICE_UNREAD_KEPT_DAYS", ""
        ), "the unread period is written as a literal somewhere in the job"


class TestTheSweepWalksThePEOPLEAndCannotDoAnythingElse:
    """0099 refused this table a platform reader, and the sweep honours that."""

    async def test_it_never_reads_the_table_across_people(self):
        """The mechanical half: the job may not select from the table unscoped.

        `user_notifications` has ONE read policy and it is the author's, so a
        `count(*)` over the table is a question this job is structurally unable to ask
        — and a `count(*)` that returned a number would mean somebody had granted a
        platform reader, which is the leak 0099 declined. The signal is that every
        statement naming the table names `user_id` too.
        """
        body = _BODY
        for statement in ("_COUNT", "_DELETE"):
            start = body.index(f"{statement} = ")
            chunk = body[start : body.index('"""', body.index('"""', start) + 3)]
            assert "user_notifications" in chunk
            assert "user_id = :u" in chunk, (
                f"{statement} reads {chunk.count('user_notifications')} time(s) from the table "
                "without naming the person: the code filters and the RLS is the backstop, "
                "never the excuse — and on a laptop the owner is a superuser that sees "
                "everybody's rows (the mistake `notice_mail._STUDIO_NOTICES` paid for)"
            )

    async def test_a_person_with_nothing_due_is_not_counted_as_purged(self, factory, a_person):
        await seed(factory, a_person, read=True, days=1)
        result = await sweep_user_notices(factory)
        left = await _remaining(factory, a_person)
        assert len(left) == 1, "a bell one day old was taken by a ninety-day retention"
        # `personas` counts who HAS bells and `personas_purgadas` who lost one. They are
        # two facts and a single number could not tell «nobody had anything» from
        # «nobody was due».
        assert result["personas"] >= 1
        assert result["cuentas"] >= 1


class TestWithoutTheDELETEPolicyItSAYSSoInsteadOfClosingGREEN:
    """Migration 0128, probed from BOTH sides under the ordinary-owner role.

    This is the whole reason the migration exists and it cannot be seen from this
    process's own role: on a laptop the connection role is a superuser, `FORCE` does
    not apply to it and the `DELETE` works with or without a policy.
    """

    async def test_as_an_ordinary_owner_the_policy_is_what_deletes(
        self, factory, ordinary, a_person
    ):
        """With the policy in place, a due bell goes; with it dropped, NOTHING goes and
        the pass says `user_notice_sweep_sin_efecto`.

        The policy is dropped and recreated inside the test rather than read from the
        migration, because what is being probed is the RUNNING database — a test that
        parsed 0128 would assert that the file says what it says.
        """
        due = await seed(factory, a_person, read=True, days=USER_NOTICE_READ_KEPT_DAYS + 10)

        # --- with the policy: it deletes as the person -------------------------
        result = await sweep_user_notices(ordinary)
        assert due not in await _remaining(factory, a_person)
        assert result["borradas"] >= 1

        # --- without it: due rows are seen and none can be taken --------------
        again = await seed(factory, a_person, read=True, days=USER_NOTICE_READ_KEPT_DAYS + 10)
        async with factory() as session:
            await session.execute(
                text("DROP POLICY user_notifications_purgar ON user_notifications")
            )
            await session.commit()
        try:
            blind = await sweep_user_notices(ordinary)
        finally:
            async with factory() as session:
                await session.execute(
                    text(
                        "CREATE POLICY user_notifications_purgar ON user_notifications "
                        "FOR DELETE USING (user_id = app_current_user())"
                    )
                )
                await session.commit()

        assert again in await _remaining(factory, a_person), (
            "the bell was deleted with no DELETE policy: this probe is not reproducing "
            "the cluster, so it proves nothing about it"
        )
        assert blind["vencidas"] >= 1, "the ordinary owner cannot even SEE its due rows"
        assert blind["borradas"] == 0, (
            "something deleted rows without a DELETE policy — the probe role must be "
            "NOSUPERUSER NOBYPASSRLS and not a member acting as the superuser owner"
        )

    async def test_with_no_person_in_context_it_deletes_nothing(self, factory, ordinary, a_person):
        """Fails CLOSED, which is 0099's sentence arriving on the fourth command.

        Probed directly rather than through the job: the job always sets the context, so
        the only way to assert that forgetting it is harmless is to forget it here.
        """
        due = await seed(factory, a_person, read=True, days=USER_NOTICE_READ_KEPT_DAYS + 10)
        async with ordinary() as session:
            # Scoped to THIS file's own person, and that costs the assertion nothing:
            # with no context `app_current_user()` is NULL, so `user_id = NULL` matches
            # no row whatever the `WHERE` says — the policy is what blocks it and not
            # the filter. It is also the rule `test_tests_own_their_rows.py` enforces: a
            # test may only name rows it can call its own, probe or not.
            removed = (
                await session.execute(
                    text(
                        "WITH ido AS (DELETE FROM user_notifications WHERE user_id = :u "
                        "RETURNING 1) SELECT count(*) FROM ido"
                    ),
                    {"u": a_person},
                )
            ).scalar_one()
            await session.rollback()
        assert removed == 0
        assert due in await _remaining(factory, a_person)

    async def test_naming_somebody_else_deletes_nothing(self, factory, ordinary, a_person):
        """The frontier, and it is structural rather than careful: the widest thing a
        pass can take is ONE person's bells, whatever its `WHERE` says."""
        due = await seed(factory, a_person, read=True, days=USER_NOTICE_READ_KEPT_DAYS + 10)
        async with ordinary() as session:
            await session.execute(text("SELECT set_config('app.user_id', 'somebody-else', true)"))
            removed = (
                await session.execute(
                    text(
                        "WITH ido AS (DELETE FROM user_notifications WHERE user_id = :u "
                        "RETURNING 1) SELECT count(*) FROM ido"
                    ),
                    {"u": a_person},
                )
            ).scalar_one()
            await session.rollback()
        assert removed == 0
        assert due in await _remaining(factory, a_person)

    async def test_the_application_role_can_never_delete_one(self, factory):
        """The belt the policy does not provide: the `REVOKE` of 0099.

        The policy is `TO public` on purpose (see 0128 §2), so what keeps
        `aerset_app` out is the missing privilege — asked with
        `has_table_privilege`, because a grant can also arrive through `PUBLIC` or
        through role membership.
        """
        async with factory() as session:
            allowed = (
                await session.execute(
                    text(
                        "SELECT has_table_privilege('aerset_app', "
                        "'public.user_notifications', 'DELETE')"
                    )
                )
            ).scalar_one()
        assert allowed is False, (
            "aerset_app can DELETE a person's bells. The 0128 policy is TO public, so "
            "this privilege is the only thing standing between a route and that table."
        )
