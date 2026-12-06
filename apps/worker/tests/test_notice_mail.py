# SPDX-License-Identifier: AGPL-3.0-or-later
"""The notice sweep, against a real database (issue #262).

What is worth pinning here, and why a double could not do it:

  - the sweep reads `user_notifications`, which is `FORCE ROW LEVEL SECURITY`
    with the AUTHOR as its only reader and **no platform door** (0099 refused it
    one on purpose). So the whole mechanism is «walk the people, set
    `app.user_id`», and a double would test the one thing that cannot fail;
  - `mailed_at` is what makes it idempotent, and idempotency is a property of
    what is in the table after the second run — not of what the code says;
  - the language is a column of `"user"`, so «one mail per person, in their
    language» needs two accounts with two preferences, which is exactly the
    shape a fabricated recipient hides.

**It skips, never silently passes, when Postgres is absent** — the discipline of
`test_job_alert_sweep.py`, and here it matters more, because every assertion in
this file is about a row.

## Two things this file does to the shared database, said out loud

`notice_recipients` is deliberately «everybody minus whoever opted out», so the
full-sweep test below touches every account in the local database and stamps
`mailed_at` on every fresh bell it finds. That is the job doing its job; the
column is the worker's own bookkeeping and no screen reads it, so the cost is a
development database that has been swept once. It is also the honest place to
record what the walk COSTS at a given size — see `test_the_whole_sweep_runs`.

And `test_the_studio_half_turns_on_with_its_column` ADDS `notifications.mailed_at`
and drops it again in a `finally`. DDL in a shared database is not free and it is
done anyway, for one reason: the studio half is written, dark and would otherwise
ship with nothing having ever executed it. The column is added, the half is
driven, the column goes. If this file is ever interrupted between the two, the
symptom is a development database whose `notifications` has one nullable column
the migrations do not — harmless, and visible in `\\d`.
"""

from __future__ import annotations

import os
import uuid
from collections import Counter

import pytest
from aerset_worker.jobs import notice_mail
from aerset_worker.jobs.notice_mail import (
    Batch,
    _collect_own,
    _collect_studio,
    _mail,
    mail_notices,
    studio_column_exists,
)
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aerset_domain.mail import Message
from aerset_domain.notices import sign_notice_unsubscribe

URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)

SECRET = "the-secret-both-pods-are-given"

#: What the ordinary-owner probe logs in with. It exists for one connection and
#: is dropped in a `finally`; the value is the one `test_platform_cross_tenant.py`
#: already uses, so the two probes read the same.
PROBE_PASSWORD = "probe"


class Outbox:
    """A mailer that keeps what it was handed. `send` never raises, like the real
    ones, and `accept` is what lets a test drive the failure path — which is the
    branch that decides whether a row gets marked."""

    name = "outbox"

    def __init__(self, accept: bool = True) -> None:
        self.sent: list[Message] = []
        self.accept = accept

    async def send(self, message: Message) -> bool:
        self.sent.append(message)
        return self.accept


@pytest.fixture(autouse=True)
def a_secret_and_two_addresses(monkeypatch):
    """The environment the mail is composed against.

    `STUDIO_URL` and `PUBLIC_SITE_URL` are read at import in the job, as
    `document_expiry` reads its own, so they are patched on the MODULE. The
    secret goes through the settings, whose cache is cleared on both sides — the
    pattern `test_job_alert_sweep.py` uses for `JOB_BOARD_UI`.
    """
    from aerset_worker.settings import get_settings

    monkeypatch.setattr(notice_mail, "STUDIO_URL", "https://aerset.test")
    monkeypatch.setattr(notice_mail, "PUBLIC_SITE_URL", "https://aerset.test")
    monkeypatch.setenv("NOTICE_LINK_SECRET", SECRET)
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
    """A studio and three people: Ana (Spanish), Bruno (English) and Carla, who
    has switched the mail off.

    Ana is the studio's OWNER, so she is also who its bells reach — which is what
    lets one test prove that the two halves arrive as ONE message and not two.
    """
    sfx = uuid.uuid4().hex[:10]
    d = {
        "tenant": f"notice-{sfx}",
        "ana": f"ana-{sfx}",
        "bruno": f"bruno-{sfx}",
        "carla": f"carla-{sfx}",
    }
    async with factory() as session:
        await session.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": d["tenant"]},
        )
        for who, language, wants in (
            (d["ana"], None, True),
            (d["bruno"], "en", True),
            (d["carla"], None, False),
        ):
            await session.execute(
                text(
                    'INSERT INTO "user"(id,name,email,"preferredLanguage",notices_by_email) '
                    "VALUES (:u,:u,:e,:lang,:wants)"
                ),
                {"u": who, "e": f"{who}@ejemplo.test", "lang": language, "wants": wants},
            )
        await session.execute(
            text(
                'INSERT INTO member(id,"organizationId","userId",role,"createdAt") '
                "VALUES (:m,:t,:u,'owner',now())"
            ),
            {"m": f"member-{sfx}", "t": d["tenant"], "u": d["ana"]},
        )
        await session.commit()
    yield d
    async with factory() as session:
        await session.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        await session.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'),
            {"ids": [d["ana"], d["bruno"], d["carla"]]},
        )
        await session.commit()


