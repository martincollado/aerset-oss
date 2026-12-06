# SPDX-License-Identifier: AGPL-3.0-or-later
"""The job-alert sweep, against a real database (issue #231, F3).

It crosses the active `job_alerts` against the published board and drops one
notice per (person, posting) on the right bell — and a mail, if the person asked
for one. What is worth pinning, and why against a real Postgres rather than a
double:

  - the MATCH is a set of predicates over region, type, night and notice days,
    and the mistake in each is always the same — the wrong side of an inclusion —
    so every filter is looked at from both directions;
  - it is IDEMPOTENT: a second run writes nothing new and mails nothing, because
    the unique index of 0099 turns the second `app_platform_notify_user` into a 0
    (the reason the sweep can scan the whole board every day);
  - the bell fills whether or not the person wanted mail; the MAIL is gated on
    `email_channel` AND on the notice being freshly written;
  - and both reads go through the platform functions, which are `FORCE` and read
    zero as the owner without their switch — so a double would test the one thing
    that cannot fail. It skips, never silently passes, when Postgres is absent.

And since F2 there is a switch ABOVE all of that: `JOB_BOARD_UI`. Where the
board's screens do not exist, this sweep does nothing at all — half of it (the
screens dark, the alerts alive) would drop links to a 404 into a pilot's bell
and send an offer out of the product that cannot be withdrawn. Every test here
turns it ON, because what they measure is the matching; the OFF case is its own
test at the end, and it is the one that would otherwise pass for the wrong
reason on a machine whose environment happens not to set the key.
"""

from __future__ import annotations

import os
import uuid
from datetime import date, timedelta

import pytest
from aerset_worker.jobs.job_alert_sweep import check_job_alerts
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aerset_domain.job_board import REGIONS
from aerset_domain.job_match import (
    MATCH_PREDICATE_SQL,
    AlertCriteria,
    OfferFacts,
    matching_offers,
)

URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)

CANTABRIA = "Cantabria"
GALICIA = "Galicia"


@pytest.fixture(autouse=True)
def board_is_lit(monkeypatch):
    """The board EXISTS for these tests, and it is said out loud.

    `get_settings` is `lru_cache`d, so the environment is set and the cache is
    cleared on both sides — the pattern `test_job_board_rls.py` already uses. It
    is `autouse` rather than per-test because the alternative is a suite that
    goes green by matching nothing the day somebody's environment drops the key.
    """
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("JOB_BOARD_UI", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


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
    """A studio and two candidate people. Cleaned up by cascade (their alerts and
    bells go with them).

    **Except the bells that land on somebody else, which is what this file MAKES.**
    It calls the real `check_job_alerts`, and the real sweep notifies every account
    on the platform whose alert matches — not only Ana and Luis. On a local database
    that means the standing fixture `u-bolsa-b` (Cantabria, active since 2026-08-25),
    whose account this file does not own and does not delete. The posting then goes
    with the studio below, so what is left is a bell whose `href` is a 404 and which
    **nothing in the product retires**: `user_notifications.dedupe_key` is `job:<id>`
    and there is no foreign key to `job_postings`, because a bell is a person's and a
    posting is a studio's.

    Measured on 2026-09-12: **1.549 such bells against 2 honest ones**, and ELEVEN
    more from a single full run of this suite once the older pile had been purged —
    which is how the producer was identified as this file rather than the `worker`
    container. The teardown below now takes them by the ids of the postings this
    test's studio published, collected BEFORE the `DELETE` that cascades them away,
    and **never by `kind`**: `JOB_ALERT` is the product's word, and a
    `DELETE … WHERE kind = 'JOB_ALERT'` would take `u-bolsa-b`'s whole panel with it,
    which is the `test_tests_own_their_rows.py` rule exactly.
    """
    sfx = uuid.uuid4().hex[:10]
    d = {
        "tenant": f"alert-{sfx}",
        "author": f"author-{sfx}",
        "ana": f"ana-{sfx}",
        "luis": f"luis-{sfx}",
    }
    async with factory() as session:
        await session.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": d["tenant"]},
        )
        for who in (d["author"], d["ana"], d["luis"]):
            await session.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:u,:e)'),
                {"u": who, "e": f"{who}@ejemplo.test"},
            )
        # The AUTHOR is a member of the studio that publishes, and Ana and Luis
        # are not. Without this row every «your own studio» assertion below would
        # pass by matching nothing, which is the vacuity of #196 in a fixture.
        await session.execute(
            text(
                'INSERT INTO member(id,"organizationId","userId",role,"createdAt") '
                "VALUES (:m,:t,:u,'owner',now())"
            ),
            {"m": f"member-{sfx}", "t": d["tenant"], "u": d["author"]},
        )
        await session.commit()
    yield d
    async with factory() as session:
        # The posting ids FIRST: the `DELETE` below cascades them away and afterwards
        # there is nothing left to recognise their bells by.
        postings = [
            str(row[0])
            for row in (
                await session.execute(
                    text("SELECT id FROM job_postings WHERE tenant_id = :t"), {"t": d["tenant"]}
                )
            ).all()
        ]
        await session.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        await session.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'),
            {"ids": [d["author"], d["ana"], d["luis"]]},
        )
        if postings:
            # Bells on accounts this file does NOT own, named by the id of the posting
            # that caused them. See the docstring for why they exist at all.
            await session.execute(
                text(
                    "DELETE FROM user_notifications "
                    " WHERE kind = 'JOB_ALERT' AND dedupe_key = ANY(:keys)"
                ),
                {"keys": [f"job:{pid}" for pid in postings]},
            )
        await session.commit()


