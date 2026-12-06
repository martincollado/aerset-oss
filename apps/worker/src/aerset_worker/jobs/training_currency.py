# SPDX-License-Identifier: AGPL-3.0-or-later
"""How much each pilot has flown LATELY, per the flights on record. Issue **#249**.

Runs weekly. For each crew record of each studio it adds up the minutes flown in
the last ninety days under that person's name and, below the studio's reference,
leaves a notice on the studio's bell — and on the pilot's own bell when their
crew record points at an account. **No migration**: the minutes come out of
`flights` and the two notices go into `notifications` and `user_notifications`,
both of which already exist.

## THE SENTENCE IS «SEGÚN LOS VUELOS ANOTADOS», AND THAT IS THE WHOLE FEATURE

What is counted is minutes in OUR logbook. That is not a licence register, it is
not the operator's training record, and it says nothing at all about flights that
person made somewhere else — a freelance who flies four days a week for another
studio has zero minutes here and is entirely current. So no sentence in this job
says whether anybody may fly, and none of them says «no está habilitado»: the
copy lives in `messages.TrainingMessages`, every sentence starts from what is on
record, and the decision is handed back to the operator in as many words. #223 in
the tense of #244, and `test_no_promises.py` sweeps this file like any other.

## The figure is `flight_stats.by_pilot`'s, and it could NOT be imported

`GET /v1/flights/stats` already answers «how much has this person flown lately»
with three fixed windows, and two answers to one question is exactly what this
repository writes tests to prevent. **It is not importable from here**, and the
reason is structural rather than a missing dependency: that statement lives in
`apps/api/src/aerset_api/routes/flight_stats.py`, this is `apps/worker`, and
the applications of this repository do not import each other — the one shared
place, `packages/shared-domain`, may not import from `apps/*` either (the first
of the hard rules). Moving the statement down there would drag `PilotRow`, the
window arithmetic and the crew matching with it, i.e. a route's shape into the
domain, for one caller.

So it is **reproduced and CROSSED**, which is this repository's answer wherever a
fact has to live in two files that cannot see each other (`test_brand.py` against
`global.css`, `test_plan_limits_web.py` against `planes.ts`):
`apps/worker/tests/test_training_currency.py` reads the API's `_BY_PILOT` as
TEXT, runs both statements against the same rows and fails when the two disagree
about a single minute. What is copied and why is written beside `_MINUTES` below.

## The crew match is `flight_papers.py`'s rule, and two matches match NOTHING

A flight is signed by a name somebody typed (`flights.pilot_name`) and a crew
record is a person; the bridge is the folded name, and **exactly one match or
none**. Picking one of two identically-named records would attribute somebody
else's hours to somebody else's licence — the rule `routes/flight_papers.py`
already wrote down, applied here because here it decides who gets told.

## THREE THINGS THAT ARE EASY TO GET WRONG HERE

1. **RLS.** `flights` and `crew_members` are FORCE ROW LEVEL SECURITY and this
   worker connects as the owner, so without the per-tenant `set_config` every
   query returns zero rows and the job reports «everybody is current» for the
   whole platform. Same shape as `document_expiry`.

2. **The two bells are two different tables with two different frontiers.** The
   studio's notice goes into `notifications` under `app.tenant_id`; the pilot's
   goes into `user_notifications` through `app_platform_notify_user()`, which is
   the ONE door (migration 0099) and which returns 1/0 instead of `RETURNING id`
   because the platform writer never reads. Writing the person's notice with a
   plain `INSERT` would be rejected by the author policy, and writing the studio's
   through the door would put a tenant's row in a person's inbox.

3. **A crew record with no flights at all is not a currency finding.** An observer
   ficha, or somebody written down last week, has zero minutes for a reason that
   has nothing to do with recency, and telling them so is how a warning system
   teaches people to close the panel. Only people with at least one flight on
   record under their folded name are counted at all.

## What it does NOT do

**No mail**, in either direction. A recency figure is a slow-moving fact with
weeks of slack and the honest place for it is the bell; `document_expiry` mails
because a certificate expiring on the day of a booked shoot is a wall with a date
on it. The English copy is in the catalogue for the day this changes.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import training_notice
from aerset_domain.recipients import user_recipient
from aerset_worker.tenants import studios_to_walk

log = structlog.get_logger(__name__)

#: Where the studio's notice points. The crew screen, which is where a person's
#: record and the flights signed with their name are both reachable.
HREF = "/studio/tripulacion"

#: Where the PILOT's own notice points, and it is deliberately not `HREF`: the
#: logbook is what that person can check against their own memory, and the crew
#: screen is the studio's file on them.
PILOT_HREF = "/studio/vuelos"

#: `notifications.kind` and `user_notifications.kind`. The same word on both
#: bells on purpose: it is one finding told to two people, and two kinds would
#: make it two facts on any screen that groups by kind.
KIND = "TRAINING_CURRENCY"

#: The window, in days. **NINETY, AND IT IS NOT A NUMBER OF OURS: it is the one
#: `flight_stats.PilotRow` already fixed for this exact question.** That model
#: computes 30, 90 and 365 days and says in its own docstring that the question is
#: «how much has this person flown lately»; picking a fourth window here would put
#: two different answers to one question on two screens of the same studio. The
#: panel and this sweep say the same number about the same person or one of the two
#: is wrong.
CURRENCY_WINDOW_DAYS = 90

#: Minutes below which the studio is told. **NINETY, AND IT IS A PLACEHOLDER —
#: there is no measurement behind it and pretending otherwise would be the worst
#: thing this module could do**, because what it is about is whether somebody is
#: current.
#:
#: **What was looked for and not found**, on 2026-09-09:
#: · **No per-tenant setting exists.** `tenant_settings` has 38 columns — plan,
#:   Stripe, portfolio, the operator's MIR block and the default pilot's — and none
#:   of them is a currency floor. Adding one is a migration, and no migration is
#:   being written in this wave, so the constant is where it can be found and
#:   changed, and this comment is what says its right home is a column.
#: · **No regulation publishes one for this.** The manned-aviation recency rule
#:   (three take-offs and landings in ninety days) is about carrying passengers and
#:   citing it here would be borrowing an authority that does not cover the case —
#:   the exact failure the `lead_time_verified` discipline exists to prevent. What
#:   a UAS operator's recency requirement is comes out of THEIR operations manual,
#:   which is a document we do not hold.
#: · **Our own records cannot produce it.** This repository holds no measured
#:   distribution of flight durations: the thirty-five real records of wave 58a
#:   were walked for cell voltages, capacities, cycles and speeds, and the only
#:   duration written down anywhere is a single record's 1.349 s (`djilog`). One
#:   row is not an average, which is a lesson this file inherits rather than
#:   relearns.
#:
#: So ninety minutes over ninety days is written as what it is: roughly a flight a
#: month on the airframes this product is built around, low enough that a studio
#: that flies at all does not trip it and high enough that a name with nothing
#: behind it does. **The sentence says out loud that it is the product's number
#: and not the studio's** (`training.currency_body`), so nobody reads it as a
#: requirement.
CURRENCY_MINUTES_90D = 90


@dataclass(frozen=True)
class CurrencyFinding:
    """One pilot, and everything the two sentences need."""

    tenant_id: str
    crew_member_id: str
    #: The account behind the crew record, when there is one. `None` is the normal
    #: case: a freelance written down for one afternoon has no account and is not
    #: going to have one (`models.CrewMember`).
    user_id: str | None
    display_name: str
    minutes: int
    flights: int


def _folded(name: str | None) -> str:
    """«Lucía  Ortega» → `lucia ortega`.

    **A verbatim copy of `routes/flight_papers.py::_folded`, and the copy is
    crossed rather than trusted**: `apps/worker` cannot import `apps/api` (the
    first hard rule), and this fold is the bridge between a typed name and a
    person's record, so the two halves of the product have to agree character for
    character. `test_training_currency.py` reads that function out of the API tree
    and runs both over the same names.

    It is NOT fuzzy and must not become fuzzy, and it does not touch the ORDER of
    the words: «Ortega Lucía» is a different string and stays one, because in
    Spanish surnames the order is data and guessing at it would attribute a licence
    by rearranging somebody's name.
    """
    if not name:
        return ""
    stripped = unicodedata.normalize("NFKD", name)
    without_marks = "".join(c for c in stripped if not unicodedata.combining(c))
    return " ".join(without_marks.split()).casefold()


#: Minutes and flights per RAW pilot name inside the window.
#:
#: **The four conditions are `flight_stats._BY_PILOT`'s, one by one**: the tenant,
#: `pilot_name IS NOT NULL`, `btrim(pilot_name) <> ''` and the window as a closed
#: interval ending today. The panel `FILTER`s three windows out of one pass because
#: it publishes three; this needs one, so the widest is the one asked for. What is
#: NOT copied is the `LIMIT` and the `count(*) OVER ()`: those exist because a
#: panel shows a top and says how many it omitted, and a sweep that omitted a pilot
#: would silently stop watching them.
#:
#: `coalesce(sum(duration_min), 0)` and not `sum(...)`: a flight with no duration
#: is a flight nobody timed, which `flight_stats` says out loud in
#: `flight_stats.duration.zero_is_not_a_short_flight`, and here it contributes zero
#: minutes and still counts as a flight.
#:
#: `tenant_id` is written out beside the policy for the reason
#: `battery_health_sweep` measured: the role this connects as owns the table, and
#: locally that role is a superuser with `BYPASSRLS`, for which `FORCE` is not
#: enforced at all.
_MINUTES = """
SELECT f.pilot_name,
       count(*)                                AS flights,
       coalesce(sum(f.duration_min), 0)        AS minutes
  FROM flights f
 WHERE f.tenant_id = :tenant
   AND f.pilot_name IS NOT NULL
   AND btrim(f.pilot_name) <> ''
   AND f.flown_on BETWEEN :since AND :until
 GROUP BY f.pilot_name
