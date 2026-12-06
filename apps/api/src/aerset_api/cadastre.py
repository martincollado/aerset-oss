# SPDX-License-Identifier: AGPL-3.0-or-later
"""The door to the Dirección General del Catastro, and the cache in front of it (#280).

`aerset_domain.buildings` reads the answers; this module ASKS, remembers and
says what went wrong. It is the only place in the product that talks to
`ovc.catastro.meh.es`, for the reason `geo.py::_open_meteo` gives for being the
only door to Open-Meteo: a new call site has to come through here, and here the
brake and the counter are mandatory arguments.

## Three answers, and only one of them is «no buildings»

The WFS answers «No records founded for BBOX and SRS provided» —HTTP 200— in
three situations that the product must NOT confuse:

1. the box really holds no building (a field);
2. the box is in **Navarra or the País Vasco**, whose FORAL cadastres this
   service does not serve (its own documentation: «todo el territorio Español
   excepto país Vasco y Navarra»);
3. the axis order of the box is wrong (see `buildings.SRS_URN`).

The third is closed by construction and pinned by tests. The first two are told
apart by asking the CADASTRAL PARCELS service over the same box, and only when
the buildings came back empty: every piece of land this cadastre covers belongs
to some parcel, rustic or urban, so a covered box has parcels and a foral one
has none. Measured on 2026-09-23 with a 100 m box: Pamplona, Tudela, Bilbao,
Vitoria and Donostia answer «No records» to both; a field in Ávila with no
building answers five parcels. **No parcels and no buildings is said as «sin
datos del Catastro aquí», never as «no hay edificios»** — and outside the two
foral communities it can also be a box of sea or of public road, which is why
the sentence names the two communities as the likely reason and not as a fact.

Canarias, Ceuta and Melilla ARE covered: measured the same day, Las Palmas
answered 104 buildings, Ceuta 82 and Melilla 101 over a 200 m box.

## The cache: in process, by rounded point, and it holds no failure

**No migration and no Redis** (the lane's constraint, and the product's rule):
an `OrderedDict` LRU with a TTL, the shape of `zone_cache.py`. With N replicas
the ceiling is N calls per TTL per point and a deploy empties it; the rate limit,
counted in PostgreSQL, is what bounds the total regardless.

- **Key**: the point rounded to `buildings.KEY_DECIMALS` (four decimals, ~11 m),
  and the box is centred on the rounded point and widened by
  `buildings.KEY_MARGIN_M`, so it always contains the served radius of the real
  one. Two shoots at the same location share an entry; a point re-typed a few
  metres away usually does too.
- **TTL 12 h.** The service is «continuamente actualizado» but a building does
  not appear between the morning and the afternoon; twelve hours means a pilot
  who opens the page the day before and on the day sees a fresh read both times.
- **Budget in VERTICES** (`zone_cache.py`'s argument: counting entries lets a few
  huge ones fill the pod). Measured: the Madrid and Santander boxes are 1.787 and
  2.145 vertices, so 100.000 holds ~50 dense town centres, ~14 MB at the ~143 B a
  vertex measured for the zone cache.
- **A failure is never cached.** An outage cached for twelve hours would be the
  product saying «no pudimos consultar» long after the service came back.
- **A «no coverage» answer IS cached**: Navarra does not stop being foral.

## The wider box of A3 (#286), and the half that never asks

A3's 150 m (`buildings.A3_DISTANCE_M`) needs buildings further out than the
100 m of article 40, and a full 160 m box over Puerta del Sol is 19-21 s. So the
wider box is asked **only when the 100 m answer did not already settle the
question** — no residential, commercial, industrial or public-service building
within 100 m, which is where the area is sparse and the wider box is quick
(3-6 s measured on a village edge) — and it is asked with `count` (the WFS
parameter the service honours) so the rare dense case in between is capped at
7,8 s instead of 20 (`buildings.A3_WIDE_COUNT`). It has its own cache, same TTL,
same brake, same usage row: `lookup_wide`.

## The heights of the 3D views (#303), and why they are a THIRD call

The 3D views of a shoot and of a recorded flight extrude buildings. OpenStreetMap
heights are estimates from tags; the Catastro's count of floors is a registry
fact. **But the answer this module already reads (`BU.BUILDING`) does not carry
the floors** — measured: `numberOfFloorsAboveGround` is nil, `other:unpopulated`,
in all 211 recorded buildings — so the floors come from the building PARTS
(`BU.BUILDINGPART`) over the SAME 100 m box, with the same key, TTL, brake and
usage row: `lookup_parts`, cache `PARTS_CACHE`. It is not the buildings page's
call and cannot share its answer; what it does share is the coverage: when that
page has already found the point foral (`held(...).covered is False`), the 3D
views do not ask at all. The view asks AFTER it is interactive and draws
OpenStreetMap until the Catastro answers (3,6 s over Puerta del Sol, 478 parts,
1,2 MB measured on 2026-09-23).

**`held` and `held_wide` read the two caches and never call anybody.** They are
what the shoot's viability panel uses (#278 awaits its answer before painting
the page, and 5-20 s of Catastro there would be the page not loading). A miss
is `None`, which the panel says out loud as «sin consultar». With N replicas a
miss is also «this pod did not ask»: the page that asks and the panel that reads
can land on different pods, and the panel then says «sin consultar» about a point
another pod knows — the direction that errs towards saying less.
"""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import httpx2
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.ratelimit import hit_limit, note_excess
from aerset_api.tenancy import CADASTRE_LOOKUP, record_usage
from aerset_domain import buildings
from aerset_domain import service_health as sh
from aerset_domain.rate_limits import CADASTRE_PER_HOUR, CADASTRE_PER_MINUTE

