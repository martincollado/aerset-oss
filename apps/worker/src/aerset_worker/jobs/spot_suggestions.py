# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Un sitio donde ya vuelas»: the weekly pass over the take-off points. Issue **#249**.

The last box of phase 7, and the one that crosses the product's two halves. Runs
weekly. For each studio it reads the home points its own logbook stores
(`flights.home_lat/home_lon`, migration 0109), groups the ones that are the same
field (`aerset_domain.spot_suggestions`), and leaves ONE notice per new field on
the bell of the PERSON who flew there most — with a link to the ordinary «subir un
spot» form, coordinates already filled in. **No migration**: the points come out of
`flights` and the notice goes into `user_notifications`, which exists since 0099.

## THE NOTICE IS A COUNT OF OUR OWN ROWS, AND THAT IS THE WHOLE FEATURE

Nothing here asks ENAIRE, MITECO or the terrain about anything, so no sentence
says a word about the place: «constan cuatro despegues tuyos alrededor de este
punto» is a fact about the logbook, and «aquí se puede volar» is a verdict that
belongs to `community/classification.py` and runs when — and only when — somebody
actually creates the spot. A suggestion that arrived pre-blessed would be the
product granting permission by omission, which is issue #223 through the one door
nobody was watching. `test_no_promises.py` sweeps this file like any other.

## THE OPT-IN IS THE ACT OF CREATING THE SPOT, AND THERE IS NO COLUMN FOR IT

The wave was told to write no migration, and it turned out not to need one: what
this job produces is a notice, the notice links to the form, and if nobody presses
the button nothing is ever published. «No me lo vuelvas a sugerir» is likewise
free — `user_notifications` has a unique index on `(user_id, dedupe_key)`, so a
field announced once is never announced again, whatever this job does afterwards.
What the SCREEN needs on top of that is in `routes/spots.py`; it uses the `read_at`
of this same row, which is the state that already exists.

## THE PERSON'S BELL AND NOT THE STUDIO'S, and that is a decision

`training_currency` writes to both because a pilot's recency is a fact the studio
is responsible for. A spot is not: it is COMMUNITY data, its frontier is the
author (`spots.created_by`, migration 0029) and it carries no `tenant_id` at all,
so telling the whole studio that one of its pilots could contribute a place would
be putting a person's contribution on the organisation's board. One reader, one
row, in that person's own language.

## FOUR THINGS THAT ARE EASY TO GET WRONG HERE

1. **RLS, twice, and the two contexts are different.** `flights` and `locations`
   are FORCE ROW LEVEL SECURITY under `app.tenant_id`, and `spots` is FORCE under
   `app.user_id` (`published OR created_by = app_current_user()`). This worker
   connects as the owner, so without BOTH `set_config`s every query returns zero
   rows and the job reports that nobody flies anywhere — for the whole platform.

2. **The spots are read as the studio's OWNER and not as the recipient**, and the
   order is why: the recipient of a notice depends on which group it is, and the
   groups depend on which spots already cover them. Reading once per tenant breaks
   the circle, and the answer it gives is exactly the frontier the brief asked for
   — «público o del estudio», i.e. `published OR mine` under the owner's context.

3. **`notifications` has no platform policy at all** (0099), so the person's row
   goes through `app_platform_notify_user()`, which is the ONE door and which
   returns 1/0 instead of `RETURNING id` because the platform writer never reads.

4. **A tenant whose flights carry no position is the NORMAL case.** A hand-typed
   row has no home point and neither does a CSV whose track never got a fix, so
   most studios produce nothing here and that is not a failure. The counts say how
   many points were LOOKED at, which is the number that shows the RLS context is
   being set.

## What it does NOT do

**No mail.** A place to fly from is an invitation, not a deadline, and the honest
place for an invitation is the bell; `document_expiry` mails because a certificate
expiring on the day of a booked shoot is a wall with a date on it. And it does not
create, publish or reserve anything: see the second section.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import spot_suggestion_notice
from aerset_domain.recipients import user_recipient
from aerset_domain.spot_suggestions import (
    BBOX_PAD_DEGREES,
    KNOWN_LOCATION_RADIUS_M,
    KNOWN_SPOT_RADIUS_M,
    NOTICE_KIND,
    WINDOW_DAYS,
    KnownPlace,
    RepeatedSite,
    TakeoffPoint,
    repeated_sites,
)

# **Imported and not copied a third time.** This fold is the bridge between the
# name somebody typed on a flight and a crew record, and `training_currency`
# already carries the verbatim copy of `routes/flight_papers.py::_folded` that
# `apps/worker` needs because it may not import `apps/api` (the first hard rule).
# A third copy would be a third place for the same rule to drift, and the cross
# that keeps the existing two honest is written in that job's test.
from aerset_worker.jobs.training_currency import _folded
from aerset_worker.tenants import studios_to_walk

