# SPDX-License-Identifier: AGPL-3.0-or-later
"""The community map: public reads, authored writes.

Two audiences on one router, and the split is deliberate:

  `/v1/public/spots*`   no session NEEDED. The map anyone can land on from a
                        search result. Reads published rows only.
  `/v1/spots*`          a session. Creating, editing and rating.

## The public reads accept a VIEWER (App Review 1.2, 2026-09-30)

A block (0121) is a RESTRICTIVE policy keyed on `app.user_id`, so a read that
binds nobody applies none — and the phone reads its «near me» list and a spot's
panel through these routes, with its bearer on every call. So the list kept the
author somebody had just blocked, and opening the pin said «No encontrado».

The public reads therefore take an OPTIONAL principal (`auth.viewer_principal`):
no `Authorization` is the public map exactly as before; a valid bearer binds
`app.user_id` and the policies subtract that person's blocks; an invalid one is
a 401, never «treat it as anonymous». Two things move with it and both are
written where they live: a personalised answer is `private, no-store` and every
answer carries `Vary: Authorization` (`_answer_for`); and these statements say
`status = 'published'` out loud, because with a viewer bound `spots_lectura`
also lets its author see their own hidden and draft spots, and a public list
must not grow them.

The full sheet of a spot needs an account (product decision, 2026-08-04): the
map is the shop window, the detail is what the account is for. The public list
therefore carries what a pin needs and stops there — no obstacles, no cautions,
no photos, no author.

## Who can (issue #186 audit)

**Any member**, and the role inside the studio says nothing here: spots belong to
the COMMUNITY and their frontier is the author (`app.user_id`, migration 0029),
not the tenant. An `admin` does not administer their colleagues' spots nor their
public profile, exactly as they do not administer their support tickets.

"""

import json
import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import AwareDatetime, BaseModel, Field
from slugify import slugify
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.auth import CurrentPrincipal, Principal, ViewerPrincipal
from aerset_api.community import recorded
from aerset_api.community.classification import classify_point
from aerset_api.community.context import set_user_context
from aerset_api.community.media import MAX_PER_SPOT as MAX_PHOTOS
from aerset_api.community.media import (
    InvalidImage,
    make_display,
    parse_video,
    sniff_image,
)
from aerset_api.community.recorded import MAX_NAME
from aerset_api.community.tracks import InvalidGpx, parse_gpx
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.ratelimit import hit_limit, note_excess
from aerset_api.refusals import (
    InvalidBlock,
    InvalidPublicProfile,
    InvalidSpot,
    ProfileConflict,
    RateCapped,
    SpotConflict,
)
from aerset_api.routes.logbook import reverse_geocode
from aerset_domain.errors import NotFoundError, ValidationFailed
from aerset_domain.language import DEFAULT_LOCALE, Locale, route_locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.storage import (
    ObjetoAusente,
    build_community_key,
    get_storage,
)
from aerset_domain.rate_limits import BLOCK_A_MEMBER, RECLASSIFY_SPOT
from aerset_domain.spot_suggestions import (
    BBOX_PAD_DEGREES,
    KNOWN_LOCATION_RADIUS_M,
    KNOWN_SPOT_RADIUS_M,
    NOTICE_KIND,
    WINDOW_DAYS,
    KnownPlace,
    RepeatedSite,
    TakeoffPoint,
    is_site_key,
    repeated_sites,
)
from aerset_domain.spots import (
    AWARDS,
    MAX_BIO,
    MAX_DISPLAY_NAME,
    MAX_HANDLE,
    MAX_RADIO_KM,
    VERDICT_PROOF_KEYS,
    VEREDICTOS_NO_SUGERIDOS,
    InvalidProfile,
    UnprovenVerdict,
    award_copy_in,
    award_label,
    check_storable,
    clean_bio,
    clean_display_name,
    clean_handle,
    clean_stored_zone_names,
    displayable_verdict,
    hobby_score,
    label_in,
    radius_box,
    unknown_terms,
    vocabularies_in,
)

router = APIRouter(tags=["spots"])
log = structlog.get_logger()

#: A bounding box wider than this is somebody looking at a continent, and the
#: honest answer there is "zoom in" rather than ten thousand rows.
#:
#: 24° and not 12°: mainland Spain spans ~12.6° of longitude, so a 12° cap
#: rejected the country view — the map's own landing zoom — and the first thing
#: a visitor saw was "acerca el mapa" over an empty rectangle. Measured, not
#: guessed: `north=44 south=36 east=3 west=-9.5` came back 422.
MAX_BBOX_DEGREES = 24.0

#: Ceiling on one query. Reaching it means the answer is incomplete, and the
#: response says so rather than letting a truncated map look exhaustive.
MAX_PINS = 500


# ──────────────────────────────────────────────────────────────── schemas ──


class SpotPin(BaseModel):
    """What the map draws. Kept small on purpose: this is the payload that
    multiplies by the number of pins in view."""

    id: uuid.UUID
    slug: str
    name: str
    lat: float
    lon: float
    difficulty: str
    verification: str
    rating_avg: float | None = None
    rating_count: int = 0
    #: How far this pin is from the point that was asked about, in kilometres
    #: (wave **70**).
    #:
    #: **`None` on the box path, and that is not a missing value**: a rectangle
    #: has no point to measure from, so there is no distance for that request to
    #: report. It is only filled when the caller asked with `near=`, and a client
    #: has to branch on it rather than treat `null` as zero — zero is «you are
    #: standing on it», which is a thing this field can legitimately say.
    #:
    #: Measured by PostGIS over `spots.geog` (the generated, GIST-indexed
    #: geography column of 0029) and never in Python: `ST_Distance` on a
    #: `geography` answers metres on the spheroid, and it is the same expression
    #: `search_to_fly` has used since it existed. A second great-circle formula
    #: here would be a second answer to «how far» on the same two rows.
    #:
    #: **`SpotDetail` and `PanelOut` inherit it and can never fill it**, and that
    #: is said out loud rather than left to be puzzled over. Both answer ONE spot
    #: by slug, so neither has a point to measure from and both serve `null` for
    #: ever. The alternative was a separate pin model for the `near=` path, which
    #: buys nothing —the field would still be `null` on the box path, which is the
    #: same request shape— and costs a renamed schema on the one operation the
    #: phone already reads. `null` means «nobody asked about a point» on all three,
    #: which is one rule and not three.
    distance_km: float | None = None


class SpotDetail(SpotPin):
    description: str | None = None
    notes: str | None = None
    takeoff_lat: float | None = None
    takeoff_lon: float | None = None
    takeoff_flags: list[str] = []
    takeoff_notes: str | None = None
    environment: list[str] = []
    drone_types: list[str] = []
    obstacles: list[str] = []
    cautions: list[str] = []
    best_time: list[str] = []
    access_modes: list[str] = []
    access_minutes: int | None = None
    access_difficulty: int | None = None
    access_notes: str | None = None
    classification: dict[str, Any] = {}
    classified_at: datetime | None = None
    #: The video, in the two pieces it is stored as (never the whole URL, see
    #: `parse_video`). It comes out here because `PUT /spots/{id}` REPLACES the
    #: whole row: without being able to read it, the edit screen cannot send it
    #: back and fixing a typo in the name would delete the video without saying
    #: anything. It discloses nothing — the public panel already serves them.
    video_provider: str | None = None
    video_id: str | None = None
    created_at: datetime
    author: str | None = None
    #: Their public address, and only if the page really exists: it needs the
    #: switch on AND a handle chosen. Without this the sheet would link to a 404
    #: — or worse, would give away that somebody has their profile switched off.
    author_handle: str | None = None
    mine: bool = False


class SpotIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    # How you get there. It is the half of the decision the map cannot show: a
    # viewpoint 40 minutes away with the backpack is not the same plan as one you
    # park next to, and finding that out on arrival is what the community avoids.
    access_modes: list[str] = []
    access_minutes: int | None = Field(default=None, ge=0, le=600)
    access_difficulty: int | None = Field(default=None, ge=1, le=5)
    access_notes: str | None = None
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    description: str | None = None
    notes: str | None = None
    takeoff_lat: float | None = Field(default=None, ge=-90, le=90)
    takeoff_lon: float | None = Field(default=None, ge=-180, le=180)
    takeoff_flags: list[str] = []
    takeoff_notes: str | None = None
    environment: list[str] = []
    drone_types: list[str] = []
    obstacles: list[str] = []
    cautions: list[str] = []
    best_time: list[str] = []
    #: The link exactly as it is copied from the browser bar. It is NOT stored
    #: that way: `parse_video` extracts provider and id, because a stranger's URL
    #: stored whole ends up being an `<iframe src>` to wherever they like.
    video: str | None = None


class ClassificationOut(BaseModel):
    """What the alta form shows BEFORE anything is saved, so the person can see
    what we think of the point and correct the place if it is not what they
    meant."""

    difficulty: str
    reasons: list[str]
    complete: bool
    detail: dict[str, Any]
    classified_at: datetime


class AwardOut(BaseModel):
    """One line of the «cómo se suman» table, exactly as the domain pays it out.

    **No credits since #77**: the community pays out a single currency and it is
    not spent on anything. See the points header of `aerset_domain.spots`.
    """

    kind: str
    label: str
    points: int
    note: str | None


class Vocabulary(BaseModel):
    """The controlled lists, served so the web renders exactly what the API
    accepts. One source (`aerset_domain.spots`), no drift.

    **Since 2026-08-21 it is served per language, and the SLUGS never move.**
    The keys of every map below are the stored values — renaming one is a
    migration — so what the locale changes is the right-hand side and nothing
    else. That is what lets the two spot forms be served in English while the
    row they write stays byte for byte the same.
    """

    #: The language this answer is actually written in, echoed back.
    #:
    #: The shape of `waitlist.Policy.locale` and `contacto.Policy.locale`, and
    #: for a weaker reason honestly stated: a vocabulary in the wrong language is
    #: recoverable —the slug underneath is the same— while a consent sentence is
    #: not. It is echoed anyway because it costs nothing and it is the only shape
    #: that cannot lie: a locale that goes out in the query and is not honoured
    #: would paint a Spanish form under an English heading with a 200 on top.
    locale: str
    access_modes: dict[str, str]
    environment: dict[str, str]
    drone_types: dict[str, str]
    obstacles: dict[str, str]
    cautions: dict[str, str]
    best_time: dict[str, str]
    takeoff_flags: dict[str, str]
    #: What each contribution pays. It goes here for the reason the docstring
    #: gives: the studio printed its own hand-written copy of these figures, so
    #: the table people read and what is actually credited could part company
    #: with nothing failing — and somebody would have spent twenty minutes
    #: documenting an access route for points that were no longer those.
    awards: list[AwardOut]


# ─────────────────────────────────────────────────────────────── helpers ──

_PIN_COLUMNS = "id, slug, name, lat, lon, difficulty, verification, rating_avg, rating_count"

# ── The verdict is degraded HERE, when serving, and nowhere else (issue #221)
#
# The alternative was mirroring the rule in TypeScript, and it loses for a
# mechanical reason rather than a preference: **no screen reads the row**. The six
# surfaces that paint a verdict — the `/studio/volar` card, the spot sheet, the
# three MapLibre maps and an author's public page — all receive `difficulty` from
# this API, so degrading on the way out is ONE copy of the truth and zero mirrors.
# A TS mirror would be the second copy of a safety rule, of the kind that drift
# apart with no error at all — the same failure `planes.ts` has to keep tied down
# with a test because there it could not be avoided.
#
# It does not replace migration 0086 or its `CHECK` either: those repair and close
# the DATABASE, this is the belt for a row that arrives from outside the product
# (a seed, an import), which is exactly how the one that opened the issue arrived.


def _proof_projection(column: str = "classification") -> str:
    """The three marks and NOTHING else, for queries that do not carry the detail.

    `_PIN_COLUMNS` is the payload that multiplies by the number of pins, and
    `classification` holds the whole list of zones and protected areas inside —
    kilobytes per row, five hundred rows per viewport. So the map queries do not
    fetch the detail: they fetch the answer to the only question the verdict needs.

    The names come from `VERDICT_PROOF_KEYS` and are not written here: two lists
    of keys drift apart, and drifting here would degrade the entire map to
    `desconocido` without a single error.
    """
    pairs = ", ".join(f"'{key}', {column} -> '{key}'" for key in VERDICT_PROOF_KEYS)
    return f"jsonb_build_object({pairs}) AS classification_proof"


def _refuse_unproven(result: Any) -> None:
    """Writing refuses an unproven permissive verdict before touching the database.

    Today it is UNREACHABLE down this path and it is written anyway, which is the
    point: `classify_point` always leaves the three marks, so this can only fire
    the day somebody changes the classifier and drops one. That day the 0086
    `CHECK` would stop it regardless — with an `IntegrityError`, i.e. a **500 on
    the form somebody just filled in**. This turns it into a 422 that says what is
    missing. Same division of labour as RLS: the application validates and
    explains, the database refuses whatever happens.
    """
    try:
        check_storable(result.difficulty, result.detail)
    except UnprovenVerdict as exc:
        log.error("spot_verdict_unproven", difficulty=result.difficulty, error=str(exc))
        raise ValidationFailed(str(exc)) from None


def _detail_of(row: dict[str, Any]) -> Any:
    """A row's detail, whether it came whole or as the three-mark projection.

    asyncpg hands `jsonb` back as a `dict` through the ORM and as a `str` through
    `text()` depending on the path, so this normalises it in one place instead of
    repeating the `isinstance` in every route — which is where it would be
    forgotten.
    """
    detail = row.get("classification_proof")
    if detail is None:
        detail = row.get("classification")
    if isinstance(detail, str):
        try:
            detail = json.loads(detail)
        except ValueError:
            return None
    return detail


def _shown(row: dict[str, Any]) -> dict[str, Any]:
    """The row as it may be displayed: with its verdict already degraded.

    It logs when it degrades, at WARNING: after 0086 a permissive row with no
    proof can only have arrived from outside the product, so it is news and not
    noise. Without the line the degradation would be silent — correct, but
    indistinguishable from a spot that genuinely could not be checked.
    """
    data = dict(row)
    stored = data.get("difficulty")
    shown = displayable_verdict(stored, _detail_of(data))
    if shown != stored:
        log.warning(
            "spot_verdict_degraded",
            spot=str(data.get("slug") or data.get("id") or "?"),
            stored=stored,
            shown=shown,
        )
        data["difficulty"] = shown
    data.pop("classification_proof", None)
    if isinstance(data.get("classification"), dict):
        # Zone names frozen BEFORE they were cleaned of ENAIRE's markup.
        data["classification"] = clean_stored_zone_names(data["classification"])
    return data


#: Paying out a contribution. **With named notation and skipping `p_credits`**,
#: which is the detail that matters since #77 (migration 0079).
#:
#: `app_award_points` keeps its 0052 signature — it is `SECURITY DEFINER` over
#: `FORCE`d tables and rewriting it just to drop a parameter is asking the
#: repository once more for the trap that has already cost it five times — so the
#: parameter is still there with its `DEFAULT 0`. What no longer exists is the
#: way to fill it: `Award` does not have the field, the community pays out ONE
#: currency, and this template leaves no positional slot to put a number in. A
#: literal `0` repeated in seven places would be an invitation to change it.
#:
#: The `kind` is interpolated and the other values are parameterised: it is a
#: module literal (always a key of `AWARDS`), never something coming from outside.
AWARD_SQL = "SELECT app_award_points(:u, '{kind}', :p, p_spot_id => :s)"


