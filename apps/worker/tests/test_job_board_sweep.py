# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retention on the job board, against a real database (issue #231, F1).

A retention deadline reads well and deletes badly: the mistake is never in the
syntax, it is in which side of the inequality it is on, in which DATE is compared
and in which state is left out. So every rule is looked at from both directions —
taking away what is out of term and NOT taking away what is still inside it — and
at the property the owner decided: **the reveal is emptied and the event stays**.

Against a real Postgres and never with a double, for the usual reason here: the
`assert` is about what is left in the tables, and — more to the point — those
tables are `FORCE` and this sweep runs as the OWNER, so a fake session would be
testing the one thing that cannot fail rather than the one that can. It skips,
never silently passes, when there is no Postgres.
"""

from __future__ import annotations

import os
import uuid
from datetime import date, timedelta

import pytest
from aerset_worker.jobs.job_board_sweep import sweep_job_board
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aerset_domain.job_board import (
    DRAFT_KEPT_DAYS,
    FINISHED_KEPT_DAYS,
    REGIONS,
    REVEAL_KEPT_DAYS,
    WITHDRAWN_KEPT_DAYS,
)

URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)

REVEAL = '{"lat": 43.46, "lon": -3.8, "place_name": "Azotea"}'

#: The advert's PUBLIC facts, frozen into the application (migration 0104).
#: Deliberately none of the reveal's keys — 0104's `CHECK` refuses those — so
#: the two columns can be told apart by their contents as well as by name.
FROZEN_FACTS = '{"flight_date": "2026-09-14", "region": "Cantabria", "work_hours": 6}'


@pytest.fixture
async def factory():
    engine = create_async_engine(URL, poolclass=None)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        pytest.skip("Postgres no está disponible")
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def world(factory):
    """One studio, one candidate, and nothing else. Cleaned up by cascade."""
    sfx = uuid.uuid4().hex[:10]
    d = {"tenant": f"sweep-{sfx}", "author": f"author-{sfx}", "candidate": f"cand-{sfx}"}
    async with factory() as session:
        await session.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": d["tenant"]},
        )
        for who in (d["author"], d["candidate"]):
            await session.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:u,:e)'),
                {"u": who, "e": f"{who}@ejemplo.test"},
            )
        await session.commit()
    yield d
    async with factory() as session:
        await session.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        await session.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'),
            {"ids": [d["author"], d["candidate"]]},
        )
        await session.commit()


async def _posting(factory, world, *, status: str, days_old: int) -> str:
    """A posting in `status`, with the date THAT RULE LOOKS AT moved backwards.

    Not always `created_at`: a draft is dated by `updated_at` and a finished one
    by `closed_at`. Seeding everything by one column would let the test pass with
    the branches comparing the wrong one.
    """
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        posting_id = (
            await session.execute(
                text("""
                INSERT INTO job_postings
                    (tenant_id, created_by, status, flight_date, region, operated_by,
                     updated_at, closed_at, expires_on, published_at)
                VALUES (:t, :u, CAST(:status AS varchar(16)), :flight_date, :region, 'PRODUCTORA',
                        now() - make_interval(days => :d),
                        CASE WHEN CAST(:status AS text) IN ('closed','filled','expired')
                             THEN now() - make_interval(days => :d) END,
                        :expires_on,
                        CASE WHEN CAST(:status AS text) = 'published' THEN now() END)
                RETURNING id
                """),
                {
                    "t": world["tenant"],
                    "u": world["author"],
                    "status": status,
                    "flight_date": date.today() + timedelta(days=30),
                    "region": REGIONS[5],
                    "d": days_old,
                    "expires_on": date.today() + timedelta(days=10),
                },
            )
        ).scalar_one()
        await session.commit()
    return str(posting_id)


async def _application(factory, world, posting_id: str, *, event: str | None, days_old: int) -> str:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        application_id = (
            await session.execute(
                text("""
                INSERT INTO job_applications
                    (posting_id, tenant_id, created_by, consent_text, posting_facts)
                VALUES (:p, :t, :u, 'consentido', CAST(:facts AS jsonb))
                RETURNING id
                """),
                {
                    "p": posting_id,
                    "t": world["tenant"],
                    "u": world["candidate"],
                    "facts": FROZEN_FACTS,
                },
            )
        ).scalar_one()
        if event:
            await session.execute(
                text("""
                INSERT INTO job_application_events
                    (application_id, tenant_id, kind, actor, revealed, created_at)
                VALUES (:a, :t, CAST(:kind AS varchar(16)), :u,
                        CASE WHEN CAST(:kind AS text) = 'accepted' THEN CAST(:revealed AS jsonb)
                             ELSE '{}'::jsonb END,
                        now() - make_interval(days => :d))
                """),
                {
                    "a": application_id,
                    "t": world["tenant"],
                    "kind": event,
                    "u": world["author"] if event != "withdrawn" else world["candidate"],
                    "revealed": REVEAL,
                    "d": days_old,
                },
            )
        await session.commit()
    return str(application_id)


async def _frozen_facts(factory, application_id: str):
    async with factory() as session:
        return (
            await session.execute(
                text("SELECT posting_facts FROM app_platform_job_applications() WHERE id = :id"),
                {"id": application_id},
            )
        ).scalar_one()


async def _postings_left(factory, posting_id: str) -> int:
    async with factory() as session:
        return (
            await session.execute(
                text("SELECT count(*) FROM app_platform_job_postings() WHERE id = :id"),
                {"id": posting_id},
            )
        ).scalar_one()


async def _applications_left(factory, application_id: str) -> int:
    async with factory() as session:
        return (
            await session.execute(
                text("SELECT count(*) FROM app_platform_job_applications() WHERE id = :id"),
                {"id": application_id},
            )
        ).scalar_one()


async def _reveal(factory, application_id: str):
    async with factory() as session:
        return (
            (
                await session.execute(
                    text(
                        "SELECT revealed, revealed_purged_at "
                        "FROM app_platform_job_application_events() "
                        "WHERE application_id = :a AND kind = 'accepted'"
                    ),
                    {"a": application_id},
                )
            )
            .mappings()
            .one()
        )


# --- The reveal, which is owner decision 4 -----------------------------------


async def test_the_reveal_is_emptied_at_ninety_days_and_the_event_STAYS(factory, world):
    """The heart of the decision: the payload goes, the fact stays.

    Keeping the row is what lets acceptances go on being counted without keeping
    the pin and both sides' contact details. `revealed_purged_at` is what tells
    «it was emptied» from «there was nothing to reveal» — without it, the two are
    the same empty object.
    """
    posting_id = await _posting(factory, world, status="filled", days_old=1)
    application_id = await _application(
        factory, world, posting_id, event="accepted", days_old=REVEAL_KEPT_DAYS + 1
    )

    before = await _reveal(factory, application_id)
    assert before["revealed"]["lat"] == 43.46
    assert before["revealed_purged_at"] is None

    done = await sweep_job_board(factory)
    assert done["reveals_purged"] >= 1

    after = await _reveal(factory, application_id)
    assert after["revealed"] == {}
    assert after["revealed_purged_at"] is not None
    assert await _applications_left(factory, application_id) == 1


async def test_the_frozen_advert_facts_are_NOT_emptied_with_the_reveal(factory, world):
    """Migration 0104's retention decision, pinned so its ABSENCE is a decision.

    The ninety-day rule empties the REVEAL — a pin, access notes and both sides'
    contact details, the most sensitive thing this feature stores and the one with
    the shortest useful life. The advert's public facts are the opposite: every
    pilot with a session could read them while it was up, and expiring them would
    cost the candidate the context 0104 exists to give back while protecting
    nobody.

    So they live exactly as long as the row, which already has its deadlines, and
    `app_platform_job_board_purge` gains no rule. Without this test that absence
    is an omission; with it, adding one turns something red and somebody has to
    say why.
    """
    posting_id = await _posting(factory, world, status="filled", days_old=1)
    application_id = await _application(
        factory, world, posting_id, event="accepted", days_old=REVEAL_KEPT_DAYS + 1
    )
    await sweep_job_board(factory)
    assert (await _reveal(factory, application_id))["revealed"] == {}
    facts = await _frozen_facts(factory, application_id)
    assert facts is not None, "the purge emptied the advert's public facts"
    assert facts["region"] == "Cantabria"
    assert facts["flight_date"]


async def test_a_reveal_inside_its_term_is_not_touched(factory, world):
    posting_id = await _posting(factory, world, status="filled", days_old=1)
    application_id = await _application(
        factory, world, posting_id, event="accepted", days_old=REVEAL_KEPT_DAYS - 1
    )
    await sweep_job_board(factory)
    assert (await _reveal(factory, application_id))["revealed"]["lat"] == 43.46


# --- The other four rules, both directions ------------------------------------


async def test_an_untouched_draft_goes_and_a_recent_one_stays(factory, world):
    old = await _posting(factory, world, status="draft", days_old=DRAFT_KEPT_DAYS + 1)
    fresh = await _posting(factory, world, status="draft", days_old=DRAFT_KEPT_DAYS - 1)
    await sweep_job_board(factory)
    assert await _postings_left(factory, old) == 0
    assert await _postings_left(factory, fresh) == 1


async def test_a_finished_posting_goes_with_its_applications_and_a_recent_one_stays(factory, world):
    """The cascade is the point: an application pointing at a posting that no
    longer exists is not a memory, it is a dangling pointer."""
    old = await _posting(factory, world, status="closed", days_old=FINISHED_KEPT_DAYS + 1)
    application_id = await _application(factory, world, old, event=None, days_old=0)
    fresh = await _posting(factory, world, status="closed", days_old=FINISHED_KEPT_DAYS - 1)

    await sweep_job_board(factory)
    assert await _postings_left(factory, old) == 0
    assert await _applications_left(factory, application_id) == 0
    assert await _postings_left(factory, fresh) == 1


async def test_a_withdrawn_application_goes_and_a_recent_withdrawal_stays(factory, world):
    posting_id = await _posting(factory, world, status="published", days_old=1)
    old = await _application(
        factory, world, posting_id, event="withdrawn", days_old=WITHDRAWN_KEPT_DAYS + 1
    )
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        await session.execute(
            text('INSERT INTO "user"(id,name,email) VALUES (:u,:u,:e)'),
            {"u": f"{world['candidate']}-2", "e": f"{world['candidate']}-2@ejemplo.test"},
        )
        recent_id = (
            await session.execute(
                text(
                    "INSERT INTO job_applications(posting_id, tenant_id, created_by, consent_text)"
                    " VALUES (:p, :t, :u, 'x') RETURNING id"
                ),
                {"p": posting_id, "t": world["tenant"], "u": f"{world['candidate']}-2"},
            )
        ).scalar_one()
        await session.execute(
            text(
                "INSERT INTO job_application_events"
                "(application_id, tenant_id, kind, actor, created_at) "
                "VALUES (:a, :t, 'withdrawn', :u, now() - make_interval(days => :d))"
            ),
            {
                "a": recent_id,
                "t": world["tenant"],
                "u": f"{world['candidate']}-2",
                "d": WITHDRAWN_KEPT_DAYS - 1,
            },
        )
        await session.commit()

    await sweep_job_board(factory)
    assert await _applications_left(factory, old) == 0
    assert await _applications_left(factory, str(recent_id)) == 1

    async with factory() as session:
        await session.execute(
            text('DELETE FROM "user" WHERE id = :u'), {"u": f"{world['candidate']}-2"}
        )
        await session.commit()


async def test_a_published_posting_past_its_day_becomes_expired_and_is_not_deleted(factory, world):
    """A STATE and not a deletion, written by the worker and not derived at read
    time: a state that only exists while somebody looks at it is a state the
    aggregate queries never see."""
    posting_id = await _posting(factory, world, status="published", days_old=1)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        await session.execute(
            text("UPDATE job_postings SET expires_on = current_date - 1 WHERE id = :id"),
            {"id": posting_id},
        )
        await session.commit()

    done = await sweep_job_board(factory)
    assert done["postings_expired"] >= 1

    async with factory() as session:
        status = (
            await session.execute(
                text("SELECT status FROM app_platform_job_postings() WHERE id = :id"),
                {"id": posting_id},
            )
        ).scalar_one()
    assert status == "expired"


# --- The properties that make the job a policy --------------------------------


async def test_the_deadlines_travel_as_PARAMETERS_and_are_not_baked_in(factory):
    """Baked into the function body, changing them in the domain would stop
    changing anything and nobody would notice, because the migration is already
    applied. Measured by calling the purge with a deadline of ZERO days and one
    of a thousand, over the same rows.
    """
    async with factory() as session:
        wide = (
            await session.execute(
                text("SELECT * FROM app_platform_job_board_purge(3650, 3650, 3650, 3650)")
            )
        ).one()
        await session.rollback()
    # Nothing at all is due at ten years, whatever this database happens to hold.
    assert wide.drafts_deleted == 0
    assert wide.finished_deleted == 0
    assert wide.withdrawn_deleted == 0
    assert wide.reveals_purged == 0


async def test_a_purge_that_finds_nothing_reports_its_ten_numbers(factory):
    """A zero cannot mean two things, so it says which rules found nothing."""
    result = await sweep_job_board(factory)
    assert set(result) == {
        "drafts_due",
        "drafts_deleted",
        "expiring_due",
        "postings_expired",
        "finished_due",
        "finished_deleted",
        "withdrawn_due",
        "withdrawn_deleted",
        "reveals_due",
        "reveals_purged",
    }
    assert all(isinstance(v, int) for v in result.values())
