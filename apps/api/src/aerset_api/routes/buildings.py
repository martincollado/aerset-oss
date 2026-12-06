# SPDX-License-Identifier: AGPL-3.0-or-later
"""The buildings around a shoot's point, and the distances of RD 517/2024 art. 40 (#280).

`GET /v1/shoots/{shoot_id}/buildings`. The shoot brings the point (its location)
and the aircraft (the drones assigned to it); the Catastro brings the building
footprints; PostGIS measures; `aerset_domain.buildings` says what article 40
apartado 3.b sets for each aircraft. **Advisory only**: nothing here says a flight
may be made, and an empty answer is never «no hay edificios» unless the Catastro
covers the box and published none in it.

## Who can (issue #186 audit)

**Any member.** It is the same kind of answer as `geo/airspace`: how far the
aircraft has to keep from what is built around the point. A safety reading is not
rationed by role, and nothing here writes a row or touches money or identity.

## A GET that reaches a third party, and why that is allowed here

`routes/flight_context.py` writes that «a GET in this product does not spend
somebody else's quota». The Catastro has no quota and no price (CC BY 4.0, public
service), and the three things that argument feared are closed one by one: the
page asks for this from a FULL navigation with prefetch off
(`data-astro-prefetch="false"` + `data-astro-reload`), so hovering a link does
not reach the Catastro; a repeated point is answered by the in-process cache of
`aerset_api.cadastre` without leaving the pod; and a loop is braked per tenant
(`CADASTRE_PER_MINUTE` / `CADASTRE_PER_HOUR`). Nothing is stored, so there is no row to
write and no POST to make.

## The geometry is PostGIS's, and nothing is stored

The repository measures distances with PostGIS (`protected_areas`, the zone of
operation of #260), so this does too: the footprints travel as GeoJSON in ONE
parameter, `ST_Distance` over `geography` measures in metres on the ellipsoid, and
`ST_Buffer` over `geography` draws the 5 m and 30 m rings. No table is written:
the query reads its input from `jsonb_array_elements` and forgets it.

## How it fails, and it always fails CLOSED

| what happened | `available` | `reason` |
|---|---|---|
| the location has no coordinates | `false` | `no_coordinates` |
| no buildings AND no parcels in the box | `false` | `no_cadastre_coverage` |
| the Catastro timed out, errored or answered something unreadable | `false` | `cadastre_unavailable` |
| the tenant's bucket is spent | `false` | `rate_limited` (+ `Retry-After`) |
| PostGIS could not measure the footprints | `false` | `could_not_measure` |

In every row of that table the article and the aircraft's reading are STILL
served: they do not depend on the Catastro, and they are what the operator needs
most.

## Two answers more since #286: A3's 150 m and the infrastructure zones

- **`a3`** — Reg. (UE) 2019/947 UAS.OPEN.040 point 2: in A3, 150 m from
  residential, commercial, industrial or recreational areas. ESTIMATED from the
  Catastro's use codes (`buildings.py`, section 5). The 100 m answer above is
  read first; only when it does not settle the question —no counted building
  within 100 m— is the wider box asked (`cadastre.lookup_wide`), and only when
  some aircraft of the shoot may fly A3 (or none can be read). Its failures are
  the table's, plus `incomplete` (the wider box came back at the service's cap
  without a counted building) and `not_applicable` (no aircraft flies A3 here).
- **`infrastructure`** — the zones of RD 517/2024 arts. 38-39 that ENAIRE
  publishes (`aerset_api.enaire_infrastructure`), measured from the point in
  PostGIS. `enaire_unavailable` when ENAIRE could not be asked, never an empty
  list; an empty list is «ENAIRE publishes none within 150 m», and the page says
  in the same breath what ENAIRE does not publish.

Both are ALSO what the viability panel (#278) reads, through `a3_facts` and
`infrastructure_facts` below — with one difference that is the whole point:
the panel never asks the Catastro: `a3_facts` hands `_a3` a reader of the caches.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import structlog
from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import text

from aerset_api import cadastre, enaire_infrastructure
from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_domain import buildings, infrastructure
from aerset_domain import viability as vb
from aerset_domain.errors import NotFoundError

router = APIRouter(prefix="/shoots", tags=["buildings"])
log = structlog.get_logger()


class BuildingOut(BaseModel):
    #: The cadastral reference, which is what a person looks up in the Sede.
    reference: str
    #: INSPIRE `currentUse` code (`1_residential`…), untranslated: it is a datum.
    current_use: str | None
    #: INSPIRE `conditionOfConstruction` (`functional`, `ruin`…).
    condition: str | None
    #: Metres from the point to the footprint, on the ellipsoid. 0 when inside.
    distance_m: float
    #: The point falls inside this footprint.
    contains_point: bool
    #: GeoJSON `Polygon`/`MultiPolygon`, `[lon, lat]`.
    geometry: dict


class AircraftDistanceOut(BaseModel):
    equipment_id: uuid.UUID
    name: str
    weight_g: int | None
    eas_class: str | None
    #: Whether somebody confirmed the class label on the airframe (#232).
    marking_confirmed: bool
    #: `aerset_domain.buildings.DistanceRule`.
    rule: str
    #: The horizontal distance apartado 3.b sets for this aircraft, or `None`.
    distance_m: int | None
    #: The C2 low-speed floor, or `None`.
    reducible_to_m: int | None
    #: With `marking_not_confirmed`: the distance IF the recorded class is confirmed.
    if_confirmed_m: int | None
    #: `aerset_domain.buildings.A3Rule` (#286): whether A3's 150 m reaches it here.
    a3_rule: str
    #: The permit engine's subcategories for this aircraft at this location, with
    #: an unconfirmed class read as unmarked (#232). `[]` without a weight.
    subcategories: list[str]


class LegalQuoteOut(BaseModel):
    reference: str
    #: Literal, in Spanish in every language of the product (the frontier rule).
    text: str
    source_url: str
    vintage: str
    reviewed_at: date


class A3UseOut(BaseModel):
    #: `aerset_domain.buildings.AreaUse`.
    use: str
    count: int
    #: Whether this use counts as one of the four areas of UAS.OPEN.040 point 2.
    counted: bool


class A3BuildingOut(BaseModel):
    """A footprint of the WIDER box, beyond the 100 m list and within 150 m."""

    reference: str
    current_use: str | None
    #: `aerset_domain.buildings.AreaUse`.
    use: str
    distance_m: float
    geometry: dict


class A3Out(BaseModel):
    """A3's 150 m (#286), ESTIMATED from the Catastro's use codes.

    `available: false` is never «no areas»: `reason` says what failed. With
    `available: true`, `settled` says whether the answer is complete; an
    unsettled answer is printed as open, never as «none».
    """

    available: bool
    #: `not_applicable` | `no_coordinates` | `no_cadastre_coverage` |
    #: `cadastre_unavailable` | `rate_limited` | `could_not_measure` |
    #: `incomplete`, or null.
    reason: str | None
    #: The norm's distance, 150.
    distance_m: int
    #: The radius the buildings were complete to: 100 or 150. Null when not read.
    searched_m: int | None
    settled: bool
    #: The nearest building of a COUNTED use, and that use.
    nearest_m: float | None
    nearest_use: str | None
    uses: list[A3UseOut]
    #: The wider box's footprints between 100 and 150 m (the map draws them).
    buildings: list[A3BuildingOut]
    quotes: list[LegalQuoteOut]
    consulted_at: datetime | None


class InfrastructureZoneOut(BaseModel):
    identifier: str | None
    name: str | None
    #: `railway` (ADIF) | `facility` — `aerset_domain.infrastructure.ZoneFamily`.
    family: str
    #: ED-318 `type` as ENAIRE publishes it (`REQ_AUTHORIZATION`, `CONDITIONAL`).
    kind: str | None
    purpose: str | None
    holder: str | None
    site_url: str | None
    lower: float | None
    lower_reference: str | None
    upper: float | None
    upper_reference: str | None
    uom: str | None
    #: ENAIRE's own edit date.
    updated: str | None
    #: Metres from the point to the zone, 0 inside it.
    distance_m: float
    contains_point: bool
    geometry: dict


class InfrastructureOut(BaseModel):
    """The zones of RD 517/2024 arts. 38-39 that ENAIRE publishes near the point (#286).

    An empty `zones` with `available: true` is «ENAIRE publishes none within
    `radius_m`»; the page says with it that critical infrastructure, roads, lines
    and hospitals are not in any source of ours.
    """

    available: bool
    #: `no_coordinates` | `enaire_unavailable` | `could_not_measure`, or null.
    reason: str | None
    radius_m: int
    zones: list[InfrastructureZoneOut]
    #: The distances of article 39.2, from the norm (the quotes carry the text).
    linear_m: int
    non_linear_m: int
    above_the_top_m: int
    quotes: list[LegalQuoteOut]
    attribution: str
    viewer_url: str
    consulted_at: datetime | None


class ShootBuildingsOut(BaseModel):
    available: bool
    reason: str | None
    location_name: str
    lat: float | None
    lon: float | None
    #: The environment annotated on the location (`URBAN`, `RURAL`…).
    environment: str
    #: `urban` or `not_urban`: whether apartado 3.b reaches it by that annotation.
    scope: str
    radius_m: int
    buildings: list[BuildingOut]
    #: Footprints within `radius_m`, and how many are within 5 and 30 m.
    total: int
    within_5m: int
    within_30m: int
    nearest_m: float | None
    point_inside_building: bool
    #: The union of the 5 m and 30 m rings around the footprints, GeoJSON.
    buffer_5m: dict | None
    buffer_30m: dict | None
    aircraft: list[AircraftDistanceOut]
    quotes: list[LegalQuoteOut]
    attribution: str
    licence: str
    licence_url: str
    source_url: str
    #: When the Catastro was read (the cache may be up to twelve hours old).
    consulted_at: datetime | None
    #: Issue #286.
    a3: A3Out
    infrastructure: InfrastructureOut


#: ONE statement: the footprints in, their distance to the point and the two rings
#: out. Nothing is written. `ST_MakeValid` because a footprint that
#: self-touches would make `ST_Buffer` raise and take the whole answer with it.
_MEASURE = text(
    """
    WITH f AS (
        SELECT (e->>'i')::int AS i,
               ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(e->>'g'), 4326)) AS g
        FROM jsonb_array_elements(CAST(:features AS jsonb)) AS e
    ),
    p AS (SELECT ST_SetSRID(ST_MakePoint(:lon, :lat), 4326) AS g),
    d AS (
        SELECT f.i, f.g,
               ST_Distance(f.g::geography, p.g::geography) AS metres,
               ST_Intersects(f.g, p.g) AS inside
        FROM f, p
    ),
    near AS (SELECT * FROM d WHERE metres <= :radius)
    SELECT
        (SELECT coalesce(jsonb_agg(jsonb_build_array(i, metres, inside) ORDER BY metres, i),
                         '[]'::jsonb) FROM near) AS rows,
        (SELECT ST_AsGeoJSON(ST_Union(ST_Buffer(g::geography, :c1)::geometry), 7)
           FROM near) AS ring_5,
        (SELECT ST_AsGeoJSON(ST_Union(ST_Buffer(g::geography, :c2)::geometry), 7)
           FROM near) AS ring_30
    """
)


async def _measure(
    session, lat: float, lon: float, footprints: tuple[buildings.Footprint, ...]
) -> tuple[list[BuildingOut], dict | None, dict | None]:
    if not footprints:
        return [], None, None
    features = [
        {"i": i, "g": json.dumps(buildings.to_geojson(f))} for i, f in enumerate(footprints)
    ]
    row = (
        await session.execute(
            _MEASURE,
            {
                "features": json.dumps(features),
                "lat": lat,
                "lon": lon,
                "radius": buildings.SEARCH_RADIUS_M,
                "c1": buildings.C1_DISTANCE_M,
                "c2": buildings.C2_DISTANCE_M,
            },
        )
    ).one()
    rows = row.rows if isinstance(row.rows, list) else json.loads(row.rows)
    out = [
        BuildingOut(
            reference=footprints[i].reference,
            current_use=footprints[i].current_use,
            condition=footprints[i].condition,
            distance_m=round(float(metres), 1),
            contains_point=bool(inside),
            geometry=buildings.to_geojson(footprints[i]),
        )
        for i, metres, inside in rows
    ]
    ring_5 = json.loads(row.ring_5) if row.ring_5 else None
    ring_30 = json.loads(row.ring_30) if row.ring_30 else None
    return out, ring_5, ring_30


#: The distance of each geometry to the point, and whether it contains it. The
#: rings are `_MEASURE`'s business; this is the half the A3 box, ENAIRE's zones
#: and the viability panel need, and nothing is written either.
_DISTANCES = text(
    """
    WITH f AS (
        SELECT (e->>'i')::int AS i,
               ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(e->>'g'), 4326)) AS g
        FROM jsonb_array_elements(CAST(:features AS jsonb)) AS e
    ),
    p AS (SELECT ST_SetSRID(ST_MakePoint(:lon, :lat), 4326) AS g)
    SELECT f.i, ST_Distance(f.g::geography, p.g::geography) AS metres,
           ST_Intersects(f.g, p.g) AS inside
    FROM f, p
    ORDER BY metres, f.i
    """
)


async def _distances(
    session, lat: float, lon: float, geometries: list[dict]
) -> list[tuple[int, float, bool]]:
    """`(index, metres, inside)` for every geometry, nearest first."""
    if not geometries:
        return []
    features = [{"i": i, "g": json.dumps(g)} for i, g in enumerate(geometries)]
    rows = (
        await session.execute(
            _DISTANCES, {"features": json.dumps(features), "lat": lat, "lon": lon}
        )
    ).all()
    return [(int(i), float(metres), bool(inside)) for i, metres, inside in rows]


def _quotes(quotes) -> list[LegalQuoteOut]:
    return [
        LegalQuoteOut(
            reference=q.reference,
            text=q.text,
            source_url=q.source_url,
            vintage=q.vintage,
            reviewed_at=q.reviewed_at,
        )
        for q in quotes
    ]


# --- A3's 150 m (#286) -----------------------------------------------------------


@dataclass
class _A3:
    """The A3 answer before it becomes wire: shared by the page and the panel."""

    reason: str | None = None
    evidence: buildings.A3Evidence | None = None
    extra: list[A3BuildingOut] | None = None
    consulted_at: datetime | None = None
    #: Seconds the tenant's Catastro bucket asks to wait, when it braked.
    retry_after: int | None = None


async def _a3(
    session,
    lat: float,
    lon: float,
    near: list[tuple[str | None, float]],
    *,
    reach: bool | None,
    wide: Callable[[], Awaitable[cadastre.WideLookup | None]],
) -> _A3:
    """A3's evidence from the 100 m buildings, and the wider box only if still open.

    `near` is `(current_use, metres)` of the footprints within 100 m. `wide`
    returns the A3 box — asked (the page) or read from the cache (the panel) —
    or `None` when the panel's cache has nothing, which is «not consulted».
    """
    first = buildings.a3_evidence(
        [buildings.MeasuredBuilding(use, metres) for use, metres in near],
        searched_m=buildings.SEARCH_RADIUS_M,
        complete=True,
    )
    if reach is False:
        # No aircraft flies A3 here: said first, whatever the buildings are, and
        # the wider box would be a call for nothing.
        return _A3(reason="not_applicable", evidence=first)
    if first.settled:
        return _A3(evidence=first)
    try:
        box = await wide()
    except cadastre.Braked as braked:
        return _A3(reason="rate_limited", evidence=first, retry_after=braked.retry_after)
    except cadastre.Unavailable:
        return _A3(reason="cadastre_unavailable", evidence=first)
    if box is None:
        return _A3(reason="not_consulted", evidence=first)
    try:
        async with session.begin_nested():
            measured = await _distances(
                session, lat, lon, [buildings.to_geojson(f) for f in box.footprints]
            )
    except Exception as exc:
        log.error("buildings_a3_measure_failed", error=type(exc).__name__)
        return _A3(reason="could_not_measure", evidence=first, consulted_at=box.consulted_at)
    evidence = buildings.a3_evidence(
        [
            buildings.MeasuredBuilding(box.footprints[i].current_use, metres)
            for i, metres, _ in measured
        ],
        searched_m=buildings.A3_DISTANCE_M,
        complete=not box.capped,
    )
    extra = [
        A3BuildingOut(
            reference=box.footprints[i].reference,
            current_use=box.footprints[i].current_use,
            use=buildings.area_use(box.footprints[i].current_use).value,
            distance_m=round(metres, 1),
            geometry=buildings.to_geojson(box.footprints[i]),
        )
        for i, metres, _ in measured
        if buildings.SEARCH_RADIUS_M < metres <= buildings.A3_DISTANCE_M
    ]
    return _A3(
        reason=None if evidence.settled else "incomplete",
        evidence=evidence,
        extra=extra,
        consulted_at=box.consulted_at,
    )


def _a3_out(result: _A3, *, consulted_at: datetime | None) -> A3Out:
    evidence = result.evidence
    uses = [
        A3UseOut(use=use.value, count=count, counted=use in buildings.A3_COUNTED)
        for use, count in (evidence.uses if evidence else ())
    ]
    return A3Out(
        available=evidence is not None,
        reason=result.reason,
        distance_m=buildings.A3_DISTANCE_M,
        searched_m=evidence.searched_m if evidence else None,
        settled=bool(evidence and evidence.settled),
        nearest_m=evidence.nearest_m if evidence else None,
        nearest_use=evidence.nearest_use.value if evidence and evidence.nearest_use else None,
        uses=uses,
        buildings=result.extra or [],
        quotes=_quotes(buildings.A3_QUOTES),
        consulted_at=result.consulted_at or consulted_at,
    )


def _a3_failed(reason: str) -> A3Out:
    return _a3_out(_A3(reason=reason), consulted_at=None)


def a3_reach_of(drones, environment: str | None) -> bool | None:
    """`buildings.a3_reach` over a shoot's drones as ORM rows, at its location."""
    return buildings.a3_reach(
        [
            buildings.read_a3(
                e.weight_g,
                e.eas_class,
                marking_confirmed=e.class_label_confirmed_at is not None,
                environment=environment,
            )
            for e in drones
        ]
    )


