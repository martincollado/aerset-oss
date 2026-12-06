# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's saved locations.

A point with its name, so it does not have to be looked up again every time a
shoot is prepared there. Ordinary tenant data: RLS by `tenant_id`.

## Who can (issue #186 audit)

**Any member.** Saving where you shoot is the day's work.
"""

import json
import re
import uuid
from datetime import datetime

import httpx2
import structlog
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, text

from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.refusals import LocationConflict
from aerset_api.routes._helpers import get_tenant_owned_or_404

# The two halves of the crossing this router does NOT reimplement — see the
# chapter «THE ZONE OF OPERATION» below for why each one is imported and not
# copied.
from aerset_api.routes.flight_context import _client, arcgis_query
from aerset_api.routes.geo import (
    ATTRIBUTION as MITECO_ATTRIBUTION,
)
from aerset_api.routes.geo import (
    ENAIRE_ATTRIBUTION,
    ENAIRE_VIEWER,
    ENAIRE_ZONES_URL,
    _limit_of,
)
from aerset_api.routes.logbook import CARTOCIUDAD_URL
from aerset_api.tenancy import enforce_quota
from aerset_domain.enums import Environment
from aerset_domain.geotrack import haversine_m
from aerset_domain.location_areas import (
    ASSESSMENT_CONTRACT,
    AreaKind,
    AreaReason,
    ConditionsSource,
    DerivedConditions,
    ProtectedOverlap,
    ZoneOverlap,
    circle_ring,
    close_ring,
    coverage_band,
    derive_conditions,
    validate_radius,
    validate_ring,
    worst_case,
)
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import Location, Shoot
from aerset_domain.scene3d import metres_of, zone_name

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/locations", tags=["locations"])


class LocationIn(BaseModel):
    name: str
    lat: float | None = None
    lon: float | None = None
    environment: Environment = Environment.RURAL
    in_ctr: bool = False
    near_aerodrome: bool = False
    in_protected_area: bool = False
    region: str | None = None
    # Zone floors in metres AGL (ENAIRE), per location. None = unknown.
    ctr_floor_m: int | None = None
    aerodrome_floor_m: int | None = None
    notes: str | None = None


class LocationOut(LocationIn):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    #: Where the three boxes above come from (migration 0115, issue #260). It is
    #: on the way OUT and never on the way IN, for the reason
    #: `equipment.specs_source` is: it asserts something about OUR measurement,
    #: not about the place, so a request body may not claim it.
    conditions_source: ConditionsSource = ConditionsSource.MANUAL
    override_reason: str | None = None


@router.get("", response_model=list[LocationOut])
async def list_locations(session: DbSession, principal: CurrentPrincipal) -> list[Location]:
    rows = await session.execute(
        select(Location).where(Location.tenant_id == principal.tenant_id).order_by(Location.name)
    )
    return list(rows.scalars())


@router.post("", response_model=LocationOut, status_code=201)
async def create_location(
    body: LocationIn, session: DbSession, principal: CurrentPrincipal
) -> Location:
    await enforce_quota(session, principal.tenant_id, "locations", locale=principal.locale)
    location = Location(tenant_id=principal.tenant_id, **body.model_dump())
    session.add(location)
    await session.flush()
    # The boxes and floors are ANSWERED from the point (#309): a new location
    # has no areas yet, so the point is the zone of operation. A client that
    # sent its own boxes gets them replaced by the measurement — the same rule
    # the areas already follow — and keeps them only if the sources are dark.
    await _measure_point_into(session, location)
    return location


@router.get("/{location_id}", response_model=LocationOut)
async def get_location(
    location_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> Location:
    return await get_tenant_owned_or_404(session, Location, principal.tenant_id, location_id)


@router.patch("/{location_id}", response_model=LocationOut)
async def update_location(
    location_id: uuid.UUID, body: LocationIn, session: DbSession, principal: CurrentPrincipal
) -> Location:
    location = await get_tenant_owned_or_404(session, Location, principal.tenant_id, location_id)
    values = body.model_dump()
    moved = (body.lat, body.lon) != (location.lat, location.lon)
    if ConditionsSource(location.conditions_source) is not ConditionsSource.MANUAL:
        # The three boxes are ANSWERED here, not asked: this form still sends
        # them —a PATCH replaces the whole row, so blanking them would be worse—
        # and letting them through would silently undo a measurement with the
        # checkbox that was painted from it. Contradicting a measurement is
        # `PUT …/conditions`, which demands a written reason. The floors go with
        # them (#309): the studio form no longer sends them, and a PATCH without
        # them would blank the floor that keeps a TMA from 305 m out of a 60 m
        # flight.
        for box in ("in_ctr", "near_aerodrome", "in_protected_area", *_FLOORS):
            values.pop(box)
    else:
        # A MANUAL row keeps whatever floors it had when the form does not send
        # them: `None` in the body is «not asked», not «erase».
        for floor in _FLOORS:
            if floor not in body.model_fields_set:
                values.pop(floor)
    for key, value in values.items():
        setattr(location, key, value)
    await session.flush()
    if moved or ConditionsSource(location.conditions_source) is ConditionsSource.MANUAL:
        # A new point is a new measurement; an old MANUAL row gets measured the
        # first time it is saved. With areas drawn, the areas decide (#260).
        if await _has_areas(session, location):
            await _rederive(session, location, principal)
        else:
            await _measure_point_into(session, location)
    return location


_FLOORS = ("ctr_floor_m", "aerodrome_floor_m")

#: The radius the point is measured over when a location has no areas. Small on
#: purpose: it is the take-off point, and 25 m is the error of the pin somebody
#: drops on a map at the zoom they drop it.
POINT_RADIUS_M = 25


async def _has_areas(session, location: Location) -> bool:
    return bool(
        (
            await session.execute(
                text(
                    "SELECT 1 FROM location_areas WHERE tenant_id = :t AND location_id = :l LIMIT 1"
                ),
                {"t": location.tenant_id, "l": location.id},
            )
        ).first()
    )


async def _protected_at(session, lat: float, lon: float) -> list[ProtectedOverlap] | None:
    """MITECO's spaces AT the point. `None` when the query broke, never `[]`."""
    try:
        rows = (
            await session.execute(
                text(
                    "SELECT source, name, designation, designation_code, authority, region "
                    "FROM protected_areas "
                    "WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)) "
                    "ORDER BY source, name"
                ),
                {"lat": lat, "lon": lon},
            )
        ).all()
    except Exception:
        log.exception("location_point_protected_failed")
        return None
    return [
        ProtectedOverlap(
            source=r[0],
            name=r[1],
            designation=r[2],
            designation_code=r[3],
            authority=r[4],
            region=r[5],
            coverage=1.0,
        )
        for r in rows
    ]