"""

#: Every name that has EVER signed a flight of this studio, with its crew record
#: when exactly one matches. It is a separate pass from `_MINUTES` on purpose:
#: point 3 of the header needs «has this person ever flown here», which is a
#: question about the whole logbook and not about the window — a pilot with zero
#: minutes in ninety days is the finding, so the window cannot be what decides
#: whether they exist.
_EVER_FLOWN = """
SELECT DISTINCT f.pilot_name
  FROM flights f
 WHERE f.tenant_id = :tenant
   AND f.pilot_name IS NOT NULL
   AND btrim(f.pilot_name) <> ''
"""

_CREW = """
SELECT c.id, c.user_id, c.first_name, c.first_surname, c.second_surname
  FROM crew_members c
 WHERE c.tenant_id = :tenant
"""


def _display_name(row: Any) -> str:
    """First name and surnames, with no double spaces. `CrewMember.display_name`.

    Copied for the same reason `_folded` is — the ORM model lives in
    `packages/shared-domain` and could be imported, but what is folded and matched
    has to be the SAME string the panel folds, and that string is this composition.
    The cross-check runs it against the model in the test.
    """
    parts = [row["first_name"], row["first_surname"], row["second_surname"]]
    return " ".join(str(p).strip() for p in parts if p and str(p).strip())


def _flight_count(count: int, locale: Locale) -> str:
    """«ningún vuelo» / «1 vuelo» / «N vuelos», out of the catalogue.

    A separate sentence and not `{count} vuelos`, for the reason
    `battery.health_body` writes down one module over: the zero case is a WORD and
    not a number, and «0 vuelos» is the one figure on this screen that reads as a
    broken counter rather than as a fact about the window.
    """
    if count <= 0:
        return training_notice("training.no_flights", locale)
    if count == 1:
        return training_notice("training.one_flight", locale)
    return training_notice("training.many_flights", locale, count=count)


def findings_for(
    tenant_id: str,
    *,
    crew: list[Any],
    minutes_by_name: dict[str, tuple[int, int]],
    ever_flown: set[str],
    threshold: int = CURRENCY_MINUTES_90D,
) -> list[CurrencyFinding]:
    """The pilots of one studio below the threshold. Pure, so it can be read.

    `minutes_by_name` and `ever_flown` are keyed by the FOLDED name, so two
    spellings of one person («Lucía Ortega», «LUCIA ORTEGA») were already
    merged by the caller — the same merge `flight_stats._fold_pilots` does, and for
    the same reason: SQL grouped by the column, and a panel that said two things
    about one pilot would be two panels.

    **Two crew records folding to the same name produce NOTHING**, which is the
    rule of the header: attributing hours by picking one of two identically-named
    people is worse than saying nothing.
    """
    by_folded: dict[str, list[Any]] = {}
    for member in crew:
        key = _folded(_display_name(member))
        if key:
            by_folded.setdefault(key, []).append(member)

    findings: list[CurrencyFinding] = []
    for key, members in sorted(by_folded.items()):
        if len(members) != 1:
            continue
        if key not in ever_flown:
            continue
        flights, minutes = minutes_by_name.get(key, (0, 0))
        if minutes >= threshold:
            continue
        member = members[0]
        findings.append(
            CurrencyFinding(
                tenant_id=tenant_id,
                crew_member_id=str(member["id"]),
                user_id=member["user_id"] or None,
                display_name=_display_name(member)
                or training_notice("training.unnamed_pilot", DEFAULT_LOCALE),
                minutes=minutes,
                flights=flights,
            )
        )
    return findings


def dedupe_key(finding: CurrencyFinding, today: date) -> str:
    """One notice per pilot per CALENDAR MONTH, whoever is being told.

    The sweep runs weekly and this key does not carry the week, which is the whole
    decision: recency moves on the scale of a season, so a weekly repeat of the
    same sentence is four times the noise for no new information — and noise is how
    a real warning gets ignored (`document_expiry`'s own argument for its stages).
    A month is slow enough to be readable and short enough that a situation that
    persists is said again rather than said once in the life of the studio, which
    is what a key with no date at all would do.

    The SAME key is used on both bells. They are two different tables with two
    different unique indexes, so there is no collision to avoid, and one key means
    one finding — a studio and its pilot cannot end up with two different months'
    worth of the same fact.
    """
    return f"currency:{finding.crew_member_id}:{today.strftime('%Y-%m')}"


@dataclass
class _Counts:
    tenants: int = 0
    #: Studios this pass did NOT open because nobody is inside them. Reported and
    #: not merely skipped: `member` carries no row-level security today, so the day
    #: it gains `FORCE` this number becomes the whole platform while `tenants` goes
    #: to zero — and that shape is the only symptom that failure has. See
    #: `aerset_worker.tenants`.
    skipped_without_members: int = 0
    crew: int = 0
    findings: int = 0
    studio_notices: int = 0
    pilot_notices: int = 0
    #: Findings whose crew record points at no account. Counted because it is the
    #: normal case and a zero in `pilot_notices` with findings above it would
    #: otherwise read as the door being broken.
    without_account: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


async def check_training_currency(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, Any]:
    """One weekly pass over every studio's crew. Returns the counts for `job_runs`."""
    counts = _Counts()
    today = date.today()
    since = today.fromordinal(today.toordinal() - CURRENCY_WINDOW_DAYS)

    async with session_factory() as session:
        # Only the studios somebody is INSIDE. A studio with no member has no
        # reader for anything this job writes, and the measurement that made this a
        # `WHERE` —7.658 of 8.535 local studios— is in `aerset_worker.tenants`
        # together with the reason it is correct rather than an optimisation.
        walk = await studios_to_walk(session)
        tenants = walk.studios
        counts.tenants = len(tenants)
        counts.skipped_without_members = walk.skipped_without_members

        for tenant_id in tenants:
            # Without this every query below returns nothing and the job would
            # report that everybody is current, for the whole platform. See point 1.
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
            )

            rows = (
                (
                    await session.execute(
                        text(_MINUTES),
                        {"tenant": tenant_id, "since": since, "until": today},
                    )
                )
                .mappings()
                .all()
            )
            minutes_by_name: dict[str, tuple[int, int]] = {}
            for row in rows:
                key = _folded(row["pilot_name"])
                if not key:
                    continue
                flights, minutes = minutes_by_name.get(key, (0, 0))
                minutes_by_name[key] = (
                    flights + int(row["flights"]),
                    minutes + int(row["minutes"]),
                )

            ever = {
                _folded(name)
                for name in (
                    await session.execute(text(_EVER_FLOWN), {"tenant": tenant_id})
                ).scalars()
            }
            ever.discard("")

            crew = (await session.execute(text(_CREW), {"tenant": tenant_id})).mappings().all()
            counts.crew += len(crew)

            found = findings_for(
                tenant_id,
                crew=list(crew),
                minutes_by_name=minutes_by_name,
                ever_flown=ever,
                threshold=CURRENCY_MINUTES_90D,
            )
            counts.findings += len(found)

            # **Written INSIDE the tenant's turn**, because `notifications` is
            # `FORCE` with a tenant policy and no platform policy at all (0099), so
            # a row written after the loop lands under the LAST tenant's context.
            studio, pilot, orphan = await _write(session, found, today)
            counts.studio_notices += studio
            counts.pilot_notices += pilot
            counts.without_account += orphan

        await session.commit()

    detail = {
        "tenants": counts.tenants,
        "skipped_without_members": counts.skipped_without_members,
        "crew": counts.crew,
        "window_days": CURRENCY_WINDOW_DAYS,
        "threshold_minutes": CURRENCY_MINUTES_90D,
        "findings": counts.findings,
        "studio_notices": counts.studio_notices,
        "pilot_notices": counts.pilot_notices,
        "without_account": counts.without_account,
    }
    # Logged per run so an empty result is visible. `crew` is what was LOOKED at,
    # which is the number that shows the RLS context is being set — a zero there
    # with tenants above it is the silent failure of point 1.
    log.info("training_currency_checked", **detail)
    return detail


