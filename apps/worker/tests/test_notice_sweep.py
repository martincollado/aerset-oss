# SPDX-License-Identifier: AGPL-3.0-or-later
"""The retention of a STUDIO's bell, against a real database (§7 quinquies, wave 84b).

A retention deadline reads well and deletes badly: what goes wrong is which side of the
inequality it is on, which DATE it compares and which state it leaves out. So this file
looks at both directions over the two periods — taking away what is out of term and NOT
taking away what is inside it — because a single period would have been enough to make
a one-directional test pass.

## And a THIRD direction this table has and the person's does not

Three of the eight classes are written by a scheduled job out of a CONDITION it
re-checks every night, with a `dedupe_key` carrying no date. Delete one and the next
pass writes it again, so the deletion retires nothing, restarts the row's ninety days,
undoes a dismissal and sends its mail a second time.

That argument is not restated here, it is **executed**:
`TestAStandingBellIsNotRetiredAndTheReasonIsRunNotRecited` seeds a real expired document
with a real `document_expiry` notice, lets the sweep decline it, and then —as the
counter-proof— deletes it by hand and runs the producer, which brings it back with
`read_at` NULL and today's date. The day somebody moves `DOCUMENT_EXPIRY` into
`STUDIO_RETIRED_KINDS`, the first half of that test goes red with the measurement
attached instead of a comment being edited.

## No probe role here, and that is the difference from 7 quater.3

`user_notifications` needed one because its `DELETE` had no policy at all until 0128, so
the failure was invisible from a superuser's connection. `notifications` has
`tenant_isolation` `FOR ALL, TO public` (0013): `DELETE` is covered and there is no
migration to probe. What IS asserted about the base is that the policy still has that
shape — read back out of `pg_policy` — because the day it is narrowed to `FOR SELECT`
this sweep becomes the silent zero `notice_sweep_sin_efecto` exists to denounce.

## What is asserted about the COUNTERS, and what is not

The sweep walks every studio in the database, so `total`, `permanentes` and `vencidas`
include rows this file did not write. The exact assertions are therefore about THIS
file's rows, by `dedupe_key`; the counters are asserted as «at least mine». Asserting
`borradas == 2` would be a test that goes red the day somebody's laptop happens to hold
an old notice, which is a true fact about that laptop and not a regression.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
from aerset_worker.jobs import document_expiry as expiry
from aerset_worker.jobs.notice_sweep import sweep_notices
from sqlalchemy import text

from aerset_domain.notices import (
    STUDIO_NOTICE_READ_KEPT_DAYS,
    STUDIO_NOTICE_UNREAD_KEPT_DAYS,
    STUDIO_RETIRED_KINDS,
    STUDIO_STANDING_KINDS,
)
from tests.conftest import an_owner, owning_factory

#: The job's SOURCE, read once at import time. Two of the assertions below are textual
#: and they live in an `async def`, so reading a file inside one would be a blocking
#: call on the event loop — which `ruff`'s ASYNC240 says out loud. The body only
#: (everything after the module docstring), so the prose that EXPLAINS a period cannot
#: be mistaken for the period being written there: the discipline every textual guard
#: in this repository follows.
_JOB = (
    Path(__file__).resolve().parents[1] / "src" / "aerset_worker" / "jobs" / "notice_sweep.py"
).read_text(encoding="utf-8")
_BODY = _JOB.split('"""', 2)[2]

#: The same body with the COMMENT lines taken out. Two assertions below are about what
#: the job does and not about what it explains, and the job explains `studios_to_walk`
#: at length in order to say why it is the wrong question here — a guard that forbade
#: the word would forbid writing the reason down, which is the opposite of the rule.
_CODE = "\n".join(line for line in _BODY.splitlines() if not line.lstrip().startswith("#"))

#: The class the seeded bells carry when the test is about a PERIOD and not about a
#: class. It has to be one of `STUDIO_RETIRED_KINDS` or every period assertion below
#: would pass for the wrong reason — and `HISTORY_EXPORT` is the plainest of the five:
#: an archive that was built once.
RETIRABLE = "HISTORY_EXPORT"