async def measure_point(
    session, lat: float, lon: float
) -> tuple[DerivedConditions | None, list[ZoneOverlap], list[ProtectedOverlap]]:
    """The three boxes and their floors for a POINT, from ENAIRE and MITECO.

    `None` for the conditions when either source did not answer: a box a source
    could not be asked about is not a box that is off.
    """
    ring = circle_ring(lat, lon, POINT_RADIUS_M)
    try:
        features = await _zones_over(ring)
    except Exception:
        log.exception("location_point_zones_failed")
        features = None
    spaces = await _protected_at(session, lat, lon)
    zones = [_overlap_of(f, 1.0) for f in features or []]
    if features is None or spaces is None:
        return None, zones, spaces or []
    return derive_conditions(zones, spaces), zones, spaces


async def _measure_point_into(session, location: Location) -> None:
    if location.lat is None or location.lon is None:
        return
    if ConditionsSource(location.conditions_source) is ConditionsSource.OVERRIDE:
        return
    measured, _, _ = await measure_point(session, location.lat, location.lon)
    if measured is None:
        return
    location.in_ctr = measured.in_ctr
    location.near_aerodrome = measured.near_aerodrome
    location.in_protected_area = measured.in_protected_area
    location.ctr_floor_m = measured.ctr_floor_m
    location.aerodrome_floor_m = measured.aerodrome_floor_m
    location.conditions_source = ConditionsSource.MEASURED
    location.override_reason = None
    await session.flush()


class ProbePlace(BaseModel):
    """Where the point is, from IGN's CartoCiudad. A SUGGESTION to confirm."""

    name: str | None
    municipality: str | None
    province: str | None
    #: The INE code of the autonomous community, `01`…`19`. The web holds the
    #: INE's long names (the MIR form's), in that same order.
    region_code: str | None


class LocationProbeOut(BaseModel):
    lat: float
    lon: float
    place: ProbePlace | None
    #: `URBAN` when the nearest address is a street a few metres away, `RURAL`
    #: otherwise; `None` when nothing answered. Pre-selected, never imposed.
    environment_hint: Environment | None
    #: Both sources answered: `measured` is what a save would write.
    available: bool
    measured: dict[str, bool] | None
    ctr_floor_m: int | None
    aerodrome_floor_m: int | None
    zones: list[ZoneOverlapOut]
    protected_areas: list[ProtectedOverlapOut]
    zones_attribution: str
    protected_attribution: str


#: CartoCiudad's `tip_via` values that are a settlement's STREETS. A dispersed
#: hamlet (`DISEMINADOS`), a road (`CARRETERA`) or a track is not.
_URBAN_WAYS = frozenset(
    {"CALLE", "AVENIDA", "PLAZA", "PASEO", "RONDA", "TRAVESIA", "GLORIETA", "PASAJE", "BULEVAR"}
)
#: How close the nearest address must be to read the point as in a town.
_URBAN_WITHIN_M = 80


def _title(text_: str) -> str:
    small = {"de", "del", "la", "las", "los", "el", "y"}
    words = re.sub(r"-[A-Z]$", "", text_.strip()).lower().split()
    return " ".join(w if (i and w in small) else w[:1].upper() + w[1:] for i, w in enumerate(words))


async def _reverse(lat: float, lon: float) -> dict | None:
    try:
        async with httpx2.AsyncClient(timeout=6.0) as client:
            res = await client.get(
                CARTOCIUDAD_URL,
                params={"lat": f"{lat:.6f}", "lon": f"{lon:.6f}", "outputformat": "json"},
            )
        answer = res.json() if res.status_code == 200 and res.content else None
    except httpx2.HTTPError, ValueError:
        log.info("cartociudad_sin_respuesta")
        return None
    return answer if isinstance(answer, dict) else None


def place_of(
    answer: dict | None, lat: float, lon: float
) -> tuple[ProbePlace | None, Environment | None]:
    if not answer or not (answer.get("muni") or answer.get("poblacion")):
        return None, None
    muni = (answer.get("muni") or answer.get("poblacion") or "").strip()
    way = (answer.get("tip_via") or "").strip().upper()
    address = (answer.get("address") or "").strip()
    if way == "DISEMINADOS" and address:
        name = f"{_title(address)} ({muni})" if _title(address) != muni else muni
    else:
        name = (answer.get("poblacion") or muni).strip()
    code = (answer.get("comunidadAutonomaCode") or "").strip() or None
    distance = None
    if answer.get("lat") is not None and answer.get("lng") is not None:
        distance = haversine_m(lat, lon, float(answer["lat"]), float(answer["lng"]))
    environment = (
        Environment.URBAN
        if way in _URBAN_WAYS and distance is not None and distance <= _URBAN_WITHIN_M
        else Environment.RURAL
    )
    return (
        ProbePlace(
            name=name,
            municipality=muni,
            province=(answer.get("province") or "").strip() or None,
            region_code=code if code and code.isdigit() and 1 <= int(code) <= 19 else None,
        ),
        environment,
    )