log = structlog.get_logger(__name__)

#: Where the notice points: the ordinary upload form, prefilled. The query
#: parameters are Spanish because the route is (`/studio/spots/nuevo`), and a URL
#: is copy rather than an identifier — see the header of `nuevo.astro`.
HREF = "/studio/spots/nuevo"


@dataclass(frozen=True)
class Suggestion:
    """One repeated field, and everybody it needs to be announced to."""

    tenant_id: str
    site: RepeatedSite
    #: The account the notice goes to: whoever signed most of the take-offs there
    #: and has a crew record pointing at an account, or the studio's owner.
    user_id: str


#: Every take-off point of one studio inside the window.
#:
#: `home_lat`/`home_lon` are the FIRST LOCATED point of the track (migration 0109)
#: and `NULL` across the pair is the normal state — a hand-typed row has none. The
#: `IS NOT NULL` is what makes this query cheap on a logbook that is mostly typed;
#: the (0, 0) case is dropped in the domain, where the reason is written.
#:
#: `tenant_id` is spelled out beside the policy for the reason
#: `battery_health_sweep` measured: the role this connects as owns the table, and
#: locally that role is a superuser with `BYPASSRLS`, for which `FORCE` is not
#: enforced at all.
_TAKEOFFS = """
SELECT f.flown_on, f.home_lat, f.home_lon, f.max_altitude_m, f.pilot_name
  FROM flights f
 WHERE f.tenant_id = :tenant
   AND f.home_lat IS NOT NULL
   AND f.home_lon IS NOT NULL
   AND f.flown_on BETWEEN :since AND :until
"""

#: The studio's own saved Locations. Compared at `KNOWN_LOCATION_RADIUS_M`, which
#: is `logbook.PLACE_RADIUS_M` — see the domain module's header for why the two
#: kinds of known place do not share a number.
_LOCATIONS = """
SELECT l.lat, l.lon
  FROM locations l
 WHERE l.tenant_id = :tenant
   AND l.lat IS NOT NULL
   AND l.lon IS NOT NULL
"""

#: The spots that already exist near where this studio flies.
#:
#: **No `WHERE status`**, and that is the point: the RLS policy `spots_lectura` is
#: `status = 'published' OR created_by = app_current_user()`, so with the owner's
#: context set this returns exactly «public, plus this studio's own» without the
#: query having an opinion. A `WHERE` here would be a second, weaker copy of a
#: frontier the database already draws.
_NEARBY_SPOTS = """
SELECT s.lat, s.lon
  FROM spots s
 WHERE s.lat BETWEEN :south AND :north
   AND s.lon BETWEEN :west AND :east
"""

#: The studio's owner, who is both the fallback recipient and the context the
#: spots are read under. `"createdAt"` orders because a studio has exactly one
#: owner today and a `LIMIT 1` with no order is how that stops being true quietly.
_OWNER = """
SELECT m."userId"
  FROM member m
 WHERE m."organizationId" = :tenant
   AND m.role = 'owner'
 ORDER BY m."createdAt", m.id
 LIMIT 1
"""

#: Crew records with an account behind them. `None` is the normal case — a
#: freelance written down for one afternoon has no account and is not going to
#: have one (`models.CrewMember`) — so this is only asked for the names that
#: actually signed something.
_CREW_WITH_ACCOUNT = """
SELECT c.user_id, c.first_name, c.first_surname, c.second_surname
  FROM crew_members c
 WHERE c.tenant_id = :tenant
   AND c.user_id IS NOT NULL
"""


def _display_name(row: Any) -> str:
    """First name and surnames, with no double spaces. `CrewMember.display_name`.

    Copied for the same reason `training_currency` copies it: what is folded and
    matched has to be the SAME string the panel folds, and that string is this
    composition.
    """
    parts = [row["first_name"], row["first_surname"], row["second_surname"]]
    return " ".join(str(p).strip() for p in parts if p and str(p).strip())


def _point_text(lat: float, lon: float) -> str:
    """The centroid, written the way a coordinate is written.

    **With a DOT and in every language**, which is the written exception of
    `packages/numbers`: a coordinate is not a quantity somebody reads, it is a code
    transcribed into ENAIRE and into the Ministry's form. Five decimals is ~1 m,
    which is already finer than the source: `home_lat` is read off an encoded
    polyline carrying 1e-5 degrees.
    """
    return f"{lat:.5f}, {lon:.5f}"


def fmt_date(value: object) -> str:
    """Date as dd/mm/yyyy, and it never raises.

    The same shape as `fleet_alerts.fmt_date` and `document_expiry.fmt_date`, and
    deliberately not imported from either: those modules are about certificates and
    about one pack, and a helper shared between three of them is the seam along
    which one changes for another's reason. The format is the convention of Spain,
    the UK and Ireland — the two languages the catalogue is written in — which is
    the same reading `messages` already made for the mails.
    """
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return str(value) if value is not None else "—"