async def _pay_review_if_due(session: AsyncSession, user_id: str, spot_id: uuid.UUID) -> None:
    """Pays `rating_given` **only to whoever was there** (issue #77).

    Putting up a star was the best-paid contribution per minute in the whole
    product: five points and a credit for one click, repeatable spot by spot
    without leaving the house, and on top of that it moved the average others use
    to decide where to drive. Now the review is paid when **both** proofs that
    somebody travelled are there: a photo of THEIRS of that spot and a written
    comment.

    The two halves are completed in either order, so this is called from rating
    **and** from uploading a photo. If it were only called on rating, whoever
    writes the review before uploading the photo would never be paid and whoever
    does it the other way round would: the order would decide the payment, which
    is arbitrary and invisible. `app_award_points` is idempotent by (user,
    milestone, spot), so calling it from both paths pays once.

    And **it is not called when it is not due**: a call with zero points would
    consume the idempotency key and leave the review, completed later, never
    paid. The milestone is paid or it is not touched.

    **Authorship is filtered by this QUERY and not by RLS.** Both tables have a
    read policy of `USING (true)` — the map is public — so the author frontier
    only covers writing. Without the `created_by = :u` and the `user_id = :u`,
    somebody else's photo would pay anybody's review: the repository's rule,
    written for `tenant_id` and holding just as well here, is that the code
    filters and RLS is the backstop, not the excuse.

    And it has to be paid with the milestone already written: the caller must
    have done their INSERT first, because what this looks at is the state of the
    database.
    """
    listo = (
        await session.execute(
            text(
                """
                SELECT EXISTS (
                    SELECT 1 FROM spot_ratings
                     WHERE spot_id = :s AND user_id = :u
                       AND coalesce(btrim(comment), '') <> ''
                ) AND EXISTS (
                    SELECT 1 FROM spot_photos
                     WHERE spot_id = :s AND created_by = :u
                )
                """
            ),
            {"s": spot_id, "u": user_id},
        )
    ).scalar_one()
    if not listo:
        return
    award = AWARDS["rating_given"]
    await session.execute(
        text(AWARD_SQL.format(kind="rating_given")),
        {"u": user_id, "p": award.points, "s": spot_id},
    )


def _video_columns(payload: SpotIn, locale: Locale) -> dict[str, str | None]:
    """Provider and id, or both NULL. The 0034 CHECK constraint demands they
    travel together, so they are resolved at once or not at all."""
    try:
        proveedor, video_id = parse_video(payload.video, locale=locale)
    except InvalidImage as e:
        raise ValidationFailed(str(e)) from None
    return {"video_provider": proveedor, "video_id": video_id}


def _validate_vocabularies(payload: SpotIn, *, locale: Locale) -> None:
    """Reject invented slugs instead of storing them.

    A typo'd term is invisible in every filter: the spot silently stops showing
    up in searches that should have found it, and nothing anywhere errors.
    """
    problems: list[str] = []
    for field_name in ("environment", "drone_types", "obstacles", "cautions", "best_time"):
        bad = unknown_terms(field_name, getattr(payload, field_name))
        if bad:
            problems.append(f"{field_name}: {', '.join(bad)}")
    bad_modes = unknown_terms("access_modes", payload.access_modes)
    if bad_modes:
        problems.append(f"access_modes: {', '.join(bad_modes)}")
    bad_flags = unknown_terms("takeoff_flags", payload.takeoff_flags)
    if bad_flags:
        problems.append(f"takeoff_flags: {', '.join(bad_flags)}")
    if problems:
        raise InvalidSpot(
            refusal("spot.unknown_values", locale, problems=" · ".join(problems)),
            code="spot.unknown_values",
        )


async def _unique_slug(session: DbSession, name: str) -> str:
    """`puerto-de-liencres`, then `puerto-de-liencres-2`…

    Two people WILL upload the same headland and both are right, so a collision
    is an ordinary event and not an error to hand back to somebody who just
    filled in a form.
    """
    base = slugify(name)[:80] or "spot"
    taken = set(
        (
            await session.execute(
                text("SELECT slug FROM spots WHERE slug = :base OR slug LIKE :like"),
                {"base": base, "like": f"{base}-%"},
            )
        )
        .scalars()
        .all()
    )
    if base not in taken:
        return base
    for n in range(2, 200):
        candidate = f"{base}-{n}"
        if candidate not in taken:
            return candidate
    return f"{base}-{uuid.uuid4().hex[:6]}"


# ───────────────────────────────────────────────────────────────── public ──


def _parse_near(near: str, served: Locale) -> tuple[float, float]:
    """`"43.46,-3.81"` into a pair, or the keyed refusal that says it was not one.

    **One parameter and not two** (`lat=`/`lon=`), because a coordinate is one
    thing: with two, «half a point» is expressible — `near_lat` with no
    `near_lon` — and every reader of this route would have to decide what that
    means. It is also the shape `search_to_fly` already refuses to grow: there
    the point IS the request, here it is an alternative to a rectangle, and an
    alternative has to be present or absent as a whole.

    Both halves fold into ONE refusal on purpose. «That is not a pair of
    numbers», «that latitude is off the planet» and «you sent a point and no
    radius» are the same instruction to whoever is holding the phone — ask again
    with a proper point — and three keys would be three sentences saying it.
    """
    parts = near.split(",")
    if len(parts) != 2:
        raise InvalidSpot(refusal("spot.bad_near", served), code="spot.bad_near")
    try:
        lat, lon = (float(part.strip()) for part in parts)
    except ValueError:
        raise InvalidSpot(refusal("spot.bad_near", served), code="spot.bad_near") from None
    # The same bounds the box parameters carry as `ge`/`le`. They are checked
    # here and not by FastAPI because this arrives as ONE string: a `Query`
    # constraint cannot see inside it.
    if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        raise InvalidSpot(refusal("spot.bad_near", served), code="spot.bad_near")
    return lat, lon


def _check_box(north: float, south: float, east: float, west: float, served: Locale) -> None:
    """The one place a viewport is refused, for both map routes (issue #299).

    `test_error_codes.py` refuses two `raise` sites under one key, and it is
    right: two copies of «what box is too wide» drift apart, and then the same
    viewport is a map on one route and a refusal on the other.
    """
    if north <= south or east <= west:
        raise InvalidSpot(refusal("spot.bad_bbox", served), code="spot.bad_bbox")
    if (north - south) > MAX_BBOX_DEGREES or (east - west) > MAX_BBOX_DEGREES:
        raise InvalidSpot(refusal("spot.zoom_in", served), code="spot.zoom_in")


def _within_circle(
    lat: float, lon: float, radius_km: float, params: dict[str, Any], *, metres: str
) -> str:
    """`ST_DWithin` over `geog`, behind a rectangle the planner CAN index (#302).

    `ST_DWithin` is what makes the answer the exact circle, and it stays. What it
    cannot do is reach an index from `aerset_app`: `spots` is under RLS and
    `ST_DWithin` is not LEAKPROOF, so the planner cannot push it below the
    policies and reads every published spot (measured, #299). So the circle is
    asked for AFTER a rectangle that contains it (`radius_box`), whose `float8`
    comparisons ARE leakproof and walk `ix_spots_lat_lon` (migration 0144): 50k
    spots, 10 km around Madrid, 85 ms → 0,5 ms. The rectangle may only be too
    WIDE, never too narrow, and where no rectangle can contain the circle (a pole,
    the antimeridian) there is none and the statement is the exact, slower one.

    The ONE place a circle over spots is written: `near=` and the «¿dónde vuelo?»
    search both call it, so the rectangle cannot be forgotten on one of them.
    `metres` names the parameter the caller already binds the radius to.
    """
    predicate = f"ST_DWithin(geog, ST_MakePoint(:lon, :lat)::geography, :{metres})"
    box = radius_box(lat, lon, radius_km)
    if box is None:
        return predicate
    params |= {
        "box_south": box.south,
        "box_north": box.north,
        "box_west": box.west,
        "box_east": box.east,
    }
    return (
        "lat BETWEEN :box_south AND :box_north AND lon BETWEEN :box_west AND :box_east "
        f"AND {predicate}"
    )


#: The header every personalisable public read carries, whoever asks.
#:
#: `Vary: Authorization` on the ANONYMOUS answer too, and that is the half that
#: matters: Cloud CDN sits in front with `USE_ORIGIN_HEADERS`, and a request that
#: carries `Authorization` is served from its cache when the stored response
#: opted in with `public` — so without this a phone's list could come back as the
#: anonymous copy somebody else warmed, with the author it blocked still in it.
#: Cloud CDN refuses to STORE a response whose `Vary` names anything outside its
#: short list (`infra/gcp/lb-cdn.sh`), so these answers stop being cached at the
#: edge at all. Nothing of ours read them there: the web asks the API inside the
#: cluster and caches its OWN proxy answer, which never varies (it forwards no
#: credential, `pages/api/spots.ts`).
VIEWER_VARY = "Authorization"

#: What a personalised answer is: this person's, now, and nobody else's.
PERSONAL_CACHE = "private, no-store"


async def _bind_viewer(session: AsyncSession, viewer: Principal | None) -> None:
    """Who the community's RESTRICTIVE policies are evaluated for (0121).

    `None` is the public map, exactly as before: an empty `app.user_id`, in which
    no block applies. A viewer is the person holding the bearer, and their blocks
    are what the six `*_block` policies subtract — from this read and from every
    reader written next month, which is why the effect is not a `WHERE` here.
    """
    await set_user_context(session, viewer.user_id if viewer else None)


def _answer_for(response: Response, viewer: Principal | None, *, shared: str | None) -> None:
    """The cache headers of a public community read, in ONE place.

    Anonymous → `shared` (or nothing, which is what these routes sent before);
    with a viewer → `private, no-store`, because the answer is filtered by that
    person's blocks and must never reach anybody else from any cache, nor reach
    them from a copy stored before they blocked someone.
    """
    response.headers["Vary"] = VIEWER_VARY
    if viewer is not None:
        response.headers["Cache-Control"] = PERSONAL_CACHE
    elif shared is not None:
        response.headers["Cache-Control"] = shared


@router.get("/public/spots", response_model=list[SpotPin])
async def public_spots(
    response: Response,
    session: DbSession,
    viewer: ViewerPrincipal,
    north: float | None = Query(default=None, ge=-90, le=90),
    south: float | None = Query(default=None, ge=-90, le=90),
    east: float | None = Query(default=None, ge=-180, le=180),
    west: float | None = Query(default=None, ge=-180, le=180),
    near: str | None = Query(
        default=None,
        description="`lat,lon` in decimal degrees. With `radius_km`, replaces the box.",
    ),
    #: **`MAX_RADIO_KM` and NOT a ceiling of this route's own** (wave 70).
    #: `aerset_domain.spots` has answered «how far is near me» since
    #: `search_to_fly` existed —150 km, «beyond it, it stops being *near my
    #: city* and the result fills up with places nobody is going to drive
    #: to»— and this route asks the same question. A second constant here
    #: would have been a second product decision about the same distance, and
    #: the first draft of this route had one: `MAX_RADIUS_KM`, one letter away
    #: from the name above and ten times its value.
    radius_km: float | None = Query(default=None, gt=0, le=MAX_RADIO_KM),
    difficulty: str | None = None,
    drone_type: str | None = None,
    locale: str = DEFAULT_LOCALE,
) -> list[SpotPin]:
    """Pins inside the viewport, **or** within a radius of a point.

    The RLS context is bound EXPLICITLY, to the viewer or to nobody — see
    `community.context`: on a pooled connection, not setting it would inherit
    whoever used it last. With a viewer the authors they blocked are not here
    (the module docstring), and the answer is theirs alone (`_answer_for`).

    **`locale` is a query parameter for the same reason `vocabulary`'s is**
    (issue #226): it is the PAGE speaking and never `Accept-Language`, and
    `route_locale` folds anything we do not serve to Spanish in silence, because
    what arrives here is a query string on a sessionless public route and a line
    at ERROR per request would be a switch for filling the error log. Every
    refusal below is read by somebody looking at the public map, who has no
    credential for the API to have learnt a language from.

    ## The second door, and why the first one did not change (wave 70)

    `near=lat,lon&radius_km=` was asked for by the phone, which had been drawing
    a box around itself and sorting the answer in JavaScript — two
    approximations of a thing PostGIS already answers exactly, over a column
    (`spots.geog`) that has been generated and GIST-indexed since 0029 for
    precisely this.

    **The four box parameters became OPTIONAL and nothing else moved.** That is
    additive by the contract's rule: a client that has always sent the four
    still sends them and gets byte-identical rows, in the same order, from the
    same statement. What it buys is that «no box» is now expressible, which is
    what a request that brings a point instead needs to be able to say.

    **The two doors are exclusive and the third case is a refusal rather than a
    guess.** A request carrying both would have to be answered by picking one,
    and whichever this file picked would be a rule nobody reading the call site
    could see. A request carrying neither is `spot.bad_bbox`, because a listing
    of every spot on earth is the answer this route has never given.

    **`ORDER BY distance_km` and NOT the box's popularity order.** They are
    different questions: a rectangle is «what is worth seeing here», and a radius
    is «what is near me», where the nearest is the point of asking. It is also
    what makes `MAX_PINS` mean something on this path — truncating a
    distance-sorted list drops the far ones, and truncating a popularity-sorted
    one drops whatever happens to fall off the end.
    """
    served = route_locale(locale)
    box = (north, south, east, west)
    a_box = any(value is not None for value in box)
    #: The point, once it is known to be one. `None` all the way down the box
    #: path, which is what the statement below branches on — never `a_point`,
    #: which only says that SOMETHING about a point arrived.
    point: tuple[float, float] | None = None

    if (near is not None or radius_km is not None) and a_box:
        raise InvalidSpot(refusal("spot.bad_near", served), code="spot.bad_near")

    if near is not None or radius_km is not None:
        if near is None or radius_km is None:
            # Half a request. `spot.bad_near` and not a 422 from FastAPI,
            # because neither parameter is wrong on its own — what is wrong
            # is that only one of them came.
            raise InvalidSpot(refusal("spot.bad_near", served), code="spot.bad_near")
        point = _parse_near(near, served)
    else:
        if not all(value is not None for value in box):
            raise InvalidSpot(refusal("spot.bad_bbox", served), code="spot.bad_bbox")
        assert north is not None and south is not None  # narrowed by the line above
        assert east is not None and west is not None
        _check_box(north, south, east, west, served)

    await _bind_viewer(session, viewer)

    filters = ""
    params: dict[str, Any] = {"limit": MAX_PINS}
    if difficulty:
        filters += " AND difficulty = :difficulty"
        params["difficulty"] = difficulty
    if drone_type:
        filters += " AND :drone_type = ANY(drone_types)"
        params["drone_type"] = drone_type

    if point is not None and radius_km is not None:
        # `point is not None` is what says the radius path was taken, so the
        # coordinates are read from it rather than parsed a second time — and
        # `radius_km` is re-stated beside it because the two travel together and
        # the branch above is what guarantees it, which a reader should not have
        # to reconstruct.
        lat, lon = point
        params |= {"lat": lat, "lon": lon, "metres": radius_km * 1000}
        within = _within_circle(lat, lon, radius_km, params, metres="metres")
        statement = f"""
                SELECT {_PIN_COLUMNS}, {_proof_projection()},
                       ST_Distance(geog, ST_MakePoint(:lon, :lat)::geography) / 1000.0
                           AS distance_km
                FROM spots
                WHERE {within}
                  AND status = 'published'
                  {filters}
                ORDER BY distance_km
                LIMIT :limit
                """
    else:
        params |= {"north": north, "south": south, "east": east, "west": west}
        statement = f"""
                SELECT {_PIN_COLUMNS}, {_proof_projection()}
                FROM spots
                WHERE lat BETWEEN :south AND :north
                  AND lon BETWEEN :west AND :east
                  AND status = 'published'
                  {filters}
                ORDER BY rating_count DESC, created_at DESC
                LIMIT :limit
                """

    rows = ((await session.execute(text(statement), params)).mappings()).all()
    # The `difficulty = :difficulty` filter above still looks at what is STORED,
    # and that is correct: degrading only ever moves permissive → `desconocido`,
    # never towards a graver verdict, so whoever filters by `restringido` sees
    # exactly the same pins. What can happen is that whoever filters by `libre`
    # gets a pin painted «Sin comprobar» — show less, never something different,
    # and hiding it would make a spot vanish off the map without saying so.
    _answer_for(response, viewer, shared=None)
    return [SpotPin(**_shown(row)) for row in rows]


#: The CEILING of the map route (issue #299), and it is not the old 500.
#:
#: The 500 of `MAX_PINS` was a DOM budget: every pin was an `<img>` the browser
#: repositioned on every frame. Since the maps cluster on the GPU that budget is
#: gone, and what is left to bound is the database and the wire. Measured on
#: 2026-09-23 on the ephemeral database with 50,000 synthetic spots, the
#: whole-Spain box holding 46,467 of them (`aerset_app`, RLS on, `jit` off):
#:
#:   rows      fetch (unordered)   raw JSON   gzip
#:   10,000    25 ms               668 KB     142 KB
#:   20,000    54 ms               1.3 MB     284 KB
#:   46,467    134 ms              3.1 MB     660 KB
#:
#: 20,000 keeps the worst answer under 300 KB on the wire and inside ~60 ms of
#: database, and no box below the national view reaches it at that density (a
#: province holds 5,473). It is written HERE and not in `rate_limits.py`
#: because it bounds one answer's size, not how often anyone may ask.
MAP_CEILING = 20_000