async def a3_facts(
    session, lat: float | None, lon: float | None, *, reach: bool | None, now: datetime
) -> vb.A3Facts:
    """The panel's A3 row, from the CACHES ONLY — never a call to the Catastro (#286).

    The shoot's page awaits the viability before painting, and a Catastro box
    over a town centre is 5,7-8,0 s: asking here would be the page not loading.
    """
    located = lat is not None and lon is not None
    if not located or reach is not True:
        # Not this shoot's regime, no point, or no aircraft to tell: judged now,
        # and none of the three needs the Catastro.
        return vb.A3Facts(located=located, reaches=reach, checked_at=now)
    held = cadastre.held(lat, lon)
    if held is None:
        # Nobody asked: no «consultado» stamp, it would date a read that never happened.
        return vb.A3Facts(located=True, reaches=reach, consulted=False)
    if not held.covered:
        return vb.A3Facts(
            located=True, reaches=reach, consulted=True, covered=False, checked_at=held.consulted_at
        )
    try:
        async with session.begin_nested():
            measured = await _distances(
                session, lat, lon, [buildings.to_geojson(f) for f in held.footprints]
            )
    except Exception as exc:
        log.error("viability_a3_measure_failed", error=type(exc).__name__)
        return vb.A3Facts(
            located=True, reaches=reach, consulted=True, measured=False, checked_at=now
        )
    near = [
        (held.footprints[i].current_use, metres)
        for i, metres, _ in measured
        if metres <= buildings.SEARCH_RADIUS_M
    ]

    async def cached_wide() -> cadastre.WideLookup | None:
        return cadastre.held_wide(lat, lon)

    result = await _a3(session, lat, lon, near, reach=reach, wide=cached_wide)
    evidence = result.evidence
    if result.reason == "not_consulted":
        return vb.A3Facts(located=True, reaches=reach, consulted=False)
    if result.reason == "could_not_measure" or evidence is None:
        return vb.A3Facts(
            located=True, reaches=reach, consulted=True, measured=False, checked_at=now
        )
    return vb.A3Facts(
        located=True,
        reaches=reach,
        consulted=True,
        settled=evidence.settled,
        counted_uses=tuple(use.value for use in evidence.counted_uses),
        nearest_m=round(evidence.nearest_m) if evidence.nearest_m is not None else None,
        unpublished=evidence.unpublished,
        checked_at=result.consulted_at or held.consulted_at,
    )