#: And its opposite, for the assertions that are about the class. `DOCUMENT_EXPIRY` and
#: not one of the other two because it is the one whose re-minting is MEASURED below,
#: end to end, against its real producer.
STANDING = "DOCUMENT_EXPIRY"

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def factory():
    """The rows this file writes, and the ONE way they are removed (see `conftest.py`).

    A studio of its own, remembered and deleted by id on the way out: `notifications`
    and `documents` both carry `tenant_id` with `ON DELETE CASCADE`, so the teardown is
    one statement and cannot reach a stranger's row.
    """
    async with owning_factory(
        probes=("SELECT 1 FROM notifications LIMIT 0",),
        reason="base de datos no disponible o sin migrar",
    ) as owned:
        yield owned


@pytest.fixture
async def a_studio(factory):
    """One studio with somebody inside it.

    The member is not decoration: `document_expiry` asks `studios_to_walk` which
    studios to open and that answer is «the ones somebody is inside», so without it the
    counter-proof below would run against a studio the producer never visits — a test
    passing on zero findings, which proves nothing.
    """
    tenant = factory.studio(f"notice-sweep-{uuid.uuid4().hex[:12]}")
    async with factory() as session:
        await session.execute(
            text("INSERT INTO organization (id, name, slug) VALUES (:t, :t, :t)"),
            {"t": tenant},
        )
        await session.commit()
    await an_owner(factory, tenant)
    return tenant


async def seed(factory, tenant: str, *, read: bool, days: int, kind: str = RETIRABLE) -> str:
    """One bell of `tenant`, aged by `days`, read or not. Returns its `dedupe_key`.

    The `read_at` it sets is a day AFTER the creation rather than `now()`, so the two
    dates cannot be confused by a sweep that compared the wrong one — the mistake
    `test_contact_sweep.py`'s seeder is shaped against and `test_user_notice_sweep.py`
    repeats on the other bell.
    """
    key = f"probe84b:{uuid.uuid4().hex[:10]}"
    async with factory() as session:
        await session.execute(
            text(
                "INSERT INTO notifications "
                "  (tenant_id, kind, severity, title, dedupe_key, created_at, read_at) "
                "VALUES (:t, :k, 'INFO', 'aviso de prueba', :d, "
                "        now() - make_interval(days => :days), "
                "        CASE WHEN :read THEN now() - make_interval(days => :days - 1) END)"
            ),
            {"t": tenant, "k": kind, "d": key, "days": days, "read": read},
        )
        await session.commit()
    return key


async def _remaining(factory, tenant: str) -> set[str]:
    async with factory() as session:
        found = (
            await session.execute(
                text("SELECT dedupe_key FROM notifications WHERE tenant_id = :t"), {"t": tenant}
            )
        ).all()
    return {row[0] for row in found}