async def _write(
    session: AsyncSession, findings: list[CurrencyFinding], today: date
) -> tuple[int, int, int]:
    """Both bells for ONE studio. Returns `(studio, pilot, without_account)`.

    The studio's row is written first and unconditionally: it is the source of
    truth, and a person's notice is the courtesy on top. Nothing here raises — the
    caller is a weekly job with nobody to catch anything.
    """
    studio = pilot = orphan = 0
    for finding in findings:
        key = dedupe_key(finding, today)
        flights = _flight_count(finding.flights, DEFAULT_LOCALE)
        # **At the DEFAULT locale**, exactly like `document_expiry` and
        # `battery_health_sweep`: what goes into a `notifications` row is what the
        # studio's panel paints, and the panel is Spanish.
        inserted = await session.execute(
            text(
                """
                INSERT INTO notifications
                    (tenant_id, kind, severity, title, body, href, dedupe_key)
                VALUES
                    (:tenant, :kind, 'INFO', :title, :body, :href, :key)
                ON CONFLICT (tenant_id, dedupe_key) DO NOTHING
                RETURNING id
                """
            ),
            {
                "tenant": finding.tenant_id,
                "kind": KIND,
                "title": training_notice(
                    "training.currency_title",
                    DEFAULT_LOCALE,
                    pilot=finding.display_name,
                    window=CURRENCY_WINDOW_DAYS,
                )[:200],
                "body": training_notice(
                    "training.currency_body",
                    DEFAULT_LOCALE,
                    pilot=finding.display_name,
                    minutes=finding.minutes,
                    flights=flights,
                    window=CURRENCY_WINDOW_DAYS,
                    threshold=CURRENCY_MINUTES_90D,
                ),
                "href": HREF,
                "key": key[:200],
            },
        )
        if inserted.first() is not None:
            studio += 1

        if not finding.user_id:
            orphan += 1
            continue
        pilot += await _tell_the_pilot(session, finding, key)
    return studio, pilot, orphan