log = structlog.get_logger()

#: Measured latency of a 100 m box over a dense centre: 5,7-8,0 s, with a tail.
#: 25 s leaves three times that before the page says it could not ask.
TIMEOUT_SECONDS = 25

#: A 100 m box over a dense centre is ~400 KB. Anything past this is not an answer
#: to the box we asked for, and parsing it would be work for nothing.
MAX_BYTES = 8 * 1024 * 1024

#: Seconds waited before each retry when the connection BROKE (not on a timeout, not on an
#: HTTP status), so up to four attempts per call. Issue #488, measured in pro on
#: 2026-10-19 from the api pod with this very call (a `GetFeature` of a small box): the
#: Catastro answers a TCP reset to 14 of 80 first attempts — TLS completes, the request
#: goes out, the answer is `ReadError` in 0,1-0,5 s — and the resets come in bursts of a
#: second or two, so a retry at once usually meets the same one. With pauses of 0,4 s and
#: 1,2 s (three attempts) 2 of 40 calls still failed; with 0,5 / 1,5 / 3 s (four) 0 of 40.
#: Not TLS (the service only speaks 1.2 and forcing it changes nothing), not IPv6 (it has
#: no AAAA), not keep-alive (every call opens its own connection), not the `User-Agent`;
#: 0 of 40 from a laptop. The pilot's page waits at most 5 s more, and only when the
#: alternative is saying «no pudimos consultar». A GET of a WFS is idempotent.
RETRY_PAUSES_S: tuple[float, ...] = (0.5, 1.5, 3.0)

TTL_SECONDS = 12 * 3600
VERTEX_BUDGET = 100_000
MAX_ENTRIES = 256


def _client() -> httpx2.AsyncClient:
    """The ONE construction site of an HTTP client here — `flight_context._client`'s
    reason: a test substitutes this name and nothing global."""
    return httpx2.AsyncClient(timeout=TIMEOUT_SECONDS)


class Unavailable(Exception):
    """The Catastro could not be asked or its answer could not be read."""


class Braked(Exception):
    """The tenant's bucket is spent. Carries the seconds to wait."""

    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after
        super().__init__(f"braked for {retry_after} s")


@dataclass(frozen=True)
class Lookup:
    """What the Catastro said about one box."""

    #: The footprints. Empty with `covered=True` means the box holds none.
    footprints: tuple[buildings.Footprint, ...]
    #: `False` when neither buildings nor parcels came back: «sin datos».
    covered: bool
    #: When the Catastro was read, which the screen prints beside the data.
    consulted_at: datetime

    @property
    def vertices(self) -> int:
        return sum(f.vertices for f in self.footprints)


@dataclass(frozen=True)
class WideLookup:
    """What the Catastro said about the A3 box (#286). Coverage is the 100 m lookup's."""

    footprints: tuple[buildings.Footprint, ...]
    #: The answer came back at `buildings.A3_WIDE_COUNT`: there may be more.
    capped: bool
    consulted_at: datetime

    @property
    def vertices(self) -> int:
        return sum(f.vertices for f in self.footprints)


class _Weighed(Protocol):
    @property
    def vertices(self) -> int: ...


@dataclass(frozen=True)
class _Entry[T: _Weighed]:
    lookup: T
    stored_at: float