async def _posting(
    factory,
    world,
    *,
    region: str = CANTABRIA,
    operation_type: str | None = None,
    at_night: bool = False,
    flight_in_days: int = 30,
) -> str:
    async with factory() as session:
        posting_id = (
            await session.execute(
                text("""
                INSERT INTO job_postings
                    (tenant_id, created_by, status, flight_date, region, operated_by,
                     operation_type, at_night, published_at, expires_on)
                VALUES (:t, :u, 'published', :flight_date, :region, 'PRODUCTORA',
                        :op, :night, now(), :expires_on)
                RETURNING id
                """),
                {
                    "t": world["tenant"],
                    "u": world["author"],
                    "flight_date": date.today() + timedelta(days=flight_in_days),
                    "region": region,
                    "op": operation_type,
                    "night": at_night,
                    "expires_on": date.today() + timedelta(days=10),
                },
            )
        ).scalar_one()
        await session.commit()
    return str(posting_id)


async def _alert(
    factory,
    user_id: str,
    *,
    active: bool = True,
    email_channel: bool = True,
    regions: list[str] | None = None,
    operation_types: list[str] | None = None,
    include_night: bool = True,
    min_notice_days: int | None = None,
) -> None:
    async with factory() as session:
        await session.execute(
            text("""
            INSERT INTO job_alerts
                (user_id, active, email_channel, regions, operation_types,
                 include_night, min_notice_days)
            VALUES (:u, :active, :email, :regions, :types, :night, :notice)
            ON CONFLICT (user_id) DO UPDATE SET
                active = EXCLUDED.active, email_channel = EXCLUDED.email_channel,
                regions = EXCLUDED.regions, operation_types = EXCLUDED.operation_types,
                include_night = EXCLUDED.include_night,
                min_notice_days = EXCLUDED.min_notice_days
            """),
            {
                "u": user_id,
                "active": active,
                "email": email_channel,
                "regions": regions or [],
                "types": operation_types or [],
                "night": include_night,
                "notice": min_notice_days,
            },
        )
        await session.commit()