# --- The infrastructure zones ENAIRE publishes (#286) -----------------------------


async def _infrastructure(session, lat: float, lon: float) -> InfrastructureOut:
    base: dict[str, Any] = {
        "radius_m": infrastructure.SEARCH_RADIUS_M,
        "zones": [],
        "linear_m": infrastructure.LINEAR_DISTANCE_M,
        "non_linear_m": infrastructure.NON_LINEAR_DISTANCE_M,
        "above_the_top_m": infrastructure.ABOVE_THE_TOP_M,
        "quotes": _quotes(infrastructure.QUOTES),
        "attribution": infrastructure.ATTRIBUTION,
        "viewer_url": infrastructure.VIEWER_URL,
        "consulted_at": None,
    }
    try:
        found = await enaire_infrastructure.lookup(lat, lon)
    except enaire_infrastructure.Unavailable:
        return InfrastructureOut(available=False, reason="enaire_unavailable", **base)
    try:
        async with session.begin_nested():
            measured = await _distances(
                session, lat, lon, [infrastructure.to_geojson(z) for z in found.zones]
            )
    except Exception as exc:
        log.error("infrastructure_measure_failed", error=type(exc).__name__)
        return InfrastructureOut(
            available=False,
            reason="could_not_measure",
            **(base | {"consulted_at": found.consulted_at}),
        )
    zones = []
    for i, metres, inside in measured:
        if metres > infrastructure.SEARCH_RADIUS_M:
            continue
        zone = found.zones[i]
        zones.append(
            InfrastructureZoneOut(
                identifier=zone.identifier,
                name=zone.name,
                family=zone.family.value,
                kind=zone.kind,
                purpose=zone.purpose,
                holder=zone.holder,
                site_url=zone.site_url,
                lower=zone.lower,
                lower_reference=zone.lower_reference,
                upper=zone.upper,
                upper_reference=zone.upper_reference,
                uom=zone.uom,
                updated=zone.updated,
                distance_m=round(metres, 1),
                contains_point=inside,
                geometry=infrastructure.to_geojson(zone),
            )
        )
    return InfrastructureOut(
        available=True, reason=None, **(base | {"zones": zones, "consulted_at": found.consulted_at})
    )