def notice_href(site: RepeatedSite) -> str:
    """Where the notice points: the upload form with the point already in it.

    The coordinates travel in ONE parameter and with a dot, so the string can be
    pasted and read back by eye; `vuelos` rides along so the form can say out loud
    what it was prefilled from, and never so it can be stored — a spot has no
    column for how often somebody flew there and must not grow one.
    """
    return f"{HREF}?desde={site.lat:.5f},{site.lon:.5f}&vuelos={site.flights}"


def dedupe_key(site: RepeatedSite) -> str:
    """One notice per FIELD, for ever, and there is no date in it.

    That absence is the whole decision. A suggestion is an invitation and not a
    warning: told once and declined, telling it again every month is noise, and
    noise is how a real notice stops being read (`document_expiry`'s own argument
    for its stages, applied in the other direction). The key is the centroid
    snapped to a ~50 m grid, so one more flight moving the centre a few metres does
    not announce the same field twice — see `spot_suggestions.site_key`.
    """
    return site.key


def _body(site: RepeatedSite, locale: Locale) -> str:
    """The sentence, composed out of the counts and nothing else.

    The height is its own clause with its own two keys — the shape
    `training_currency._flight_count` uses — because «ninguno de esos vuelos trae
    altura anotada» is a fact about the records and «0 m» is the one figure on this
    screen that reads as a broken counter.
    """
    if site.max_altitude_m is None:
        height = spot_suggestion_notice("spot_suggestion.height_unknown", locale)
    else:
        height = spot_suggestion_notice(
            "spot_suggestion.height_known", locale, height=site.max_altitude_m
        )
    return spot_suggestion_notice(
        "spot_suggestion.body",
        locale,
        first=fmt_date(site.first_flown_on),
        last=fmt_date(site.last_flown_on),
        flights=site.flights,
        days=site.days,
        point=_point_text(site.lat, site.lon),
        height=height,
        spot_radius=int(KNOWN_SPOT_RADIUS_M),
        location_radius=int(KNOWN_LOCATION_RADIUS_M),
    )


@dataclass
class _Counts:
    tenants: int = 0
    #: Studios this pass did NOT open because nobody is inside them. Reported and
    #: not merely skipped: `member` carries no row-level security today, so the day
    #: it gains `FORCE` this number becomes the whole platform while `tenants` goes
    #: to zero — and that shape is the only symptom that failure has. See
    #: `aerset_worker.tenants`.
    skipped_without_members: int = 0
    #: Take-off points LOOKED at. A zero here with tenants above it is the silent
    #: failure of point 1 of the header.
    takeoffs: int = 0
    sites: int = 0
    notices: int = 0
    #: Sites whose notice was already on that person's bell. The normal state from
    #: the second week onwards, counted because a zero in `notices` with sites
    #: above it would otherwise read as the door being broken.
    already_told: int = 0
    #: Sites whose studio has no owner with an account. Should be zero: every
    #: organisation is created with its member in the same transaction.
    without_recipient: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


async def _owner_of(session: AsyncSession, tenant_id: str) -> str | None:
    return (await session.execute(text(_OWNER), {"tenant": tenant_id})).scalar_one_or_none()


async def _accounts_by_folded_name(session: AsyncSession, tenant_id: str) -> dict[str, str]:
    """Folded crew name → account, and **two matches match NOTHING**.

    The rule is `routes/flight_papers.py`'s and `training_currency`'s: picking one
    of two identically-named records would put somebody else's suggestion on
    somebody else's bell. Here that costs a notice going to the studio's owner
    instead, which is the safe direction.
    """
    rows = (await session.execute(text(_CREW_WITH_ACCOUNT), {"tenant": tenant_id})).mappings().all()
    found: dict[str, list[str]] = {}
    for row in rows:
        key = _folded(_display_name(row))
        if key and row["user_id"]:
            found.setdefault(key, []).append(str(row["user_id"]))
    return {key: accounts[0] for key, accounts in found.items() if len(accounts) == 1}