#: The columns of `SpotMapOut.rows`, in order. A map needs exactly these: the
#: slug keys a pin and opens its card, the name is the hover title and the
#: list's label, and the verdict names the pin drawing. Verification, rating and
#: everything else come with the card (`/public/spots/{slug}/panel`).
MAP_COLUMNS: tuple[str, ...] = ("slug", "name", "lon", "lat", "verdict")

#: Five decimals of a degree is ~1.1 m, finer than the pin drawn over it.
MAP_DECIMALS = 5

#: The anonymous map's freshness: a pin somebody just added shows within half a
#: minute. A viewer's map is never shared (`_answer_for`).
MAP_CACHE = "public, max-age=30"


class SpotMapOut(BaseModel):
    """The spots of a viewport, COMPACT, for the clustered maps (issue #299).

    Rows of five values instead of objects of ten keys: at 46k spots that is
    3.1 MB against 10.7 MB raw, 660 KB against 1.7 MB gzipped (measured with
    `MAP_CEILING`). The field names travel ONCE, in `columns`, and a client reads
    rows by position — `test_spot_map_route.py` pins the order.

    `capped` is true only when the box held more than `ceiling` spots; the map
    then shows the `ceiling` most rated and SAYS so. `count` is what came, never
    an estimate of what is there.
    """

    columns: list[str]
    rows: list[tuple[str, str, float, float, str]]
    count: int
    ceiling: int
    capped: bool


@router.get("/public/spots/map", response_model=SpotMapOut)
async def public_spot_map(
    response: Response,
    session: DbSession,
    viewer: ViewerPrincipal,
    north: float = Query(ge=-90, le=90),
    south: float = Query(ge=-90, le=90),
    east: float = Query(ge=-180, le=180),
    west: float = Query(ge=-180, le=180),
    difficulty: str | None = None,
    drone_type: str | None = None,
    locale: str = DEFAULT_LOCALE,
) -> SpotMapOut:
    """Every published spot inside the viewport, up to `MAP_CEILING`.

    **A second route and not a `format=` on `/public/spots`**, because that one
    has readers that are not these maps — the phone's list around it, its
    OpenAPI client and the `near=` path — and its 500 and its object shape are
    part of their contract. This one serves the web maps only.

    ## Which index it uses, and why it is not the spatial one (measured)

    `ix_spots_geog` cannot serve a query from `aerset_app`: `spots` is under
    RLS, and PostgreSQL only pushes a user predicate below the policies when its
    operator is LEAKPROOF. Neither `&&` nor `ST_DWithin` over `geography` is, so
    with RLS on the planner cannot reach it whatever the box. The `float8`
    comparisons of `lat BETWEEN … AND lon BETWEEN …` ARE leakproof, and since
    migration 0144 they walk the B-tree `ix_spots_lat_lon`: 50k spots, a city box
    7,97 → 0,35 ms, a province 12,03 → 6,20 ms, and the whole of Spain unchanged
    (~46 ms), because reading most of a table is what a sequential scan is for.
    The statement stays on `lat`/`lon`, exact for a box that does not cross the
    antimeridian (the box refuses one that does).

    ## `jit` off, for this statement

    The planner prices the policies' subplans at ~425k per scan and turns JIT on,
    which spent 8 to 10 ms compiling for a 7 ms query. `SET LOCAL` lives and dies
    with this request's transaction.

    ## Ordered only when it matters

    Unordered with `LIMIT ceiling + 1` first: at the whole-Spain box sorting the
    46k rows cost ~80 ms more than fetching them. Only when that overflows is the
    box asked again, most rated first, which is the same order `/public/spots`
    truncates by.
    """
    served = route_locale(locale)
    _check_box(north, south, east, west, served)

    await _bind_viewer(session, viewer)
    await session.execute(text("SET LOCAL jit = off"))

    filters = ""
    params: dict[str, Any] = {
        "north": north,
        "south": south,
        "east": east,
        "west": west,
        "decimals": MAP_DECIMALS,
    }
    if difficulty:
        filters += " AND difficulty = :difficulty"
        params["difficulty"] = difficulty
    if drone_type:
        filters += " AND :drone_type = ANY(drone_types)"
        params["drone_type"] = drone_type

    def statement(order: str) -> str:
        return f"""
            SELECT slug, name,
                   round(lon::numeric, :decimals)::float8 AS lon,
                   round(lat::numeric, :decimals)::float8 AS lat,
                   difficulty, {_proof_projection()}
            FROM spots
            WHERE lat BETWEEN :south AND :north
              AND lon BETWEEN :west AND :east
              AND status = 'published'
              {filters}
            {order}
            LIMIT :limit
            """

    rows = (
        (await session.execute(text(statement("")), params | {"limit": MAP_CEILING + 1}))
        .mappings()
        .all()
    )
    capped = len(rows) > MAP_CEILING
    if capped:
        rows = (
            (
                await session.execute(
                    text(statement("ORDER BY rating_count DESC, created_at DESC")),
                    params | {"limit": MAP_CEILING},
                )
            )
            .mappings()
            .all()
        )
        log.info("spot_map_capped", ceiling=MAP_CEILING, box=[north, south, east, west])

    shown = [_shown(row) for row in rows]
    # The same freshness the web proxy promises (`pages/api/spots.ts`): a pin
    # somebody just added shows within half a minute. Only for nobody: a viewer's
    # map is filtered by their blocks (`_answer_for`).
    _answer_for(response, viewer, shared=MAP_CACHE)
    return SpotMapOut(
        columns=list(MAP_COLUMNS),
        rows=[(r["slug"], r["name"], r["lon"], r["lat"], r["difficulty"]) for r in shown],
        count=len(shown),
        ceiling=MAP_CEILING,
        capped=capped,
    )


class AuthorSpot(BaseModel):
    """One of their spots, exactly as it is shown on their page. Just enough to
    decide whether to go in: the full sheet still asks for an account."""

    slug: str
    name: str
    difficulty: str
    verification: str
    rating_avg: float | None
    rating_count: int
    created_at: datetime


class AuthorOut(BaseModel):
    handle: str
    display_name: str
    bio: str | None
    level_name: str
    points_total: int
    member_since: datetime | None
    spots: list[AuthorSpot]


@router.get("/public/spots/authors/{handle}", response_model=AuthorOut)
async def public_author(
    handle: str, response: Response, session: DbSession, viewer: ViewerPrincipal
) -> AuthorOut:
    """Somebody's page, served to whoever has not signed in.

    ## The three conditions, and why all three give the SAME 404

    There is a page if that person chose an address, chose a handle and turned
    the switch on. If any of the three is missing this answers 404 and not 403: a
    403 would confirm that the account exists and that its profile is switched
    off, and that is already information about somebody who has explicitly asked
    not to appear. «Aquí no hay nada» is the only answer that does not give the
    decision away.

    ## What does NOT come out

    Not the email, not the account name, not the organisation. The level and the
    points do, which are the reputation that gives the page its point — and since
    #77 they are also all there is: no wallet is left to show.

    The spots come out through RLS, which already limits to `status = 'published'`
    when there is no session — not through a WHERE the next refactor could lose.
    """
    from aerset_domain.spots import level_for

    # Bound explicitly and never left to whatever the pooled connection carried:
    # «no hay sesión» is a REAL state here (`community/context.py`) and it is the
    # one in which no block applies. With a viewer, their blocks apply: the page of
    # somebody they blocked is the same 404 as a page that does not exist — no
    # oracle, the rule of 0121.
    await _bind_viewer(session, viewer)

    row = (
        (
            await session.execute(
                text(
                    """
                SELECT p.handle, p.display_name, p.bio, p.points_total, p.created_at,
                       p.user_id
                FROM community_profile p
                WHERE lower(p.handle) = lower(:h)
                  AND p.public_profile
                  AND p.display_name IS NOT NULL AND p.display_name <> ''
                """
                ),
                {"h": handle},
            )
        )
        .mappings()
        .first()
    )
    if not row:
        raise NotFoundError("Autor", handle)

    spots = (
        (
            await session.execute(
                text(
                    f"""
                SELECT slug, name, difficulty, verification, rating_avg, rating_count,
                       created_at, {_proof_projection()}
                FROM spots
                WHERE created_by = :u
                  AND status = 'published'
                ORDER BY created_at DESC
                LIMIT 100
                """
                ),
                {"u": row["user_id"]},
            )
        )
        .mappings()
        .all()
    )

    _, level = level_for(row["points_total"])
    _answer_for(response, viewer, shared=None)
    return AuthorOut(
        handle=row["handle"],
        display_name=row["display_name"],
        bio=row["bio"] or None,
        level_name=level,
        points_total=row["points_total"],
        member_since=row["created_at"],
        spots=[AuthorSpot(**_shown(s)) for s in spots],
    )


@router.get("/public/spots/vocabulary", response_model=Vocabulary)
async def vocabulary(locale: str = DEFAULT_LOCALE) -> Vocabulary:
    """The controlled lists and the awards table, in one language.

    ## `locale` is a query parameter and not a header, and that is the rule

    It is the PAGE speaking, not the browser: `/studio/spots/nuevo` knows which
    language it is painting —it read it from the session— and says so. The
    `Accept-Language` header says what somebody's browser was configured with
    years ago, possibly in another country, and honouring it here would put the
    checkbox labels in a different language from the heading above them. Same
    line `route_locale` already draws for the two public forms (appendix F5).

    `route_locale` folds anything we do not serve to Spanish **in silence**: what
    arrives here is a query string on a sessionless public route, so a line at
    ERROR per request would be a switch for filling the error log. The answer
    carries the locale it actually served, so the silence is visible to the page
    rather than to nobody.
    """
    served = route_locale(locale)
    return Vocabulary(
        locale=served,
        **vocabularies_in(served),
        awards=[
            AwardOut(
                kind=kind,
                label=award_copy_in(kind, served)[0],
                points=award.points,
                note=award_copy_in(kind, served)[1],
            )
            # Most to least: whoever looks at this table is deciding what to
            # spend their time on, so what pays most goes on top. The ORDER is
            # the points and never the label, so it does not move with the
            # language — somebody comparing the two versions is comparing rows.
            for kind, award in sorted(AWARDS.items(), key=lambda item: item[1].points, reverse=True)
        ],
    )


# ────────────────────────────────────────────────────────── with session ──


@router.get("/spots/classify", response_model=ClassificationOut)
async def classify(
    session: DbSession,
    principal: CurrentPrincipal,
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
) -> ClassificationOut:
    """What we make of a point, before anything is stored.

    Behind a session because it costs a call to ENAIRE: unauthenticated, this
    endpoint would be a free proxy to somebody else's ArcGIS.
    """
    result = await classify_point(session, lat, lon, tenant_id=principal.tenant_id)
    return ClassificationOut(
        difficulty=result.difficulty,
        reasons=result.verdict.reasons,
        complete=result.verdict.complete,
        detail=result.detail,
        classified_at=result.classified_at,
    )


# **THIS BLOCK GOES BEFORE `/spots/{slug}` AND THAT IS NOT COSMETIC.** FastAPI
# matches in DEFINITION order, so a literal route declared after a parameterised
# one on the same prefix is never reached: `GET /v1/spots/suggestions` would be
# answered by `spot_detail` with `slug="suggestions"` — a 404 for a route that
# exists, with nothing anywhere going red, because `/spots/{slug}` is a perfectly
# good match. **There is no guard for this in the tree**, and saying so is the
# point: what keeps it right is this comment and
# `test_spot_suggestions_route.py::test_the_literal_route_is_reachable`, which
# drives the address rather than reading the file.
# --------------------------------------------------------------------------
# «Sitios donde ya vuelas» — the suggestion, computed live
# --------------------------------------------------------------------------
#
# The other end of `aerset_worker.jobs.spot_suggestions`. That one runs weekly
# and leaves a notice on somebody's bell; this one answers the same question for
# the screen, **right now and over the same rows**, because a strip that painted a
# week-old snapshot would keep offering a place the person created a spot for five
# minutes ago.
#
# **The two are the same statement because they call the same function.** What is
# not shared is the SQL — `apps/api` and `apps/worker` do not import each other
# (the first hard rule) and `packages/shared-domain` holds no SQL — so the four
# queries are written twice and CROSSED as text by
# `packages/shared-domain/tests/test_spot_suggestions_wire.py`, which is this
# repository's answer wherever one fact has to live in two files that cannot see
# each other (`test_brand.py` against `global.css`, `test_plan_limits_web.py`
# against `planes.ts`).
#
# **Nothing here says a word about the place.** No zone, no aerodrome, no
# protected area and no verdict: what is served is a count of this studio's own
# rows. The airspace is classified when — and only when — somebody actually
# creates the spot, which is the opt-in. See the domain module's header.


class SpotSuggestionOut(BaseModel):
    """One field this studio flies from that is not on any map yet."""

    #: The `dedupe_key` of the notice this field produces, and the address of the
    #: dismiss route. It carries the centroid so the two ends can match a group
    #: computed now against a notice written a week ago — see `site_key`.
    key: str
    lat: float
    lon: float
    flights: int
    days: int
    first_flown_on: date
    last_flown_on: date
    #: Above the TAKE-OFF point and not above sea level (migration 0062). `None`
    #: when none of those flights carries one, which is a fact about the records.
    max_altitude_m: int | None = None
    #: «Municipio (Provincia)», for the name the upload form is prefilled with.
    #: `None` is normal: IGN did not answer, or the point is outside Spain.
    place: str | None = None
    #: The weekly sweep has already put this field on this person's bell. **Since
    #: migration 0117 this is NOT a condition for silencing anything**: the
    #: silence has a row of its own (`spot_suggestion_dismissals`), so «no
    #: sugerir» works on a field the sweep has not reached yet. It still travels
    #: because «this was announced» is a true and useful fact about a suggestion —
    #: it is what tells «I already read about this one» apart from «this is new».
    announced: bool = False


class SpotSuggestionDismissed(BaseModel):
    """What `dismiss` did, and it is a pair on purpose.

    `dismissed` says the silence is now on record; `announced` says whether there
    was also a bell to mark read. **The two stopped being cause and effect in
    migration 0117**: before it, a field the weekly sweep had not reached had no
    row to write on, so `dismissed` could only be `false` and the screen had to
    say so in a sentence. Now `dismissed` is `true` whenever the person asked for
    it, and `announced` is kept because it is a different fact — it is what lets
    the screen tell «I already had a notice about this» apart from «this one is
    new», which read identically as a bare `false`.
    """

    dismissed: bool
    announced: bool


#: This studio's take-off points inside the window. **Crossed with
#: `aerset_worker.jobs.spot_suggestions._TAKEOFFS`**; see the block above.
_TAKEOFFS = """
SELECT f.flown_on, f.home_lat, f.home_lon, f.max_altitude_m, f.pilot_name
  FROM flights f
 WHERE f.tenant_id = :tenant
   AND f.home_lat IS NOT NULL
   AND f.home_lon IS NOT NULL
   AND f.flown_on BETWEEN :since AND :until
"""

#: Crossed with the worker's `_LOCATIONS`.
_STUDIO_LOCATIONS = """
SELECT l.lat, l.lon
  FROM locations l
 WHERE l.tenant_id = :tenant
   AND l.lat IS NOT NULL
   AND l.lon IS NOT NULL
"""

#: Crossed with the worker's `_NEARBY_SPOTS`. No `WHERE status` here either: the
#: policy `spots_lectura` is what draws the «published OR mine» line, and a `WHERE`
#: would be a second, weaker copy of it.
_NEARBY_SPOTS = """
SELECT s.lat, s.lon
  FROM spots s
 WHERE s.lat BETWEEN :south AND :north
   AND s.lon BETWEEN :west AND :east
"""

#: The notices this person already has for this family, and whether they read them.
#: RLS (`user_notifications_propios`) restricts it to their own, so there is no
#: `WHERE user_id` — and `set_user_context` above is what makes that true rather
#: than empty.
_MY_NOTICES = """
SELECT n.dedupe_key, n.read_at IS NOT NULL AS dismissed
  FROM user_notifications n
 WHERE n.kind = :kind
"""

