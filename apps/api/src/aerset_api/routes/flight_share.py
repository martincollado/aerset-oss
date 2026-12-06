# SPDX-License-Identifier: AGPL-3.0-or-later
"""Showing ONE flight's replay to somebody who has no account (issue #248).

A client of a production company wants to see the shot flown, and a portfolio
wants to show a flight without giving away a studio. Both are the same request —
«this one flight, to whoever holds this link, until this date» — and this file is
all of it: three routes behind a session that create, list and revoke a link, and
ONE public route that resolves it.

## What travels, and it is a SUBSET and not the replay

`GET /v1/flights/{id}/telemetry` answers a member of the studio and carries
everything the black box holds. What a link hands to a stranger is deliberately
less, and each absence is a decision rather than a filter somebody remembered:

- **the pilot's own positions are out unless `includes_pilot`**, and even then
  they are out unless the person who CREATED the link could see them — the rule
  `may_see_the_pilot_series` already owns, asked at creation and frozen on the
  row. A flag on a row cannot widen what its author was allowed to share.
- **the photos are out unless `includes_photos`**, and what travels is never the
  bytes: it is the marker on the map. The JPEG stays behind a session.
- **no name of a person, ever.** `flights.pilot_name` is free text somebody typed
  and it identifies a human being; a shared replay is a track, a set of warnings
  and a time axis, and nobody's name is any part of what it exists to show.
- **no serial number**, of the aircraft or of anything else. A serial is the
  identifier a fleet is inventoried by, it is what a permit application quotes,
  and it says which company flew this — which is exactly what a studio sharing a
  shot with a client has not agreed to hand over.

What is left is what it takes to PAINT the flight: the track, the heights, the
speed, the events, the time axis and the aircraft's commercial name. That is the
sentence the whole file is built to keep, and `test_flight_share.py` asserts it
on the BYTES of the response rather than on a list of fields.

## Who can (issue #186 audit)

**Any MEMBER creates, lists and revokes a link**, and the reading is the one this
file's header argues: what a link hands over is a subset of what every member of
the studio can already open on the replay screen, so making it the owner's would
have meant a studio where a shot cannot be shown to a client unless one person is
at their desk.

**With ONE narrowing, and it is a ROW and not a route**: `includes_pilot` is
checked against `may_see_the_pilot_series` — the owner of the studio and the
person who imported the record, #243's rule — and it is checked AT CREATION and
frozen on the row. A member who cannot see that series cannot hand it to a
stranger, and the check does not run again on the public route because the row is
what that route trusts: re-evaluating it later would evaluate a rule against a
principal that no longer exists, so somebody leaving the studio would silently
narrow a live link and a promotion would silently widen one.

**And ONE route with NO session at all**, `GET /v1/public/replay/{token}`, which
is the only address in this wave that anybody on the internet can reach. What
guards it is the token — 256 bits from `secrets`, stored hashed — plus the window
on the row, plus a rate limit counted against the token. It is deliberately in
this router and not in `portfolio` or `stats`: the public side of a feature
belongs with the private side that mints it, because two files would be two places
to change what a shared replay is allowed to carry.

## The token is shown ONCE and stored HASHED

`secrets.token_urlsafe(32)` — 256 bits, so guessing it is not a possibility that
has to be bounded with an attempt cap; it is what makes an attempt cap
unnecessary. The row keeps `sha256` of it, exactly as the waiting list, the
contact form and the extension credential do, and for the reason `contacto.py`
writes down: a leaked copy of the database must not turn into a list of working
links.

**The consequence is that a link cannot be shown again**, and the create route's
answer is the only place the plain text exists. It is said out loud in the
response's own field name (`token`, present on the create and on nothing else)
because the issue that introduced the contact form took for granted that the
panel could show its validation link, and it could not.

## An expired or revoked link is a 404 with a NOUN, and never a 410

410 Gone is the semantically precise answer and it is the wrong one here: it
means «this used to be here», which confirms to whoever is trying tokens that
they found one — that a flight exists behind it, that a studio created it, and
roughly when. The whole of what a share link protects is that a token which does
not resolve tells you nothing at all, so the four ways of not resolving —
invented, expired, revoked, deleted — answer the same 404 with the same noun.

For the same reason there is **no keyed refusal on that path**: a catalogue
sentence explaining that the link expired is the 410 written in prose.

## The public route crosses a studio, and the definer is how

`flight_telemetry` and its three neighbours are `FORCE ROW LEVEL SECURITY` and
this route has no session, so a plain `SELECT` here returns zero rows and no
error — the trap this repository has written down seven times. The crossing goes
through `app_flight_share_by_token(text)`, migration 0109's definer, which takes
a token and answers the share it resolves to. **That function is the only thing
on this path that may cross a studio**, and what it returns is a row and not the
flight: the tenant it names is then set as this transaction's RLS context and
everything else is read as an ordinary tenant read. One door, and it is the
narrowest one that answers the question.

**The window is checked HERE as well as in the definer**, and that is the house
rule rather than belt and braces for its own sake: application code filters and
the database is the backstop, not the excuse. It matters more than usual because
the two halves are written by two hands in one wave — the definer is 0109's — and
the failure mode of trusting one of them is a link that outlives its own expiry
date with nothing going red.

## The rate limit is counted against the TOKEN

`rate_limits.PUBLIC_REPLAY_PER_TOKEN`, and it is the first cap on a
`/v1/public/*` route. The registry's own note that those carry none was amended
in the same commit rather than left standing: it is right that this API never
sees a client's IP, and it did not weigh a public address that turns a 40 KB blob
into 1,6 MB of JSON per call. The bucket is the token's HASH and never the token,
because a bucket name reaches the log.
"""