async def _notice_for(factory, user_id: str, posting_id: str) -> dict | None:
    """The person's bell notice about ONE posting, or None.

    Posting-specific on purpose: the sweep is GLOBAL and the database is shared
    with other work, so «this person's bell is empty» is not a safe assertion —
    «this person was (not) told about THIS posting» is. Read as the owner, which
    is a superuser locally and so sees every row.
    """
    async with factory() as session:
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT kind, title, body, href, dedupe_key FROM user_notifications "
                        "WHERE user_id = :u AND dedupe_key = :k"
                    ),
                    {"u": user_id, "k": f"job:{posting_id}"},
                )
            )
            .mappings()
            .all()
        )
    return dict(rows[0]) if rows else None


async def _count_for(factory, user_id: str, posting_id: str) -> int:
    async with factory() as session:
        return (
            await session.execute(
                text(
                    "SELECT count(*) FROM user_notifications WHERE user_id = :u AND dedupe_key = :k"
                ),
                {"u": user_id, "k": f"job:{posting_id}"},
            )
        ).scalar_one()


# ─────────────────────────────────────────────────────────── the happy path ──


async def test_a_match_fills_the_bell_and_mails(factory, world):
    posting_id = await _posting(factory, world, region=CANTABRIA)
    await _alert(factory, world["ana"], regions=[CANTABRIA], email_channel=True)

    result = await check_job_alerts(factory)
    assert result["matched"] >= 1
    assert result["written"] >= 1
    assert result["mailed"] >= 1

    notice = await _notice_for(factory, world["ana"], posting_id)
    assert notice is not None
    assert notice["kind"] == "JOB_ALERT"
    assert notice["href"] == f"/studio/bolsa/{posting_id}"
    # The stored sentence announces an OFFER, never a verdict (#223).
    assert CANTABRIA in notice["title"]
    assert "busca piloto" in notice["body"]


async def test_it_is_idempotent(factory, world):
    posting_id = await _posting(factory, world, region=CANTABRIA)
    await _alert(factory, world["ana"], regions=[CANTABRIA])

    await check_job_alerts(factory)
    await check_job_alerts(factory)
    # The second run writes nothing new: one notice per (person, posting), ever.
    assert await _count_for(factory, world["ana"], posting_id) == 1


async def test_the_bell_fills_when_email_is_off(factory, world):
    posting_id = await _posting(factory, world, region=CANTABRIA)
    await _alert(factory, world["ana"], regions=[CANTABRIA], email_channel=False)

    await check_job_alerts(factory)
    # The bell fills whether or not mail was wanted; the mail is gated on
    # `email_channel`, which the ConsoleMailer cannot observe per person — the
    # bell is the exact assertion.
    assert await _notice_for(factory, world["ana"], posting_id) is not None


# ─────────────────────────────────────────────────────────────── the filters ──


async def test_region_narrows(factory, world):
    posting_id = await _posting(factory, world, region=CANTABRIA)
    # Ana wants Galicia only; Luis wants everything (empty = all).
    await _alert(factory, world["ana"], regions=[GALICIA])
    await _alert(factory, world["luis"], regions=[])

    await check_job_alerts(factory)
    assert await _notice_for(factory, world["ana"], posting_id) is None
    assert await _notice_for(factory, world["luis"], posting_id) is not None


async def test_night_is_excluded_when_not_wanted(factory, world):
    posting_id = await _posting(factory, world, region=CANTABRIA, at_night=True)
    await _alert(factory, world["ana"], regions=[CANTABRIA], include_night=False)
    await _alert(factory, world["luis"], regions=[CANTABRIA], include_night=True)

    await check_job_alerts(factory)
    assert await _notice_for(factory, world["ana"], posting_id) is None
    assert await _notice_for(factory, world["luis"], posting_id) is not None


async def test_operation_type_narrows_and_a_null_type_does_not_match(factory, world):
    bvlos = await _posting(factory, world, region=CANTABRIA, operation_type="BVLOS")
    untyped = await _posting(factory, world, region=CANTABRIA, operation_type=None)
    await _alert(factory, world["ana"], regions=[CANTABRIA], operation_types=["BVLOS"])

    await check_job_alerts(factory)
    assert await _notice_for(factory, world["ana"], bvlos) is not None
    # A posting that did not state its type is not guessed in.
    assert await _notice_for(factory, world["ana"], untyped) is None