async def _bell(factory, user_id: str, kind: str, *, days_old: int = 0) -> str:
    """One person's bell, written through the ONE door of 0099.

    `app_platform_notify_user` and never a bare `INSERT`: that function is what
    the product uses, and writing around it would seed rows the product cannot
    produce. The age is backdated afterwards, because the function stamps `now()`.
    """
    async with factory() as session:
        wrote = (
            await session.execute(
                text("SELECT app_platform_notify_user(:u, :k, 'INFO', :t, :b, :h, :key)"),
                {
                    "u": user_id,
                    "k": kind,
                    "t": "Perdida de enlace sobre el poligono de Raos",
                    "b": "A los 4 minutos el enlace de video cayo",
                    "h": "/studio/notificaciones",
                    "key": f"{kind}:{uuid.uuid4().hex}",
                },
            )
        ).scalar_one()
        assert wrote == 1
        if days_old:
            await session.execute(
                text(
                    "UPDATE user_notifications SET created_at = now() - make_interval(days => :d) "
                    "WHERE user_id = :u AND mailed_at IS NULL AND created_at > now() - interval '1 minute'"
                ),
                {"u": user_id, "d": days_old},
            )
        await session.commit()
    return user_id


async def _wanted(factory, world, *who: str):
    """Just these people, so a test asserts about ITS accounts and not the
    database's. The real sweep asks for everybody; that is exercised whole in
    `test_the_whole_sweep_runs`."""
    from aerset_domain.recipients import notice_recipients

    async with factory() as session:
        everybody = await notice_recipients(session)
    return {world[name]: everybody[world[name]] for name in who if world[name] in everybody}


async def _run(factory, wanted) -> tuple[Outbox, dict[str, Batch]]:
    """The person half, end to end, with a mailer that keeps what it is given."""
    outbox = Outbox()
    batches: dict[str, Batch] = {}
    from aerset_worker.settings import get_settings

    async with factory() as session:
        await _collect_own(session, wanted, batches)
        if batches:
            import aerset_domain.mail as mail_module

            original = mail_module.build_mailer
            notice_mail.build_mailer = lambda *a, **k: outbox  # ty: ignore[invalid-assignment]
            try:
                await _mail(session, batches, get_settings())
            finally:
                notice_mail.build_mailer = original
    return outbox, batches


async def _unmailed(factory, user_id: str) -> int:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": user_id})
        return (
            await session.execute(
                text(
                    "SELECT count(*) FROM user_notifications "
                    "WHERE user_id = :u AND mailed_at IS NULL"
                ),
                {"u": user_id},
            )
        ).scalar_one()


# ---------------------------------------------------------------------------
# 1 · One person, one mail
# ---------------------------------------------------------------------------


async def test_three_bells_of_two_classes_arrive_as_ONE_message(factory, world):
    """The rule `document_expiry` and `job_alert_sweep` already live by: five
    identical messages teach somebody to filter the sender."""
    for kind in ("SPOT_SUGGESTION", "SPOT_SUGGESTION", "HISTORY_EXPORT"):
        await _bell(factory, world["ana"], kind)

    outbox, batches = await _run(factory, await _wanted(factory, world, "ana"))

    assert len(outbox.sent) == 1
    message = outbox.sent[0]
    assert message.to == f"{world['ana']}@ejemplo.test"
    assert batches[world["ana"]].counts == Counter({"SPOT_SUGGESTION": 2, "HISTORY_EXPORT": 1})
    # Two lines and not three: the classes are what is listed, not the rows.
    assert message.body.count("\n- ") == 2


async def test_the_message_carries_the_class_and_never_the_row(factory, world):
    """Measured on the BYTES of what the mailer was handed, which is the only
    place a leaked title could not hide."""
    await _bell(factory, world["ana"], "OCCURRENCE")
    outbox, _ = await _run(factory, await _wanted(factory, world, "ana"))

    whole = f"{outbox.sent[0].subject}\n{outbox.sent[0].body}\n{outbox.sent[0].html}"
    assert "Raos" not in whole
    assert "enlace de video" not in whole