from __future__ import annotations

import gzip
import json
import secrets
import uuid
from datetime import UTC, datetime

import structlog
from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from aerset_api.auth import CurrentPrincipal, hash_token, set_tenant_context
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.ratelimit import RateExceeded, hit_limit, note_excess
from aerset_api.refusals import InvalidFlightShare
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_api.routes.flight_media import media_out, media_rows, thumb_bytes
from aerset_api.routes.replay import (
    _flags_are_booleans,
    may_see_the_pilot_series,
    photo_bytes,
    photo_response,
)
from aerset_domain.djilog import REPLAY_CONTRACT, decode_replay
from aerset_domain.errors import NotFoundError
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import Flight
from aerset_domain.rate_limits import PUBLIC_REPLAY_MEDIA_PER_TOKEN, PUBLIC_REPLAY_PER_TOKEN

log = structlog.get_logger(__name__)

router = APIRouter(tags=["flight-share"])

#: The longest a link may live, in days.
#:
#: Thirty, and the number is the errand's. What makes it defensible rather than
#: round is what it is bounding: a link that does not expire is a link nobody ever
#: takes down, so the cap is not there to be generous, it is there to make sure
#: somebody has to look at this again. A month covers the delivery of a job — a
#: shoot, an edit and a client's review — which is the whole of what this is for.
MAX_SHARE_DAYS = 30

#: The default when the caller does not say. Seven days: a working week, which is
#: the window in which a client actually opens a link somebody sent them, and
#: short enough that the common case leaves nothing behind.
DEFAULT_SHARE_DAYS = 7

#: How many LIVE links one flight may carry at once.
#:
#: Five. It is not a plan limit and it is not a rate limit: it is the number above
#: which nobody can remember what they created, and a handful of live links to a
#: flight that nobody remembers making is the same thing as a public flight. It is
#: per FLIGHT and not per studio, because the thing a person reasons about is
#: «who can see THIS shot».
#:
#: A revoked or expired link does not count: what is being bounded is what is
#: open, not what has ever existed.
MAX_LIVE_SHARES = 5

#: The gzip level of the public replay's body, the same six and for the same
#: reason `routes/replay.py` uses it: measured on that replay, nine buys 1,4% of
#: size for 3,5 times the CPU, and this runs on every view.
GZIP_LEVEL = 6

#: Migration 0109's definer. Written out rather than composed so a grep for the
#: function name finds this caller.
_BY_TOKEN = "SELECT * FROM app_flight_share_by_token(:token)"


def new_share_token() -> str:
    """32 bytes from `secrets`, url-safe base64: 256 bits.

    The same shape and the same argument as `contacto.py::_new_token` and
    `auth.new_extension_token`. It carries NO prefix, unlike the extension's
    `aex_`: that one exists so a leaked bearer token can be recognised in a log or
    a paste, and here the opposite is wanted — a share token is a URL somebody
    sends to a client, and a recognisable prefix is a string a crawler can grep
    the internet for.
    """
    return secrets.token_urlsafe(32)