@router.get("/probe", response_model=LocationProbeOut)
async def probe_point(
    lat: float, lon: float, session: DbSession, principal: CurrentPrincipal
) -> LocationProbeOut:
    """What the product would answer for a point, BEFORE it is saved (#309).

    The studio's form asks for a pin and a name; everything else is read here and
    shown to be confirmed: the place from CartoCiudad, the zones from ENAIRE, the
    protected spaces from MITECO. Nothing is written — a save measures again.
    """
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(status_code=422, detail="lat/lon out of range")
    measured, zones, spaces = await measure_point(session, lat, lon)
    place, environment = place_of(await _reverse(lat, lon), lat, lon)
    return LocationProbeOut(
        lat=lat,
        lon=lon,
        place=place,
        environment_hint=environment,
        available=measured is not None,
        measured=measured.as_wire() if measured else None,
        ctr_floor_m=measured.ctr_floor_m if measured else None,
        aerodrome_floor_m=measured.aerodrome_floor_m if measured else None,
        zones=[_zone_out(z) for z in zones],
        protected_areas=[_protected_out(p) for p in spaces],
        zones_attribution=ENAIRE_ATTRIBUTION,
        protected_attribution=MITECO_ATTRIBUTION,
    )


# `/probe` has to be tried BEFORE `/{location_id}`, or «probe» is read as an id
# and answered 422. The models it returns live further down this module, so it
# cannot simply be written above; it is moved to the head of the router instead.
router.routes.insert(0, router.routes.pop())


