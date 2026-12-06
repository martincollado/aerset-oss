# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shoot's area in 3D — and the same facts in text on a phone (#292).

`GET /v1/shoots/{shoot_id}/scene`. One answer for the two screens of the owner's
rule (2026-09-23): the desktop/tablet view extrudes it over the terrain, the phone
prints it. What it carries:

- **The UAS zones of a 3 km square around the take-off point**, from the SAME
  cached read of servAIS as the public map (`geo.zones_for_box`: its cache, its
  two ENAIRE brakes, its «degrade, never cut»), each clipped to the square and with
  its vertical band turned into metres over the terrain by
  `aerset_domain.scene3d.volume` — directly for AGL, approximately for AMSL, and
  NOT AT ALL for a flight level or an unknown reference, with the reason.
- **The terrain** at the take-off point and under every zone that has an AMSL
  limit: ONE call to Open-Meteo's elevation (up to 100 points per call), through
  `geo._open_meteo`, so counted (`terrain_elevation`) and braked like every other.
- **The tallest OpenStreetMap buildings within 300 m** (`building_tiles`), for the
  phone, which draws none.
- **The open category's 120 m**, as a number for the plane the view draws and as
  the literal article the number comes from (`regime.ART_4_1_E`).

## Who can (issue #186 audit)

**Any member, on every plan.** It is a reading of the shoot's own place, like
`shoots/{id}/buildings` and `geo/airspace`: no money, no identity, no row a person
sees. It writes rows only in `usage_events` (the outbound calls) and `rate_limit`
(the brakes), exactly as those two do.

## And the same reading hung from a recorded FLIGHT (#303)