class ShareIn(BaseModel):
    """What a person chooses when they make a link.

    The two `includes_*` default to **False**, which is the whole shape of this
    feature: the errand's words are «con la traza del piloto y las fotos fuera
    salvo opt-in», and a default that had to be turned off would make the safe
    state the one somebody has to remember.
    """

    expires_in_days: int = Field(default=DEFAULT_SHARE_DAYS, ge=1)
    includes_pilot: bool = False
    includes_photos: bool = False


class ShareOut(BaseModel):
    """A live link, as the studio's own screen sees it.

    **`token` is `None` on every one of these except the one just created**, and
    that is not a nullable field waiting to be filled in: the plain text exists
    once, in the answer to the `POST`, and the row keeps only its hash. A screen
    that could re-read a token would be a database that can hand out working
    links.
    """

    id: uuid.UUID
    flight_id: uuid.UUID
    created_at: datetime
    expires_at: datetime
    includes_pilot: bool
    includes_photos: bool
    revoked_at: datetime | None = None
    #: The plain token, ONCE, on creation. See the class docstring.
    token: str | None = None
    #: Where to send whoever the link is for. Composed by the API and not by the
    #: screen so the address exists in one place — the same rule
    #: `routes/replay.py` follows for a photo's `url`.
    url: str | None = None


def _share_url(token: str) -> str:
    """The address a person hands to somebody else: the PAGE, on the public host.

    It was the API path (`/v1/public/replay/{token}`) until the pre-beta review
    (#234, 2026-09-09) found that the dialog copied it verbatim and the link a
    client received answered JSON. The page `/p/vuelo/[token]` is what renders
    it, and the host is `public_site_url`, the same way an invitation's link is
    composed (`routes/invitations.py`): the studio never guesses its own domain.
    """
    return f"{get_settings().public_site_url.rstrip('/')}/p/vuelo/{token}"


def _out(row, *, token: str | None = None) -> ShareOut:
    return ShareOut(
        id=row["id"],
        flight_id=row["flight_id"],
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        includes_pilot=row["includes_pilot"],
        includes_photos=row["includes_photos"],
        revoked_at=row["revoked_at"],
        token=token,
        url=_share_url(token) if token else None,
    )


async def _flight_or_404(
    session: DbSession, principal: CurrentPrincipal, flight_id: uuid.UUID
) -> Flight:
    return await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)