class TestTheTwoPeriodsDecideInBothDirections:
    """The rule, asserted over the rows and never over a count.

    Four bells around the two deadlines. A test that only seeded the two that go would
    pass against a sweep with no `WHERE` at all, which is the failure a retention pass
    can produce and never be forgiven for.
    """

    async def test_a_read_bell_past_its_term_goes_and_a_recent_one_stays(self, factory, a_studio):
        old = await seed(factory, a_studio, read=True, days=STUDIO_NOTICE_READ_KEPT_DAYS + 10)
        recent = await seed(factory, a_studio, read=True, days=STUDIO_NOTICE_READ_KEPT_DAYS - 10)

        result = await sweep_notices(factory)

        left = await _remaining(factory, a_studio)
        assert old not in left, (
            "a READ studio bell older than the term stayed: the retention §7 quater.4 "
            "asked for is not being applied"
        )
        assert recent in left, (
            "a READ bell INSIDE its term was deleted: the inequality is the wrong way "
            "round, which is the mistake a one-directional test cannot see"
        )
        # «At least mine»: the sweep walks every studio, so these counters include rows
        # this file did not write. See the module header.
        assert result["borradas"] >= 1
        assert result["vencidas"] >= 1

    async def test_an_unread_bell_gets_the_LONGER_term(self, factory, a_studio):
        """The asymmetry, which is the decision and runs against the intuition.

        An unread warning is work still OWED to whoever opens that panel, so it lives a
        year and not ninety days. Seeded at a hundred days: past the read term and well
        inside the unread one, so a sweep that used ONE period would take it.
        """
        between = await seed(factory, a_studio, read=False, days=STUDIO_NOTICE_READ_KEPT_DAYS + 10)
        ancient = await seed(
            factory, a_studio, read=False, days=STUDIO_NOTICE_UNREAD_KEPT_DAYS + 10
        )

        await sweep_notices(factory)

        left = await _remaining(factory, a_studio)
        assert between in left, (
            "an UNREAD bell past the READ term was deleted: the two periods have "
            "collapsed into one, and the one that lost is the studio's unfinished work"
        )
        assert ancient not in left, "an UNREAD bell past a year stayed: nothing retires it"

    async def test_the_periods_are_the_DOMAIN_and_not_this_job(self):
        """They travel as parameters, which is what makes them changeable.

        `contact_sweep`'s, `history_export_sweep`'s and `user_notice_sweep`'s
        discipline: a period baked into the statement stops being changeable, and then
        editing the domain changes nothing and nobody notices. The signal is textual and
        deliberately narrow — the two names have to appear in the job and no digit of
        either may.
        """
        body = _BODY
        assert "STUDIO_NOTICE_READ_KEPT_DAYS" in body
        assert "STUDIO_NOTICE_UNREAD_KEPT_DAYS" in body
        assert f"days => {STUDIO_NOTICE_READ_KEPT_DAYS}" not in body
        assert str(STUDIO_NOTICE_UNREAD_KEPT_DAYS) not in body.replace(
            "STUDIO_NOTICE_UNREAD_KEPT_DAYS", ""
        ), "the unread period is written as a literal somewhere in the job"

    async def test_the_set_of_classes_is_the_DOMAIN_too(self):
        """And so is WHICH classes may be retired, for exactly the same reason.

        A `kind IN ('FLIGHT_IMPORT', …)` written into the statement would be a second
        catalogue, and the day a ninth class is decided the two would disagree in
        silence. No member of either set may be spelled in the job.
        """
        body = _BODY
        assert "STUDIO_RETIRED_KINDS" in body
        for kind in STUDIO_RETIRED_KINDS | STUDIO_STANDING_KINDS:
            assert f"'{kind}'" not in body and f'"{kind}"' not in body, (
                f"{kind} is written as a literal in the job: the set has to travel as a "
                "parameter out of `aerset_domain.notices`"
            )