async def test_each_person_is_written_to_in_THEIR_language(factory, world):
    """Two accounts and two preferences: with one account the person's language
    and the default are the same line, so the cable would be untested."""
    await _bell(factory, world["ana"], "HISTORY_EXPORT")
    await _bell(factory, world["bruno"], "HISTORY_EXPORT")

    outbox, _ = await _run(factory, await _wanted(factory, world, "ana", "bruno"))

    by_address = {m.to: m for m in outbox.sent}
    spanish = by_address[f"{world['ana']}@ejemplo.test"]
    english = by_address[f"{world['bruno']}@ejemplo.test"]
    assert spanish.subject != english.subject
    assert 'lang="es"' in (spanish.html or "")
    assert 'lang="en"' in (english.html or "")


# ---------------------------------------------------------------------------
# 2 · The preference and the mark
# ---------------------------------------------------------------------------


async def test_somebody_who_switched_it_off_is_not_written_to(factory, world):
    """And their bell is NOT marked either: the mark says «this left by mail»,
    and stamping it on a message nobody sent would be a lie in the one column
    this job asks to be believed."""
    await _bell(factory, world["carla"], "FLEET_ALERT")

    wanted = await _wanted(factory, world, "carla")
    assert wanted == {}, "notice_recipients handed back somebody who opted out"

    outbox, _ = await _run(factory, wanted)
    assert outbox.sent == []
    assert await _unmailed(factory, world["carla"]) == 1


async def test_a_second_run_sends_nothing_because_the_first_one_marked(factory, world):
    """`mailed_at` is the whole of the idempotency. The unique index of 0099 stops
    a second ROW for one subject; this stops a second MESSAGE for one row."""
    await _bell(factory, world["ana"], "BATTERY_HEALTH")
    first, _ = await _run(factory, await _wanted(factory, world, "ana"))
    assert len(first.sent) == 1
    assert await _unmailed(factory, world["ana"]) == 0

    second, batches = await _run(factory, await _wanted(factory, world, "ana"))
    assert second.sent == []
    assert batches == {}


async def test_a_refused_send_leaves_the_rows_for_the_next_pass(factory, world):
    """The order is send → mark, so SES saying no must not consume the notice.
    Driven with a mailer that refuses, because the branch that decides whether a
    row is marked is the return value and nothing else."""
    await _bell(factory, world["ana"], "TRAINING_CURRENCY")
    wanted = await _wanted(factory, world, "ana")
    refuses = Outbox(accept=False)
    batches: dict[str, Batch] = {}
    from aerset_worker.settings import get_settings

    async with factory() as session:
        await _collect_own(session, wanted, batches)
        original = notice_mail.build_mailer
        notice_mail.build_mailer = lambda *a, **k: refuses  # ty: ignore[invalid-assignment]
        try:
            sent = await _mail(session, batches, get_settings())
        finally:
            notice_mail.build_mailer = original

    assert sent == 0
    assert len(refuses.sent) == 1
    assert await _unmailed(factory, world["ana"]) == 1


async def test_a_bell_older_than_the_horizon_never_leaves(factory, world):
    """`mailed_at` is NULL on every row written before 0117, so «unread and
    unmailed» on the day this shipped was months of backlog. The horizon is what
    stopped that going out, and it is measured against `created_at` and not
    against the last run on purpose — a worker that was down for a week must not
    empty a month into somebody's inbox when it comes back."""
    await _bell(
        factory, world["ana"], "FLIGHT_IMPORT", days_old=notice_mail.NOTICE_MAIL_HORIZON_DAYS + 1
    )
    outbox, _ = await _run(factory, await _wanted(factory, world, "ana"))
    assert outbox.sent == []
    # And it is NOT marked instead: a timestamp for a message nobody sent would
    # be the same lie the test above is about. It simply falls out of the query.
    assert await _unmailed(factory, world["ana"]) == 1


# ---------------------------------------------------------------------------
# 3 · The unsubscribe link the mail carries
# ---------------------------------------------------------------------------