class LookupCache[T: _Weighed]:
    """Bounded LRU with a TTL. One event loop and no `await` inside, like `ZoneCache`.

    Generic since #286: the same shape holds the 100 m answers, the A3 ones and
    ENAIRE's infrastructure zones (`aerset_api.enaire_infrastructure`), each
    in an instance of its own and with its own TTL.
    """

    def __init__(self, *, ttl_seconds: int = TTL_SECONDS) -> None:
        self._entries: OrderedDict[tuple[float, float], _Entry[T]] = OrderedDict()
        self._vertices = 0
        self._ttl = ttl_seconds

    def get(self, key: tuple[float, float], *, now: float | None = None) -> T | None:
        moment = time.monotonic() if now is None else now
        entry = self._entries.get(key)
        if entry is None:
            return None
        if moment - entry.stored_at >= self._ttl:
            self._forget(key)
            return None
        self._entries.move_to_end(key)
        return entry.lookup

    def put(self, key: tuple[float, float], lookup: T, *, now: float | None = None) -> None:
        if lookup.vertices > VERTEX_BUDGET:
            return
        self._forget(key)
        self._entries[key] = _Entry(lookup, time.monotonic() if now is None else now)
        self._vertices += lookup.vertices
        while self._entries and (
            self._vertices > VERTEX_BUDGET or len(self._entries) > MAX_ENTRIES
        ):
            oldest = next(iter(self._entries))
            self._forget(oldest)

    def clear(self) -> None:
        self._entries.clear()
        self._vertices = 0

    def __len__(self) -> int:
        return len(self._entries)

    def _forget(self, key: tuple[float, float]) -> None:
        entry = self._entries.pop(key, None)
        if entry is not None:
            self._vertices -= entry.lookup.vertices


#: The process's cache of 100 m answers (article 40).
CACHE: LookupCache[Lookup] = LookupCache()
#: And of the A3 boxes (#286).
WIDE_CACHE: LookupCache[WideLookup] = LookupCache()


@dataclass(frozen=True)
class PartsLookup:
    """The building parts of the 100 m box, with their floors (#303)."""

    parts: tuple[buildings.BuildingPart, ...]
    consulted_at: datetime

    @property
    def vertices(self) -> int:
        return sum(p.vertices for p in self.parts)


#: And of the building parts the 3D views extrude (#303).
PARTS_CACHE: LookupCache[PartsLookup] = LookupCache()


async def _brake(session: AsyncSession, tenant_id: str) -> None:
    """Both windows, the minute one first — `geo._frenar_al_proveedor`'s order."""
    for limit in (CADASTRE_PER_MINUTE, CADASTRE_PER_HOUR):
        mark = await hit_limit(session, limit, tenant_id)
        if not mark.exceeded:
            continue
        note_excess(mark)
        raise Braked(mark.reset_seconds)


async def _get_with_retry(
    client: httpx2.AsyncClient, url: str, params: dict[str, str], typenames: str
) -> bytes:
    """The GET, asked again after each pause in `RETRY_PAUSES_S` if the connection broke.

    Only what `service_health.is_transient` calls transient — the same rule as the
    health probe, so the panel and the page agree on what a flap is. The error that
    escapes is the LAST attempt's.
    """
    for pause in (*RETRY_PAUSES_S, None):
        try:
            response = await client.get(url, params=params)
            response.raise_for_status()
            return response.content
        except httpx2.HTTPError as exc:
            if pause is None or not sh.is_transient(exc):
                raise
            log.info(
                "cadastre_upstream_retry",
                typenames=typenames,
                error=type(exc).__name__,
                pause_s=pause,
            )
            await asyncio.sleep(pause)
    raise AssertionError("unreachable: the last attempt returns or raises")


async def _ask(
    client: httpx2.AsyncClient,
    url: str,
    typenames: str,
    box: tuple[float, float, float, float],
    *,
    session: AsyncSession,
    tenant_id: str,
    count: int | None = None,
) -> bytes:
    """One braked, counted call. The count goes in a `finally`, like `_open_meteo`."""
    await _brake(session, tenant_id)
    started = time.monotonic()
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typenames": typenames,
        "srsname": buildings.SRS_URN,
        "bbox": buildings.bbox_param(box),
    }
    if count is not None:
        params["count"] = str(count)
    try:
        body = await _get_with_retry(client, url, params, typenames)
    except httpx2.HTTPError as exc:
        log.warning(
            "cadastre_upstream_failed",
            typenames=typenames,
            error=type(exc).__name__,
            ms=round((time.monotonic() - started) * 1000),
        )
        raise Unavailable(type(exc).__name__) from None
    finally:
        # ONE row per call to the door, however many attempts it took: the usage is
        # ours (a lookup the pilot asked for), not the number of packets it needed.
        await record_usage(session, tenant_id, CADASTRE_LOOKUP)
    if len(body) > MAX_BYTES:
        log.warning("cadastre_upstream_too_big", typenames=typenames, bytes=len(body))
        raise Unavailable("too big")
    log.info(
        "cadastre_upstream",
        typenames=typenames,
        bytes=len(body),
        ms=round((time.monotonic() - started) * 1000),
    )
    return body