class TestAStandingBellIsNotRetiredAndTheReasonIsRunNotRecited:
    """The decision of this wave, and the measurement that chose it, as a guard.

    §7 quinquies. Deleting a bell whose producer re-mints it retires nothing, restarts
    its clock, undoes a dismissal and sends its mail again — so the sweep declines the
    class. The second test is the counter-proof: without it the first one would also
    pass against a sweep that deleted nothing at all.
    """

    async def test_a_standing_bell_past_BOTH_terms_stays(self, factory, a_studio):
        read = await seed(
            factory, a_studio, read=True, days=STUDIO_NOTICE_READ_KEPT_DAYS + 10, kind=STANDING
        )
        unread = await seed(
            factory, a_studio, read=False, days=STUDIO_NOTICE_UNREAD_KEPT_DAYS + 10, kind=STANDING
        )
        # One retirable row of the same age, so «nothing was deleted» cannot be what
        # makes this test pass.
        going = await seed(factory, a_studio, read=True, days=STUDIO_NOTICE_READ_KEPT_DAYS + 10)

        result = await sweep_notices(factory)

        left = await _remaining(factory, a_studio)
        assert read in left and unread in left, (
            f"a {STANDING} bell was retired. Its producer re-mints it from a live "
            "condition, so the row is back the same night with a new `created_at` and "
            "`read_at` NULL — see the second test of this class, which measures it"
        )
        assert going not in left, "no row at all was deleted: this test proves nothing"
        assert result["permanentes"] >= 2, (
            "the two excluded rows are not being COUNTED: without that number a studio "
            "whose every bell is a live expiry reports `vencidas: 0`, which reads "
            "exactly like «nothing is old yet»"
        )

    async def test_deleting_one_by_hand_brings_it_back_unread_the_same_night(
        self, factory, a_studio, monkeypatch
    ):
        """The measurement of 2026-09-14, executed rather than quoted.

        A real expired document, its real notice written by `document_expiry`, marked
        read and aged past the term. Taken away by hand —which is what the sweep would
        do if `DOCUMENT_EXPIRY` were retirable— the producer writes it again with
        today's date, no `read_at`, and a mail to go with it.
        """
        mailed: list[list[object]] = []

        async def _no_mail(session, fresh):
            mailed.append(list(fresh))

        monkeypatch.setattr(expiry, "_mail", _no_mail)

        async with factory() as session:
            await session.execute(
                text(
                    "INSERT INTO documents "
                    "  (tenant_id, category, kind, title, storage_key, filename, expires_on) "
                    "VALUES (:t, 'PILOT', 'RADIO_OPERATOR', 'EARO de prueba', "
                    "        :key, 'earo.pdf', :d)"
                ),
                {
                    "t": a_studio,
                    "key": f"{a_studio}/documentos/earo.pdf",
                    "d": date.today() - timedelta(days=200),
                },
            )
            await session.commit()

        await expiry.check_document_expiry(factory)

        async def _row():
            async with factory() as session:
                return (
                    await session.execute(
                        text(
                            "SELECT dedupe_key, created_at::date AS dia, current_date AS hoy, read_at "
                            "FROM notifications WHERE tenant_id = :t AND kind = :k"
                        ),
                        {"t": a_studio, "k": STANDING},
                    )
                ).one()

        first = await _row()
        assert first.dedupe_key.endswith(":0"), (
            "the producer did not write the CRITICAL stage for a document expired 200 "
            "days ago: this counter-proof is no longer measuring what it claims"
        )

        # The operator reads it, and the row ages past the ninety days.
        async with factory() as session:
            await session.execute(
                text(
                    "UPDATE notifications SET read_at = now() - make_interval(days => 80), "
                    "  created_at = now() - make_interval(days => :old) "
                    "WHERE tenant_id = :t AND kind = :k"
                ),
                {"t": a_studio, "k": STANDING, "old": STUDIO_NOTICE_READ_KEPT_DAYS + 10},
            )
            await session.execute(
                text("DELETE FROM notifications WHERE tenant_id = :t AND kind = :k"),
                {"t": a_studio, "k": STANDING},
            )
            await session.commit()

        mailed.clear()
        await expiry.check_document_expiry(factory)

        again = await _row()
        assert again.dedupe_key == first.dedupe_key, "a different row: the key is not stable"
        # The DATABASE's today and not Python's: `created_at::date` is read in
        # the session's zone (UTC), and after midnight in Madrid the two differ by
        # a day — measured at 00:40 on 2026-09-29, red for no reason at all.
        assert again.dia == again.hoy, (
            "the re-minted row did not carry today's date, so deleting it would not "
            "restart its ninety days — re-read the header before trusting this"
        )
        assert again.read_at is None, (
            "the re-minted row kept its `read_at`: the dismissal would NOT be undone, "
            "which is one of the four reasons this class is excluded"
        )
        assert mailed and any(mailed), (
            "no mail would have been sent, so the retention pass would not have become "
            "a notifier — the sharpest of the four reasons"
        )