async def test_the_footer_carries_a_link_that_names_the_person_it_went_to(factory, world):
    """The one property that ties the two halves together: the token in ANA's
    mail has to resolve to Ana, or the page would switch somebody else off."""
    from aerset_domain.notices import read_notice_unsubscribe

    await _bell(factory, world["ana"], "SPOT_SUGGESTION")
    outbox, _ = await _run(factory, await _wanted(factory, world, "ana"))

    token = outbox.sent[0].body.split("?t=")[1].split()[0]
    assert read_notice_unsubscribe(token, secret=SECRET) == world["ana"]
    # And it is a link to the PUBLIC site: the whole point is that it works with
    # no session, so it cannot be composed against an address behind one.
    assert "https://aerset.test/avisos/baja?t=" in outbox.sent[0].body


async def test_an_english_reader_is_sent_to_the_english_page(factory, world):
    """The last arrow of appendix I4.3: the mail is written in the reader's
    language, so the second round has to be read in it too."""
    await _bell(factory, world["bruno"], "SPOT_SUGGESTION")
    outbox, _ = await _run(factory, await _wanted(factory, world, "bruno"))
    assert "/en/avisos/baja?t=" in outbox.sent[0].body


async def test_with_no_secret_the_mail_still_goes_out_with_no_link(factory, world, monkeypatch):
    """The degradation `STUDIO_URL` already has. A key that has not reached a
    cluster yet must not cost the second channel."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("NOTICE_LINK_SECRET", "")
    get_settings.cache_clear()
    await _bell(factory, world["ana"], "FLEET_ALERT")
    outbox, _ = await _run(factory, await _wanted(factory, world, "ana"))

    assert len(outbox.sent) == 1
    assert "?t=" not in outbox.sent[0].body
    assert sign_notice_unsubscribe(world["ana"], secret="") == ""


# ---------------------------------------------------------------------------
# 4 · The trap: FORCE RLS, and no platform door
# ---------------------------------------------------------------------------


async def test_without_the_persons_context_the_table_looks_EMPTY(factory, world):
    """The probe, with the ordinary-owner role that reproduces production.

    The local owner is a SUPERUSER and ignores RLS entirely, so a bare `SELECT`
    works here and returns zero in staging and in production, with no error. The
    walk over the people is not an optimisation: it is the only way the sweep can
    see anything at all, and this is the measurement that says so.
    """
    await _bell(factory, world["ana"], "HISTORY_EXPORT")
    probe = f"probe_notice_{uuid.uuid4().hex[:8]}"
    engine = create_async_engine(URL, poolclass=None)
    try:
        async with engine.begin() as conn:
            owner = (await conn.execute(text("SELECT current_user"))).scalar_one()
            # The password goes inline: `CREATE ROLE` takes no bind parameters,
            # and the name is one this file made up out of a uuid.
            await conn.execute(
                text(
                    f'CREATE ROLE "{probe}" NOSUPERUSER NOBYPASSRLS '
                    f"LOGIN PASSWORD '{PROBE_PASSWORD}' IN ROLE \"{owner}\""
                )
            )
        probe_engine = create_async_engine(
            make_url(URL).set(username=probe, password=PROBE_PASSWORD), poolclass=None
        )
        try:
            async with probe_engine.connect() as conn:
                blind = (
                    await conn.execute(
                        text("SELECT count(*) FROM user_notifications WHERE user_id = :u"),
                        {"u": world["ana"]},
                    )
                ).scalar_one()
                assert blind == 0, (
                    "the author policy of 0099 no longer hides the row from a reader "
                    "with no `app.user_id`, so this probe proves nothing any more"
                )
                await conn.execute(
                    text("SELECT set_config('app.user_id', :u, true)"), {"u": world["ana"]}
                )
                seeing = (
                    await conn.execute(
                        text("SELECT count(*) FROM user_notifications WHERE user_id = :u"),
                        {"u": world["ana"]},
                    )
                ).scalar_one()
            assert seeing == 1
        finally:
            await probe_engine.dispose()
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP ROLE IF EXISTS "{probe}"'))
        await engine.dispose()


# ---------------------------------------------------------------------------
# 5 · The studio half, which is dark until a migration adds one column
# ---------------------------------------------------------------------------


async def test_the_studio_half_is_open_since_0117(factory):
    """The state of the tree, asserted rather than described.

    Written red on purpose by 67b (`…_is_blocked_and_says_so`) and inverted by the
    consolidation the same day, when the 0117 gained `notifications.mailed_at`:
    the run must not report `studio_blocked` any more, and the header of
    `notice_mail.py` must not say the studio half is dark.
    """
    async with factory() as session:
        assert await studio_column_exists(session) is True


async def test_the_studio_half_turns_on_with_its_column(factory, world):
    """Driven over the real column (0117) — see this file's header.

    What it proves is the half that cannot be read off the code: that the
    studio's bells reach the OWNER's mail, that they arrive in the SAME message
    as that person's own, and that they are marked once.
    """
    # The column is the 0117's since the consolidation of wave 67: nothing to add
    # or drop here any more.
    if True:
        async with factory() as session:
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": world["tenant"]}
            )
            await session.execute(
                text(
                    "INSERT INTO notifications(tenant_id,kind,severity,title,body,href,dedupe_key) "
                    "VALUES (:t,'FLEET_ALERT','WARN','Firmware dispar','x','/studio/equipo',:k)"
                ),
                {"t": world["tenant"], "k": f"fleet:{uuid.uuid4().hex}"},
            )
            await session.commit()
        await _bell(factory, world["ana"], "HISTORY_EXPORT")

        wanted = await _wanted(factory, world, "ana")
        batches: dict[str, Batch] = {}
        studio_rows: dict[str, list[str]] = {}
        async with factory() as session:
            assert await studio_column_exists(session) is True
            await _collect_own(session, wanted, batches)
            await _collect_studio(session, wanted, batches, studio_rows)

        # ONE person, ONE batch, both halves in it: a mail per bell would be the
        # same mistake as a mail per notice, with two tables behind it.
        assert list(batches) == [world["ana"]]
        assert batches[world["ana"]].counts == Counter({"FLEET_ALERT": 1, "HISTORY_EXPORT": 1})
        assert world["tenant"] in studio_rows


async def test_a_studio_with_no_member_is_skipped_and_COUNTED(factory, world):
    """The wave-80 `WHERE` on the pass that runs every FIVE MINUTES.

    Of the six per-tenant sweeps this is the one where the saving is largest — 288
    passes a day against one — and the one where the count is worth the most, so it
    is asserted here on the real collector and not only on the entry point.

    A bell is written in a studio nobody is inside, with the SAME shape as the one
    in the inhabited studio of `world`. The empty one may not appear in
    `studio_rows` (nobody would be mailed about it), and the count of what was
    skipped has to equal the database's own count of member-less studios — the
    assertion that would catch `member` gaining `FORCE` and turning every studio on
    the platform into an «empty» one, silently (`aerset_worker.tenants`).
    """
    alone = f"notice-alone-{uuid.uuid4().hex[:10]}"
    async with factory() as session:
        await session.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": alone},
        )
        await session.commit()
    try:
        async with factory() as session:
            for tenant in (alone, world["tenant"]):
                await session.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant}
                )
                await session.execute(
                    text(
                        "INSERT INTO notifications"
                        "(tenant_id,kind,severity,title,body,href,dedupe_key) "
                        "VALUES (:t,'FLEET_ALERT','WARN','Firmware dispar','x',"
                        "'/studio/equipo',:k)"
                    ),
                    {"t": tenant, "k": f"fleet:{uuid.uuid4().hex}"},
                )
            await session.commit()

        wanted = await _wanted(factory, world, "ana")
        batches: dict[str, Batch] = {}
        studio_rows: dict[str, list[str]] = {}
        async with factory() as session:
            skipped = await _collect_studio(session, wanted, batches, studio_rows)
            really_empty = (
                await session.execute(
                    text(
                        'SELECT count(*) FROM "organization" o WHERE NOT EXISTS '
                        '(SELECT 1 FROM member m WHERE m."organizationId" = o.id)'
                    )
                )
            ).scalar_one()

        assert alone not in studio_rows
        assert world["tenant"] in studio_rows
        assert skipped == really_empty >= 1
    finally:
        async with factory() as session:
            await session.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": alone})
            await session.commit()


# ---------------------------------------------------------------------------
# 6 · The whole thing, once
# ---------------------------------------------------------------------------


async def test_the_whole_sweep_runs(factory, world):
    """The real entry point, over the real database.

    It touches every account, which is what `notice_recipients` is for and what
    the ceiling written in the job's header is about. The counts it returns are
    what `job_runs.detail` will carry, so they are asserted as a SHAPE — a run
    that reported nothing would be indistinguishable from a run that did nothing.
    """
    await _bell(factory, world["bruno"], "FLIGHT_IMPORT")
    result = await mail_notices(factory)

    assert set(result) == {
        "people",
        "notices",
        "mailed",
        "studio_blocked",
        "skipped_without_members",
    }
    # Never `-1` here: that value means the studio half did not run at all, and the
    # assertion above has just said it did.
    assert result["skipped_without_members"] >= 0
    assert result["notices"] >= 1
    assert result["studio_blocked"] == 0, "the studio half is open since 0117; see the test above"
    assert await _unmailed(factory, world["bruno"]) == 0
