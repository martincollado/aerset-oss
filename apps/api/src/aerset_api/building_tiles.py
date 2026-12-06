# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ONE door to OpenFreeMap's vector tiles from the server (#292).

The browser draws the buildings of the shoot's 3D view straight from OpenFreeMap's
tiles; nothing here takes part in that. This module exists for the OTHER half of
the owner's rule of 2026-09-23 — on a phone nothing is drawn and the same
information is given as text — because «the tallest buildings within 300 m and how
far they are» needs the heights, and the only nationwide source of heights the
product already uses is that tile's `building` layer (OpenMapTiles schema,
`render_height`). The Catastro was the other candidate and it was left out, with
the measurement: its `BU.BUILDING` features carry no floors (they live in
`BU.BUILDINGPART`, a second WFS call on a service that takes 5-8 s for a 100 m box,
see `aerset_domain.buildings`).

## What leaves, and how often

1. **The TileJSON** (`https://tiles.openfreemap.org/planet`), which names this
   week's tile set in its URL (`…/planet/20260913_164504_pt/{z}/{x}/{y}.pbf`,
   read on 2026-09-23). Kept `TILEJSON_TTL_S`.
2. **One z14 tile per tile the 300 m circle touches** — one almost always, at most
   four. Measured on 2026-09-23 over Puerta del Sol: 601.635 bytes gzip, 1.013.198
   raw, 206 building features (merged blocks at that zoom) and 84.191 vertices,
   decoded in 39 ms (`aerset_domain.vector_tile`, only that layer). What is kept
   in memory is the decoded buildings, never the bytes, for `TILE_TTL_S` — the set
   changes weekly and a tile URL carries its version.

Every call that leaves is ONE `building_tile` row in `usage_events`, in a
`finally` (the `_open_meteo` discipline): counted, never priced
(`costs.NO_COST_ON_THE_ROW`). **No rate limit**: OpenFreeMap publishes none and
charges nothing, the route that uses this is a studio page a person opens, and the
cache answers every other shoot in the same kilometre from memory. The day that
changes, the series is there.

## How it fails

`Unavailable` with a reason, never an empty list: «no buildings within 300 m» and
«we could not read the tile» are different sentences on the phone (and a village
with no building at all is a real answer only when the tile WAS read).
"""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass

import httpx2
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.tenancy import BUILDING_TILE, record_usage
from aerset_domain import scene3d, vector_tile

log = structlog.get_logger()

TILEJSON_URL = "https://tiles.openfreemap.org/planet"

#: OpenMapTiles' highest zoom, and the only one with every building in it (z13
#: drops the small ones). The TileJSON says `maxzoom: 14`, read on 2026-09-23.
ZOOM = 14

TILEJSON_TTL_S = 3_600
TILE_TTL_S = 24 * 3_600

#: A tile past this is not a tile we asked for. The densest measured is ~1 MB raw.
MAX_BYTES = 8 * 1024 * 1024

#: Decoded tiles kept, and a vertex budget across them: 60 of Madrid's size is
#: ~5 M vertices, which is more than a pod should hold for a text summary.
MAX_TILES = 64
VERTEX_BUDGET = 1_500_000

TIMEOUT_SECONDS = 12

USER_AGENT = "Aerset shoot scene (+https://aerset.com; info@aerset.com)"

ATTRIBUTION = "Edificios: © OpenStreetMap contributors (ODbL), vía OpenMapTiles y OpenFreeMap"
SOURCE_URL = "https://openfreemap.org/"


def _client() -> httpx2.AsyncClient:
    """The ONE construction site of an HTTP client here. A test substitutes this name."""
    return httpx2.AsyncClient(timeout=TIMEOUT_SECONDS, headers={"User-Agent": USER_AGENT})


class Unavailable(Exception):
    """No buildings answer: `reason` is the wire code the screen turns into words."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class _Tile:
    buildings: tuple[scene3d.Building, ...]
    vertices: int
    stored_at: float


class TileCache:
    """Bounded LRU of decoded tiles, plus the TileJSON's template. No `await` inside."""

    def __init__(self) -> None:
        self._tiles: OrderedDict[tuple[str, int, int], _Tile] = OrderedDict()
        self._vertices = 0
        self.template: str | None = None
        self.template_at = 0.0

    def look_up(self, key: tuple[str, int, int], now: float) -> _Tile | None:
        tile = self._tiles.get(key)
        if tile is None:
            return None
        if now - tile.stored_at >= TILE_TTL_S:
            self._drop(key)
            return None
        self._tiles.move_to_end(key)
        return tile

    def store(self, key: tuple[str, int, int], tile: _Tile) -> None:
        if tile.vertices > VERTEX_BUDGET:
            return
        self._drop(key)
        self._tiles[key] = tile
        self._vertices += tile.vertices
        while len(self._tiles) > MAX_TILES or self._vertices > VERTEX_BUDGET:
            oldest = next(iter(self._tiles))
            self._drop(oldest)

    def _drop(self, key: tuple[str, int, int]) -> None:
        tile = self._tiles.pop(key, None)
        if tile is not None:
            self._vertices -= tile.vertices

    def clear(self) -> None:
        """For tests: a module global that survives between tests is a shared fixture."""
        self._tiles.clear()
        self._vertices = 0
        self.template = None
        self.template_at = 0.0

    def __len__(self) -> int:
        return len(self._tiles)