class TestTheSweepWalksTheSTUDIOSAndCannotDoAnythingElse:
    """There is no platform reader for this table, and the belt is not optional."""

    async def test_every_statement_that_names_the_table_names_the_studio(self):
        """The mechanical half, and on a laptop it is the whole of it.

        The worker connects as the OWNER, which locally is a SUPERUSER that bypasses RLS
        whatever `FORCE` says — so a statement without `tenant_id = :t` answers the
        WHOLE table once per studio and writes nobody's numbers into everybody's report.
        That is the mistake `notice_mail._STUDIO_NOTICES` paid for and the reason
        `document_expiry` writes the same belt.
        """
        body = _BODY
        for statement in ("_COUNT", "_DELETE"):
            start = body.index(f"{statement} = ")
            chunk = body[start : body.index('"""', body.index('"""', start) + 3)]
            assert "notifications" in chunk
            assert "tenant_id = :t" in chunk, (
                f"{statement} reads from the table without naming the studio: the code "
                "filters and the RLS is the backstop, never the excuse"
            )

    async def test_it_walks_EVERY_studio_and_not_only_the_inhabited_ones(self):
        """`studios_to_walk` answers a different question and must not be used here.

        That helper exists so a job does not WRITE into a panel nobody opens. Retention
        is the opposite question: a studio with nobody inside is precisely the one whose
        bells will never be read, so skipping it would be the quietest possible way to
        keep this table growing.
        """
        # `_CODE` and not `_BODY`: the job NAMES the helper in a comment, on purpose,
        # to say why it is the wrong question here.
        assert "studios_to_walk" not in _CODE
        assert "FROM organization" in _CODE

    async def test_a_studio_with_nothing_due_is_not_counted_as_purged(self, factory, a_studio):
        await seed(factory, a_studio, read=True, days=1)
        result = await sweep_notices(factory)
        left = await _remaining(factory, a_studio)
        assert len(left) == 1, "a bell one day old was taken by a ninety-day retention"
        # `con_avisos` counts who HAS bells and `estudios_purgados` who lost one. They
        # are two facts and a single number could not tell «nobody had anything» from
        # «nobody was due».
        assert result["con_avisos"] >= 1
        assert result["estudios"] >= 1

    async def test_mailed_at_and_pushed_at_are_neither_read_nor_written(self):
        """The two columns this pass deliberately does not touch.

        They answer «was this announced», the two announcing jobs stop at seven days and
        six hours, and the youngest row this pass can reach is ninety days old — so
        there is nothing to coordinate, and naming either would invent a fourth rule
        nobody argued.
        """
        body = _BODY
        assert "mailed_at" not in body
        assert "pushed_at" not in body


class TestTheBaseStillCoversTheDELETE:
    """0013's policy is why this wave needed no migration. If it narrows, say so."""

    async def test_tenant_isolation_is_still_FOR_ALL_and_TO_public(self, factory):
        """Read out of `pg_policy` and not out of the migration file.

        A test that parsed 0013 would assert that the file says what it says. What
        decides whether this sweep can delete anything is the RUNNING database — and the
        day somebody narrows this policy to `FOR SELECT`, every pass becomes the silent
        zero `notice_sweep_sin_efecto` exists to denounce.
        """
        async with factory() as session:
            found = (
                await session.execute(
                    text(
                        "SELECT polname, CAST(polcmd AS text) AS cmd, "
                        "       array_to_string(polroles::regrole[], ',') AS roles "
                        "  FROM pg_policy WHERE polrelid = 'notifications'::regclass"
                    )
                )
            ).all()
        policies = {row.polname: (row.cmd, row.roles) for row in found}
        assert policies.get("tenant_isolation") == ("*", "-"), (
            "`notifications.tenant_isolation` is no longer `FOR ALL, TO public`. That "
            "shape is the whole reason §7 quinquies needed no migration; narrowed, this "
            "sweep deletes nothing and raises nothing — the failure 0128 had to exist "
            "against on the other bell"
        )

    async def test_the_application_role_can_delete_one_and_that_is_deliberate(self, factory):
        """The opposite of `user_notifications`, and worth saying out loud.

        0099 REVOKEd `DELETE` from `aerset_app` on the person's bell, so nothing a
        request can reach deletes one. This table never did: a studio's warnings are the
        studio's, and the panel's own «marcar todo como leído» lives on the same rows.
        Asked with `has_table_privilege` because a grant can also arrive through
        `PUBLIC` or through role membership.
        """
        async with factory() as session:
            allowed = (
                await session.execute(
                    text(
                        "SELECT has_table_privilege('aerset_app', 'public.notifications', 'DELETE')"
                    )
                )
            ).scalar_one()
        assert allowed is True, (
            "`aerset_app` lost DELETE on `notifications`. That is not this sweep's "
            "path —the worker is the owner— but it is a change to the frontier and it "
            "has to be a decision, not a side effect"
        )