async def lookup(lat: float, lon: float, *, session: AsyncSession, tenant_id: str) -> Lookup:
    """The footprints around a point, from the cache or from the Catastro.

    Raises `Braked` when the tenant's bucket is spent and `Unavailable` when the
    service could not be asked or read. Neither is ever turned into an empty list.
    """
    key = buildings.cache_key(lat, lon)
    held = CACHE.get(key)
    if held is not None:
        log.debug("cadastre_cache_hit", footprints=len(held.footprints), covered=held.covered)
        return held

    box = buildings.box_for(key)
    async with _client() as client:
        body = await _ask(
            client,
            buildings.BUILDINGS_WFS,
            "BU.BUILDING",
            box,
            session=session,
            tenant_id=tenant_id,
        )
        try:
            footprints = buildings.parse_buildings(body)
        except buildings.CadastreError as exc:
            log.warning("cadastre_answer_unreadable", typenames="BU.BUILDING", error=str(exc))
            raise Unavailable(str(exc)) from None
        covered = True
        if not footprints:
            parcels = await _ask(
                client,
                buildings.PARCELS_WFS,
                "CP.CADASTRALPARCEL",
                box,
                session=session,
                tenant_id=tenant_id,
            )
            try:
                covered = buildings.has_parcels(parcels)
            except buildings.CadastreError as exc:
                log.warning(
                    "cadastre_answer_unreadable", typenames="CP.CADASTRALPARCEL", error=str(exc)
                )
                raise Unavailable(str(exc)) from None

    found = Lookup(tuple(footprints), covered, datetime.now(UTC))
    CACHE.put(key, found)
    return found


async def lookup_wide(
    lat: float, lon: float, *, session: AsyncSession, tenant_id: str
) -> WideLookup:
    """The buildings of the A3 box around a point, from the cache or from the Catastro.

    Asked by the buildings route ONLY after `lookup` said the point is covered and
    the 100 m answer did not settle A3 (see this module's header). Same failures
    as `lookup`: `Braked` and `Unavailable`, never an empty list for either. An
    empty answer here is a real empty — coverage was established by `lookup`.
    """
    key = buildings.cache_key(lat, lon)
    held_now = WIDE_CACHE.get(key)
    if held_now is not None:
        log.debug("cadastre_wide_cache_hit", footprints=len(held_now.footprints))
        return held_now
    async with _client() as client:
        body = await _ask(
            client,
            buildings.BUILDINGS_WFS,
            "BU.BUILDING",
            buildings.wide_box_for(key),
            session=session,
            tenant_id=tenant_id,
            count=buildings.A3_WIDE_COUNT,
        )
    try:
        footprints = buildings.parse_buildings(body)
    except buildings.CadastreError as exc:
        log.warning("cadastre_answer_unreadable", typenames="BU.BUILDING", error=str(exc))
        raise Unavailable(str(exc)) from None
    # The service returns `count + 1` features (measured: 61 for 60), so `>=`.
    found = WideLookup(
        tuple(footprints), len(footprints) >= buildings.A3_WIDE_COUNT, datetime.now(UTC)
    )
    WIDE_CACHE.put(key, found)
    return found


async def lookup_parts(
    lat: float, lon: float, *, session: AsyncSession, tenant_id: str
) -> PartsLookup:
    """The building parts of the 100 m box around a point, with their floors (#303).

    Same box and key as `lookup`, its own cache, the same brake and usage row, and
    the same failures: `Braked` and `Unavailable`, never an empty list for either.
    An EMPTY answer is either a box with no building or a foral cadastre (the
    parts service answers «No records» for both, measured over Pamplona); the
    caller says «the Catastro publishes no heights here», never «no buildings».
    """
    key = buildings.cache_key(lat, lon)
    held_now = PARTS_CACHE.get(key)
    if held_now is not None:
        log.debug("cadastre_parts_cache_hit", parts=len(held_now.parts))
        return held_now
    async with _client() as client:
        body = await _ask(
            client,
            buildings.BUILDINGS_WFS,
            buildings.BUILDING_PARTS_TYPENAME,
            buildings.box_for(key),
            session=session,
            tenant_id=tenant_id,
        )
    try:
        parts = buildings.parse_building_parts(body)
    except buildings.CadastreError as exc:
        log.warning(
            "cadastre_answer_unreadable",
            typenames=buildings.BUILDING_PARTS_TYPENAME,
            error=str(exc),
        )
        raise Unavailable(str(exc)) from None
    found = PartsLookup(tuple(parts), datetime.now(UTC))
    PARTS_CACHE.put(key, found)
    return found


def held(lat: float, lon: float) -> Lookup | None:
    """The 100 m answer this process already holds for the point, or `None`. No call."""
    return CACHE.get(buildings.cache_key(lat, lon))


def held_wide(lat: float, lon: float) -> WideLookup | None:
    """The A3 answer this process already holds for the point, or `None`. No call."""
    return WIDE_CACHE.get(buildings.cache_key(lat, lon))