`GET /v1/flights/{flight_id}/scene` is the analysis screen's 3D view: the zones
and the take-off terrain of a square around the TAKE-OFF point of the DJI
record, wide enough for the whole track (`scene3d.flight_half_side_m`). Hung from
the flight and never from a free `lat/lon`, for the reason the traffic layer
gives (#296): the point comes out of a row of the studio, so this is not a proxy
to sweep Spain with. The TRACK is not in it — the browser already holds the whole
`replay.v1` — and neither are the buildings (the view draws them from the base
map's tiles and the phone, which draws nothing, never asks). `404` when the
flight has no telemetry, exactly like `/telemetry`, and `no-store` because the
take-off point of a movement record is where somebody was.

## And the Catastro's HEIGHTS, asked after the view is up (#303)

`GET /v1/shoots/{id}/scene/catastro` and `GET /v1/flights/{id}/scene/catastro`:
the building PARTS of the Catastro's 100 m box around the take-off point, each
with its floors and an ESTIMATED height (`floors * buildings.METRES_PER_FLOOR`),
through `cadastre.lookup_parts` — the buildings page's box, key, 12 h TTL, brake
and usage row. A separate route because the Catastro takes seconds and the view
must not wait for it: it draws OpenStreetMap first and swaps the box in when this
answers. Every failure is a reason (`no_coverage`, `rate_limited`,
`cadastre_unavailable`, `no_parts`), never an empty list read as «no buildings».

## A GET that reaches third parties, and why that is allowed here

It is only rendered by `/studio/rodajes/[id]/3d`, which a person opens: the
shoot's page links to it with `data-astro-prefetch="false"`, so hovering the link
cannot spend an ENAIRE, Open-Meteo or OpenFreeMap call (the reason
`routes/flight_context.py` gives for its own rule). The flight's is only asked
when somebody opens the 3D view of the analysis screen on a computer or a tablet
(`/studio/api/vuelos/escena`), never when the page loads.

## What it does NOT say

Whether the flight is inside a zone — that is `/v1/geo/airspace`'s verdict, with
its terrain margin, and the operations page prints it. Here: the published limits,
their conversion, and whether the take-off point falls inside the outline. Never
«puedes volar», never «no hay zonas» (#223): an empty list with
`available: true` is «ENAIRE publishes none in this square», and the screens say it
in those words.
"""

from __future__ import annotations

import uuid
from typing import cast

import httpx2
import structlog
from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api import building_tiles, cadastre
from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.ratelimit import RateExceeded
from aerset_api.routes import geo
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_api.tenancy import (
    TERRAIN_ELEVATION,
    enforce_deferred_feature,
    get_plan,
    opens_now,
)
from aerset_domain import buildings as cadastre_buildings
from aerset_domain import regime, scene3d
from aerset_domain.djilog import decode_replay
from aerset_domain.errors import NotFoundError
from aerset_domain.persistence.models import Flight

log = structlog.get_logger()

router = APIRouter(prefix="/shoots", tags=["scene"])

#: The same reading, hung from a recorded FLIGHT (#303): the analysis screen's 3D
#: view. A router of its own because the prefix is another table's.
flight_router = APIRouter(prefix="/flights", tags=["scene"])

#: Open-Meteo's elevation endpoint takes up to 100 coordinates per call; the
#: take-off point is one of them.
MAX_TERRAIN_POINTS = 100


def _client() -> httpx2.AsyncClient:
    """The ONE construction site of the elevation call's client. A test substitutes it."""
    return httpx2.AsyncClient(timeout=10)


class SceneQuoteOut(BaseModel):
    """A literal fragment of a norm, served in the language it was written in."""

    reference: str
    text: str
    source_url: str
    provenance: str


class SceneBoxOut(BaseModel):
    west: float
    south: float
    east: float
    north: float


class SceneTerrainOut(BaseModel):
    available: bool
    #: `rate_limited` | `unavailable`, or null.
    reason: str | None
    #: Metres above sea level at the take-off point (Copernicus GLO-90, 90 m cells).
    takeoff_m: float | None
    attribution: str


class SceneZoneOut(BaseModel):
    identifier: str | None
    #: As published; null when ENAIRE gives none (every RVF zone).
    name: str | None
    #: ED-318 `type` (`REQ_AUTHORIZATION`, `PROHIBITED`…): what decides the colour.
    type: str | None
    #: ENAIRE's `extendedProperties` («CTR», «ATZ», «RVF»…).
    family: str | None
    #: The limits exactly as ENAIRE publishes them: «3000 FT AGL».
    lower_text: str | None
    upper_text: str | None
    #: The same limits in METRES over their own reference; null for a flight level.
    lower_m: float | None
    lower_reference: str | None
    upper_m: float | None
    upper_reference: str | None
    #: The drawing: metres over the terrain, or why not (`scene3d.NotDrawn`).
    drawn: bool
    base_m: float | None
    top_m: float | None
    approximate: bool
    capped: bool
    reason: str | None
    #: The terrain figure an AMSL limit was converted with, at the zone's anchor.
    terrain_m: float | None
    #: Whether the take-off point falls inside the published outline.
    over_point: bool
    updated_at: str | None
    #: Clipped to the scene's square. `[[[lon, lat], …], …]`, LON FIRST.
    rings: list[list[list[float]]]


class SceneZonesOut(BaseModel):
    available: bool
    #: `rate_limited` | `enaire_unavailable`, or null.
    reason: str | None
    #: The last known answer, served because a brake is on or servAIS failed.
    stale: bool
    truncated: bool
    items: list[SceneZoneOut]
    attribution: str
    viewer_url: str


class SceneBuildingOut(BaseModel):
    #: OpenMapTiles' `render_height`: the OSM height, else floors x 3,66 m, else 5 m.
    height_m: float
    min_height_m: float
    distance_m: float
    #: From the take-off point to the building's nearest point, degrees from true
    #: north; null when the point is inside it.
    bearing_deg: float | None
    lat: float
    lon: float


class SceneBuildingsOut(BaseModel):
    available: bool
    #: `tiles_unavailable`, or null.
    reason: str | None
    radius_m: int
    total: int
    nearest_m: float | None
    tallest: list[SceneBuildingOut]
    attribution: str
    source_url: str


class ShootSceneOut(BaseModel):
    available: bool
    #: `no_coordinates`, or null.
    reason: str | None
    lat: float | None
    lon: float | None
    location_name: str
    max_height_m: int | None
    open_category_ceiling_m: int
    open_category_quote: SceneQuoteOut
    display_ceiling_m: int
    half_side_m: int
    box: SceneBoxOut | None
    terrain: SceneTerrainOut
    zones: SceneZonesOut
    buildings: SceneBuildingsOut


async def _shoot(session: AsyncSession, tenant_id: str, shoot_id: uuid.UUID):
    row = (
        (
            await session.execute(
                text(
                    """
                    SELECT l.lat, l.lon, l.name AS location_name, s.max_height_m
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


async def _elevations(
    points: list[tuple[float, float]], *, session: AsyncSession, tenant_id: str
) -> tuple[list[float | None] | None, str | None]:
    """Metres AMSL at every `(lat, lon)`, in ONE metered call, or `(None, reason)`.

    Inside a SAVEPOINT, as `geo._horizon` does and for its reason: `_open_meteo`
    writes the brake and the usage row through the request's session, and an error
    in there must not abort the transaction the rest of this answer needs.
    """
    try:
        async with session.begin_nested(), _client() as client:
            r = await geo._open_meteo(
                client,
                geo.OPEN_METEO_ELEVATION_URL,
                {
                    "latitude": ",".join(f"{p[0]:.5f}" for p in points),
                    "longitude": ",".join(f"{p[1]:.5f}" for p in points),
                },
                session=session,
                tenant_id=tenant_id,
                kind=TERRAIN_ELEVATION,
            )
        values = (r.json() or {}).get("elevation") if r.status_code == 200 else None
    except RateExceeded:
        # Degrades: without terrain the AGL zones and the buildings still stand.
        log.warning("scene_terrain_rate_limited", points=len(points))
        return None, "rate_limited"
    except Exception as exc:
        log.warning("scene_terrain_failed", points=len(points), error=type(exc).__name__)
        return None, "unavailable"
    if not isinstance(values, list) or len(values) != len(points):
        log.warning("scene_terrain_incomplete", points=len(points))
        return None, "unavailable"
    return [float(v) if isinstance(v, int | float) else None for v in values], None


def _quote(citation: regime.Citation) -> SceneQuoteOut:
    return SceneQuoteOut(
        reference=citation.reference,
        text=citation.text,
        source_url=citation.source_url,
        provenance=citation.provenance,
    )


async def zones_and_terrain(
    session: AsyncSession,
    response: Response,
    *,
    tenant_id: str,
    lat: float,
    lon: float,
    box: tuple[float, float, float, float],
) -> tuple[SceneZonesOut, SceneTerrainOut]:
    """The zones of a square and the terrain under its point, for BOTH scenes.

    The shoot's (`/v1/shoots/{id}/scene`) and the flight's
    (`/v1/flights/{id}/scene`, #303) are the same reading around a different point
    and a different square, so they are ONE function: a second copy of «clip, then
    convert AMSL with the terrain of its own zone» is two conversions that drift.
    `(lat, lon)` is the take-off point: the first elevation asked for, and the
    point `over_point` is measured against.
    """
    west, south, east, north = box

    # 1 · The zones, from the public map's own cached read.
    read = await geo.zones_for_box(session, north=north, south=south, east=east, west=west)
    if read.retry_after is not None:
        response.headers["Retry-After"] = str(read.retry_after)
    held = [
        z for z in (read.zones or []) if z.touches(north=north, south=south, east=east, west=west)
    ]
    truncated = len(held) > scene3d.MAX_SCENE_ZONES
    held = held[: scene3d.MAX_SCENE_ZONES]
    clipped = [(z, scene3d.clip_rings(z.zone.rings, box)) for z in held]
    clipped = [(z, rings) for z, rings in clipped if rings]

    # 2 · The terrain: the take-off point, plus the anchor of every AMSL zone.
    needs_terrain = [
        (i, scene3d.anchor(rings))
        for i, (z, rings) in enumerate(clipped)
        if scene3d.Reference.AMSL
        in (
            z.lower.reference if z.lower else None,
            z.upper.reference if z.upper else None,
        )
    ]
    needs_terrain = [(i, a) for i, a in needs_terrain if a is not None][: MAX_TERRAIN_POINTS - 1]
    points = [(lat, lon)] + [(a[1], a[0]) for _, a in needs_terrain]
    values, terrain_reason = await _elevations(points, session=session, tenant_id=tenant_id)
    takeoff_m = values[0] if values else None
    terrain_at = {i: values[k + 1] for k, (i, _) in enumerate(needs_terrain)} if values else {}

    items: list[SceneZoneOut] = []
    for i, (z, rings) in enumerate(clipped):
        lower = z.lower or scene3d.vertical_limit(None, None, None)
        upper = z.upper or scene3d.vertical_limit(None, None, None)
        terrain_m = terrain_at.get(i)
        drawing = scene3d.volume(lower, upper, terrain_m)
        items.append(
            SceneZoneOut(
                identifier=z.identifier,
                name=z.published_name,
                type=z.zone.kind,
                family=z.family,
                lower_text=lower.text,
                upper_text=upper.text,
                lower_m=lower.metres,
                lower_reference=lower.reference_raw,
                upper_m=upper.metres,
                upper_reference=upper.reference_raw,
                drawn=drawing.drawn,
                base_m=drawing.base_m,
                top_m=drawing.top_m,
                approximate=drawing.approximate,
                capped=drawing.capped,
                reason=drawing.reason.value if drawing.reason else None,
                terrain_m=None if terrain_m is None else round(terrain_m, 1),
                over_point=scene3d.contains(z.zone.rings, lon, lat),
                updated_at=z.zone.updated_at,
                rings=rings,
            )
        )

    return (
        SceneZonesOut(
            available=read.zones is not None,
            reason=read.reason,
            stale=read.stale,
            truncated=truncated,
            items=items,
            attribution=geo.ENAIRE_ATTRIBUTION,
            viewer_url=geo.ENAIRE_VIEWER,
        ),
        SceneTerrainOut(
            available=takeoff_m is not None,
            reason=terrain_reason if takeoff_m is None else None,
            takeoff_m=None if takeoff_m is None else round(takeoff_m, 1),
            attribution=geo.TERRAIN_ATTRIBUTION,
        ),
    )


@router.get("/{shoot_id}/scene", response_model=ShootSceneOut)
async def shoot_scene(
    shoot_id: uuid.UUID, response: Response, session: DbSession, principal: CurrentPrincipal
) -> ShootSceneOut:
    """The zones, terrain and buildings of a 3 km square around the shoot's point."""
    place = await _shoot(session, principal.tenant_id, shoot_id)
    lat, lon = place["lat"], place["lon"]
    terrain_attribution = geo.TERRAIN_ATTRIBUTION
    empty_zones = SceneZonesOut(
        available=False,
        reason=None,
        stale=False,
        truncated=False,
        items=[],
        attribution=geo.ENAIRE_ATTRIBUTION,
        viewer_url=geo.ENAIRE_VIEWER,
    )
    base = {
        "location_name": place["location_name"],
        "max_height_m": place["max_height_m"],
        "open_category_ceiling_m": scene3d.OPEN_CATEGORY_CEILING_M,
        "open_category_quote": _quote(regime.ART_4_1_E),
        "display_ceiling_m": scene3d.DISPLAY_CEILING_M,
        "half_side_m": scene3d.SCENE_HALF_SIDE_M,
    }
    if lat is None or lon is None:
        return ShootSceneOut(
            available=False,
            reason="no_coordinates",
            lat=None,
            lon=None,
            box=None,
            terrain=SceneTerrainOut(
                available=False, reason=None, takeoff_m=None, attribution=terrain_attribution
            ),
            zones=empty_zones,
            buildings=SceneBuildingsOut(
                available=False,
                reason=None,
                radius_m=scene3d.BUILDING_RADIUS_M,
                total=0,
                nearest_m=None,
                tallest=[],
                attribution=building_tiles.ATTRIBUTION,
                source_url=building_tiles.SOURCE_URL,
            ),
            **base,
        )

    box = scene3d.scene_box(lat, lon)
    west, south, east, north = box
    zones, terrain = await zones_and_terrain(
        session, response, tenant_id=principal.tenant_id, lat=lat, lon=lon, box=box
    )

    # 2 · The buildings, for the phone's summary (and the desktop's list).
    try:
        async with session.begin_nested():
            summary = await building_tiles.buildings_near(
                lat, lon, session=session, tenant_id=principal.tenant_id
            )
        buildings = SceneBuildingsOut(
            available=True,
            reason=None,
            radius_m=summary.radius_m,
            total=summary.total,
            nearest_m=summary.nearest_m,
            tallest=[
                SceneBuildingOut(
                    height_m=b.height_m,
                    min_height_m=b.min_height_m,
                    distance_m=b.distance_m,
                    bearing_deg=b.bearing_deg,
                    lat=b.lat,
                    lon=b.lon,
                )
                for b in summary.tallest
            ],
            attribution=building_tiles.ATTRIBUTION,
            source_url=building_tiles.SOURCE_URL,
        )
    except building_tiles.Unavailable as missing:
        buildings = SceneBuildingsOut(
            available=False,
            reason=missing.reason,
            radius_m=scene3d.BUILDING_RADIUS_M,
            total=0,
            nearest_m=None,
            tallest=[],
            attribution=building_tiles.ATTRIBUTION,
            source_url=building_tiles.SOURCE_URL,
        )

    return ShootSceneOut(
        available=True,
        reason=None,
        lat=lat,
        lon=lon,
        box=SceneBoxOut(west=west, south=south, east=east, north=north),
        terrain=terrain,
        zones=zones,
        buildings=buildings,
        **base,
    )


class FlightSceneOut(BaseModel):
    """The analysis screen's 3D view of a recorded flight (#303)."""

    available: bool
    #: `no_track` (the record has samples and not one position), or null.
    reason: str | None
    #: The TAKE-OFF point: the first sample of the record that has a position.
    lat: float | None
    lon: float | None
    box: SceneBoxOut | None
    half_side_m: float
    #: The furthest the track got from the take-off point, metres, flat.
    track_extent_m: float | None
    #: The track goes beyond the square: the zones stop at its edge.
    capped: bool
    open_category_ceiling_m: int
    open_category_quote: SceneQuoteOut
    display_ceiling_m: int
    terrain: SceneTerrainOut
    zones: SceneZonesOut


@flight_router.get("/{flight_id}/scene", response_model=FlightSceneOut)
async def flight_scene(
    flight_id: uuid.UUID, response: Response, session: DbSession, principal: CurrentPrincipal
) -> FlightSceneOut:
    """The zones and the take-off terrain of the square a recorded flight flew in.

    **The whole answer IS the capability** (`flight_3d`, Piloto's from the end of
    the beta — issue #306), so without it this is a 402 and not a smaller scene:
    there is no free part of a flight's 3D view to fall back to, and the analysis
    screen shows the plan's notice instead of asking. It is not a safety reading —
    the shoot's own 3D view (#292), which is one, stays free and never reaches
    this line. Off while `PLAN_GATES_ENFORCED` is. The ownership check goes
    FIRST, so a flight of another studio is still a 404 and not a plan notice.
    """
    await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    await enforce_deferred_feature(
        session, principal.tenant_id, "flight_3d", locale=principal.locale
    )
    row = (
        (
            await session.execute(
                text("SELECT blob FROM flight_telemetry WHERE flight_id = :f AND tenant_id = :t"),
                {"f": flight_id, "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("FlightTelemetry", flight_id)
    # A movement record: the take-off point is where somebody was.
    response.headers["Cache-Control"] = "no-store"

    payload = decode_replay(bytes(row["blob"]))
    lats = cast("list[float | None]", payload.get("lat") or [])
    lons = cast("list[float | None]", payload.get("lon") or [])
    home = next(((a, b) for a, b in zip(lats, lons, strict=False) if scene3d.located(a, b)), None)
    base = {
        "open_category_ceiling_m": scene3d.OPEN_CATEGORY_CEILING_M,
        "open_category_quote": _quote(regime.ART_4_1_E),
        "display_ceiling_m": scene3d.DISPLAY_CEILING_M,
    }
    if home is None:
        return FlightSceneOut(
            available=False,
            reason="no_track",
            lat=None,
            lon=None,
            box=None,
            half_side_m=float(scene3d.FLIGHT_SCENE_MIN_HALF_SIDE_M),
            track_extent_m=None,
            capped=False,
            terrain=SceneTerrainOut(
                available=False, reason=None, takeoff_m=None, attribution=geo.TERRAIN_ATTRIBUTION
            ),
            zones=SceneZonesOut(
                available=False,
                reason=None,
                stale=False,
                truncated=False,
                items=[],
                attribution=geo.ENAIRE_ATTRIBUTION,
                viewer_url=geo.ENAIRE_VIEWER,
            ),
            **base,
        )

    lat, lon = home
    extent = scene3d.track_extent_m(lat, lon, lats, lons)
    half, capped = scene3d.flight_half_side_m(extent)
    box = scene3d.scene_box(lat, lon, half)
    west, south, east, north = box
    zones, terrain = await zones_and_terrain(
        session, response, tenant_id=principal.tenant_id, lat=lat, lon=lon, box=box
    )
    return FlightSceneOut(
        available=True,
        reason=None,
        lat=lat,
        lon=lon,
        box=SceneBoxOut(west=west, south=south, east=east, north=north),
        half_side_m=half,
        track_extent_m=round(extent, 1),
        capped=capped,
        terrain=terrain,
        zones=zones,
        **base,
    )


# --- The Catastro's heights, asked after the view is interactive (#303) -----------


class SceneCadastrePartOut(BaseModel):
    """One building part: its floors and the height the view extrudes it to."""

    floors: int | None
    #: `floors * metres_per_floor`, an ESTIMATE; null for no count or zero floors.
    height_m: float | None
    #: `[[[lon, lat], …], …]` per polygon, LON FIRST.
    polygons: list[list[list[list[float]]]]


class SceneCadastreOut(BaseModel):
    available: bool
    #: `no_coordinates` | `no_track` | `no_coverage` | `rate_limited` |
    #: `cadastre_unavailable` | `no_parts` | `plan` (the heights are not in this
    #: plan, issue #306: the view keeps OpenStreetMap's), or null.
    reason: str | None
    #: The box the Catastro was asked: inside it, the view hides OpenStreetMap's.
    box: SceneBoxOut | None
    metres_per_floor: float
    consulted_at: str | None
    parts: list[SceneCadastrePartOut]
    attribution: str
    licence: str
    licence_url: str


def _cadastre_answer(
    *, reason: str | None, box=None, found: cadastre.PartsLookup | None = None
) -> SceneCadastreOut:
    parts = [p for p in (found.parts if found else ()) if p.height_m is not None]
    return SceneCadastreOut(
        available=bool(parts),
        reason=reason if reason else (None if parts else "no_parts"),
        box=box,
        metres_per_floor=cadastre_buildings.METRES_PER_FLOOR,
        consulted_at=found.consulted_at.isoformat() if found else None,
        parts=[
            SceneCadastrePartOut(
                floors=p.floors,
                height_m=p.height_m,
                polygons=[[[list(pt) for pt in ring] for ring in poly] for poly in p.polygons],
            )
            for p in parts
        ],
        attribution=cadastre_buildings.ATTRIBUTION,
        licence=cadastre_buildings.LICENCE,
        licence_url=cadastre_buildings.LICENCE_URL,
    )


async def cadastre_heights(
    session: AsyncSession, response: Response, *, tenant_id: str, lat: float, lon: float
) -> SceneCadastreOut:
    """The parts of the buildings page's 100 m box around a point, for BOTH views.

    Piloto's from the end of the beta (`cadastre_heights`, issue #306). Without it
    the Catastro is not asked — not one call, not one row of `usage_events` — and
    the answer says `plan`: the view keeps OpenStreetMap's buildings, which is
    what it drew before the Catastro was wired. Less, never something different.
    """
    south, west, north, east = cadastre_buildings.box_for(cadastre_buildings.cache_key(lat, lon))
    box = SceneBoxOut(west=west, south=south, east=east, north=north)
    if not opens_now(await get_plan(session, tenant_id), "cadastre_heights"):
        return _cadastre_answer(reason="plan", box=box)
    known = cadastre.held(lat, lon)
    if known is not None and not known.covered:
        # The buildings page already found this point foral: do not ask again.
        return _cadastre_answer(reason="no_coverage", box=box)
    try:
        async with session.begin_nested():
            found = await cadastre.lookup_parts(lat, lon, session=session, tenant_id=tenant_id)
    except cadastre.Braked as braked:
        response.headers["Retry-After"] = str(braked.retry_after)
        return _cadastre_answer(reason="rate_limited", box=box)
    except cadastre.Unavailable:
        return _cadastre_answer(reason="cadastre_unavailable", box=box)
    return _cadastre_answer(reason=None, box=box, found=found)


@router.get("/{shoot_id}/scene/catastro", response_model=SceneCadastreOut)
async def shoot_scene_cadastre(
    shoot_id: uuid.UUID, response: Response, session: DbSession, principal: CurrentPrincipal
) -> SceneCadastreOut:
    """The Catastro's building heights around the shoot's point, for the 3D view."""
    place = await _shoot(session, principal.tenant_id, shoot_id)
    if place["lat"] is None or place["lon"] is None:
        return _cadastre_answer(reason="no_coordinates")
    return await cadastre_heights(
        session, response, tenant_id=principal.tenant_id, lat=place["lat"], lon=place["lon"]
    )


@flight_router.get("/{flight_id}/scene/catastro", response_model=SceneCadastreOut)
async def flight_scene_cadastre(
    flight_id: uuid.UUID, response: Response, session: DbSession, principal: CurrentPrincipal
) -> SceneCadastreOut:
    """The Catastro's building heights around a recorded flight's take-off point."""
    await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    row = (
        (
            await session.execute(
                text("SELECT blob FROM flight_telemetry WHERE flight_id = :f AND tenant_id = :t"),
                {"f": flight_id, "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("FlightTelemetry", flight_id)
    response.headers["Cache-Control"] = "no-store"
    payload = decode_replay(bytes(row["blob"]))
    lats = cast("list[float | None]", payload.get("lat") or [])
    lons = cast("list[float | None]", payload.get("lon") or [])
    home = next(((a, b) for a, b in zip(lats, lons, strict=False) if scene3d.located(a, b)), None)
    if home is None or home[0] is None or home[1] is None:
        return _cadastre_answer(reason="no_track")
    return await cadastre_heights(
        session, response, tenant_id=principal.tenant_id, lat=home[0], lon=home[1]
    )