async def test_min_notice_days_floor(factory, world):
    # A shoot three days out, and an alert that wants at least ten days' notice.
    posting_id = await _posting(factory, world, region=CANTABRIA, flight_in_days=3)
    await _alert(factory, world["ana"], regions=[CANTABRIA], min_notice_days=10)
    await _alert(factory, world["luis"], regions=[CANTABRIA], min_notice_days=1)

    await check_job_alerts(factory)
    assert await _notice_for(factory, world["ana"], posting_id) is None
    assert await _notice_for(factory, world["luis"], posting_id) is not None


async def test_an_inactive_alert_is_skipped(factory, world):
    posting_id = await _posting(factory, world, region=CANTABRIA)
    await _alert(factory, world["ana"], regions=[CANTABRIA], active=False)

    await check_job_alerts(factory)
    assert await _notice_for(factory, world["ana"], posting_id) is None


async def test_a_draft_posting_does_not_match(factory, world):
    """Only PUBLISHED postings are on the board; a draft is the studio's private
    work in progress."""
    async with factory() as session:
        posting_id = str(
            (
                await session.execute(
                    text("""
                INSERT INTO job_postings
                    (tenant_id, created_by, status, flight_date, region, operated_by)
                VALUES (:t, :u, 'draft', :fd, :r, 'PRODUCTORA')
                RETURNING id
                """),
                    {
                        "t": world["tenant"],
                        "u": world["author"],
                        "fd": date.today() + timedelta(days=30),
                        "r": CANTABRIA,
                    },
                )
            ).scalar_one()
        )
        await session.commit()
    await _alert(factory, world["ana"], regions=[CANTABRIA])

    await check_job_alerts(factory)
    assert await _notice_for(factory, world["ana"], posting_id) is None


async def test_the_offering_studio_is_NOT_told_about_its_own_advert(factory, world):
    """The frontier, and it is not merely noise.

    `/studio/bolsa/{id}` already tells a member of the offering studio «este
    anuncio es tuyo» and offers no way to apply, so a bell notice pointing there
    leads to a screen that refuses the only action it invited — a bug people
    report as one. The exclusion is by MEMBERSHIP of the offering tenant, which
    is the same test that screen makes, so the bell and the screen answer alike.
    """
    posting_id = await _posting(factory, world, region=CANTABRIA)
    # The author's OWN criteria are as wide as they come and their alert is on.
    await _alert(factory, world["author"], regions=[CANTABRIA])
    # And somebody outside the studio, so the run cannot pass by matching nobody.
    await _alert(factory, world["ana"], regions=[CANTABRIA])

    await check_job_alerts(factory)

    assert await _notice_for(factory, world["author"], posting_id) is None
    assert await _notice_for(factory, world["ana"], posting_id) is not None