@router.post("/flights/{flight_id}/share", response_model=ShareOut, status_code=201)
async def create_share(
    flight_id: uuid.UUID, body: ShareIn, session: DbSession, principal: CurrentPrincipal
) -> ShareOut:
    """Make a link to one flight's replay. The token comes back ONCE.

    **`includes_pilot` is decided against what the CREATOR may see, and frozen.**
    The pilot's own positions are visible to the owner of the studio and to
    whoever imported the record, and to nobody else (#243). So a member who
    cannot see that series cannot hand it to a stranger either — and the check
    happens HERE, at creation, rather than at every read of the public route,
    because the row is what the public route trusts and a rule re-evaluated later
    would be a rule evaluated against a principal that no longer exists. A person
    who leaves the studio must not silently turn a live link into a narrower one,
    and a person promoted to owner must not silently widen it.

    It is **refused out loud** rather than quietly stored as `false`: this is the
    one place in this feature where saying no is safe, because the person asking
    is a member of the studio who already knows the flight exists. Quietly
    downgrading it would hand somebody a link they believe carries a trace and
    then not carry it — a promise broken where nobody can see it.
    """
    await _flight_or_404(session, principal, flight_id)

    if body.expires_in_days > MAX_SHARE_DAYS:
        raise InvalidFlightShare(
            refusal("flight_share.window_too_long", principal.locale, max=MAX_SHARE_DAYS),
            code="flight_share.window_too_long",
        )

    has_telemetry = (
        await session.execute(
            text("SELECT 1 FROM flight_telemetry WHERE flight_id = :f AND tenant_id = :t LIMIT 1"),
            {"f": flight_id, "t": principal.tenant_id},
        )
    ).scalar_one_or_none()
    if has_telemetry is None:
        # A 422 with a key and not a 404: the flight IS there and the person is
        # looking at it. What is missing is the black box, which is the normal
        # state of a hand-typed row and of every CSV import, and the sentence says
        # so instead of sending somebody to look for a flight they can see.
        raise InvalidFlightShare(
            refusal("flight_share.no_telemetry", principal.locale),
            code="flight_share.no_telemetry",
        )

    live = (
        await session.execute(
            text(
                "SELECT count(*) FROM flight_shares WHERE flight_id = :f AND tenant_id = :t "
                "AND revoked_at IS NULL AND expires_at > now()"
            ),
            {"f": flight_id, "t": principal.tenant_id},
        )
    ).scalar_one()
    if live >= MAX_LIVE_SHARES:
        raise InvalidFlightShare(
            refusal("flight_share.too_many", principal.locale, max=MAX_LIVE_SHARES),
            code="flight_share.too_many",
        )

    includes_pilot = body.includes_pilot
    if includes_pilot and not await may_see_the_pilot_series(session, principal, flight_id):
        raise NotFoundError("FlightPilotSeries", flight_id)

    token = new_share_token()
    row = (
        (
            await session.execute(
                text(
                    "INSERT INTO flight_shares "
                    "  (tenant_id, flight_id, token_hash, created_by, expires_at, "
                    "   includes_pilot, includes_photos) "
                    "VALUES (:t, :f, :h, :u, now() + make_interval(days => :d), :p, :ph) "
                    "RETURNING id, flight_id, created_at, expires_at, includes_pilot, "
                    "          includes_photos, revoked_at"
                ),
                {
                    "t": principal.tenant_id,
                    "f": flight_id,
                    "h": hash_token(token),
                    "u": principal.user_id,
                    "d": body.expires_in_days,
                    "p": includes_pilot,
                    "ph": body.includes_photos,
                },
            )
        )
        .mappings()
        .one()
    )
    log.info(
        "flight_share_created",
        flight=str(flight_id),
        share=str(row["id"]),
        days=body.expires_in_days,
        # What the link CARRIES, never the token and never its hash: a log line is
        # the one place a credential leaks without anybody attacking anything.
        includes_pilot=includes_pilot,
        includes_photos=body.includes_photos,
    )
    return _out(row, token=token)