async def _known_places(
    session: AsyncSession, tenant_id: str, points: list[TakeoffPoint], owner: str | None
) -> list[KnownPlace]:
    """Everywhere this studio already has something, each with its own radius.

    The Locations come under the tenant's context, which is already set; the spots
    need `app.user_id`, which the tenant context does NOT provide (point 1). With
    no owner the context is set to empty rather than left alone: a pooled
    connection would otherwise inherit whoever used it last.
    """
    known: list[KnownPlace] = [
        KnownPlace(lat=float(row["lat"]), lon=float(row["lon"]), radius_m=KNOWN_LOCATION_RADIUS_M)
        for row in (await session.execute(text(_LOCATIONS), {"tenant": tenant_id})).mappings()
    ]
    if not points:
        return known

    await session.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": owner or ""})
    lats = [point.lat for point in points]
    lons = [point.lon for point in points]
    rows = (
        await session.execute(
            text(_NEARBY_SPOTS),
            {
                "south": min(lats) - BBOX_PAD_DEGREES,
                "north": max(lats) + BBOX_PAD_DEGREES,
                "west": min(lons) - BBOX_PAD_DEGREES,
                "east": max(lons) + BBOX_PAD_DEGREES,
            },
        )
    ).mappings()
    known.extend(
        KnownPlace(lat=float(row["lat"]), lon=float(row["lon"]), radius_m=KNOWN_SPOT_RADIUS_M)
        for row in rows
    )
    return known


def suggestions_for(
    tenant_id: str,
    *,
    sites: list[RepeatedSite],
    accounts_by_name: dict[str, str],
    owner: str | None,
) -> list[Suggestion]:
    """Who each site's notice goes to. Pure, so it can be read.

    The pilot who signed most of the take-offs there gets it when their crew record
    points at an account; otherwise the studio's owner, who is the person who can
    do something about a place their studio flies from. A site whose studio has no
    owner produces nothing — and that is not a case this product can reach: an
    organisation and its first member are written in one transaction
    (`createPersonalOrganization`).
    """
    found: list[Suggestion] = []
    for site in sites:
        pilot = accounts_by_name.get(_folded(site.top_pilot_name))
        recipient = pilot or owner
        if recipient is None:
            continue
        found.append(Suggestion(tenant_id=tenant_id, site=site, user_id=recipient))
    return found


async def check_spot_suggestions(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, Any]:
    """One weekly pass over every studio's take-off points. Returns the counts."""
    counts = _Counts()
    today = date.today()
    since = today.fromordinal(today.toordinal() - WINDOW_DAYS)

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
            # report that nobody flies anywhere, for the whole platform. Point 1.
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
            )

            rows = (
                (
                    await session.execute(
                        text(_TAKEOFFS),
                        {"tenant": tenant_id, "since": since, "until": today},
                    )
                )
                .mappings()
                .all()
            )
            points = [
                TakeoffPoint(
                    lat=float(row["home_lat"]),
                    lon=float(row["home_lon"]),
                    flown_on=row["flown_on"],
                    max_altitude_m=row["max_altitude_m"],
                    pilot_name=row["pilot_name"],
                )
                for row in rows
            ]
            counts.takeoffs += len(points)
            if not points:
                continue

            owner = await _owner_of(session, tenant_id)
            known = await _known_places(session, tenant_id, points, owner)
            sites = repeated_sites(points, known=known)
            counts.sites += len(sites)
            if not sites:
                continue

            accounts = await _accounts_by_folded_name(session, tenant_id)
            found = suggestions_for(tenant_id, sites=sites, accounts_by_name=accounts, owner=owner)
            counts.without_recipient += len(sites) - len(found)

            for suggestion in found:
                written = await _tell(session, suggestion)
                counts.notices += written
                counts.already_told += 1 - written

        await session.commit()

    detail = {
        "tenants": counts.tenants,
        "skipped_without_members": counts.skipped_without_members,
        "takeoffs": counts.takeoffs,
        "window_days": WINDOW_DAYS,
        "sites": counts.sites,
        "notices": counts.notices,
        "already_told": counts.already_told,
        "without_recipient": counts.without_recipient,
    }
    # Logged per run so an empty result is visible. `takeoffs` is what was LOOKED
    # at, which is the number that shows the RLS context is being set.
    log.info("spot_suggestions_checked", **detail)
    return detail


async def _tell(session: AsyncSession, suggestion: Suggestion) -> int:
    """One person's bell, in that person's language. Returns 1 when it wrote.

    `user_recipient` is read for the LANGUAGE and not for an address — nothing is
    mailed here (see the header). The studio's name is deliberately NOT in the
    sentence: what this describes is a field, not the organisation, and publishing
    an internal identifier in somebody's inbox says nothing and travels.
    """
    recipient = await user_recipient(session, suggestion.user_id)
    locale = recipient.locale if recipient is not None else DEFAULT_LOCALE
    site = suggestion.site
    written = (
        await session.execute(
            text("SELECT app_platform_notify_user(:u, :kind, 'INFO', :title, :body, :href, :key)"),
            {
                "u": suggestion.user_id,
                "kind": NOTICE_KIND,
                "title": spot_suggestion_notice(
                    "spot_suggestion.title", locale, flights=site.flights, days=site.days
                )[:200],
                "body": _body(site, locale),
                "href": notice_href(site),
                "key": dedupe_key(site)[:200],
            },
        )
    ).scalar_one()
    return int(written or 0)