@router.delete("/{location_id}", status_code=204)
async def delete_location(
    location_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Delete a location, its areas with it. Refused while a shoot is planned there.

    `shoots.location_id` is `ON DELETE RESTRICT` — deleting a place must never
    take the shoots planned at it — so the question is asked HERE and answered
    with the count: left to the constraint it was a 500 (pro, 2026-09-28).
    """
    location = await get_tenant_owned_or_404(session, Location, principal.tenant_id, location_id)
    shoots = (
        await session.execute(
            select(func.count())
            .select_from(Shoot)
            .where(Shoot.tenant_id == principal.tenant_id, Shoot.location_id == location_id)
        )
    ).scalar_one()
    if shoots == 1:
        raise LocationConflict(
            refusal(
                "location.used_by_shoots_one", principal.locale, name=location.name, count=shoots
            ),
            code="location.used_by_shoots_one",
        )
    if shoots:
        raise LocationConflict(
            refusal(
                "location.used_by_shoots_many", principal.locale, name=location.name, count=shoots
            ),
            code="location.used_by_shoots_many",
        )
    await session.delete(location)


# ---------------------------------------------------------------------------
# THE ZONE OF OPERATION: areas, and the assessment BY REGION (issue #260)
# ---------------------------------------------------------------------------
#
# The owner, 2026-09-09: «un rodaje se hace sobre varios puntos; una localización
# puede tener varios puntos o regiones y se calcula en base a eso».
#
# The arithmetic is `aerset_domain.location_areas`, pure and tested on its own.
# What lives here is the I/O it cannot do: the polygon that goes to ENAIRE, the
# PostGIS intersection against MITECO's spaces, and the writing back of the three
# boxes the permit engine reads.
#
# ## Nothing here is new machinery, and that is deliberate
#
# `flight_context` (migration 0107) already crosses the TRACK of a flight against
# these same layers. A polygon is that question with a surface instead of a line,
# so the parts that do not care which geometry it is are IMPORTED and not copied:
# `arcgis_query` (the rule that a missing ArcGIS service answers 200 with an error
# body, so a status code alone reads an outage as «nothing found»), `_limit_of`
# (the value, its unit and its vertical reference arrive apart and are assembled
# in ONE place), and the ENAIRE constants with their attribution.
#
# What is NOT shared is the crossing itself, because it is not the same
# computation: a track asks «which samples are inside» and answers with a STRETCH
# in time; an area asks «what fraction of my surface is inside» and answers with a
# COVERAGE. Both are `ST_Intersects` underneath and neither can be expressed as
# the other.
#
# ## The coverage is measured in SQUARE METRES and never in square degrees
#
# `location_areas.geom` is `geography` for exactly this: `ST_Area` over
# `geometry(4326)` answers in square degrees, a number that does not fail, can be
# painted on a screen and means nothing. `protected_areas.geom` is `geometry`
# —its question is intersection, not surface— so the two are crossed with an
# explicit `::geometry` and the RESULT is cast back to `geography` to be measured.

#: Areas per location, and it is a cap on OUR OWN work before it is a cap on
#: anybody's drawing: the assessment sends one polygon query to ENAIRE per area,
#: so twenty areas is twenty round trips on one screen. Twelve is well past what
#: a shoot has been seen to need (the four of a town square, the two of a
#: hillside) and it is a number somebody hits and can act on, unlike a timeout.
MAX_AREAS_PER_LOCATION = 12

#: The fields ENAIRE publishes per zone. The same list `flight_context._ZONE_FIELDS
#: holds, minus nothing: a zone answered to a polygon is the same row as a zone
#: answered to a line, and asking for fewer fields here would make the two screens
#: describe the same zone differently.
_ZONE_FIELDS = (
    "identifier,name,type,extendedProperties,reasons,message,lower,lowerReference,"
    "upper,upperReference,uom,name_authority,updateDateTime"
)


class AreaIn(BaseModel):
    """What the editor sends. A circle sends its CENTRE and its RADIUS.

    **The polygon of a circle is built by the server and never by the browser**,
    and that is the seam that matters: `circle_ring` walks the sphere, and the
    obvious client-side version (metres ÷ 111.320) draws an ellipse 38 % too wide
    at 43,5° N. Two implementations of that is two different circles for one
    radius, and only one of them is stored. The editor draws its preview with the
    SAME function compiled to the browser (`lib/areas.ts`), which is a preview and
    not the record.
    """

    name: str
    kind: AreaKind
    #: `[[lon, lat], …]` for a polygon. **LON FIRST**, which is what GeoJSON
    #: expects and the opposite of what a mapping library wants for a point.
    #: Ignored for a circle.
    ring: list[list[float]] | None = None
    centre_lat: float | None = None
    centre_lon: float | None = None
    radius_m: float | None = None


class AreaOut(BaseModel):
    """One stored area, with the outline a map can draw and its surface."""

    id: uuid.UUID
    name: str
    kind: AreaKind
    centre_lat: float | None
    centre_lon: float | None
    radius_m: float | None
    #: `GENERATED ALWAYS AS (ST_Area(geom))`, square metres. Never written.
    area_m2: float
    ring: list[list[float]]


class ZoneOverlapOut(BaseModel):
    name: str | None
    identifier: str | None
    kind: str | None
    reasons: str | None
    message: str | None
    authority: str | None
    lower_limit: str | None
    upper_limit: str | None
    updated_at: str | None
    #: 0.0 … 1.0 of the AREA's surface, not of the zone's.
    coverage: float
    #: `edge` · `partial` · `whole`. The band is named on the wire so the
    #: interface says «toca el borde» in words instead of painting a rounded 0 %.
    band: str


class ProtectedOverlapOut(BaseModel):
    source: str | None
    name: str | None
    designation: str | None
    designation_code: str | None
    authority: str | None
    region: str | None
    coverage: float
    band: str


class WorstCaseOut(BaseModel):
    """The hardest thing that applies, and WHOSE it is. Never a verdict.

    `limit_basis` is `CATALOGUE` when nothing over the area publishes a lower
    ceiling than the open category's general one, and `ZONE` when something does —
    the same two values, with the same meaning, that the flight sheet already
    prints. A third would be this product having an opinion about an operation.
    """

    limit_m: float
    limit_basis: str
    limit_zone: str | None
    zones: int
    worst_coverage: float
    most_covering: str | None


class AreaAssessmentOut(BaseModel):
    """One area, and everything published that touches it."""

    id: uuid.UUID
    name: str
    area_m2: float
    zones: list[ZoneOverlapOut]
    protected_areas: list[ProtectedOverlapOut]
    worst_case: WorstCaseOut


class ConditionsOut(BaseModel):
    """The three boxes: what is STORED, what was MEASURED, and whether they differ.

    Both, side by side, and the screen decides nothing on its own. The permit
    engine reads `stored` and only `stored` — its contract has not moved.
    """

    stored: dict[str, bool]
    source: ConditionsSource
    override_reason: str | None
    #: `None` when there is nothing to measure (no areas, or ENAIRE was dark).
    measured: dict[str, bool] | None
    differs: bool


class LocationAssessmentOut(BaseModel):
    """The assessment of a location BY REGION, worst case per area and overall.

    `available: false` means the crossing could not be performed, and it is a
    first-class answer: reporting «no zone is on record over this place» because
    a query broke is the one thing this endpoint must never do. `reason_key` says
    which of the two it is, and it is a KEY and never a sentence — the words are
    composed at the edge, in the language of whoever is reading (#226).
    """

    contract: str = ASSESSMENT_CONTRACT
    location_id: uuid.UUID
    available: bool
    #: A key of `AreaReason`. Present on an UNAVAILABLE assessment and also on an
    #: available one that carries a caveat (`ZONES_PUBLISHED_TODAY`), which is the
    #: same shape `flight_context` settled on and for the same measured reason.
    reason_key: str | None
    areas: list[AreaAssessmentOut]
    #: Every zone any area crosses, once, with the greatest coverage of any of
    #: them. What the operator reads before deciding where to stand.
    zones: list[ZoneOverlapOut]
    protected_areas: list[ProtectedOverlapOut]
    worst_case: WorstCaseOut
    conditions: ConditionsOut
    attribution: str = ENAIRE_ATTRIBUTION
    protected_attribution: str = MITECO_ATTRIBUTION
    viewer_url: str = ENAIRE_VIEWER
    #: ENAIRE's own edit date for the newest zone returned, and MITECO's dataset
    #: vintage. A source without its date is an assertion.
    zones_as_of: str | None = None
    protected_as_of: str | None = None


# --- Reading and writing an area ---------------------------------------------

#: What every read of an area selects. The outline comes out as GeoJSON and never
#: as the stored value: a `geography` read raw is hex EWKB, which no map draws.
_AREA_COLUMNS = (
    "id, name, kind, centre_lat, centre_lon, radius_m, area_m2, "
    "ST_AsGeoJSON(geom::geometry) AS outline"
)


def _ring_of(outline: str | None) -> list[list[float]]:
    """The first ring of a stored polygon, `[[lon, lat], …]`.

    Only the first: migration 0115 stores `geography(Polygon,4326)`, so a hole is
    not representable and a second ring cannot exist. Written as an index rather
    than a loop precisely so that the day the column becomes a MultiPolygon this
    is a place that has to be looked at.
    """
    if not outline:
        return []
    rings = (json.loads(outline) or {}).get("coordinates") or []
    return [[float(v[0]), float(v[1])] for v in rings[0]] if rings else []


def _area_out(row) -> AreaOut:
    return AreaOut(
        id=row.id,
        name=row.name,
        kind=AreaKind(row.kind),
        centre_lat=row.centre_lat,
        centre_lon=row.centre_lon,
        radius_m=row.radius_m,
        area_m2=row.area_m2,
        ring=_ring_of(row.outline),
    )


def _wkt(ring: list[list[float]]) -> str:
    """A closed ring as `POLYGON((lon lat, …))`.

    `%.7f` and not `repr`: seven decimals of a degree is about a centimetre, which
    is four orders of magnitude finer than anything either source publishes, and
    it keeps a stored outline from carrying seventeen digits of float noise that
    read as precision.
    """
    vertices = ", ".join(f"{v[0]:.7f} {v[1]:.7f}" for v in close_ring(ring))
    return f"POLYGON(({vertices}))"


def _geometry_of(body: AreaIn) -> tuple[str, float | None, float | None, float | None]:
    """The WKT to store and the centre/radius to keep beside it, or a 422.

    A circle is turned into its polygon HERE — see `AreaIn.ring` — so there is one
    definition of what a radius means and the browser's is a preview.
    """
    if body.kind == AreaKind.CIRCLE:
        refused = validate_radius(body.radius_m)
        if refused or body.centre_lat is None or body.centre_lon is None:
            raise HTTPException(422, (refused or AreaReason.RING_TOO_SHORT).value)
        ring = circle_ring(body.centre_lat, body.centre_lon, float(body.radius_m))
        return _wkt(ring), body.centre_lat, body.centre_lon, float(body.radius_m)

    ring = body.ring or []
    refused = validate_ring(ring)
    if refused:
        # The KEY on the wire and never a sentence: the editor composes the words
        # in the language of whoever is drawing (#226). A 422 whose body is a
        # Spanish string is a 422 the German screen cannot say out loud.
        raise HTTPException(422, refused.value)
    return _wkt(ring), None, None, None


@router.get("/{location_id}/areas", response_model=list[AreaOut])
async def list_areas(
    location_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[AreaOut]:
    await get_tenant_owned_or_404(session, Location, principal.tenant_id, location_id)
    rows = await session.execute(
        text(
            f"SELECT {_AREA_COLUMNS} FROM location_areas "
            "WHERE tenant_id = :t AND location_id = :l ORDER BY created_at"
        ),
        {"t": principal.tenant_id, "l": location_id},
    )
    return [_area_out(row) for row in rows]


@router.post("/{location_id}/areas", response_model=AreaOut, status_code=201)
async def create_area(
    location_id: uuid.UUID, body: AreaIn, session: DbSession, principal: CurrentPrincipal
) -> AreaOut:
    location = await get_tenant_owned_or_404(session, Location, principal.tenant_id, location_id)
    existing = (
        await session.execute(
            text("SELECT count(*) FROM location_areas WHERE tenant_id = :t AND location_id = :l"),
            {"t": principal.tenant_id, "l": location_id},
        )
    ).scalar_one()
    if existing >= MAX_AREAS_PER_LOCATION:
        raise HTTPException(409, "location_areas.too_many")

    wkt, lat, lon, radius = _geometry_of(body)
    row = (
        await session.execute(
            text(
                "INSERT INTO location_areas"
                "(tenant_id, location_id, name, kind, geom, centre_lat, centre_lon, radius_m) "
                "VALUES (:t, :l, :n, :k, "
                # CCW on purpose: for a `geography` polygon the winding decides
                # which side is the inside, and a clockwise ring of a big enough
                # area is the whole planet minus the field. It makes no difference
                # at the sizes `MAX_RADIUS_M` allows — measured, same square metre
                # either way — and it costs nothing to not depend on that.
                "  ST_ForcePolygonCCW(ST_GeomFromText(:w, 4326))::geography, "
                "  :clat, :clon, :r) "
                f"RETURNING {_AREA_COLUMNS}"
            ),
            {
                "t": principal.tenant_id,
                "l": location_id,
                "n": body.name.strip(),
                "k": body.kind.value,
                "w": wkt,
                "clat": lat,
                "clon": lon,
                "r": radius,
            },
        )
    ).one()
    await _rederive(session, location, principal)
    return _area_out(row)


@router.patch("/{location_id}/areas/{area_id}", response_model=AreaOut)
async def update_area(
    location_id: uuid.UUID,
    area_id: uuid.UUID,
    body: AreaIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> AreaOut:
    location = await get_tenant_owned_or_404(session, Location, principal.tenant_id, location_id)
    wkt, lat, lon, radius = _geometry_of(body)
    row = (
        await session.execute(
            text(
                "UPDATE location_areas SET name = :n, kind = :k, "
                "  geom = ST_ForcePolygonCCW(ST_GeomFromText(:w, 4326))::geography, "
                "  centre_lat = :clat, centre_lon = :clon, radius_m = :r, updated_at = now() "
                "WHERE id = :id AND tenant_id = :t AND location_id = :l "
                f"RETURNING {_AREA_COLUMNS}"
            ),
            {
                "id": area_id,
                "t": principal.tenant_id,
                "l": location_id,
                "n": body.name.strip(),
                "k": body.kind.value,
                "w": wkt,
                "clat": lat,
                "clon": lon,
                "r": radius,
            },
        )
    ).one_or_none()
    if row is None:
        # 404 and not 403: under RLS a row of another studio and a row that never
        # existed are the same absence, and saying which would be the leak.
        raise HTTPException(404, "location_areas.not_found")
    await _rederive(session, location, principal)
    return _area_out(row)


@router.delete("/{location_id}/areas/{area_id}", status_code=204)
async def delete_area(
    location_id: uuid.UUID,
    area_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
) -> None:
    location = await get_tenant_owned_or_404(session, Location, principal.tenant_id, location_id)
    await session.execute(
        text("DELETE FROM location_areas WHERE id = :id AND tenant_id = :t AND location_id = :l"),
        {"id": area_id, "t": principal.tenant_id, "l": location_id},
    )
    await _rederive(session, location, principal)


# --- The crossing -------------------------------------------------------------


async def _zones_over(ring: list[list[float]]) -> list[dict] | None:
    """The UAS zones ENAIRE publishes over one outline, or `None` if it went dark.

    `esriGeometryPolygon` with `spatialRel=esriSpatialRelIntersects`, which is the
    polygon twin of the `esriGeometryPolyline` `flight_context._line_query` sends
    for a track. `outSR=4326` is not optional when geometry is asked for: without
    it the service projects to Web Mercator and metres-from-the-origin plotted as
    degrees land the polygon in the Gulf of Guinea. `geo.py::_point_query` and
    `flight_context._line_query` both write that same sentence.

    `None` and never `[]` on a failure: an outage read as «no zones» is the one
    answer this product must never give.
    """
    if len(ring) < 4:
        return []
    params = {
        "geometry": json.dumps({"rings": [ring], "spatialReference": {"wkid": 4326}}),
        "geometryType": "esriGeometryPolygon",
        "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": _ZONE_FIELDS,
        "returnGeometry": "true",
        "outSR": 4326,
        "f": "json",
    }
    async with _client() as client:
        payload = await arcgis_query(client, ENAIRE_ZONES_URL, params)
    return None if payload is None else payload.get("features", [])


async def _coverages(session, area_id: uuid.UUID, rings: list[list[list[float]]]) -> list[float]:
    """What fraction of ONE area each zone covers, in one round trip.

    The zones travel as a JSON array and are unnested into rows, so the
    intersection and the division both happen in PostGIS — for eight zones that is
    one query instead of eight. The same shape, for the same reason,
    `flight_context._protected_areas` uses for the samples of a track.

    A zone whose intersection rounds to nothing comes back **0.0 and is kept**:
    the service said the polygons meet, so the zone's EDGE runs through the area,
    and that is precisely the case somebody walks into.
    """
    if not rings:
        return []
    geojson = [json.dumps({"type": "Polygon", "coordinates": [ring]}) for ring in rings]
    rows = (
        await session.execute(
            text(
                """
                WITH z(idx, g) AS (
                    SELECT ordinality - 1,
                           ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(value), 4326))
                      FROM unnest(CAST(:rings AS text[])) WITH ORDINALITY AS t(value, ordinality)
                )
                SELECT z.idx,
                       COALESCE(
                           ST_Area(ST_Intersection(a.geom::geometry, z.g)::geography)
                           / NULLIF(a.area_m2, 0), 0)
                  FROM location_areas a, z
                 WHERE a.id = :id
                 ORDER BY z.idx
                """
            ),
            {"id": area_id, "rings": geojson},
        )
    ).all()
    return [min(1.0, max(0.0, float(row[1]))) for row in rows]


async def _protected_over(
    session, tenant_id: str, location_id: uuid.UUID
) -> tuple[dict[uuid.UUID, list[ProtectedOverlap]] | None, str | None]:
    """MITECO's spaces over every area of the location, in ONE query.

    `authority` is the useful output and the reason this exists: overflying a
    protected space is not forbidden, it needs THAT space's manager's
    authorisation, so WHO TO ASK is the answer. `geo.py` and
    `flight_context._protected_areas` write the same sentence about the same table.

    Fails CLOSED: any exception is `None`, never an empty mapping. «No space is on
    record over this zone» and «the query broke» are the two answers this section
    exists to keep apart.
    """
    try:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT a.id, p.source, p.name, p.designation, p.designation_code,
                           p.authority, p.region, p.dataset_vintage,
                           COALESCE(
                               ST_Area(ST_Intersection(a.geom::geometry, p.geom)::geography)
                               / NULLIF(a.area_m2, 0), 0) AS coverage
                      FROM location_areas a
                      JOIN protected_areas p ON ST_Intersects(a.geom::geometry, p.geom)
                     WHERE a.tenant_id = :t AND a.location_id = :l
                     ORDER BY p.source, p.name
                    """
                ),
                {"t": tenant_id, "l": location_id},
            )
        ).all()
    except Exception:
        log.exception("location_assessment_protected_areas_failed")
        return None, None

    by_area: dict[uuid.UUID, list[ProtectedOverlap]] = {}
    for row in rows:
        by_area.setdefault(row[0], []).append(
            ProtectedOverlap(
                source=row[1],
                name=row[2],
                designation=row[3],
                designation_code=row[4],
                authority=row[5],
                region=row[6],
                coverage=min(1.0, max(0.0, float(row[8]))),
            )
        )
    return by_area, (rows[0][7] if rows else None)