async def test_the_sql_and_the_pure_reader_agree(factory, world):
    """The two copies of the predicate, crossed over the SAME rows.

    `job_match.MATCH_PREDICATE_SQL` is what the sweep joins on and
    `job_match.match_offer` is what the screens ask; they exist twice because
    doing the nightly cross in Python means loading every alert and every advert
    into a worker, and answering a screen in SQL means a round trip per advert to
    learn a REASON. This is what stops them parting.

    Every advert is crossed with every alert and the two verdicts have to be the
    same, advert by advert — including the ones that refuse, which is where a
    predicate drifts without anybody noticing: a cross that only compared the
    matches would go green the day one side stopped matching anything.
    """
    adverts = {
        "cantabria-day": await _posting(factory, world, region=CANTABRIA),
        "cantabria-night": await _posting(factory, world, region=CANTABRIA, at_night=True),
        "galicia-vlos": await _posting(factory, world, region=GALICIA, operation_type="VLOS"),
        "cantabria-soon": await _posting(factory, world, region=CANTABRIA, flight_in_days=3),
    }
    people = {
        # The author is a MEMBER of the offering studio: the `own` frontier.
        world["author"]: {"regions": [], "operation_types": []},
        world["ana"]: {"regions": [CANTABRIA], "include_night": False},
        world["luis"]: {"operation_types": ["VLOS"], "min_notice_days": 15},
    }
    for user_id, criteria in people.items():
        await _alert(factory, user_id, **criteria)

    ours = set(adverts.values())
    async with factory() as session:
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT a.user_id, p.id AS posting_id "
                        "FROM app_platform_job_alerts() a "
                        f"JOIN app_platform_job_postings() p ON {MATCH_PREDICATE_SQL} "
                        "WHERE a.active AND a.user_id = ANY(:ids)"
                    ),
                    {"ids": list(people)},
                )
            )
            .mappings()
            .all()
        )
        by_sql = {
            (r["user_id"], str(r["posting_id"])) for r in rows if str(r["posting_id"]) in ours
        }

        # And the same rows read as plain facts, for the pure reader.
        facts = (
            (
                await session.execute(
                    text(
                        "SELECT id, status, flight_date, region, operation_type, "
                        "at_night, tenant_id FROM job_postings WHERE id = ANY(:ids)"
                    ),
                    {"ids": [uuid.UUID(v) for v in adverts.values()]},
                )
            )
            .mappings()
            .all()
        )
        saved = (
            (
                await session.execute(
                    text(
                        "SELECT user_id, active, regions, operation_types, include_night, "
                        "min_notice_days FROM job_alerts WHERE user_id = ANY(:ids)"
                    ),
                    {"ids": list(people)},
                )
            )
            .mappings()
            .all()
        )

    offers = [OfferFacts.from_row(f) for f in facts]
    by_python = {
        (row["user_id"], m.posting_id)
        for row in saved
        for m in matching_offers(
            AlertCriteria.from_row(row),
            offers,
            today=date.today(),
            # Only the author belongs to the offering studio, which is the same
            # answer the `NOT EXISTS` over `member` gives on the SQL side.
            own_tenants=(world["tenant"],) if row["user_id"] == world["author"] else (),
        )
    }

    assert by_sql == by_python
    # Anti-vacuity: a cross of two empty sets is not a cross.
    assert by_python, "the bench matched nothing at all — it is measuring nothing"
    assert not any(user == world["author"] for user, _ in by_python)


def test_the_fixtures_use_real_regions():
    """A guard so the seed data cannot drift from the vocabulary the CHECK holds."""
    assert CANTABRIA in REGIONS
    assert GALICIA in REGIONS


async def test_with_the_board_DARK_nothing_is_looked_at(factory, world, monkeypatch):
    """The other half of `JOB_BOARD_UI`, and it is one decision with the screens.

    With the board dark this must not notify anybody: the alert's `href` is
    `/studio/bolsa/{id}`, which answers 404 in that environment, so a bell would
    fill with links that lead nowhere — and a mail would leave the product
    announcing an offer nobody can open, which cannot be withdrawn. The third
    reason is the one that decides: telling pilots a studio is looking for one IS
    showing the advert, i.e. the act the legal question of the dossier's §7.1 is
    about.

    **The data is the SAME data on both sides of the switch**, so what is being
    measured is the gate and not an empty database — the difference between a
    guard and a coincidence.
    """
    from aerset_worker.settings import get_settings

    posting = await _posting(factory, world, region=CANTABRIA)
    await _alert(factory, world["ana"], regions=[CANTABRIA])

    monkeypatch.setenv("JOB_BOARD_UI", "false")
    get_settings.cache_clear()
    dark = await check_job_alerts(factory)
    # `off` and not a bare zero: «nothing matched» and «nothing was looked at»
    # are different runs, and a zero cannot mean two things.
    assert dark == {"matched": 0, "written": 0, "mailed": 0, "off": 1}
    assert await _count_for(factory, world["ana"], posting) == 0

    monkeypatch.setenv("JOB_BOARD_UI", "true")
    get_settings.cache_clear()
    lit = await check_job_alerts(factory)
    assert lit["written"] >= 1
    assert await _count_for(factory, world["ana"], posting) == 1