def _infrastructure_failed(reason: str) -> InfrastructureOut:
    return InfrastructureOut(
        available=False,
        reason=reason,
        radius_m=infrastructure.SEARCH_RADIUS_M,
        zones=[],
        linear_m=infrastructure.LINEAR_DISTANCE_M,
        non_linear_m=infrastructure.NON_LINEAR_DISTANCE_M,
        above_the_top_m=infrastructure.ABOVE_THE_TOP_M,
        quotes=_quotes(infrastructure.QUOTES),
        attribution=infrastructure.ATTRIBUTION,
        viewer_url=infrastructure.VIEWER_URL,
        consulted_at=None,
    )


def _zone_label(zone: InfrastructureZoneOut) -> str:
    """How a zone is named in a sentence: ENAIRE's name, else its holder, else its id."""
    return zone.name or zone.holder or zone.identifier or "—"


async def infrastructure_facts(
    session, lat: float | None, lon: float | None, *, now: datetime
) -> vb.InfrastructureFacts:
    """The panel's infrastructure row: ENAIRE asked (quick, cached) and measured."""
    if lat is None or lon is None:
        return vb.InfrastructureFacts(located=False, available=False, checked_at=now)
    answer = await _infrastructure(session, lat, lon)
    if not answer.available:
        return vb.InfrastructureFacts(located=True, available=False, checked_at=now)
    inside = [z for z in answer.zones if z.contains_point]
    around = [z for z in answer.zones if not z.contains_point]
    published = max((z.updated for z in answer.zones if z.updated), default=None)
    return vb.InfrastructureFacts(
        located=True,
        available=True,
        containing=tuple(_zone_label(z) for z in inside),
        nearby=len(around),
        nearest_m=round(around[0].distance_m) if around else None,
        checked_at=answer.consulted_at or now,
        published=published,
    )