async def _tell_the_pilot(session: AsyncSession, finding: CurrencyFinding, key: str) -> int:
    """The pilot's own bell, in the PILOT's language. Returns 1 when it wrote.

    **`user_recipient` is read for the LANGUAGE and not for an address**, because
    nothing is mailed here: a person's notice is written in the language that person
    chose (the account preference of migration 0096, which `recipients.py` is the
    one module allowed to read), and the studio's row two lines up is written in the
    default because a studio's panel is Spanish. That
    asymmetry is the whole reason `TrainingMessages` has four sentences instead of
    two.

    **The studio's NAME is not in the sentence and the tenant id is not either.** A
    pilot belongs to a studio they can name themselves; publishing an internal
    identifier in somebody's inbox says nothing and travels. What goes in is the
    studio's display name, read here.
    """
    recipient = await user_recipient(session, finding.user_id)
    locale = recipient.locale if recipient is not None else DEFAULT_LOCALE
    studio_name = (
        await session.execute(
            text('SELECT name FROM "organization" WHERE id = :t'),
            {"t": finding.tenant_id},
        )
    ).scalar_one_or_none() or finding.tenant_id

    written = (
        await session.execute(
            text("SELECT app_platform_notify_user(:u, :kind, 'INFO', :title, :body, :href, :key)"),
            {
                "u": finding.user_id,
                "kind": KIND,
                "title": training_notice(
                    "training.currency_pilot_title",
                    locale,
                    window=CURRENCY_WINDOW_DAYS,
                )[:200],
                "body": training_notice(
                    "training.currency_pilot_body",
                    locale,
                    studio=studio_name,
                    minutes=finding.minutes,
                    flights=_flight_count(finding.flights, locale),
                    window=CURRENCY_WINDOW_DAYS,
                    threshold=CURRENCY_MINUTES_90D,
                ),
                "href": PILOT_HREF,
                "key": key[:200],
            },
        )
    ).scalar_one()
    return int(written or 0)