def _overlap_of(feature: dict, coverage: float) -> ZoneOverlap:
    attributes = feature.get("attributes") or {}
    return ZoneOverlap(
        name=zone_name(attributes.get("name")),
        identifier=attributes.get("Identifier") or attributes.get("identifier"),
        # `extendedProperties` and not `type`, which is what `geo.py` reads for
        # the same field: `type` is `COMMON`/`CUSTOMIZED` and says nothing an
        # operator can act on. `_zones_section` takes the same line.
        kind=attributes.get("extendedProperties"),
        reasons=attributes.get("reasons"),
        message=attributes.get("message"),
        authority=(attributes.get("name_authority") or "").strip() or None,
        lower_limit=_limit_of(attributes, "lower"),
        upper_limit=_limit_of(attributes, "upper"),
        # In METRES: 119 of ENAIRE's zones publish their limits in feet, and read
        # raw the ceiling arithmetic took 3.000 ft for 3.000 m (#292 found it on
        # the airspace route; this is the same field one module over).
        upper_m=metres_of(attributes.get("upper"), attributes.get("uom")),
        upper_reference=attributes.get("upperReference"),
        lower_m=metres_of(attributes.get("lower"), attributes.get("uom")),
        lower_reference=attributes.get("lowerReference"),
        updated_at=(attributes.get("updateDateTime") or "").strip() or None,
        coverage=coverage,
    )