async def _shoot(session, tenant_id: str, shoot_id: uuid.UUID):
    row = (
        (
            await session.execute(
                text(
                    """
                    SELECT l.name, l.lat, l.lon, l.environment
                    FROM shoots s JOIN locations l ON l.id = s.location_id
                    WHERE s.id = :s AND s.tenant_id = :t AND l.tenant_id = :t
                    """
                ),
                {"s": str(shoot_id), "t": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("Shoot", shoot_id)
    return row


async def _aircraft(
    session, tenant_id: str, shoot_id: uuid.UUID, environment: str
) -> list[AircraftDistanceOut]:
    rows = (
        (
            await session.execute(
                text(
                    """
                    SELECT e.id, e.brand, e.model, e.weight_g, e.eas_class,
                           e.class_label_confirmed_at IS NOT NULL AS confirmed
                    FROM shoot_equipment se
                    JOIN equipment e ON e.id = se.equipment_id
                    JOIN shoots s ON s.id = se.shoot_id
                    WHERE se.shoot_id = :s AND s.tenant_id = :t AND e.tenant_id = :t
                      AND e.category IN ('DRONE_FPV', 'DRONE_STAB')
                    ORDER BY e.brand NULLS LAST, e.model, e.id
                    """
                ),
                {"s": str(shoot_id), "t": tenant_id},
            )
        )
        .mappings()
        .all()
    )
    out = []
    for r in rows:
        reading = buildings.read_aircraft(
            r["weight_g"], r["eas_class"], marking_confirmed=bool(r["confirmed"])
        )
        a3 = buildings.read_a3(
            r["weight_g"],
            r["eas_class"],
            marking_confirmed=bool(r["confirmed"]),
            environment=environment,
        )
        out.append(
            AircraftDistanceOut(
                equipment_id=r["id"],
                name=f"{r['brand'] or ''} {r['model']}".strip(),
                weight_g=r["weight_g"],
                eas_class=r["eas_class"],
                marking_confirmed=bool(r["confirmed"]),
                rule=reading.rule.value,
                distance_m=reading.distance_m,
                reducible_to_m=reading.reducible_to_m,
                if_confirmed_m=reading.if_confirmed_m,
                a3_rule=a3.rule.value,
                subcategories=list(a3.subcategories),
            )
        )
    return out


@router.get("/{shoot_id}/buildings", response_model=ShootBuildingsOut)
async def shoot_buildings(
    shoot_id: uuid.UUID, response: Response, session: DbSession, principal: CurrentPrincipal
) -> ShootBuildingsOut:
    """The footprints within 100 m of the shoot's point, measured, with article 40.

    Since #286 also A3's 150 m (estimated from the Catastro's use codes) and the
    infrastructure zones ENAIRE publishes (RD 517/2024 arts. 38-39).
    """
    place = await _shoot(session, principal.tenant_id, shoot_id)
    environment = str(place["environment"] or "")
    aircraft = await _aircraft(session, principal.tenant_id, shoot_id, environment)
    lat, lon = place["lat"], place["lon"]
    reach = buildings.a3_reach(
        [buildings.A3Reading(buildings.A3Rule(a.a3_rule), tuple(a.subcategories)) for a in aircraft]
    )

    def answer(**kwargs) -> ShootBuildingsOut:
        base: dict[str, Any] = {
            "available": False,
            "reason": None,
            "location_name": place["name"],
            "lat": lat,
            "lon": lon,
            "environment": environment,
            "scope": buildings.scope_for(environment).value,
            "radius_m": buildings.SEARCH_RADIUS_M,
            "buildings": [],
            "total": 0,
            "within_5m": 0,
            "within_30m": 0,
            "nearest_m": None,
            "point_inside_building": False,
            "buffer_5m": None,
            "buffer_30m": None,
            "aircraft": aircraft,
            "quotes": _quotes(buildings.QUOTES),
            "attribution": buildings.ATTRIBUTION,
            "licence": buildings.LICENCE,
            "licence_url": buildings.LICENCE_URL,
            "source_url": buildings.SOURCE_URL,
            "consulted_at": None,
        }
        return ShootBuildingsOut(**(base | kwargs))

    if lat is None or lon is None:
        return answer(
            reason="no_coordinates",
            a3=_a3_failed("no_coordinates"),
            infrastructure=_infrastructure_failed("no_coordinates"),
        )

    # ENAIRE first: it is quick (0,13-0,19 s measured), independent of the
    # Catastro, and served in every branch below.
    zones = await _infrastructure(session, lat, lon)

    try:
        found = await cadastre.lookup(lat, lon, session=session, tenant_id=principal.tenant_id)
    except cadastre.Braked as braked:
        response.headers["Retry-After"] = str(braked.retry_after)
        return answer(reason="rate_limited", a3=_a3_failed("rate_limited"), infrastructure=zones)
    except cadastre.Unavailable:
        return answer(
            reason="cadastre_unavailable",
            a3=_a3_failed("cadastre_unavailable"),
            infrastructure=zones,
        )

    if not found.covered:
        return answer(
            reason="no_cadastre_coverage",
            consulted_at=found.consulted_at,
            a3=_a3_failed("no_cadastre_coverage"),
            infrastructure=zones,
        )

    try:
        async with session.begin_nested():
            near, ring_5, ring_30 = await _measure(session, lat, lon, found.footprints)
    except Exception as exc:
        log.error("buildings_measure_failed", error=type(exc).__name__)
        return answer(
            reason="could_not_measure",
            consulted_at=found.consulted_at,
            a3=_a3_failed("could_not_measure"),
            infrastructure=zones,
        )

    async def ask_wide() -> cadastre.WideLookup:
        return await cadastre.lookup_wide(lat, lon, session=session, tenant_id=principal.tenant_id)

    a3 = await _a3(
        session,
        lat,
        lon,
        [(b.current_use, b.distance_m) for b in near],
        reach=reach,
        wide=ask_wide,
    )
    if a3.retry_after is not None:
        # The wider box was braked; the article-40 half above was not.
        response.headers["Retry-After"] = str(a3.retry_after)

    return answer(
        available=True,
        buildings=near,
        total=len(near),
        within_5m=sum(1 for b in near if b.distance_m <= buildings.C1_DISTANCE_M),
        within_30m=sum(1 for b in near if b.distance_m <= buildings.C2_DISTANCE_M),
        nearest_m=near[0].distance_m if near else None,
        point_inside_building=any(b.contains_point for b in near),
        buffer_5m=ring_5,
        buffer_30m=ring_30,
        consulted_at=found.consulted_at,
        a3=_a3_out(a3, consulted_at=found.consulted_at),
        infrastructure=zones,
    )