@router.get("/flights/{flight_id}/shares", response_model=list[ShareOut])
async def list_shares(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[ShareOut]:
    """Every link ever made for this flight, live or not.

    **The dead ones are listed too**, which is the opposite of what the extension
    credentials do (`token_sweep` deletes a revoked one after seven days). The
    question a person asks here is «who did I show this flight to», and an answer
    that only lists what is open cannot be used to answer it. They fall with the
    flight, and with the account, so nothing outlives what it describes.

    Newest first: what somebody is looking for is almost always the one they just
    made.

    **The flight is checked first, so another studio's id is a 404 and not an
    empty list.** The filtered query alone would already return nothing — RLS
    would see to it even if the `WHERE` did not — and «nothing» is the wrong
    answer: it says «that flight has no links», which is a statement about a
    flight this caller may not know exists. Same shape as the revoke below, and
    the reason the two go through one helper.
    """
    await _flight_or_404(session, principal, flight_id)
    rows = await session.execute(
        text(
            "SELECT id, flight_id, created_at, expires_at, includes_pilot, includes_photos, "
            "       revoked_at FROM flight_shares "
            "WHERE flight_id = :f AND tenant_id = :t ORDER BY created_at DESC"
        ),
        {"f": flight_id, "t": principal.tenant_id},
    )
    return [_out(row) for row in rows.mappings()]


@router.delete("/flights/{flight_id}/share/{share_id}", status_code=204)
async def revoke_share(
    flight_id: uuid.UUID,
    share_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
) -> None:
    """Stop a link working, now. Idempotent.

    **It marks and does not delete**, which is the reverse of the usual reading of
    a `DELETE`. The row is the record of what was shared with whom and until when,
    and destroying it on revocation would mean the one act somebody performs when
    something has gone wrong is also the act that erases the evidence of it. The
    same argument the job board makes for freezing an advert's public facts.

    Revoking one that is already revoked answers 204 — a state you can reach twice
    is not the same as an address that is wrong — and a share of another studio is
    still a 404. `revoked_at` is not overwritten on a second call: the first
    revocation is when it stopped working.
    """
    await _flight_or_404(session, principal, flight_id)
    found = (
        await session.execute(
            text(
                "UPDATE flight_shares SET revoked_at = COALESCE(revoked_at, now()) "
                "WHERE id = :s AND flight_id = :f AND tenant_id = :t RETURNING 1"
            ),
            {"s": share_id, "f": flight_id, "t": principal.tenant_id},
        )
    ).scalar_one_or_none()
    if found is None:
        raise NotFoundError("FlightShare", share_id)
    log.info("flight_share_revoked", flight=str(flight_id), share=str(share_id))


# ---------------------------------------------------------------------------
# The public side
# ---------------------------------------------------------------------------

#: The fields of `replay.v1` a shared link carries, and NOTHING else.
#:
#: An allow-list and never a `del payload[...]`, and that is the decision this
#: constant exists for: a subtraction has to be updated the day the replay gains a
#: field, and the day it is not, the new field is on the internet. An allow-list
#: fails the other way — a field added to the replay is simply absent from a share
#: until somebody decides to put it there, which is a bug you can see and not a
#: leak you cannot.
PUBLIC_REPLAY_FIELDS = (
    "contract",
    "point_count",
    "sample_hz",
    "t_ms",
    "lat",
    "lon",
    "series",
)

#: What the header block above the map may say about the flight. The date, the
#: shape of the flight and the aircraft's COMMERCIAL name — never a serial, never
#: a person's name, never the place typed by whoever logged it (a place is where a
#: studio works, and a client already knows where their own shot was flown; a
#: portfolio's viewer does not need to).
PUBLIC_FLIGHT_FIELDS = (
    "flown_on",
    "duration_min",
    "max_altitude_m",
    "max_distance_m",
    "aircraft_name",
    "display_name",
    "color",
)


def _fingerprint(token: str) -> str:
    """Eight characters of the token's hash: enough to correlate, never a key.

    It is what a 404 on this path carries as its `key`, and `NotFoundError` puts
    that in the log line AND in the response body — so it may not be the token,
    and it may not be the whole hash either: the full hash IS the stored column,
    so anybody holding it could match it against a leaked table. Eight hex
    characters name one link among a studio's handful and are useless for
    anything else.
    """
    return hash_token(token)[:8]


async def _resolve(session: DbSession, token: str):
    """The share this token names, or `None` — through 0109's definer, then RLS.

    **Two statements, and each one does something the other cannot.**

    The first is the only statement in this file that crosses a studio and the
    only one that may. `app_flight_share_by_token` hashes the token itself,
    applies the window, and answers four columns: the flight, the studio and the
    two flags. What it does NOT answer is the share's own id or its deadline —
    which is correct for a definer, whose job is to cross and not to project — so
    the second statement fetches those as an ordinary tenant read, with
    `app.tenant_id` set to the studio the first one named.

    **And the second re-applies the window**, which is the house rule and not
    belt for its own sake: application code filters and the database is the
    backstop, not the excuse. It matters more than usual here because the two
    halves were written by two hands in one wave — the definer is 0109's — and
    the failure mode of trusting one of them is a link that outlives its own
    expiry date with nothing going red. It costs one comparison over a row that
    is already being read for its id.

    `expires_at` being `NULL` means «never», which this route never writes: every
    link it mints carries a deadline. It is handled all the same because the
    column allows it and a row written by hand, or by a later feature, would
    otherwise be read as expired at the epoch.
    """
    crossed = (await session.execute(text(_BY_TOKEN), {"token": token})).mappings().first()
    if crossed is None:
        return None

    # From here on this is an ordinary tenant read. `set_config(..., true)` is
    # transaction-local, so it does not outlive this request.
    await set_tenant_context(session, crossed["tenant_id"])
    share = (
        (
            await session.execute(
                text(
                    "SELECT id, flight_id, tenant_id, expires_at, revoked_at, "
                    "       includes_pilot, includes_photos FROM flight_shares "
                    "WHERE token_hash = :h AND tenant_id = :t"
                ),
                {"h": hash_token(token), "t": crossed["tenant_id"]},
            )
        )
        .mappings()
        .first()
    )
    if share is None:
        return None
    now = datetime.now(UTC)
    if share["revoked_at"] is not None or (
        share["expires_at"] is not None and share["expires_at"] <= now
    ):
        return None
    return share


@router.get(
    "/public/replay/{token}",
    responses={200: {"content": {"application/json": {}}}},
)
async def public_replay(token: str, session: DbSession) -> Response:
    """One flight, painted by whoever holds the link. No session, no account.

    **The rate limit is booked BEFORE the token is resolved**, which is the
    opposite order from every quota in this product and is the point: charging
    only the calls that succeed would leave the cheap half — somebody trying
    tokens — uncounted, and that is the half a public address needs bounded. It
    is also why the traffic light comes before the 404: the answer to a bad token
    must not be cheaper than the answer to a good one in any way a caller can
    measure.

    **The bucket is the token's HASH**, because `ratelimit.note_excess` writes the
    limit's prefix into the log and the day somebody widens that, a bucket that
    was the token would be the credential in a log line.

    **`Cache-Control: no-store`.** A movement record with no session behind it is
    the last thing in this product that may sit in an intermediate cache: the
    whole design is that the link stops working on a date, and a cached copy is a
    link that does not.
    """
    # The REQUEST's session and not `app.state.session_factory`, which is
    # `routes/geo.py`'s call and the one `hit_limit` is written for: what it takes
    # out of a session is the ENGINE, and it opens a session of its own from it
    # precisely because the counter has to survive this request's transaction
    # being rolled back. Reaching for the factory on `app.state` would also tie
    # this route to the lifespan having run, which is a dependency a public route
    # does not need and which no test harness provides.
    mark = await hit_limit(session, PUBLIC_REPLAY_PER_TOKEN, hash_token(token))
    if mark.exceeded:
        note_excess(mark)
        raise RateExceeded(
            "Demasiadas aperturas seguidas de este enlace. Espera un momento y vuelve a cargarlo.",
            retry_after=mark.reset_seconds,
            limit=PUBLIC_REPLAY_PER_TOKEN.limit,
        )

    share = await _resolve(session, token)
    if share is None:
        # The four ways of not resolving — invented, expired, revoked, deleted —
        # answer the same thing, with a noun and no sentence. See the module
        # header for why this is not a 410 and why there is no keyed refusal.
        #
        # **The key is eight characters of the token's HASH and never the token.**
        # `NotFoundError` puts its key in the log line AND in the 404's body, so
        # passing the token would print a live credential in both — for the one
        # branch where it is not live, and for the three where it is.
        raise NotFoundError("FlightShare", _fingerprint(token))

    flight_id = share["flight_id"]

    row = (
        (
            await session.execute(
                text(
                    "SELECT blob, pilot_blob FROM flight_telemetry "
                    "WHERE flight_id = :f AND tenant_id = :t"
                ),
                {"f": flight_id, "t": share["tenant_id"]},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        # The black box was deleted after the link was made
        # (`DELETE /flights/{id}/telemetry`). The link is alive and there is
        # nothing behind it, and the answer is the same 404 the token gets: a
        # shared replay that says «this flight lost its telemetry» is a shared
        # replay that says the flight is there.
        raise NotFoundError("FlightShare", _fingerprint(token))

    decoded = decode_replay(bytes(row["blob"]))
    payload = {name: decoded[name] for name in PUBLIC_REPLAY_FIELDS if name in decoded}
    payload["contract"] = REPLAY_CONTRACT
    # The same conversion the member's replay does, through the same function.
    # `decode_replay` divides by the scale, so the two flag columns come back as
    # `1.0`/`0.0`, and `apps/web/src/lib/replay/types.ts` declares them `boolean`:
    # a screen that asks `=== true` sees every frame as «no photo» and the markers
    # vanish, with nothing to show for it. That screen is the SAME one that paints
    # a shared replay, so serving one shape here and another there would be the
    # `warning`/`warn` seam of #243 all over again — a difference between two
    # halves that produces no error anywhere.
    _flags_are_booleans(payload.get("series") or {})

    flight = (
        (
            await session.execute(
                text(
                    "SELECT flown_on, duration_min, max_altitude_m, max_distance_m, "
                    "       aircraft_name, display_name, color FROM flights "
                    "WHERE id = :f AND tenant_id = :t"
                ),
                {"f": flight_id, "t": share["tenant_id"]},
            )
        )
        .mappings()
        .first()
    )
    payload["flight"] = (
        {
            name: (value.isoformat() if hasattr(value, "isoformat") else value)
            for name, value in dict(flight).items()
            if name in PUBLIC_FLIGHT_FIELDS
        }
        if flight is not None
        else {}
    )

    events = await session.execute(
        text(
            "SELECT t_ms, kind, severity, code, message FROM flight_events "
            "WHERE flight_id = :f AND tenant_id = :t ORDER BY t_ms, kind"
        ),
        {"f": flight_id, "t": share["tenant_id"]},
    )
    payload["events"] = [dict(e) for e in events.mappings()]

    # The photos travel only on opt-in, and since #246 their BYTES have a door of
    # their own — `url` points at it, under this same token.
    #
    # Until that issue these rows carried no `url` at all, and the note here said
    # a link would be «either a 404 or a second public surface nobody asked for».
    # The first half was true and the second was the decision that got revisited:
    # a marker with no image is a pin the reader cannot open, on the one screen
    # where the photo is the thing being shared. What makes the surface acceptable
    # is that it is not a second one — it is THIS one, addressed by the same
    # token, expiring on the same date, revoked by the same button, and refusing
    # for the same four reasons. A share minted without `includes_photos` has no
    # `url` here and its photo route answers 404: the flag is the frontier, and it
    # is read from the row on every call rather than trusted from the payload.
    payload["photos"] = []
    if share["includes_photos"]:
        photos = await session.execute(
            text(
                "SELECT id, t_ms, lat, lon FROM flight_photos "
                "WHERE flight_id = :f AND tenant_id = :t ORDER BY slot, id"
            ),
            {"f": flight_id, "t": share["tenant_id"]},
        )
        payload["photos"] = [
            {
                "id": str(p["id"]),
                "t_ms": p["t_ms"],
                "lat": float(p["lat"]) if p["lat"] is not None else None,
                "lon": float(p["lon"]) if p["lon"] is not None else None,
                # Relative, exactly like the member's replay: it works behind
                # whichever hostname the web is proxying from, and it is never a
                # signed URL — see `routes/replay.py`'s header.
                "url": f"/v1/public/replay/{token}/photos/{p['id']}",
            }
            for p in photos.mappings()
        ]

    # The files of the CARD a person matched (0155), under the SAME flag as the
    # photos: they are photos, and a link minted without them shows the record's
    # marks and no picture. Their thumbnails have a door of their own under this
    # token, with its own bucket (`PUBLIC_REPLAY_MEDIA_PER_TOKEN`).
    # The FILE NAME stays home: it is the person's (`boda_maria.jpg` is a real
    # shape) and a stranger holding the link was sent a flight, not a folder.
    # So are the camera's own clock reading and its offset, which say when and
    # in which zone somebody's camera was set.
    payload["media"] = (
        [
            {
                **media_out(r, flight_id, base=f"/v1/public/replay/{token}/media"),
                "filename": "",
                "captured_local": None,
                "clock_offset_ms": None,
            }
            for r in await media_rows(session, share["tenant_id"], flight_id)
        ]
        if share["includes_photos"]
        else []
    )

    # Only the two columns, exactly as the member's replay does it: the pilot's
    # blob is written by the same encoder so it also carries a `t_ms`, and
    # publishing the whole decoded object would put whatever a future column added
    # to it on the internet without anybody choosing to.
    payload["pilot"] = None
    if share["includes_pilot"] and row["pilot_blob"] is not None:
        pilot = decode_replay(bytes(row["pilot_blob"]))
        payload["pilot"] = {"lat": pilot.get("lat", []), "lon": pilot.get("lon", [])}

    payload["share"] = {
        "expires_at": share["expires_at"].isoformat() if share["expires_at"] else None,
        "includes_pilot": bool(share["includes_pilot"]),
        "includes_photos": bool(share["includes_photos"]),
    }

    body = gzip.compress(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str).encode(),
        compresslevel=GZIP_LEVEL,
    )
    log.info(
        "flight_share_opened",
        share=str(share["id"]),
        points=payload.get("point_count"),
        bytes=len(body),
    )
    return Response(
        content=body,
        media_type="application/json",
        headers={
            "Content-Encoding": "gzip",
            "Content-Length": str(len(body)),
            "Cache-Control": "no-store",
            "Vary": "Accept-Encoding",
            # Nothing on this page is ours to embed and nobody has asked to embed
            # it. A shared replay is a URL people paste around, and the cheapest
            # way to stop it being framed inside somebody else's page is to say so.
            "X-Robots-Tag": "noindex, nofollow",
        },
    )


@router.get(
    "/public/replay/{token}/photos/{photo_id}",
    responses={200: {"content": {"image/jpeg": {}}}},
)
async def public_replay_photo(token: str, photo_id: uuid.UUID, session: DbSession) -> Response:
    """One embedded JPEG, to whoever holds a link that was minted WITH the photos.

    **The flag is read from the row on every call and never carried in the URL.**
    The address a page follows is composed by the route above, and a page is not
    a source of authority: the only thing this route trusts is the token, and the
    only thing the token buys is the row `_resolve` returns — the studio, the
    flight, the window and the two flags. A share made without `includes_photos`
    answers 404 here for the same reason it answers with no `photos` there, and
    turning the flag off later closes both at once.

    **The 404 is the same one, with the same fingerprint and the same silence**,
    across all five ways of not being served: the token was invented, it expired,
    it was revoked, the share is gone, or it never carried the photos. Telling
    them apart would tell somebody holding a stale link which of those happened,
    and «this link is real but the photos are not in it» is a fact about a studio
    that a stranger has not been given.

    **The rate limit is the replay's own bucket**, counted against the token's
    hash exactly as the page is, and booked before the token is resolved for the
    reason written there: the answer to a bad token must not be cheaper than the
    answer to a good one in any way a caller can measure. Sharing the bucket is
    deliberate — a flight carries at most a handful of these, so a viewer opening
    every one of them costs a handful of calls, and a separate allowance would be
    a second number to reason about for a surface that is the same surface.
    """
    mark = await hit_limit(session, PUBLIC_REPLAY_PER_TOKEN, hash_token(token))
    if mark.exceeded:
        note_excess(mark)
        raise RateExceeded(
            "Demasiadas aperturas seguidas de este enlace. Espera un momento y vuelve a cargarlo.",
            retry_after=mark.reset_seconds,
            limit=PUBLIC_REPLAY_PER_TOKEN.limit,
        )

    share = await _resolve(session, token)
    if share is None or not share["includes_photos"]:
        raise NotFoundError("FlightShare", _fingerprint(token))

    data = await photo_bytes(session, share["tenant_id"], share["flight_id"], photo_id)
    return photo_response(data)


@router.get(
    "/public/replay/{token}/media/{media_id}/thumb",
    responses={200: {"content": {"image/webp": {}, "image/jpeg": {}}}},
)
async def public_replay_media(token: str, media_id: uuid.UUID, session: DbSession) -> Response:
    """One thumbnail of a card's file, to whoever holds a link minted WITH the photos.

    The photo route's rules, every one of them: the flag read from the row on each
    call, the same 404 with the same fingerprint for the five ways of not being
    served, and the bucket booked BEFORE the token is resolved. The one difference
    is the bucket itself — see `PUBLIC_REPLAY_MEDIA_PER_TOKEN` for why a flight
    with three hundred of these cannot share the page's sixty.
    """
    mark = await hit_limit(session, PUBLIC_REPLAY_MEDIA_PER_TOKEN, hash_token(token))
    if mark.exceeded:
        note_excess(mark)
        raise RateExceeded(
            "Demasiadas miniaturas seguidas de este enlace. Espera un momento y vuelve a cargarlo.",
            retry_after=mark.reset_seconds,
            limit=PUBLIC_REPLAY_MEDIA_PER_TOKEN.limit,
        )

    share = await _resolve(session, token)
    if share is None or not share["includes_photos"]:
        raise NotFoundError("FlightShare", _fingerprint(token))
    return await thumb_bytes(session, share["tenant_id"], share["flight_id"], media_id)