def _zone_out(overlap: ZoneOverlap) -> ZoneOverlapOut:
    return ZoneOverlapOut(
        name=overlap.name,
        identifier=overlap.identifier,
        kind=overlap.kind,
        reasons=overlap.reasons,
        message=overlap.message,
        authority=overlap.authority,
        lower_limit=overlap.lower_limit,
        upper_limit=overlap.upper_limit,
        updated_at=overlap.updated_at,
        coverage=round(overlap.coverage, 4),
        band=coverage_band(overlap.coverage),
    )


def _protected_out(overlap: ProtectedOverlap) -> ProtectedOverlapOut:
    return ProtectedOverlapOut(
        source=overlap.source,
        name=overlap.name,
        designation=overlap.designation,
        designation_code=overlap.designation_code,
        authority=overlap.authority,
        region=overlap.region,
        coverage=round(overlap.coverage, 4),
        band=coverage_band(overlap.coverage),
    )


def _worst_out(zones: list[ZoneOverlap]) -> WorstCaseOut:
    verdict = worst_case(zones)
    return WorstCaseOut(
        limit_m=verdict.limit.metres,
        limit_basis=verdict.limit.basis.value,
        limit_zone=verdict.limit.zone,
        zones=verdict.zones,
        worst_coverage=round(verdict.worst_coverage, 4),
        most_covering=verdict.most_covering,
    )