#: Marking the bell read is HALF of what «no sugerir» writes, and it is the half
#: that only exists once the weekly sweep has announced the field (migration 0099
#: grants the app role `SELECT` and `UPDATE` and nothing else). The
#: `read_at IS NULL` makes it report honestly on a second press instead of moving
#: the timestamp.
_DISMISS = """
UPDATE user_notifications
   SET read_at = now()
 WHERE kind = :kind
   AND dedupe_key = :key
   AND read_at IS NULL
RETURNING id
"""

#: The other half, and the one that does not depend on anything having been
#: announced (migration 0117). Read under BOTH contexts — the route sets the
#: tenant and then `set_user_context` — because the policy asks for the two: the
#: same person in two studios is being suggested two different sets of fields.
_MY_SILENCES = """
SELECT d.key
  FROM spot_suggestion_dismissals d
"""

#: `ON CONFLICT DO NOTHING` and not an `UPDATE`: a silence is written once and
#: read for ever, so a second press changes nothing and says so. The app role has
#: no `UPDATE` and no `DELETE` on this table (migration 0117), so this is the only
#: shape it could take anyway.
_SILENCE = """
INSERT INTO spot_suggestion_dismissals (tenant_id, user_id, key)
VALUES (:tenant, :user, :key)
ON CONFLICT DO NOTHING
"""


