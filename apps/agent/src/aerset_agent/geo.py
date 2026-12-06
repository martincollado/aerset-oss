# SPDX-License-Identifier: AGPL-3.0-or-later
"""Resolving a PLACE to a point, and the brake on what that costs.

Three pieces and no FastAPI, no ORM model and no `aerset_api` (ADR-057 forbids
the import and `test_agent_service_boundary.py` measures it):

1. **`geocode`** — the name a person typed into Google's Geocoding API, up to
   `MAX_CANDIDATES` candidates back, and it NEVER picks one. Choosing the first
   result behind the model's back is how «La Concha» becomes San Sebastián for
   somebody standing in Cádiz; the tool returns the list and the assistant asks
   which (dossier §5.4).
2. **The cache** — per replica, in process, folded name → candidates, 24 h and
   512 entries. A hit costs nothing, spends no bucket and is reported with
   `cached=True` so the API can tell «resolved from memory» from «resolved for
   money» and writes no row for it.
3. **`hit_limit`** — the same traffic light the API drives, on this service's OWN
   session and COMMITTED, because a counter written inside the turn's transaction
   is undone by `db.session_for`'s rollback and the cap never bites.

## The bias is measured and has to stay

`region=es` is a BIAS and not a restriction. Without it «santander» returned
**zero results** — the geocoder saw it as ambiguous — and to whoever types the
name of their own city that reads like a broken search box. With it, «Lisboa»,
«Marrakech» and «New York» still resolve where they should; checked with all
five in `apps/web/src/pages/api/geocode.ts`, which is where the trap was paid for.
A `components=country:ES` RESTRICTION would turn «Lisboa» into a box that finds
nothing, which is the failure that file's header opens with.

## The statement is COPIED and the module is not

`SELECT hits, reset_seconds FROM app_rate_hit_window(:b, :v)` is byte for byte
the statement of `apps/api/src/aerset_api/ratelimit.py::hit_limit`, and it is
copied on purpose. `apps/api` is not importable from here — that is the frontier
ADR-057 draws and the boundary test measures — and moving `hit_limit` down to
`shared-domain` drags `note_excess` and the `Retry-After`/`X-RateLimit-*`
headers with it, which is another wave. What has to be identical is the SQL
(one function, one table, migration 0080), and the function name, which is what
`test_rate_limits.py::test_the_traffic_light_is_never_passed_a_number` looks for
by name: an enforcer calls `hit_limit` with a constant of the registry and never
with a figure.

**It fails towards letting through.** A traffic light that cannot read its own
counter protects the bill, not the data; refusing every place because Postgres
blinked would leave somebody in the field with no answer over a counter. Same
decision as `/api/geocode` and the API's `hit_limit`, and it is written as an
`except` with a log line rather than inherited from a broader one.

## What is never logged

The key. It travels as a query parameter, so an `httpx2` exception's `str()`
carries the full URL — key included — and this module logs `type(exc).__name__`
and Google's `status` word, never the message and never the URL. The query is a
person's words and does not reach the log either (`GeocodeCall.query_chars`).
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx2
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.rate_limits import GEOCODE_AGENT_PER_TENANT, Limit

log = structlog.get_logger()

GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"

#: The measured bias. See the header: a bias and never a restriction.
REGION_BIAS = "es"

#: How many candidates a query may come back with. Google returns up to ten for
#: an ambiguous name; five is what a model can put to a person as «which one».
MAX_CANDIDATES = 5

#: The cache's two dimensions, per replica. 24 h because a place does not move
#: and the same operator asks about the same town all week; 512 because the whole
#: structure has to stay a footnote in a pod's memory.
CACHE_TTL_S = 24 * 3600
CACHE_ENTRIES = 512

#: Google answers a real place well under a second. Ten seconds is
#: `classification.TIMEOUT_S`, taken and not reinvented; five to connect.
TIMEOUT = httpx2.Timeout(10.0, connect=5.0)


class GeocodeFailed(Exception):
    """Google answered a status that is neither `OK` nor `ZERO_RESULTS`.

    `REQUEST_DENIED`, `OVER_QUERY_LIMIT`, `INVALID_REQUEST`, `UNKNOWN_ERROR`: the
    word is kept, because it is the one thing worth logging, and the tool turns
    it into a degradation the model can read rather than an answer from nothing.
    """

    def __init__(self, status: str) -> None:
        super().__init__(status)
        self.status = status


@dataclass(frozen=True)
class Candidate:
    """One reading of a place name, in the fields the tool hands the model."""

    formatted_address: str
    lat: float
    lon: float
    #: ISO 3166-1 alpha-2 (`short_name` of the `country` component), or `None`
    #: when Google did not say. The route decides coverage on the coordinates
    #: anyway; this is for the model to name the country when it asks «which».
    country: str | None
    #: Google could not match the whole query and answered something close.
    partial_match: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "formatted_address": self.formatted_address,
            "lat": self.lat,
            "lon": self.lon,
            "country": self.country,
            "partial_match": self.partial_match,
        }


def fold(query: str) -> str:
    """The cache key: case-folded, whitespace collapsed. «Santander» and
    «santander  » are the same question and pay once."""
    return " ".join(query.casefold().split())


def parse(payload: dict[str, Any]) -> list[Candidate]:
    """Google's `results` into candidates, at most `MAX_CANDIDATES`, in Google's
    order. A result with no geometry is skipped rather than invented."""
    candidates: list[Candidate] = []
    for result in payload.get("results") or []:
        location = ((result.get("geometry") or {}).get("location")) or {}
        if "lat" not in location or "lng" not in location:
            continue
        country = next(
            (
                component.get("short_name")
                for component in result.get("address_components") or []
                if "country" in (component.get("types") or [])
            ),
            None,
        )
        candidates.append(
            Candidate(
                formatted_address=str(result.get("formatted_address") or ""),
                lat=float(location["lat"]),
                lon=float(location["lng"]),
                country=country,
                partial_match=bool(result.get("partial_match", False)),
            )
        )
        if len(candidates) >= MAX_CANDIDATES:
            break
    return candidates


async def geocode(client: httpx2.AsyncClient, query: str, *, key: str) -> list[Candidate]:
    """The name → up to five candidates. Never picks; never reads the environment.

    `key` is an argument so that this function has exactly one way of getting it
    — from `Settings`, through the tool — and a test can hand it a string without
    touching the process environment. `ZERO_RESULTS` is a legitimate, frequent
    answer («Santander» alone does not resolve; «Santander, España» does) and
    comes back as an empty list, not as an error.
    """
    response = await client.get(
        GEOCODE_URL,
        params={"address": query, "region": REGION_BIAS, "key": key},
    )
    payload = response.json() or {}
    status = str(payload.get("status") or "")
    if status == "ZERO_RESULTS":
        return []
    if status != "OK":
        raise GeocodeFailed(status or f"HTTP {response.status_code}")
    return parse(payload)


# ---------------------------------------------------------------------------
# The cache: per replica, in process
# ---------------------------------------------------------------------------


class _Cache:
    """An LRU with a TTL, folded query → candidates. **Per replica**: two pods
    are two caches and each pays once for the same town; that is accepted, the
    alternative is a shared store for a footnote. A restart empties it.

    An empty candidate list IS cached: «no such place» costs the same call as a
    found one, and asking Google the same misspelling again is the exact spend
    this exists to avoid.
    """

    def __init__(
        self, *, entries: int, ttl_s: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._entries = entries
        self._ttl_s = ttl_s
        self._clock = clock
        self._rows: OrderedDict[str, tuple[float, list[Candidate]]] = OrderedDict()

    def get(self, query: str) -> list[Candidate] | None:
        key = fold(query)
        row = self._rows.get(key)
        if row is None:
            return None
        expires_at, candidates = row
        if self._clock() >= expires_at:
            del self._rows[key]
            return None
        self._rows.move_to_end(key)
        return list(candidates)

    def put(self, query: str, candidates: list[Candidate]) -> None:
        key = fold(query)
        self._rows[key] = (self._clock() + self._ttl_s, list(candidates))
        self._rows.move_to_end(key)
        while len(self._rows) > self._entries:
            self._rows.popitem(last=False)

    def clear(self) -> None:
        self._rows.clear()

    def __len__(self) -> int:
        return len(self._rows)


_CACHE = _Cache(entries=CACHE_ENTRIES, ttl_s=CACHE_TTL_S)


def cached(query: str) -> list[Candidate] | None:
    """The candidates a previous call bought, or `None` when this replica has to
    pay. `None` and `[]` are different answers: the second is a cached «no such
    place»."""
    return _CACHE.get(query)


def remember(query: str, candidates: list[Candidate]) -> None:
    _CACHE.put(query, candidates)


# ---------------------------------------------------------------------------
# The traffic light, in its own session
# ---------------------------------------------------------------------------


class Mark:
    """What a hit on the traffic light returns. `None` in `hits` = unreadable,
    and unreadable is let through (see the header)."""

    __slots__ = ("hits", "limit", "reset_seconds")

    def __init__(self, hits: int | None, reset_seconds: int, limit: Limit) -> None:
        self.hits = hits
        self.reset_seconds = reset_seconds
        self.limit = limit

    @property
    def exceeded(self) -> bool:
        return self.hits is not None and self.hits > self.limit.limit


async def hit_limit(
    source: async_sessionmaker[AsyncSession] | AsyncSession,
    limit: Limit,
    suffix: str = "",
) -> Mark:
    """Counts one call against `limit` and says whether it has gone over.

    **In its OWN session, and committed.** The turn's session is rolled back on
    the way out (`db.session_for`: this role has nothing to commit), so a hit
    written there would be undone with it and the cap could never fill. What is
    taken from an `AsyncSession` is its ENGINE (`.bind`), never its transaction —
    the same shape as the API's `hit_limit`, whose docstring explains the
    `geo.py::_open_meteo` case this mirrors.

    `rate_limit` carries no RLS (platform data, migration 0036), so this session
    needs no tenant context; and `aerset_agent` holds `SELECT/INSERT/UPDATE` on
    it since migration 0130, which is the one write this role can do.

    **Resolving the factory goes INSIDE the `try`.** A test's session double has
    no `bind`, and that `AttributeError` has to be one more way of failing
    towards letting through, not an exception the tool serves as an answer.
    """
    bucket = f"{limit.prefix}{suffix}"
    try:
        factory = (
            async_sessionmaker(source.bind, expire_on_commit=False)
            if isinstance(source, AsyncSession)
            else source
        )
        async with factory() as session:
            row = (
                await session.execute(
                    text("SELECT hits, reset_seconds FROM app_rate_hit_window(:b, :v)"),
                    {"b": bucket, "v": limit.window_s},
                )
            ).one()
            await session.commit()
    except Exception as exc:
        # Blind, but not silent. Let through on purpose: the light protects the
        # bill, and a counter that cannot be read is not a reason to refuse.
        log.error("rate_limit_inalcanzable", limit=limit.prefix, error=str(exc)[:200])
        return Mark(None, limit.window_s, limit)
    return Mark(int(row.hits), int(row.reset_seconds), limit)


async def hit_the_geocode_cap(
    source: async_sessionmaker[AsyncSession] | AsyncSession, tenant_id: str
) -> Mark:
    """One paid geocode against the tenant's hourly bucket (`GEOCODE_AGENT_PER_TENANT`).

    Per TENANT and not per user, because it is what `usage_events` imputes and
    what a licence negotiates: the number that limits and the number that is
    billed have to be the same one (CLAUDE.md, «Límites de ritmo»). It DEGRADES:
    past the cap the tool answers that it could not resolve the place and the
    assistant asks for coordinates — there is a way out, and cutting would leave
    somebody in the field with no answer at all.
    """
    return await hit_limit(source, GEOCODE_AGENT_PER_TENANT, tenant_id)


# ---------------------------------------------------------------------------
# Warn once
# ---------------------------------------------------------------------------

#: Logged once per process per kind of failure, never once per turn — the
#: pattern of `tracing.py::_warn_once`. A pod without the key would otherwise
#: write the same line at the rate of the questions and bury everything else.
_warned: set[str] = set()


def warn_once(event: str, **fields: Any) -> None:
    """ONE error line per process for `event`. Error and not warning: a missing
    key is a deployment that geocodes nothing, and a warning is what a reader
    skips."""
    if event in _warned:
        return
    _warned.add(event)
    log.error(event, **fields)


def _reset_for_tests() -> None:
    """Undo the process state — the cache and the latch. Tests only."""
    _CACHE.clear()
    _warned.clear()