async def _assess(
    session, principal, location: Location
) -> tuple[LocationAssessmentOut, DerivedConditions | None]:
    """The whole crossing. Returns the document AND what it measured.

    The second half of the tuple is what `_rederive` writes back, and it is
    `None` whenever the measurement could not be made — there are no areas, or
    ENAIRE was dark. **A section that could not be consulted must never be able to
    clear a box**, which is what a plain `False` here would do silently.
    """
    rows = (
        await session.execute(
            text(
                f"SELECT {_AREA_COLUMNS} FROM location_areas "
                "WHERE tenant_id = :t AND location_id = :l ORDER BY created_at"
            ),
            {"t": principal.tenant_id, "l": location.id},
        )
    ).all()

    stored = {
        "in_ctr": location.in_ctr,
        "near_aerodrome": location.near_aerodrome,
        "in_protected_area": location.in_protected_area,
    }

    def document(
        *,
        available: bool,
        reason: AreaReason | None,
        areas: list[AreaAssessmentOut],
        zones: list[ZoneOverlap],
        protected: list[ProtectedOverlap],
        measured: dict[str, bool] | None,
        zones_as_of: str | None = None,
        protected_as_of: str | None = None,
    ) -> LocationAssessmentOut:
        return LocationAssessmentOut(
            location_id=location.id,
            available=available,
            reason_key=reason.value if reason else None,
            areas=areas,
            zones=[_zone_out(z) for z in zones],
            protected_areas=[_protected_out(p) for p in protected],
            worst_case=_worst_out(zones),
            conditions=ConditionsOut(
                stored=stored,
                source=ConditionsSource(location.conditions_source),
                override_reason=location.override_reason,
                measured=measured,
                differs=measured is not None and measured != stored,
            ),
            zones_as_of=zones_as_of,
            protected_as_of=protected_as_of,
        )

    if not rows:
        # NOT a failure: it is the ordinary state of every location that existed
        # before #260, and those go on being assessed by their point exactly as
        # they were. The key says which of the two it is.
        reason = AreaReason.NO_AREAS if (location.lat is not None) else AreaReason.NOT_LOCATED
        return document(
            available=True,
            reason=reason,
            areas=[],
            zones=[],
            protected=[],
            measured=None,
        ), None

    protected_by_area, protected_as_of = await _protected_over(
        session, principal.tenant_id, location.id
    )

    assessed: list[AreaAssessmentOut] = []
    every_zone: list[ZoneOverlap] = []
    every_protected: list[ProtectedOverlap] = []
    newest: str | None = None
    zones_reachable = True

    for row in rows:
        ring = _ring_of(row.outline)
        features = await _zones_over(ring)
        if features is None:
            zones_reachable = False
            features = []
        rings = [
            (feature.get("geometry") or {}).get("rings", [[]])[0]
            for feature in features
            if ((feature.get("geometry") or {}).get("rings") or [])
        ]
        with_geometry = [
            feature for feature in features if ((feature.get("geometry") or {}).get("rings") or [])
        ]
        coverages = await _coverages(session, row.id, rings) if rings else []
        overlaps = [
            _overlap_of(feature, coverages[i] if i < len(coverages) else 0.0)
            for i, feature in enumerate(with_geometry)
        ]
        # A zone ENAIRE returned WITHOUT geometry is kept with coverage 0: the
        # service said it intersects, and dropping it would be letting a missing
        # outline delete a zone somebody published. Same decision `_zones_section`
        # takes for a zone no sample fell inside.
        overlaps += [
            _overlap_of(feature, 0.0)
            for feature in features
            if not ((feature.get("geometry") or {}).get("rings") or [])
        ]
        for overlap in overlaps:
            if overlap.updated_at and (newest is None or overlap.updated_at > newest):
                newest = overlap.updated_at
        here = protected_by_area.get(row.id, []) if protected_by_area else []
        assessed.append(
            AreaAssessmentOut(
                id=row.id,
                name=row.name,
                area_m2=row.area_m2,
                zones=[_zone_out(o) for o in overlaps],
                protected_areas=[_protected_out(p) for p in here],
                worst_case=_worst_out(overlaps),
            )
        )
        every_zone += overlaps
        every_protected += here

    # One row per zone across every area, keeping the GREATEST coverage: the same
    # CTR touching three areas is one zone in the list somebody reads, and the
    # number beside it has to be the worst of the three and not the last one.
    merged: dict[tuple[str | None, str | None], ZoneOverlap] = {}
    for overlap in every_zone:
        key = (overlap.identifier, overlap.name)
        if key not in merged or overlap.coverage > merged[key].coverage:
            merged[key] = overlap
    merged_protected: dict[tuple[str | None, str | None], ProtectedOverlap] = {}
    for space in every_protected:
        key = (space.source, space.name)
        if key not in merged_protected or space.coverage > merged_protected[key].coverage:
            merged_protected[key] = space

    zones = list(merged.values())
    spaces = list(merged_protected.values())
    derived = (
        derive_conditions(zones, spaces)
        if zones_reachable and protected_by_area is not None
        else None
    )
    reason: AreaReason | None = AreaReason.ZONES_PUBLISHED_TODAY
    if not zones_reachable:
        reason = AreaReason.ZONES_UNREACHABLE
    elif protected_by_area is None:
        reason = AreaReason.PROTECTED_AREAS_UNREACHABLE

    return document(
        available=zones_reachable and protected_by_area is not None,
        reason=reason,
        areas=assessed,
        zones=zones,
        protected=spaces,
        measured=derived.as_wire() if derived is not None else None,
        zones_as_of=newest,
        protected_as_of=protected_as_of,
    ), derived