async def _studio_sites(session: AsyncSession, principal: Principal) -> list[RepeatedSite]:
    """The fields this studio flies from, computed over today's rows.

    The tenant context is already set by `current_principal`; `app.user_id` is not,
    and without it the spot query returns only the published ones — which would be
    a narrower answer than the worker's, silently. `set_user_context` is called by
    the route before this runs.
    """
    today = date.today()
    since = today.fromordinal(today.toordinal() - WINDOW_DAYS)
    rows = (
        (
            await session.execute(
                text(_TAKEOFFS),
                {"tenant": principal.tenant_id, "since": since, "until": today},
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
    if not points:
        return []

    known = [
        KnownPlace(lat=float(row["lat"]), lon=float(row["lon"]), radius_m=KNOWN_LOCATION_RADIUS_M)
        for row in (
            await session.execute(text(_STUDIO_LOCATIONS), {"tenant": principal.tenant_id})
        ).mappings()
    ]
    lats = [point.lat for point in points]
    lons = [point.lon for point in points]
    spots = (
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
        for row in spots
    )
    return repeated_sites(points, known=known)


@router.get("/spots/suggestions", response_model=list[SpotSuggestionOut])
async def spot_suggestions(
    session: DbSession, principal: CurrentPrincipal
) -> list[SpotSuggestionOut]:
    """Places this studio already flies from and nobody has put on the map.

    Computed live rather than read off the notices, so a spot created a minute ago
    removes its suggestion on the next load — the worker runs weekly and its rows
    would be a week-old snapshot of a question whose answer moves.

    **The silence is read from TWO places and they are not the same fact.**
    `spot_suggestion_dismissals` (migration 0117) is the row «no me lo vuelvas a
    sugerir» writes, and it exists whether or not the weekly sweep has announced
    the field; the `read_at` of the person's own bell is what wave 64c had to use
    instead, and it is still honoured, because marking that notice read from the
    bell itself has always meant the same thing and the rows written that way are
    real. Either one hides the field for good. `announced` stops being a condition
    for anything and goes on travelling as what it is: whether there was a notice.

    The place name is a COURTESY and never a fact about the spot: it comes from
    `reverse_geocode`, which is the same door the flight importer uses (issue #243)
    and which never raises — a slow third party costs the strip a name, not a load.
    """
    await set_user_context(session, principal.user_id)
    sites = await _studio_sites(session, principal)
    if not sites:
        return []

    notices = {
        row["dedupe_key"]: bool(row["dismissed"])
        for row in (await session.execute(text(_MY_NOTICES), {"kind": NOTICE_KIND})).mappings()
    }
    silenced = {row["key"] for row in (await session.execute(text(_MY_SILENCES))).mappings()}

    found: list[SpotSuggestionOut] = []
    for site in sites:
        if site.key in silenced or notices.get(site.key) is True:
            continue
        found.append(
            SpotSuggestionOut(
                key=site.key,
                lat=site.lat,
                lon=site.lon,
                flights=site.flights,
                days=site.days,
                first_flown_on=site.first_flown_on,
                last_flown_on=site.last_flown_on,
                max_altitude_m=site.max_altitude_m,
                place=await reverse_geocode((site.lat, site.lon)),
                announced=site.key in notices,
            )
        )
    return found


@router.post("/spots/suggestions/{key}/dismiss", response_model=SpotSuggestionDismissed)
async def dismiss_spot_suggestion(
    key: str, session: DbSession, principal: CurrentPrincipal
) -> SpotSuggestionDismissed:
    """«No sugerir»: write the silence, and mark the bell read if there is one.

    **Two writes and only the first one always happens** (migration 0117). The
    silence is a row of `spot_suggestion_dismissals`, keyed by (studio, person,
    field), so it works on a field the weekly sweep has not announced yet — which
    is what wave 64c could not do and had to say out loud on the screen. The
    second is the `read_at` of this person's own notice, kept because that notice
    is real and a bell that stays unread about a field nobody will be suggested
    again is a badge that lies.

    **A `POST` and never a `GET`**: mail scanners follow links, and here a robot's
    click would silence a suggestion its owner never saw. Same asymmetry the
    waiting list already writes down.

    `announced: false` is a real answer and not a failure — the sweep has not
    reached this field yet — and it no longer stops anything: `dismissed` comes
    back `true` because the silence was written. It stays a 200 rather than a 404
    for the reason it always was: the suggestion the caller named does exist.
    """
    if not is_site_key(key):
        raise InvalidSpot(
            refusal("spot.not_a_suggestion", principal.locale), code="spot.not_a_suggestion"
        )
    await set_user_context(session, principal.user_id)
    announced = (
        await session.execute(
            text("SELECT 1 FROM user_notifications WHERE kind = :kind AND dedupe_key = :key"),
            {"kind": NOTICE_KIND, "key": key},
        )
    ).first() is not None
    await session.execute(text(_DISMISS), {"kind": NOTICE_KIND, "key": key})
    # The silence goes last so a failure to mark the bell cannot leave a field
    # silenced with its notice still unread — the two are one transaction, and
    # this order is the one whose partial state is the harmless one.
    await session.execute(
        text(_SILENCE),
        {"tenant": principal.tenant_id, "user": principal.user_id, "key": key},
    )
    return SpotSuggestionDismissed(dismissed=True, announced=announced)


# ---------------------------------------------------------------------------
# Blocking a community member (App Review guideline 1.2, migration 0121)
#
# **These three routes are declared BEFORE `GET /spots/{slug}`, and the order is
# load-bearing.** FastAPI matches in declaration order, so with them further
# down `GET /v1/spots/blocks` is swallowed by the sheet's own route — the slug
# «blocks» does not exist, so it answers 404 and the screen that exists to UNDO
# a block never loads. Measured, not feared: that is exactly what it did the
# first time this file was run.
# ---------------------------------------------------------------------------


class BlockIn(BaseModel):
    """Who to block, named the way THIS API names people.

    The encargo asked for `{user}`. There is no user id in this API to put
    there — `SpotDetail.author_handle` is deliberately `None` for anybody with
    their public profile switched off, and those people can be blocked too. So
    the referent is either the spot whose author is being blocked (which is
    where the button lives, beside «Denunciar») or a public handle (the author
    page). Exactly one, and naming neither is a refusal rather than a guess.
    """

    #: The slug of a spot. Its AUTHOR is the person blocked.
    spot: str | None = None
    #: A public handle, `/u/<handle>`.
    handle: str | None = None


class BlockOut(BaseModel):
    """One row of «who have I blocked», as the unblock screen needs it.

    The `id` is the handle-less handle: unblocking is
    `DELETE /v1/spots/blocks/{id}`, so somebody with no public profile can be
    let back in.
    """

    id: uuid.UUID
    #: Their public address, and only if the page really exists — the same rule
    #: `SpotDetail.author_handle` follows.
    handle: str | None = None
    #: How they sign, falling back to the account name, exactly as the sheet
    #: shows them. It is what the blocker saw when they pressed the button.
    name: str | None = None
    created_at: datetime


class BlocksPage(BaseModel):
    items: list[BlockOut]


async def _my_blocks(session: AsyncSession) -> list[BlockOut]:
    """The caller's own list, through the definer of migration 0121.

    It cannot be a plain query and that is the feature biting its own tail:
    `community_profile_block` hides a blocked person's profile FROM THE BLOCKER,
    so a `LEFT JOIN community_profile` here would return the one screen whose
    job is to undo a block with no name and no handle on it. The function takes
    no argument and filters on `app_current_user()` inside.
    """
    rows = (await session.execute(text("SELECT * FROM app_community_blocks()"))).mappings().all()
    return [BlockOut(**row) for row in rows]


@router.get("/spots/blocks", response_model=BlocksPage)
async def my_blocks(session: DbSession, principal: CurrentPrincipal) -> BlocksPage:
    """Who this person has blocked, newest first.

    Nobody else can read this list — `community_blocks` is readable only by its
    own author (0121), which is the whole privacy argument of the feature. The
    blocked person is never told.
    """
    await set_user_context(session, principal.user_id)
    await _charge_block_bucket(session, principal)
    return BlocksPage(items=await _my_blocks(session))


async def _charge_block_bucket(session: AsyncSession, principal: Principal) -> None:
    """One bucket for the three routes of one screen.

    Separating them would give three counters nobody could interpret; the list
    is in because it is the one an app repaints. It CUTS, and cutting here costs
    a retry of a button — never a report, which the guideline asks to keep
    immediate and which carries no limit at all.
    """
    hit = await hit_limit(session, BLOCK_A_MEMBER, principal.user_id)
    if hit.exceeded:
        note_excess(hit)
        raise RateCapped(
            refusal("rate.block_people", principal.locale, seconds=hit.reset_seconds),
            code="rate.block_people",
            retry_after=hit.reset_seconds,
            limit=hit.limit.limit,
        )


@router.post("/spots/blocks", response_model=BlockOut, status_code=201)
async def block_member(
    payload: BlockIn, session: DbSession, principal: CurrentPrincipal
) -> BlockOut:
    """Stop seeing what this person publishes.

    App Review guideline 1.2 asks an app with user-generated content for a way
    to block abusive users. What it does is in migration 0121 and it is not a
    `WHERE` in this route: their spots, photos, tracks, ratings, community
    profile and job adverts stop existing for the blocker through a RESTRICTIVE
    policy, so every reader is covered, including the ones written next month.

    **One direction, and no oracle.** The blocked person's map does not change,
    they are not told, and nothing in any response says a block exists. Blocking
    is reversible — that is what `DELETE` is for — and REPORTING stays exactly
    where it was, immediate and one press, because a report is what makes
    somebody else's problem stop too.
    """
    await set_user_context(session, principal.user_id)

    named = [value for value in (payload.spot, payload.handle) if value]
    if len(named) != 1:
        raise InvalidBlock(refusal("block.name_one", principal.locale), code="block.name_one")

    # Through `app_block_target` (0121, §3 bis point 5) and NOT a plain lookup:
    # the moment a block lands, the slug and the handle that named the person
    # resolve through the very policies this feature narrowed, so a plain query
    # answers 404 on the SECOND press — over a spot somebody is looking at. The
    # door steps around the block and around nothing else, and what it returns
    # never reaches a response.
    target = (
        await session.execute(
            text("SELECT app_block_target(:s, :h)"),
            {"s": payload.spot, "h": payload.handle},
        )
    ).scalar_one()

    if target is None:
        # 404 and never a refusal that names the referent: the public author page
        # already answers 404 for «does not exist», «profile off» and «no handle»
        # alike, and the sheet already 404s for a spot that is not published. This
        # opens no oracle either of them did not have.
        raise NotFoundError(
            "Spot" if payload.spot else "Autor", str(payload.spot or payload.handle)
        )

    if target == "":
        # `spots.created_by` is `ON DELETE SET NULL`: the account is gone and
        # there is nobody left to block. Said out loud rather than answering 404,
        # because the spot is right there on the screen.
        raise InvalidBlock(
            refusal("block.nobody_to_block", principal.locale),
            code="block.nobody_to_block",
        )

    if target == principal.user_id:
        # The database says no too (`ck_community_blocks_not_yourself`). This is
        # the sentence; that is the boundary.
        raise InvalidBlock(refusal("block.yourself", principal.locale), code="block.yourself")

    await _charge_block_bucket(session, principal)

    # Pressing twice is ONE block, answered the same way. A 409 here would be a
    # second device telling somebody their block did not work.
    await session.execute(
        text(
            """
            INSERT INTO community_blocks (blocker_user_id, blocked_user_id)
            VALUES (:me, :them)
            ON CONFLICT (blocker_user_id, blocked_user_id) DO NOTHING
            """
        ),
        {"me": principal.user_id, "them": target},
    )
    await session.commit()

    # The context is `SET LOCAL`, so the commit above took it with it — the trap
    # `routes/job_board.py` already pays for. Without this line the read below
    # runs with no author and `app_community_blocks()` returns nothing.
    await set_user_context(session, principal.user_id)
    block_id = (
        await session.execute(
            text(
                """
                SELECT id FROM community_blocks
                 WHERE blocker_user_id = :me AND blocked_user_id = :them
                """
            ),
            {"me": principal.user_id, "them": target},
        )
    ).scalar_one()

    # The identity comes from the same door the list uses, so the row this
    # answers with is byte for byte the row the unblock screen will show. When
    # it cannot be resolved the block STILL happened, so the answer is the row
    # with no name on it and never a 404: a refusal here would tell somebody
    # their block failed after it landed.
    return next(
        (block for block in await _my_blocks(session) if block.id == block_id),
        BlockOut(id=block_id, created_at=datetime.now(UTC)),
    )


@router.delete("/spots/blocks/{block_id}", status_code=204)
async def unblock_member(
    block_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Let them back in.

    Idempotent on purpose: a row that is not there is the state the caller
    asked for. 404 is for an id that is not theirs, which under
    `community_blocks_baja` is indistinguishable from one that never existed —
    and that is the point, because the list is nobody else's to enumerate.
    """
    await set_user_context(session, principal.user_id)
    await _charge_block_bucket(session, principal)
    await session.execute(text("DELETE FROM community_blocks WHERE id = :id"), {"id": block_id})
    await session.commit()


@router.get("/spots/{slug}", response_model=SpotDetail)
async def spot_detail(slug: str, session: DbSession, principal: CurrentPrincipal) -> SpotDetail:
    await set_user_context(session, principal.user_id)
    row = (
        (
            await session.execute(
                text(
                    """
                SELECT s.*, COALESCE(p.display_name, u.name) AS author,
                       CASE
                         WHEN p.public_profile
                          AND p.display_name IS NOT NULL AND p.display_name <> ''
                         THEN p.handle
                       END AS author_handle
                FROM spots s
                LEFT JOIN "user" u ON u.id = s.created_by
                LEFT JOIN community_profile p ON p.user_id = s.created_by
                WHERE s.slug = :slug
                """
                ),
                {"slug": slug},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("Spot", slug)
    return SpotDetail(**_shown(row), mine=row["created_by"] == principal.user_id)


@router.post("/spots", response_model=SpotDetail, status_code=201)
async def create_spot(
    payload: SpotIn, session: DbSession, principal: CurrentPrincipal
) -> SpotDetail:
    """Publishes immediately, marked unverified.

    The alternative — a review queue — was considered and rejected: a community
    that has to wait for us is a community that stops contributing. The label
    and the reporting path carry the honesty instead.
    """
    _validate_vocabularies(payload, locale=principal.locale)
    await set_user_context(session, principal.user_id)

    # Classified BEFORE the insert so the row is never briefly a spot with no
    # verdict, which is the state the map would have to render as nothing.
    result = await classify_point(
        session,
        payload.lat,
        payload.lon,
        tenant_id=principal.tenant_id,
        environment=payload.environment,
    )
    _refuse_unproven(result)
    slug = await _unique_slug(session, payload.name)

    row = (
        (
            await session.execute(
                text(
                    """
                INSERT INTO spots (
                    slug, name, description, notes, lat, lon,
                    takeoff_lat, takeoff_lon, takeoff_flags, takeoff_notes,
                    created_by, difficulty, classified_at, classification,
                    environment, drone_types, obstacles, cautions, best_time,
                    access_modes, access_minutes, access_difficulty, access_notes,
                    video_provider, video_id
                ) VALUES (
                    :slug, :name, :description, :notes, :lat, :lon,
                    :takeoff_lat, :takeoff_lon, :takeoff_flags, :takeoff_notes,
                    :created_by, :difficulty, :classified_at, :classification,
                    :environment, :drone_types, :obstacles, :cautions, :best_time,
                    :access_modes, :access_minutes, :access_difficulty, :access_notes,
                    :video_provider, :video_id
                )
                RETURNING *
                """
                ),
                {
                    **payload.model_dump(),
                    **_video_columns(payload, principal.locale),
                    "slug": slug,
                    "created_by": principal.user_id,
                    "difficulty": result.difficulty,
                    "classified_at": result.classified_at,
                    "classification": json.dumps(result.detail),
                },
            )
        )
        .mappings()
        .first()
    )

    # The profile has to exist before it can be credited, and signing up for
    # Aerset does not create one — the community is opt-in, entered by
    # contributing.
    await session.execute(
        text("INSERT INTO community_profile (user_id) VALUES (:u) ON CONFLICT DO NOTHING"),
        {"u": principal.user_id},
    )
    award = AWARDS["spot_created"]
    await session.execute(
        text(AWARD_SQL.format(kind="spot_created")),
        {"u": principal.user_id, "p": award.points, "s": row["id"]},
    )
    # Documenting the access route is paid separately, and only if it really
    # was documented: how you get there and what it costs. It is different work
    # from dropping the pin, and it is what turns a spot into something to
    # decide about.
    if payload.access_modes and payload.access_difficulty:
        acceso = AWARDS["access_documented"]
        await session.execute(
            text(AWARD_SQL.format(kind="access_documented")),
            {"u": principal.user_id, "p": acceso.points, "s": row["id"]},
        )
    await session.commit()
    return SpotDetail(**_shown(row), mine=True, author=None)


@router.put("/spots/{spot_id}", response_model=SpotDetail)
async def update_spot(
    spot_id: uuid.UUID, payload: SpotIn, session: DbSession, principal: CurrentPrincipal
) -> SpotDetail:
    """Edit your own. RLS is what enforces "your own" — the UPDATE simply
    matches no rows for anybody else, which is why the 404 below is honest."""
    _validate_vocabularies(payload, locale=principal.locale)
    await set_user_context(session, principal.user_id)

    current = (
        (await session.execute(text("SELECT lat, lon FROM spots WHERE id = :id"), {"id": spot_id}))
        .mappings()
        .first()
    )
    if current is None:
        raise NotFoundError("Spot", str(spot_id))

    # Moving the pin invalidates the verdict, so it is recomputed. Editing the
    # description does not, and re-asking ENAIRE for a typo fix would be rude
    # to a free service.
    moved = abs(current["lat"] - payload.lat) > 1e-6 or abs(current["lon"] - payload.lon) > 1e-6
    reclassify = moved
    result = (
        await classify_point(
            session,
            payload.lat,
            payload.lon,
            tenant_id=principal.tenant_id,
            environment=payload.environment,
        )
        if reclassify
        else None
    )
    if result is not None:
        _refuse_unproven(result)

    sets = """
        name = :name, description = :description, notes = :notes,
        lat = :lat, lon = :lon,
        takeoff_lat = :takeoff_lat, takeoff_lon = :takeoff_lon,
        takeoff_flags = :takeoff_flags, takeoff_notes = :takeoff_notes,
        environment = :environment, drone_types = :drone_types,
        obstacles = :obstacles, cautions = :cautions, best_time = :best_time,
        access_modes = :access_modes, access_minutes = :access_minutes,
        access_difficulty = :access_difficulty, access_notes = :access_notes,
        video_provider = :video_provider, video_id = :video_id,
        updated_at = now()
    """
    params: dict[str, Any] = {
        **payload.model_dump(),
        **_video_columns(payload, principal.locale),
        "id": spot_id,
    }
    if result is not None:
        sets += ", difficulty = :difficulty, classified_at = :classified_at, classification = :classification"
        params |= {
            "difficulty": result.difficulty,
            "classified_at": result.classified_at,
            "classification": json.dumps(result.detail),
        }

    row = (
        (await session.execute(text(f"UPDATE spots SET {sets} WHERE id = :id RETURNING *"), params))
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("Spot", str(spot_id))

    # On editing too, and not only on creating. Documenting the access route is
    # exactly what is done AFTER coming back from the place: whoever dropped the
    # pin from home and fills the access in a week later was doing the same work
    # and was paid nothing. `app_award_points` is idempotent by (user,
    # milestone, spot), so calling it on every edit pays once and only once.
    if payload.access_modes and payload.access_difficulty:
        acceso = AWARDS["access_documented"]
        await session.execute(
            text(AWARD_SQL.format(kind="access_documented")),
            {"u": principal.user_id, "p": acceso.points, "s": spot_id},
        )

    await session.commit()
    return SpotDetail(**_shown(row), mine=True, author=None)


class Reclassified(BaseModel):
    """What «Volver a comprobar» answers.

    It carries the verdict and its reasons because the screen re-requests the
    sheet afterwards (PRG) and this is what stays in the log: without it, a
    re-check that changed nothing and one that failed read the same.
    """

    difficulty: str
    reasons: list[str]
    complete: bool
    classified_at: datetime
    #: The PREVIOUS verdict. It is what makes the outcome legible: "still
    #: `desconocido`" and "went from `desconocido` to `sencillo`" are two
    #: different pieces of news for whoever just pressed the button.
    previous: str


@router.post("/spots/{spot_id}/reclassify", response_model=Reclassified)
async def reclassify_spot(
    spot_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> Reclassified:
    """Re-check a spot's airspace. Issue #221.

    ## Why this does NOT reopen #195's decision

    That issue withdrew the promise of a scheduled refresh and wrote down what has
    to be decided before building one: a worker job **has no tenant to charge**
    the Open-Meteo call inside `classify_point` to, and `usage_events.tenant_id`
    is `NOT NULL`. That is still the state: nothing is scheduled here, there is no
    `CronTrigger`, and `stale_before` still does not exist.

    What this button does is the exact opposite of an automatic refresh: **a
    person with a session is asking for it**, so there IS a tenant to charge, which
    is the direct attribution of `costs.ALLOCATION_CRITERIA["ia"]` and exactly
    what the other three doors that classify a point already do. #195's objection
    is not dodged: it does not apply.

    ## Who may, and why it is not only the author

    Anybody with a session. The classification is the ONLY column of that row that
    is not the uploader's content — our engine computes it over a public
    coordinate from ENAIRE and MITECO — and leaving it to the author alone leaves
    everybody else staring at a «Sin comprobar» nobody can fix, which is #211's
    dead end all over again.

    It writes through `app_reclassify_spot` (migration 0086) and not a direct
    `UPDATE`, and that is NOT ceremony: `spots_edicion` says
    `created_by = app_current_user()`, so an `UPDATE` by anybody else **matches
    zero rows, raises nothing and answers 200** — the trap this repository has
    written down nine times. The function writes three columns and no others.

    ## The door is the READ

    The spot is read first, under the caller's own context, so `spots_lectura`
    decides: somebody else's draft or a withdrawn spot does not exist for whoever
    asks, and this answers 404 before spending a single third-party call. The
    definer function, which runs as the owner, cannot reach it on its own because
    the identifier is handed to it by this route.
    """
    await set_user_context(session, principal.user_id)

    row = (
        (
            await session.execute(
                text(
                    "SELECT id, slug, lat, lon, environment, difficulty FROM spots WHERE id = :id"
                ),
                {"id": spot_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("Spot", str(spot_id))

    # The rate limit goes AFTER the 404 and BEFORE the third parties: spending a
    # bucket unit on a made-up identifier would turn the limit into a way for a
    # stranger to exhaust somebody else's.
    hit = await hit_limit(session, RECLASSIFY_SPOT, principal.user_id)
    if hit.exceeded:
        note_excess(hit)
        raise RateCapped(
            refusal("rate.reclassify_spot", principal.locale),
            code="rate.reclassify_spot",
            retry_after=hit.reset_seconds,
            limit=hit.limit.limit,
        )

    result = await classify_point(
        session,
        float(row["lat"]),
        float(row["lon"]),
        tenant_id=principal.tenant_id,
        environment=list(row["environment"] or []),
    )
    _refuse_unproven(result)

    written = (
        await session.execute(
            text("SELECT app_reclassify_spot(:id, :d, :at, CAST(:c AS jsonb))"),
            {
                "id": spot_id,
                "d": result.difficulty,
                "at": result.classified_at,
                "c": json.dumps(result.detail),
            },
        )
    ).scalar_one()
    # Zero is impossible — the `SELECT` above found the row and the function skips
    # RLS — so a zero means somebody deleted it in between, or that the function's
    # switch stopped doing its job. It is not swallowed.
    if not written:
        raise NotFoundError("Spot", str(spot_id))

    await session.commit()
    log.info(
        "spot_reclassified",
        spot=row["slug"],
        previous=row["difficulty"],
        difficulty=result.difficulty,
        complete=result.verdict.complete,
    )
    return Reclassified(
        difficulty=result.difficulty,
        reasons=result.verdict.reasons,
        complete=result.verdict.complete,
        classified_at=result.classified_at,
        previous=row["difficulty"],
    )


class SpotDeleted(BaseModel):
    """What it took down with it, said in numbers.

    It is not ornament: the sheet has just disappeared, so the only place a
    record of what was inside can survive is this response and its log line. And
    it separates the database deletion (which is transactional) from the object
    deletion (which is not), which are the two halves that can disagree.
    """

    slug: str
    #: Photos and tracks that hung off the spot, whosever they were: the cascade
    #: does not distinguish author, because a row pointing at a place that no
    #: longer exists is not a memory, it is a broken pointer.
    photos: int
    tracks: int
    #: Reviews BY OTHER PEOPLE that go with it.
    ratings: int
    #: Bucket objects that could not be deleted. Zero is the normal case; the
    #: rest is rubbish that costs every month and has to be findable in the log.
    orphan_blobs: int


@router.delete("/spots/{spot_id}", response_model=SpotDeleted)
async def delete_spot(
    spot_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> SpotDeleted:
    """Withdrawing a spot of your own. **HARD delete**, and the decision is argued.

    The repository's written precedent is the hard delete (`app_delete_account`,
    migration 0039) and there is no wastebasket on any screen of the product:
    inventing one here would give the word «borrar» two meanings inside the same
    studio. What DOES exist and is NOT this is `status = 'hidden'`, which is how
    the platform withdraws a reported spot — there you do have to be able to look
    at it six months later, and there whoever withdraws it is not its author.

    ## Who can: RLS decides it, not this code

    Migration **0081** adds `spots_borrado` with the SAME expression as
    `spots_edicion`. Without it the `DELETE` took zero rows with no error at all
    — permission granted by the `GRANT`, denied by the policy — and this route
    would have answered 204 without deleting anything. Hence the 404 below being
    honest: it does not tell «does not exist» from «is not yours», and it must
    not, because telling them apart in front of somebody else's identifier is an
    oracle.

    ## The order, which is where all the care is

    1. **Collect the file keys BEFORE**, because the cascade takes them and
       afterwards there is no way of knowing what was in the bucket. EVERYBODY's
       are read (`spot_photos` and `spot_tracks` have `USING (true)` reads): the
       cascade does not respect authorship and neither do the bytes.
    2. **Delete and commit.**
    3. **Delete the objects**, last. It is `delete_account`'s order, and for the
       same reason: the other way round, a bucket failure would leave a live spot
       pointing at photos that are no longer there, i.e. #129's broken sheet.
       This way the worst case is an orphan — cheap, invisible and logged at
       ERROR.

    ## What is NOT withdrawn: the points

    `point_events.spot_id` is `ON DELETE SET NULL` (0029), so the entries keep
    their points and lose their place. It is deliberate: 0029 promised that «un
    saldo raro siempre se puede explicar sumando» and deleting the entry breaks
    that promise on exactly the day it matters most. What translates that absence
    into words in the history is `PointEventOut.spot_removed`.

    An accepted consequence, written down in 0081: the milestones' idempotency
    index is partial (`WHERE spot_id IS NOT NULL`), so uploading and withdrawing
    in a loop pays again. Since #77 points are not redeemed for anything, so the
    only inflatable thing is a level; the day a level opens a door, this has to
    be looked at again.
    """
    await set_user_context(session, principal.user_id)

    # Step 1. Before deleting anything, because afterwards these rows no longer
    # exist. Both keys of every photo: forgetting the derived one leaves rubbish
    # nobody is going to look at again and that keeps costing every month (the
    # lesson of `delete_photo`). And `stored_objects` does not record the derived
    # one, so the orphan sweep would not denounce it either.
    #
    # Every key travels with its `kind`, which is the `stored_objects` column:
    # it is what the sweep crosses, so an orphan logged here and one denounced at
    # dawn are searched for with the same word.
    # Through `app_spot_blobs` (0121), and this one is the expensive half of the
    # blocking feature: a blocked person's photograph on THIS spot would keep its
    # bytes for ever otherwise — no error, and the orphan sweep cannot denounce
    # it either, because the row goes with the spot. The function checks the spot
    # is the caller's; the DELETE below is still what the policy decides.
    keys = [
        (row.kind, row.blob_key)
        for row in (
            await session.execute(
                text("SELECT kind, blob_key FROM app_spot_blobs(:s)"), {"s": spot_id}
            )
        ).all()
        if row.blob_key
    ]
    counts = (
        (await session.execute(text("SELECT * FROM app_spot_counts(:s)"), {"s": spot_id}))
        .mappings()
        .one()
    )

    # Step 2. The policy is the boundary; this WHERE only says which one.
    deleted = (
        await session.execute(
            text("DELETE FROM spots WHERE id = :id RETURNING slug"), {"id": spot_id}
        )
    ).first()
    if deleted is None:
        raise NotFoundError("Spot", str(spot_id))
    await session.commit()

    # Step 3. With the failure in plain view and never before the commit.
    store = _storage()
    orphans = 0
    for kind, key in keys:
        if not await _delete_or_orphan(
            store,
            key,
            event="spot_delete_orphan_blob",
            kind=kind,
            spot=str(spot_id),
        ):
            orphans += 1

    log.info(
        "spot_deleted",
        slug=deleted.slug,
        photos=counts["photos"],
        tracks=counts["tracks"],
        ratings=counts["ratings"],
        blobs=len(keys),
        orphan_blobs=orphans,
    )
    return SpotDeleted(
        slug=deleted.slug,
        photos=counts["photos"],
        tracks=counts["tracks"],
        ratings=counts["ratings"],
        orphan_blobs=orphans,
    )


class RatingIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str | None = None
    #: `date` and not `str`, and it is not cosmetic: asyncpg does not turn a
    #: string into a date, so a `'2026-08-01'` reached the INSERT as text and blew
    #: up with a DataError —«'str' object has no attribute 'toordinal'»— that the
    #: screen showed as «Error inesperado». Filling in «cuándo volaste», which is
    #: optional, made it impossible to rate. Measured on 2026-08-06.
    flew_on: date | None = None


@router.post("/spots/{spot_id}/rating", status_code=204)
async def rate_spot(
    spot_id: uuid.UUID, payload: RatingIn, session: DbSession, principal: CurrentPrincipal
) -> None:
    """One rating per person per spot; sending again edits yours."""
    await set_user_context(session, principal.user_id)
    exists = (
        await session.execute(text("SELECT 1 FROM spots WHERE id = :id"), {"id": spot_id})
    ).first()
    if exists is None:
        raise NotFoundError("Spot", str(spot_id))
    if (
        await session.execute(
            text("SELECT 1 FROM spots WHERE id = :id AND created_by = :u"),
            {"id": spot_id, "u": principal.user_id},
        )
    ).first() is not None:
        raise SpotConflict(
            refusal("spot.cannot_rate_your_own", principal.locale),
            code="spot.cannot_rate_your_own",
        )

    await session.execute(
        text(
            """
            INSERT INTO spot_ratings (spot_id, user_id, rating, comment, flew_on)
            VALUES (:s, :u, :r, :c, :f)
            ON CONFLICT (spot_id, user_id) DO UPDATE
                SET rating = EXCLUDED.rating,
                    comment = EXCLUDED.comment,
                    flew_on = EXCLUDED.flew_on
            """
        ),
        {
            "s": spot_id,
            "u": principal.user_id,
            "r": payload.rating,
            "c": payload.comment,
            "f": payload.flew_on,
        },
    )
    # The aggregate is recomputed by `app_refresh_spot_rating` (migration 0088)
    # and by nothing else. Until then this route ran the `UPDATE spots` here,
    # under the VOTER's session — and `spots_edicion` is
    # `created_by = app_current_user()`, which the voter never satisfies because
    # rating your own spot is refused twenty lines above. So it matched no row,
    # raised nothing, and this endpoint answered 204: `rating_avg` was never
    # updated, by construction, in every environment (issue #227).
    #
    # It returns the row count, like `app_apply_subscription()`, so a write that
    # hit nothing is logged instead of being answered with a 204.
    refreshed = (
        await session.execute(text("SELECT app_refresh_spot_rating(:s)"), {"s": spot_id})
    ).scalar_one()
    if refreshed != 1:
        log.error("spot_rating_refresh_no_effect", spot_id=str(spot_id), rows=refreshed)
    await session.execute(
        text("INSERT INTO community_profile (user_id) VALUES (:u) ON CONFLICT DO NOTHING"),
        {"u": principal.user_id},
    )
    await _pay_review_if_due(session, principal.user_id, spot_id)
    await session.commit()


#: How many reviews fit in one page. 20 is a long screen of scrolling and not a
#: dump of the table; the cap exists so that `?limit=100000` is not a way of
#: taking every comment on a spot out in one request.
RATINGS_PAGE = 20
MAX_RATINGS_PAGE = 50


class RatingOut(BaseModel):
    """A review as it is read, not as it is stored.

    **`user_id` does not come out.** Whoever has not switched their public page on
    comes out with no name, and a stable identifier beside every anonymous review
    allows grouping everything that person has written and crossing it with the
    spots they have uploaded — which is exactly what it decided not to show.
    """

    id: uuid.UUID
    rating: int
    comment: str | None
    flew_on: date | None
    created_at: datetime
    #: The community signature, never the account name. The spot's sheet DOES
    #: fall back to the account name to say who uploaded it (`spot_detail`), and
    #: here it does NOT: uploading a place to the map is publishing, and telling
    #: how the day you flew went is an opinion nobody has been asked to sign with
    #: their legal name. With no public profile, `None` — which the sheet paints
    #: as «Anónimo».
    author_name: str | None
    #: Only when there is a page to link to; the same three conditions as in
    #: `public_author`, so that a link never leads to a 404.
    author_handle: str | None
    mine: bool


class StarBucket(BaseModel):
    stars: int
    count: int


class RatingsPage(BaseModel):
    """The page that was asked for plus what it takes to head the section.

    The distribution and the average come from the SAME rows and not from
    `spots.rating_avg` / `spots.rating_count`: the denormalised ones are a cache
    that is recomputed on rating, and a histogram that did not add up to the
    total would be the quietest way of finding out that it has drifted.
    """

    total: int
    average: float | None
    distribution: list[StarBucket]
    items: list[RatingOut]


@router.get("/spots/{spot_id}/ratings", response_model=RatingsPage)
async def list_ratings(
    spot_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    limit: int = Query(RATINGS_PAGE, ge=1, le=MAX_RATINGS_PAGE),
    offset: int = Query(0, ge=0),
) -> RatingsPage:
    """What is told by whoever has already flown there.

    Behind a session, like the rest of the sheet: the public list carries what a
    pin needs and stops there (see the module docstring).

    ## Why this is read whole with the application role

    `spot_ratings` and `community_profile` have RLS **forced** and their read
    policy is `USING (true)` — checked against the database, connecting as
    `aerset_app` (NOSUPERUSER, NOBYPASSRLS) with the `app.user_id` of a third
    party who had written none of them: all three come out. It matters to leave
    it written down because the opposite failure raises nothing: a policy that
    filtered here would return zero rows and the section would say «todavía no ha
    valorado nadie» over a spot with twenty reviews. If that policy is ever
    narrowed, the way out is a SECURITY DEFINER function in the same migration
    that narrows it, never opening the read to whoever has no session.
    `test_community_isolation.py::test_ratings_are_readable_by_a_third_party`
    holds it.

    Ordered by date descending. An edited review keeps its `created_at` — the
    UPSERT does not touch it — so correcting a typo does not float the comment
    back to the top of the list.
    """
    await set_user_context(session, principal.user_id)

    summary = (
        (
            await session.execute(
                text(
                    """
                SELECT rating, COUNT(*) AS count
                FROM spot_ratings
                WHERE spot_id = :s
                GROUP BY rating
                """
                ),
                {"s": spot_id},
            )
        )
        .mappings()
        .all()
    )
    by_star = {int(f["rating"]): int(f["count"]) for f in summary}
    total = sum(by_star.values())
    media = sum(star * count for star, count in by_star.items()) / total if total else None

    rows = (
        (
            await session.execute(
                text(
                    """
                SELECT r.id, r.rating, r.comment, r.flew_on, r.created_at,
                       CASE
                         WHEN p.public_profile
                          AND p.display_name IS NOT NULL AND p.display_name <> ''
                         THEN p.display_name
                       END AS author_name,
                       CASE
                         WHEN p.public_profile
                          AND p.display_name IS NOT NULL AND p.display_name <> ''
                          AND p.handle IS NOT NULL
                         THEN p.handle
                       END AS author_handle,
                       r.user_id = :u AS mine
                FROM spot_ratings r
                LEFT JOIN community_profile p ON p.user_id = r.user_id
                WHERE r.spot_id = :s
                -- `id` es uuidv7, así que desempata por tiempo de verdad y no
                -- por un orden arbitrario que cambiaría entre páginas.
                ORDER BY r.created_at DESC, r.id DESC
                LIMIT :l OFFSET :o
                """
                ),
                {"s": spot_id, "u": principal.user_id, "l": limit, "o": offset},
            )
        )
        .mappings()
        .all()
    )

    return RatingsPage(
        total=total,
        average=round(media, 2) if media is not None else None,
        # All five, the ones at zero included: a histogram missing its empty bars
        # lies about the shape of the distribution.
        distribution=[StarBucket(stars=e, count=by_star.get(e, 0)) for e in (5, 4, 3, 2, 1)],
        items=[RatingOut(**f) for f in rows],
    )


class ReportIn(BaseModel):
    reason: str = Field(pattern="^(peligroso|ilegal|inexacto|duplicado|spam|otro)$")
    detail: str | None = None


@router.post("/spots/{spot_id}/report", status_code=204)
async def report_spot(
    spot_id: uuid.UUID, payload: ReportIn, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Flag a spot for review. Nothing happens to it automatically — a spot that
    disappeared because one person clicked would be a heckler's veto over
    somebody else's work. The queue is worked in the back office."""
    await set_user_context(session, principal.user_id)
    await session.execute(
        text(
            """
            INSERT INTO spot_reports (spot_id, user_id, reason, detail)
            VALUES (:s, :u, :r, :d)
            """
        ),
        {"s": spot_id, "u": principal.user_id, "r": payload.reason, "d": payload.detail},
    )
    await session.commit()


class ProfileOut(BaseModel):
    display_name: str | None
    bio: str | None
    #: Their public address, `/u/<handle>`. `None` = they have chosen none, and
    #: then there can be no page however much the switch is on.
    handle: str | None
    public_profile: bool
    #: The ACCOUNT name, which is what the signature falls back to while there is
    #: no `display_name`. It is returned so as to be able to show exactly how it
    #: appears on the map today: saying «vacío» in a field whose consequence is
    #: publishing your real name would hide precisely what has to be decided.
    account_name: str | None
    points_total: int
    level_index: int
    level_name: str
    spots: int
    #: Since when they have been contributing. `None` while the row does not
    #: exist — the community is opt-in and you get in by contributing.
    member_since: datetime | None


class ProfileIn(BaseModel):
    """The only thing about the profile that can be changed.

    It carries no points, and that is not an omission of this model but of the
    permissions: `aerset_app` has no UPDATE on that column nor INSERT on it
    (0029 and 0037). Even if somebody added the field here, the database would go
    on saying no.
    """

    display_name: str | None = Field(default=None, max_length=MAX_DISPLAY_NAME * 2)
    bio: str | None = Field(default=None, max_length=MAX_BIO * 2)
    handle: str | None = Field(default=None, max_length=MAX_HANDLE * 2)
    public_profile: bool = False


def _profile_row_to_out(row: Any) -> ProfileOut:
    from aerset_domain.spots import level_for

    index, name = level_for(row["points_total"])
    return ProfileOut(
        display_name=row["display_name"] or None,
        bio=row["bio"] or None,
        handle=row["handle"] or None,
        public_profile=row["public_profile"],
        account_name=row["account_name"] or None,
        points_total=row["points_total"],
        level_index=index,
        level_name=name,
        spots=row["spots"],
        member_since=row["member_since"],
    )


#: One single way of reading the profile, so that the PATCH returns exactly the
#: same as the next GET would return. When they were two different queries it was
#: a matter of time before one grew a field and the other did not.
_PROFILE_QUERY = """
    SELECT COALESCE(p.display_name, '') AS display_name,
           COALESCE(p.bio, '') AS bio,
           COALESCE(p.handle, '') AS handle,
           COALESCE(p.public_profile, false) AS public_profile,
           COALESCE(u.name, '') AS account_name,
           COALESCE(p.points_total, 0) AS points_total,
           p.created_at AS member_since,
           (SELECT COUNT(*) FROM spots WHERE created_by = :u) AS spots
    FROM (SELECT 1) x
    LEFT JOIN "user" u ON u.id = :u
    LEFT JOIN community_profile p ON p.user_id = :u
"""


@router.get("/spots/me/profile", response_model=ProfileOut)
async def my_profile(session: DbSession, principal: CurrentPrincipal) -> ProfileOut:
    await set_user_context(session, principal.user_id)
    row = (await session.execute(text(_PROFILE_QUERY), {"u": principal.user_id})).mappings().first()
    return _profile_row_to_out(row)


@router.patch("/spots/me/profile", response_model=ProfileOut)
async def update_my_profile(
    payload: ProfileIn, session: DbSession, principal: CurrentPrincipal
) -> ProfileOut:
    """How you sign what you contribute.

    ## Why it is an upsert and not an UPDATE

    The profile does not exist until something is contributed (`INSERT ... ON
    CONFLICT DO NOTHING` on every award). With a bare UPDATE, somebody who comes
    in, sees their real Google name in the notice and wants to change it BEFORE
    uploading their first spot would find that saving does nothing and says
    nothing — zero rows affected is a perfectly silent 200. And that is exactly
    the moment the decision matters, because afterwards it is already published.

    0029's INSERT policy demands `user_id = app_current_user()`, so the upsert
    cannot create somebody else's profile even if the identifier came from
    outside.

    ## Empty is an option, not an error

    Deleting the name returns the signature to the account name, which is the
    state everybody is in today. That is why the fields are cleaned to `None` and
    written all the same: without this, removing something would be impossible.
    """
    try:
        # The language is NAMED at all three call sites and never left to the
        # default (issue #226): this route has a `principal`, so a refusal that
        # came out in Spanish for somebody the API already knows reads English is
        # the exact failure the wave exists to remove. `test_refusal_catalogue`
        # sweeps the route tree for a call that omits it.
        display_name = clean_display_name(payload.display_name, locale=principal.locale)
        bio = clean_bio(payload.bio, locale=principal.locale)
        handle = clean_handle(payload.handle, locale=principal.locale)
    except InvalidProfile as e:
        raise ValidationFailed(str(e)) from None

    # The public page needs both things, and the switch alone. It is checked here
    # and not in the model because it is a rule of the product and not of the
    # format: with no address there is no URL to serve, and with no signature the
    # page would come out with the real account name — the exact step 0037 closed
    # inwards and that we are not going to reopen outwards.
    public = payload.public_profile
    if public and not handle:
        raise InvalidPublicProfile(
            refusal("profile.handle_required_before_publishing", principal.locale),
            code="profile.handle_required_before_publishing",
        )
    if public and not display_name:
        raise InvalidPublicProfile(
            refusal("profile.display_name_required_before_publishing", principal.locale),
            code="profile.display_name_required_before_publishing",
        )

    await set_user_context(session, principal.user_id)
    try:
        await session.execute(
            text(
                """
                INSERT INTO community_profile (user_id, display_name, bio, handle, public_profile)
                VALUES (:u, :n, :b, :h, :p)
                ON CONFLICT (user_id) DO UPDATE
                   SET display_name = EXCLUDED.display_name,
                       bio = EXCLUDED.bio,
                       handle = EXCLUDED.handle,
                       public_profile = EXCLUDED.public_profile,
                       updated_at = now()
                """
            ),
            {"u": principal.user_id, "n": display_name, "b": bio, "h": handle, "p": public},
        )
        await session.commit()
    except IntegrityError:
        # The unique index over lower(handle) is what decides, not a previous
        # query: checking first and writing afterwards is a race that two
        # simultaneous signups both win.
        await session.rollback()
        raise ProfileConflict(
            refusal("profile.handle_taken", principal.locale), code="profile.handle_taken"
        ) from None

    row = (await session.execute(text(_PROFILE_QUERY), {"u": principal.user_id})).mappings().first()
    return _profile_row_to_out(row)


class PointEventOut(BaseModel):
    kind: str
    label: str
    points: int
    spot_slug: str | None
    spot_name: str | None
    note: str | None
    created_at: datetime
    #: The entry belongs to a milestone that hangs off a spot and that spot is no
    #: longer there.
    #:
    #: It is computed here and not on the screen because they are TWO facts that
    #: only this layer holds together: that the row has no `spot_id` (the
    #: database) and that its milestone ought to have one
    #: (`AWARDS[...].sobre_un_spot`, the domain). Without this, the row of a
    #: withdrawn spot and that of a catalogue proposal —which never had a place—
    #: are painted identically, and the first reads as if those points came from
    #: nowhere. They do come from somewhere: from a place its author withdrew, and
    #: the ledger says so without stopping adding up.
    spot_removed: bool = False


@router.get("/spots/me/points", response_model=list[PointEventOut])
async def my_points(
    session: DbSession,
    principal: CurrentPrincipal,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[PointEventOut]:
    """The ledger: where every point comes from.

    0029 built it so that «un saldo raro siempre se pueda explicar sumando», and
    until #77 that promise could only be cashed in by whoever had access to the
    database.

    **Only the entries that moved POINTS come out.** The table also stores the
    ones that did not: the assistant queries that spent a credit (`agent_query`)
    and 0079's closing entry (`credits_retired`). With the credits withdrawn,
    those rows are worth 0 points and explain nothing of what this screen shows —
    showing them would be filling somebody's history with the remains of a
    currency that no longer exists. They stay in the database, which is where they
    have to be for the closure to be auditable.

    With that filter the sum of this list is still `points_total`, which is the
    property that makes a ledger useful.

    `point_events`'s RLS already restricts to what is yours and the app has no
    INSERT nor UPDATE on the table, so this is read-only by construction. The spot
    is joined by LEFT JOIN because an entry outlives the spot that originated it
    (`ON DELETE SET NULL`): history is not rewritten when somebody deletes a
    place.
    """
    await set_user_context(session, principal.user_id)
    rows = (
        (
            await session.execute(
                text(
                    """
                SELECT e.kind, e.points, e.note, e.created_at,
                       s.slug AS spot_slug, s.name AS spot_name,
                       e.spot_id IS NULL AS sin_spot
                FROM point_events e
                LEFT JOIN spots s ON s.id = e.spot_id
                WHERE e.points <> 0
                ORDER BY e.created_at DESC
                LIMIT :limit
                """
                ),
                {"limit": limit},
            )
        )
        .mappings()
        .all()
    )
    return [
        PointEventOut(
            **{k: v for k, v in row.items() if k != "sin_spot"},
            label=award_label(row["kind"]),
            # `AWARDS.get` and not `AWARDS[...]`: a `kind` written by an earlier
            # version of this code has to go on being readable, which is the same
            # rule `award_label` already upholds. What is not known is not accused
            # of having lost anything.
            spot_removed=row["sin_spot"]
            and getattr(AWARDS.get(row["kind"]), "sobre_un_spot", False),
        )
        for row in rows
    ]


# --------------------------------------------------------------------------
# Approach tracks
# --------------------------------------------------------------------------
#
# The file does not go through the database: the bytes go to the platform's
# common storage and the row keeps the key. And it is not served signed — it is
# served through here, after checking the session, for the same reason as a
# tenant's documents: a signed URL outlives the check that authorised it.


def _storage():
    s = get_settings()
    return get_storage(
        s.storage_backend, local_dir=s.storage_local_dir, gcs_bucket=s.gcs_bucket or None
    )


#: The store these keys live in. It is the SAME bucket as a tenant's documents
#: —`build_community_key` writes into `GCS_BUCKET`, only under another prefix—
#: so the word is the sweep's word (`storage_sweep.DOCUMENTS`) and not a new
#: one. That matters mechanically: `stored_objects` already unions `spot_photos`
#: and `spot_tracks`, so the worker reports exactly these ghosts as
#: `storage_ghosts_found` with `store="documents"`, and one search has to find
#: both halves — the ones the sweep discovers at night and the ones somebody
#: discovers by tapping a pin.
STORE = "documents"


async def _bytes_or_ghost(key: str, *, event: str, message: str, **fields: str) -> bytes:
    """The object, or a 404 that says the file is gone rather than «we broke».

    Issue #129 for the catalog photo and #172 for the corpus took this decision;
    `download_document` took it for a tenant's own papers on 2026-08-14 and left
    these two paths written down as debt rather than changing them unmeasured.
    Measured against the compose stack before touching them: a `spot_photos` or
    `spot_tracks` row pointing at a key nothing wrote answered **500,
    `text/plain`, 21 bytes** on both routes, i.e. «we are broken» about a store
    that is working perfectly.

    Two things are load-bearing and neither is the `try`:

    - **`ObjetoAusente` and never `except Exception`.** A 403, a bucket falling
      over or a network failure keep rising and keep being a 500. Answering «that
      file is not there» to an outage hides it and invites the one fix that fixes
      nothing — uploading the photo again.
    - **The message is not the one for a photo that does not exist.** They are
      different problems with different fixes: a wrong id is a wrong address, a
      ghost is something we have to go and look at. One sentence for both is how
      the incident hides behind the ordinary case (#129).
    """
    try:
        return await _storage().get(key)
    except ObjetoAusente as exc:
        log.error(event, store=STORE, key=key, **fields)
        raise HTTPException(status_code=404, detail=message) from exc


async def _delete_or_orphan(storage, key: str, *, event: str, kind: str, **fields: str) -> bool:
    """Deletes the object AFTER the commit, and if the store fails nothing blows up.

    The other half of `_bytes_or_ghost`, and for the same reason: a failure of the
    store cannot turn into a reply that lies about what has happened. There the
    lie was «we broke» about a healthy store; here it is worse, because **the row
    no longer exists**: a 500 in front of a deletion that DID happen. Reproduced
    against the compose stack on 2026-08-17 with a store that does not answer —
    `DELETE /v1/spots/tracks/{id}` and `/v1/spots/photos/{id}` both returned
    **500 `text/plain` of 21 bytes with zero rows behind them**.

    The order was decided by #211 and it is `app_delete_account()`'s (0069): keys
    collected first, `commit`, and only then the store. That way the worst case is
    an ORPHAN —an object with no row, cheap and invisible— instead of a live row
    pointing at an object that is no longer there, which is #129's broken sheet.
    What was missing was the other half of that order: that the orphan gets logged
    and that the reply goes on being the TRUE 204.

    **The vocabulary is the sweep's, not a new one.** `store` is the store's
    (`storage_sweep.DOCUMENTS`) and `kind` is the `stored_objects` column, which
    is exactly what the sweep crosses: that way one single search finds the orphan
    this line denounces and the one `storage_orphans_found` denounces at dawn.
    `log.exception` and not `log.error` because here the REASON is the exception
    —a 403 and a downed bucket are cleaned up differently— and at ERROR level
    because an object that stays is money that goes on being paid every month.

    **It does not tell failure types apart, on purpose.** `Storage.delete` has
    been idempotent in both backends since 2026-08-16, so what arrives here is NOT
    «that object was no longer there»: it is a 403, a downed bucket or a network
    outage, i.e. a real orphan. Narrowing the `except` would be narrowing it
    against an exception this path cannot receive.

    Returns whether the object went, so whoever counts can count.
    """
    try:
        await storage.delete(key)
    except Exception:
        log.exception(event, store=STORE, kind=kind, key=key, **fields)
        return False
    return True


class TrackOut(BaseModel):
    id: uuid.UUID
    name: str
    point_count: int | None
    distance_m: int | None
    size_bytes: int
    created_at: datetime
    mine: bool
    #: Google encoded polyline, ready for a static map's `path=enc:`. `None` on
    #: tracks older than migration 0033.
    polyline: str | None = None


async def _store_track(
    session: AsyncSession,
    principal: Principal,
    spot_id: uuid.UUID,
    data: bytes,
    filename: str,
    *,
    name: str | None = None,
) -> TrackOut:
    """The one path an approach track takes, whoever composed the bytes.

    Extracted on wave 69 with `record_track`, and the extraction is the point:
    the two routes must be indistinguishable from here down, or a recorded track
    is a second class of row with its own size cap, its own polyline and its own
    award — which is exactly the drift the sheet would show first and nobody
    would explain. What is above this function is the only difference there is:
    one route receives a file and the other receives what a phone measured.

    The bytes are validated BEFORE anything is stored: a file that cannot be read
    must leave neither an orphan object in the bucket nor a row pointing at it.

    `name` overrides what the GPX declares, and only the recorded route passes it.
    An uploaded file keeps naming itself, which is what it has always done.
    """
    if (
        await session.execute(text("SELECT 1 FROM spots WHERE id = :id"), {"id": spot_id})
    ).first() is None:
        raise NotFoundError("Spot", str(spot_id))

    try:
        parsed = parse_gpx(data, locale=principal.locale)
    except InvalidGpx as e:
        raise ValidationFailed(str(e)) from None

    key = build_community_key("tracks", str(spot_id), filename)
    await _storage().put(key, data, "application/gpx+xml")

    row = (
        await session.execute(
            text(
                """
                INSERT INTO spot_tracks
                    (spot_id, name, storage_key, size_bytes, point_count, distance_m,
                     polyline, created_by)
                VALUES (:s, :n, :k, :b, :p, :d, :line, :u)
                RETURNING id, name, point_count, distance_m, size_bytes, created_at, polyline
                """
            ),
            {
                "s": spot_id,
                "n": name or parsed.name or "Aproximación",
                "k": key,
                "b": len(data),
                "p": parsed.point_count,
                "d": parsed.distance_m,
                "line": parsed.polyline,
                "u": principal.user_id,
            },
        )
    ).one()

    await session.execute(
        text("INSERT INTO community_profile (user_id) VALUES (:u) ON CONFLICT DO NOTHING"),
        {"u": principal.user_id},
    )
    # Idempotent by (user, milestone, spot): uploading a second track to the same
    # spot is useful and gets stored, but it does not pay again.
    award = AWARDS["track_added"]
    await session.execute(
        text(AWARD_SQL.format(kind="track_added")),
        {"u": principal.user_id, "p": award.points, "s": spot_id},
    )
    await session.commit()
    return TrackOut(**row._mapping, mine=True)


@router.post("/spots/{spot_id}/tracks", response_model=TrackOut, status_code=201)
async def upload_track(
    spot_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    file: Annotated[UploadFile, File()],
) -> TrackOut:
    """Uploading the GPX of the approach to a spot.

    Everything that happens to the bytes is `_store_track`'s, shared with
    `record_track`; what is here is the only thing that is not shared — reading a
    multipart file.
    """
    await set_user_context(session, principal.user_id)
    data = await file.read()
    return await _store_track(session, principal, spot_id, data, file.filename or "track.gpx")


class RecordedPoint(BaseModel):
    """One fix the phone reported.

    **`lat` and `lon` are NOT bounded here**, and that is deliberate: a
    coordinate out of range comes back as `recorded_track.coordinates_out_of_range`
    — a keyed refusal in the reader's language, like every other thing that can
    be wrong with a recording — and not as pydantic's own 422, which would be the
    one refusal of this route with no key and no translation.
    """

    lat: float
    lon: float
    #: Metres, as the device reported them. `None` when it reported none, which is
    #: written into the file as a point with two coordinates and not three.
    ele_m: float | None = None
    at: AwareDatetime
    #: The horizontal error the device declares, in metres. `None` means it did
    #: not say — trusted rather than assumed bad; see `recorded.RecordedFix`.
    accuracy_m: float | None = None
    #: Which stretch of the walk this fix belongs to. The recorder opens a new one
    #: on «reanudar», and the composed GPX gets one `<trkseg>` per leg — so the
    #: drive between the car and the trailhead is never summed into the distance.
    #: See `community/recorded.py`'s header.
    #:
    #: **Non-decreasing, and `0` by default.** The default is what keeps the first
    #: shape of this body —a flat list with no legs at all— valid and meaning
    #: exactly what it meant: one leg, one segment, the same file. A body whose
    #: legs go backwards is refused with `recorded_track.legs_out_of_order`, in
    #: the reader's language, rather than by a pydantic validator with no key —
    #: the rule `lat`/`lon` above already writes down.
    leg: int = 0


class RecordedTrackIn(BaseModel):
    """What the phone sends after the walk.

    There is no cap on `points` here either. The recording is DECIMATED to the
    point ceiling `community/tracks.py` already sets for an uploaded file rather
    than refused, because a file can be exported again and a walk cannot; the
    answer says `decimated` so nobody has to guess.
    """

    name: str | None = Field(default=None, min_length=1, max_length=MAX_NAME)
    started_at: AwareDatetime
    ended_at: AwareDatetime
    points: list[RecordedPoint]


class RecordedTrackOut(TrackOut):
    """`TrackOut` plus what happened to the recording on the way into it.

    The row is a `TrackOut` and nothing more — the two extra fields describe the
    REQUEST and are not stored anywhere, because a track that was decimated is
    not a different kind of track and every read of it afterwards
    (`list_tracks`, the sheet, the download) answers the ordinary shape.
    """

    #: `true` when the recording was longer than the point cap and was thinned to
    #: it. What is drawn is the same route; what is gone is the resolution.
    decimated: bool = False
    #: How many fixes were left out for reporting an error worse than
    #: `recorded.MAX_ACCURACY_M`.
    dropped_low_accuracy: int = 0


@router.post("/spots/{spot_id}/tracks/recorded", response_model=RecordedTrackOut, status_code=201)
async def record_track(
    spot_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    body: RecordedTrackIn,
) -> RecordedTrackOut:
    """The approach recorded on the phone, composed here into the same GPX.

    Issue **#263**, wave 69. The sheet used to send people to a third-party app
    to record a `.gpx` and come back with a file; the app records the walk and
    posts what it measured, and the SERVER writes the file — see
    `community/recorded.py` for why that boundary is where it is.

    From `_store_track` down there is no difference at all between this and
    `upload_track`: same size cap, same point cap, same polyline, same key, same
    row and the same one award. The name is the exception, and only because a
    composed file's `<name>` is a name this code wrote a moment ago rather than
    one that came from anywhere.
    """
    await set_user_context(session, principal.user_id)
    try:
        composed = recorded.compose(
            recorded.Recording(
                name=body.name,
                started_at=body.started_at,
                ended_at=body.ended_at,
                fixes=[
                    recorded.RecordedFix(
                        lat=p.lat,
                        lon=p.lon,
                        ele_m=p.ele_m,
                        at=p.at,
                        accuracy_m=p.accuracy_m,
                        leg=p.leg,
                    )
                    for p in body.points
                ],
            ),
            locale=principal.locale,
        )
    except recorded.InvalidRecordedTrack as e:
        # The re-throw FORWARDS the key as well as the sentence, and it is the
        # only one in this file that does. The reader here is a phone: it prints
        # `detail` and has to decide whether offering «Reintentar» is honest, and
        # no sentence answers that — every `recorded_track.*` refusal is about
        # the recording itself and sending the same body again cannot change it,
        # while a dead line is worth another try by definition. Nothing is
        # composed here: `str(e)` is the sentence `refusal()` already wrote in the
        # reader's language and `e.code` is the key it was raised with, so this
        # is still one condition with one identifier and not two.
        raise ValidationFailed(str(e), code=e.code) from None

    stored = await _store_track(
        session,
        principal,
        spot_id,
        composed.gpx,
        recorded.FILENAME,
        name=composed.name,
    )
    return RecordedTrackOut(
        **stored.model_dump(),
        decimated=composed.decimated,
        dropped_low_accuracy=composed.dropped_low_accuracy,
    )


@router.get("/spots/{spot_id}/tracks", response_model=list[TrackOut])
async def list_tracks(
    spot_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[TrackOut]:
    await set_user_context(session, principal.user_id)
    rows = (
        await session.execute(
            text(
                """
                SELECT id, name, point_count, distance_m, size_bytes, created_at, polyline,
                       created_by = :u AS mine
                FROM spot_tracks WHERE spot_id = :s ORDER BY created_at
                """
            ),
            {"s": spot_id, "u": principal.user_id},
        )
    ).all()
    return [TrackOut(**r._mapping) for r in rows]


@router.get("/spots/tracks/{track_id}/download")
async def download_track(
    track_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> Response:
    await set_user_context(session, principal.user_id)
    row = (
        await session.execute(
            text("SELECT storage_key, name FROM spot_tracks WHERE id = :id"), {"id": track_id}
        )
    ).first()
    if row is None:
        raise NotFoundError("Track", str(track_id))
    data = await _bytes_or_ghost(
        row.storage_key,
        event="spot_track_ghost",
        message=(
            "El fichero de esta ruta no está en el almacén: la ficha apunta a algo que ya "
            "no existe. Lo hemos anotado; el resto del spot sigue siendo correcto y quien "
            "la subió puede volver a subirla."
        ),
        track=str(track_id),
    )
    return Response(
        content=data,
        media_type="application/gpx+xml",
        headers={"Content-Disposition": f'attachment; filename="{slugify(row.name)}.gpx"'},
    )


@router.delete("/spots/tracks/{track_id}", status_code=204)
async def delete_track(
    track_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Only whoever uploaded it, and RLS decides that, not this WHERE."""
    await set_user_context(session, principal.user_id)
    row = (
        await session.execute(
            text("DELETE FROM spot_tracks WHERE id = :id RETURNING storage_key"), {"id": track_id}
        )
    ).first()
    if row is None:
        raise NotFoundError("Track", str(track_id))
    await session.commit()
    # The object is deleted AFTER the commit: if the bucket deletion fails, what
    # is left is an orphan —cheap— instead of a row pointing at an object that is
    # no longer there, which is a 500 on the sheet. And the failure does NOT rise:
    # the row was deleted, so the 204 is true and the only thing outstanding is an
    # object somebody has to clean up. See `_delete_or_orphan`.
    await _delete_or_orphan(
        _storage(),
        row.storage_key,
        event="spot_track_orphan_blob",
        kind="spot_tracks",
        track=str(track_id),
    )


# --------------------------------------------------------------------------
# Photos and video
# --------------------------------------------------------------------------
#
# The media is what decides whether somebody drives for an hour, so it is served
# to the MAP PANEL and therefore with no session. That separates it from
# everything else this platform stores: the objects stay in a private bucket, but
# the endpoint that serves them is public for published spots.
#
# What stays behind the account is the detail —zones one by one, full
# classification, authorship—. The photo is the bait, not the reward.


class PhotoOut(BaseModel):
    id: uuid.UUID
    width: int | None
    height: int | None
    caption: str | None


class TrackBrief(BaseModel):
    """Just enough to say «hay ruta y son 4,2 km», without downloading the file."""

    id: uuid.UUID
    name: str
    distance_m: int | None
    point_count: int | None


class PanelOut(SpotPin):
    """Everything it takes to DECIDE to go, without asking for an account.

    The first version fell short: verdict, one sentence and little else. A terse
    panel forces the sheet open to learn the basics, and then the panel is no use
    at all. What goes here is what somebody looks at before taking on an hour's
    drive —what can be seen, with which drone, what obstacles there are, when to
    go, which aerodrome falls nearby and how far away— and what stays behind the
    account is the zone-by-zone breakdown with its heights and the raw
    classification.

    **The vocabularies are resolved HERE, not in the client.** The API owns the
    list, so returning ready-made labels is what stops the panel ending up showing
    «puesta_sol» — which is exactly what happened once on the sheet.
    """

    description: str | None = None
    notes: str | None = None
    takeoff_notes: str | None = None
    access_modes: list[str] = []
    access_minutes: int | None = None
    access_difficulty: int | None = None
    access_notes: str | None = None
    #: Already in Spanish and ready to paint.
    environment: list[str] = []
    drone_types: list[str] = []
    obstacles: list[str] = []
    cautions: list[str] = []
    best_time: list[str] = []
    photos: list[PhotoOut] = []
    video_provider: str | None = None
    video_id: str | None = None
    tracks: list[TrackBrief] = []
    reasons: list[str] = []
    #: How many UAS zones are overhead and what they are called. The detail with
    #: heights and conditions stays behind the account.
    zone_names: list[str] = []
    protected_areas: list[str] = []
    nearest_aerodrome: str | None = None
    nearest_aerodrome_km: float | None = None
    judged_at_height_m: int | None = None
    created_at: datetime | None = None
    classified_at: datetime | None = None


@router.get("/public/spots/{slug}/panel", response_model=PanelOut)
async def spot_panel(
    slug: str,
    response: Response,
    session: DbSession,
    viewer: ViewerPrincipal,
    locale: str = DEFAULT_LOCALE,
) -> PanelOut:
    """With no session on purpose: it is what you see on tapping a map pin.

    **The `locale` is the map's and it is here for one reason: the two halves of
    a tag must not disagree.** The two spot forms have been offering these terms
    in English since 2026-08-21 (`/public/spots/vocabulary`), so a panel that
    kept translating the slugs with the Spanish table would show «Ideal para
    puesta de sol» to whoever ticked «Best at sunset» twenty minutes earlier —
    one vocabulary printed two ways, which is the #65 failure in miniature. Same
    query parameter and the same silent fold as the vocabulary route.
    """
    # Bound explicitly (see `public_author`). With a viewer, a blocked author's
    # spot is a 404 here as it is on the full sheet, and a blocked person's photos
    # and tracks on somebody else's spot drop out of the two lists below.
    await _bind_viewer(session, viewer)

    row = (
        (
            await session.execute(
                text(
                    f"""
                    SELECT {_PIN_COLUMNS}, description, notes, takeoff_notes,
                           access_modes, access_minutes, access_difficulty, access_notes,
                           environment, drone_types, obstacles, cautions, best_time,
                           video_provider, video_id, classification, classified_at, created_at
                    FROM spots WHERE slug = :slug
                    """
                ),
                {"slug": slug},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("Spot", slug)

    photos = (
        await session.execute(
            text(
                "SELECT id, width, height, caption FROM spot_photos "
                "WHERE spot_id = :id ORDER BY position, created_at"
            ),
            {"id": row["id"]},
        )
    ).mappings()

    tracks = (
        await session.execute(
            text(
                "SELECT id, name, distance_m, point_count FROM spot_tracks "
                "WHERE spot_id = :id ORDER BY created_at"
            ),
            {"id": row["id"]},
        )
    ).mappings()

    data = dict(row)
    classification = data.pop("classification", None) or {}
    if isinstance(classification, str):
        classification = json.loads(classification)
    classification = clean_stored_zone_names(classification)

    # The slugs are translated here. A panel that shows `puesta_sol` is not a
    # panel, it is a dump of the table.
    served = route_locale(locale)
    for field in (
        "environment",
        "drone_types",
        "obstacles",
        "cautions",
        "best_time",
        "access_modes",
    ):
        data[field] = [label_in(field, v, served) for v in (data.get(field) or [])]

    aerodromo = classification.get("nearest_aerodrome") or {}
    _answer_for(response, viewer, shared=None)
    return PanelOut(
        **data,
        photos=[PhotoOut(**p) for p in photos],
        tracks=[TrackBrief(**t) for t in tracks],
        reasons=classification.get("reasons", []),
        # `zone_name` serves `None` for a name that is empty once cleaned (every RVF
        # zone, ENAIRE's literal `<Null>`), and `.get(key, default)` does not apply
        # its default to a key that EXISTS with `None`: the panel was a 500.
        zone_names=[
            z.get("name") or z.get("identifier") or "Zona UAS"
            for z in classification.get("zones", [])
        ],
        protected_areas=[
            a.get("name", "Espacio protegido") for a in classification.get("protected_areas", [])
        ],
        nearest_aerodrome=aerodromo.get("name"),
        nearest_aerodrome_km=aerodromo.get("distance_km"),
        judged_at_height_m=classification.get("judged_at_height_m"),
    )


@router.post("/spots/{spot_id}/photos", response_model=PhotoOut, status_code=201)
async def upload_photo(
    spot_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    file: Annotated[UploadFile, File()],
) -> PhotoOut:
    await set_user_context(session, principal.user_id)
    if (
        await session.execute(text("SELECT 1 FROM spots WHERE id = :id"), {"id": spot_id})
    ).first() is None:
        raise NotFoundError("Spot", str(spot_id))

    # Through `app_spot_counts` (0121) and NOT a plain count: this route lets
    # ANYBODY with a session add a photograph to ANYBODY's spot, so under the
    # blocker's context a plain count comes back SHORT and the cap would be
    # higher for whoever has blocked somebody. A privacy feature is not allowed
    # to raise a ceiling.
    how_many = (
        await session.execute(text("SELECT photos FROM app_spot_counts(:id)"), {"id": spot_id})
    ).scalar_one()
    if how_many >= MAX_PHOTOS:
        raise SpotConflict(
            refusal("spot.photo_cap", principal.locale, max=MAX_PHOTOS),
            code="spot.photo_cap",
        )

    data = await file.read()
    try:
        # The type is decided by the file's SIGNATURE, not by the header the
        # browser sent: that one is changed in three lines.
        info = sniff_image(data, locale=principal.locale)
    except InvalidImage as e:
        raise ValidationFailed(str(e)) from None

    store = _storage()
    key = build_community_key("photos", str(spot_id), file.filename or "foto.jpg")
    await store.put(key, data, info.content_type)

    # The version that gets served. It is generated HERE and not in the worker on
    # purpose: the panel needs it the moment it is uploaded, and a photo that
    # takes a minute to appear reads as the upload having failed. If some day this
    # weighs, it gets moved — but then something will have to be shown meanwhile.
    display = build_community_key("photos", str(spot_id), "display.webp")
    display_bytes, width, height = make_display(data, locale=principal.locale)
    await store.put(display, display_bytes, "image/webp")

    row = (
        await session.execute(
            text(
                """
                INSERT INTO spot_photos
                    (spot_id, storage_key, content_type, size_bytes, width, height,
                     display_key, display_bytes, position, created_by)
                VALUES (:s, :k, :ct, :b, :w, :h, :dk, :db, :o, :u)
                RETURNING id, width, height, caption
                """
            ),
            {
                "s": spot_id,
                "k": key,
                "ct": info.content_type,
                "b": len(data),
                "w": width,
                "h": height,
                "dk": display,
                "db": len(display_bytes),
                "o": how_many,
                "u": principal.user_id,
            },
        )
    ).one()

    await session.execute(
        text("INSERT INTO community_profile (user_id) VALUES (:u) ON CONFLICT DO NOTHING"),
        {"u": principal.user_id},
    )
    award = AWARDS["photo_added"]
    await session.execute(
        text(AWARD_SQL.format(kind="photo_added")),
        {"u": principal.user_id, "p": award.points, "s": spot_id},
    )
    # The other half of the review by whoever went: if there was already a
    # comment, the photo just uploaded is what was missing. See
    # `_pay_review_if_due`.
    await _pay_review_if_due(session, principal.user_id, spot_id)
    await session.commit()
    return PhotoOut(**row._mapping)


@router.get("/public/spots/photos/{photo_id}")
async def photo_bytes(photo_id: uuid.UUID, session: DbSession) -> Response:
    """The image, with no session.

    The bucket is still not public: this is served by the API, which is what
    decides. It is cached aggressively because the key carries a uuid and the
    content of a key NEVER changes — without this, every opening of the panel
    downloads the whole photos from the bucket again and the platform pays for
    them.
    """
    # No session, said explicitly and not left to whatever the pooled connection
    # carried: «no hay sesión» is a REAL state here (`community/context.py`), and
    # since 0121 it is also the state in which no block applies — the public map
    # sees everything. An unbound context here would make that depend on the
    # previous transaction.
    await set_user_context(session, None)
    row = (
        await session.execute(
            text("SELECT storage_key, content_type, display_key FROM spot_photos WHERE id = :id"),
            {"id": photo_id},
        )
    ).first()
    if row is None:
        raise NotFoundError("Foto", str(photo_id))

    # Always the servable version. The original NEVER leaves here: it weighs
    # megabytes and carries inside the GPS coordinates of where the photo was
    # taken, and these photos are public. `display_key` is NULL only on rows older
    # than 0035, and there it falls back to the original because showing the heavy
    # photo is better than showing nothing — but it is a situation to be
    # extinguished, not a mode of use.
    #
    # A ghost under either key is a 404 with its own sentence, never a 500. The
    # DERIVED one is the half that most needed watching: `stored_objects` does
    # not union `display_key`, so the worker's sweep cannot see that object go
    # missing and this line is the only thing that ever says it out loud.
    ghost_message = (
        "La imagen de esta foto no está en el almacén: la ficha apunta a algo que ya no "
        "existe. Lo hemos anotado; el resto del spot sigue siendo correcto."
    )
    if row.display_key:
        return Response(
            content=await _bytes_or_ghost(
                row.display_key,
                event="spot_photo_ghost",
                message=ghost_message,
                photo=str(photo_id),
                variant="display",
            ),
            media_type="image/webp",
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )
    return Response(
        content=await _bytes_or_ghost(
            row.storage_key,
            event="spot_photo_ghost",
            message=ghost_message,
            photo=str(photo_id),
            variant="original",
        ),
        media_type=row.content_type or "application/octet-stream",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.delete("/spots/photos/{photo_id}", status_code=204)
async def delete_photo(
    photo_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Only whoever uploaded it, and RLS decides that."""
    await set_user_context(session, principal.user_id)
    row = (
        await session.execute(
            text("DELETE FROM spot_photos WHERE id = :id RETURNING storage_key, display_key"),
            {"id": photo_id},
        )
    ).first()
    if row is None:
        raise NotFoundError("Foto", str(photo_id))
    await session.commit()
    # BOTH objects: forgetting the derived one leaves rubbish nobody is going to
    # look at again and that keeps costing every month. And EACH ONE WITH ITS OWN
    # `except`, which is the half that does not show in the diff: chained, a
    # failure on the original took the attempt on the derived one with it — i.e.
    # two orphans for the price of one, and the second with not one line naming it.
    #
    # Because the derived one is the case that most needs it: `stored_objects`
    # does NOT union `display_key`, so no sweep denounces that orphan and this
    # line is the only thing that can say it. It is the same asymmetry
    # `_bytes_or_ghost` already carries written down for the download.
    store = _storage()
    await _delete_or_orphan(
        store,
        row.storage_key,
        event="spot_photo_orphan_blob",
        kind="spot_photos",
        photo=str(photo_id),
        variant="original",
    )
    if row.display_key:
        await _delete_or_orphan(
            store,
            row.display_key,
            event="spot_photo_orphan_blob",
            kind="spot_photos",
            photo=str(photo_id),
            variant="display",
        )


# --------------------------------------------------------------------------
# «¿Dónde quieres volar?»
# --------------------------------------------------------------------------


class Sugerencia(SpotPin):
    """A proposed spot, with what justifies why it comes out where it comes out."""

    #: NARROWED from the `float | None` this inherits since wave 70, and the
    #: narrowing is the point: on this route a point is always given, so the
    #: distance is always measured. It is the SAME field and the same name — that
    #: is why wave 70 chose `distance_km` for the pin instead of coining a second
    #: word for one measurement.
    distance_km: float
    #: The domain's number. It is returned so the ordering can be DEBUGGED from
    #: outside: if something comes out odd, it shows in the response without
    #: opening the database.
    score: float
    reasons: list[str] = []
    access_minutes: int | None = None
    access_difficulty: int | None = None
    has_track: bool = False


@router.get("/public/spots/search", response_model=list[Sugerencia])
async def search_to_fly(
    response: Response,
    session: DbSession,
    viewer: ViewerPrincipal,
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
    radius_km: float = Query(default=50, gt=0, le=MAX_RADIO_KM),
    drone: str | None = None,
    max_walk: int | None = Query(default=None, ge=0, le=600),
    include_restricted: bool = False,
    limit: int = Query(default=12, ge=1, le=50),
) -> list[Sugerencia]:
    """What makes the map a product and not a viewer.

    ENAIRE already shows the zones, and better than we do. What nobody does is
    cross them with places where somebody has actually flown, with how far you
    walk to get there and with how far they are from where you are — which is the
    question people have in their heads: «¿dónde puedo volar el sábado?».

    The distance filtering is done by PostGIS with `ST_DWithin` over the `geog`
    column, behind the rectangle of `_within_circle` — `ix_spots_geog` is out of
    reach under RLS and `ix_spots_lat_lon` (0144) is not. The ORDER, on
    the other hand, is set by `aerset_domain.spots.hobby_score` in Python, and
    not by an `ORDER BY` — the rule that decides what a beginner sees has to be
    readable and testable, not buried inside a query.
    """
    # Bound explicitly (see `public_author`): the studio asks this with the
    # person's session (`/studio/volar`), and their blocks apply.
    await _bind_viewer(session, viewer)

    params: dict[str, Any] = {"lat": lat, "lon": lon, "metros": radius_km * 1000}
    # Behind the rectangle the planner can index under RLS (#302, 0144).
    condiciones = [
        _within_circle(lat, lon, radius_km, params, metres="metros"),
        "status = 'published'",
    ]
    if drone:
        condiciones.append(":drone = ANY(drone_types)")
        params["drone"] = drone
    if max_walk is not None:
        # NULL is «no lo dijo», and that does not disqualify: it is accepted and
        # ordered afterwards. Excluding it would leave out nearly every new spot.
        condiciones.append("(access_minutes IS NULL OR access_minutes <= :max_walk)")
        params["max_walk"] = max_walk
    if not include_restricted:
        condiciones.append("difficulty <> ALL(:no_sugeridos)")
        params["no_sugeridos"] = list(VEREDICTOS_NO_SUGERIDOS)

    rows = (
        (
            await session.execute(
                text(
                    f"""
                    SELECT {_PIN_COLUMNS}, access_minutes, access_difficulty, classification,
                           ST_Distance(geog, ST_MakePoint(:lon, :lat)::geography) / 1000.0
                               AS distance_km,
                           EXISTS (SELECT 1 FROM spot_tracks t WHERE t.spot_id = spots.id)
                               AS has_track
                    FROM spots
                    WHERE {" AND ".join(condiciones)}
                    -- Un tope generoso antes de puntuar: se ordena en Python, así
                    -- que hay que traer suficientes candidatos para que el orden
                    -- signifique algo, pero no la provincia entera.
                    ORDER BY distance_km
                    LIMIT 200
                    """
                ),
                params,
            )
        )
        .mappings()
        .all()
    )

    sugerencias: list[Sugerencia] = []
    for row in rows:
        # The verdict is degraded BEFORE scoring, not just before painting. With
        # `hobby_score` over the stored value, a hollow `libre` would still come
        # out FIRST in the list — weight 0.0 — under a «Sin comprobar» label: the
        # product would say one thing with the label and the opposite with the
        # order, and the order is what people read first. `PESO_VEREDICTO` already
        # has a number for `desconocido` (26.0), which is the one that applies.
        data = _shown(dict(row))
        classification = data.pop("classification", None) or {}
        if isinstance(classification, str):
            classification = json.loads(classification)
        sugerencias.append(
            Sugerencia(
                **data,
                reasons=classification.get("reasons", []),
                score=hobby_score(
                    difficulty=data["difficulty"],
                    distance_km=row["distance_km"],
                    verified=row["verification"] == "verified",
                    rating_avg=float(row["rating_avg"]) if row["rating_avg"] else None,
                    has_access=row["access_minutes"] is not None
                    or row["access_difficulty"] is not None,
                    has_track=row["has_track"],
                ),
            )
        )
    sugerencias.sort(key=lambda s: s.score)
    _answer_for(response, viewer, shared=None)
    return sugerencias[:limit]