CACHE = TileCache()


def buildings_of(data: bytes, *, x: int, y: int) -> tuple[scene3d.Building, ...]:
    """The `building` layer of one z14 tile, in `(lon, lat)`."""
    layer = vector_tile.decode_layer(data, "building")
    if layer is None:
        return ()
    out = []
    for feature in layer.features:
        if feature.geom_type != vector_tile.POLYGON:
            continue
        if feature.properties.get("hide_3d") is True:
            # An outline whose parts are drawn instead: counting it too would
            # count the same building twice.
            continue
        height = feature.properties.get("render_height")
        base = feature.properties.get("render_min_height")
        rings = [
            [
                list(vector_tile.to_lon_lat(p, x=x, y=y, zoom=ZOOM, extent=layer.extent))
                for p in part
            ]
            for part in feature.parts
            if len(part) >= 4
        ]
        if not rings:
            continue
        out.append(
            scene3d.Building(
                id=feature.id,
                height_m=float(height) if isinstance(height, int | float) else 0.0,
                min_height_m=float(base) if isinstance(base, int | float) else 0.0,
                rings=rings,
            )
        )
    return tuple(out)


async def _get(client: httpx2.AsyncClient, url: str, *, session: AsyncSession, tenant_id: str):
    """One outbound call, counted whatever happens (`_open_meteo`'s `finally`)."""
    try:
        return await client.get(url)
    finally:
        await record_usage(session, tenant_id, BUILDING_TILE)


async def _template(client: httpx2.AsyncClient, *, session: AsyncSession, tenant_id: str) -> str:
    now = time.monotonic()
    if CACHE.template and now - CACHE.template_at < TILEJSON_TTL_S:
        return CACHE.template
    response = await _get(client, TILEJSON_URL, session=session, tenant_id=tenant_id)
    response.raise_for_status()
    tiles = (response.json() or {}).get("tiles") or []
    template = tiles[0] if tiles and isinstance(tiles[0], str) else None
    if not template or "{z}" not in template or not template.startswith("https://"):
        raise ValueError("TileJSON without a usable tile template")
    CACHE.template = template
    CACHE.template_at = now
    return template


async def buildings_near(
    lat: float, lon: float, *, session: AsyncSession, tenant_id: str
) -> scene3d.BuildingsSummary:
    """The tallest buildings within `scene3d.BUILDING_RADIUS_M` of the point."""
    box = scene3d.scene_box(lat, lon, scene3d.BUILDING_RADIUS_M)
    wanted = vector_tile.tiles_covering(*box, ZOOM)
    buildings: list[scene3d.Building] = []
    started = time.monotonic()
    fetched = 0
    try:
        async with _client() as client:
            template = await _template(client, session=session, tenant_id=tenant_id)
            for x, y in wanted:
                key = (template, x, y)
                held = CACHE.look_up(key, time.monotonic())
                if held is None:
                    url = template.replace("{z}", str(ZOOM)).replace("{x}", str(x))
                    url = url.replace("{y}", str(y))
                    response = await _get(client, url, session=session, tenant_id=tenant_id)
                    fetched += 1
                    if response.status_code == 404:
                        # NOT «no buildings»: the tile set in the template is
                        # versioned weekly, and a 404 is most likely a set that
                        # was retired while we held its name. Forget it, say we
                        # could not read, and the next request asks again.
                        CACHE.template = None
                    response.raise_for_status()
                    if len(response.content) > MAX_BYTES:
                        raise ValueError(f"{len(response.content)} bytes")
                    # The sea answers 200 with a tiny tile and no building layer,
                    # which decodes to an empty tuple: THAT is a real «nothing».
                    decoded = buildings_of(response.content, x=x, y=y)
                    vertices = sum(len(r) for b in decoded for r in b.rings)
                    held = _Tile(decoded, vertices, time.monotonic())
                    CACHE.store(key, held)
                buildings.extend(held.buildings)
    except (httpx2.HTTPError, ValueError) as exc:
        log.warning(
            "building_tiles_failed",
            tiles=len(wanted),
            error=type(exc).__name__,
            ms=round((time.monotonic() - started) * 1000),
        )
        raise Unavailable("tiles_unavailable") from exc
    if fetched:
        log.info(
            "building_tiles_upstream",
            tiles=len(wanted),
            fetched=fetched,
            ms=round((time.monotonic() - started) * 1000),
        )
    return scene3d.summarize_buildings(buildings, lat, lon)