async def _rederive(session, location: Location, principal) -> None:
    """Write the measured boxes back onto the location, unless somebody overrode.

    **Why the boxes are STORED and not computed on read.** The permit engine, the
    dossier, the MIR communication and the shoot all read `locations.in_ctr` and
    its two siblings, and they do it in the middle of a transaction that has no
    business making six HTTP requests to ENAIRE. Storing keeps that contract
    exactly where it was — three booleans on a row — and it is also what makes the
    derivation VISIBLE: the screen can show that the measurement disagrees with
    what was ticked, which a value computed on the fly could never do because
    there would be nothing to disagree with.

    Three states and each one is a decision:

    - `OVERRIDE`: the operator has said the measurement is wrong here and written
      down why. Nothing is touched, ever. The measurement still travels on the
      assessment so the disagreement stays on screen.
    - the measurement could not be made (`measured is None`): nothing is touched.
      A section that could not be consulted must not be able to clear a box.
    - otherwise the three booleans and the source are written.

    It runs on every area write and not on the read, because a `GET` that writes
    is a `GET` that cannot be cached, retried or served to a reader — and because
    the moment the answer changes is the moment somebody moves a polygon.
    """
    if ConditionsSource(location.conditions_source) is ConditionsSource.OVERRIDE:
        return
    try:
        _, measured = await _assess(session, principal, location)
    except Exception:
        # An area is saved even when the crossing cannot be done. Refusing the
        # drawing because ENAIRE is down would make a source's outage into a wall
        # in front of the operator's own data.
        log.exception("location_conditions_derivation_failed")
        return
    if measured is None:
        return
    location.in_ctr = measured.in_ctr
    location.near_aerodrome = measured.near_aerodrome
    location.in_protected_area = measured.in_protected_area
    # The floors go with the boxes: a box without its floor makes the engine fail
    # closed, which demanded CTR coordination under a TMA from 305 m AGL for a
    # 60 m flight (Ucieda, 2026-09-28).
    location.ctr_floor_m = measured.ctr_floor_m
    location.aerodrome_floor_m = measured.aerodrome_floor_m
    location.conditions_source = ConditionsSource.MEASURED
    location.override_reason = None
    await session.flush()


@router.get("/{location_id}/assessment", response_model=LocationAssessmentOut)
async def location_assessment(
    location_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> LocationAssessmentOut:
    """What is published over this zone of operation, area by area and worst case.

    It names the zones and prints THEIR limits, with the date each source last
    said so. It does not say that anything may be done: the product advises, and
    the last word is ENAIRE's own viewer (issue #223).
    """
    location = await get_tenant_owned_or_404(session, Location, principal.tenant_id, location_id)
    document, _ = await _assess(session, principal, location)
    return document


class ConditionsIn(BaseModel):
    """An override of the three boxes, WITH its reason. Or its withdrawal.

    `override_reason` empty withdraws the override and puts the location back on
    whatever the measurement says, which is why this is one endpoint and not two:
    the two acts are the same field.
    """

    in_ctr: bool
    near_aerodrome: bool
    in_protected_area: bool
    override_reason: str | None = None


@router.put("/{location_id}/conditions", response_model=LocationOut)
async def override_conditions(
    location_id: uuid.UUID, body: ConditionsIn, session: DbSession, principal: CurrentPrincipal
) -> Location:
    """Contradict the measurement, in writing, or stop contradicting it.

    The reason is REQUIRED by the database (migration 0115) and not only by this
    route, and that is on purpose: a disagreement with a measurement that does not
    say why is exactly what nobody will be able to explain a year from now.
    """
    location = await get_tenant_owned_or_404(session, Location, principal.tenant_id, location_id)
    reason = (body.override_reason or "").strip()
    if not reason:
        location.conditions_source = ConditionsSource.MANUAL
        location.override_reason = None
        location.in_ctr = body.in_ctr
        location.near_aerodrome = body.near_aerodrome
        location.in_protected_area = body.in_protected_area
        await session.flush()
        # Back to whatever the areas say, if there are any.
        await _rederive(session, location, principal)
        return location
    location.in_ctr = body.in_ctr
    location.near_aerodrome = body.near_aerodrome
    location.in_protected_area = body.in_protected_area
    location.conditions_source = ConditionsSource.OVERRIDE
    location.override_reason = reason
    await session.flush()
    return location
