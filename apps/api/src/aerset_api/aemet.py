# SPDX-License-Identifier: AGPL-3.0-or-later
"""The door to AEMET OpenData: what the nearest station says NOW (issue #287).

A forecast is a model's opinion of a grid cell; a station is a thermometer and an
anemometer somewhere near the point. This module fetches the latest hourly
observation of every AEMET station, keeps it for ten minutes and answers «the
station nearest to this point says X, N km away, M minutes ago» — next to what
the forecast said for that same hour. It is the only place in the product that
talks to `opendata.aemet.es`, for `geo._open_meteo`'s reason: a new call site has
to come through here, where the brake and the counter are not optional.

## It DISPLAYS, it never corrects

Nothing here moves a forecast figure or reaches `flight_conditions.assess`. A
station is one exposure (a mast on an airfield, a roof in a town) and a forecast
is a cell of up to 25 km; «correcting» one with the other would need a
calibration per station that nobody has measured. What is honest is to put the
two numbers side by side, with the distance and the age of the reading, and let
the pilot see when the model is off today. The verdict is the forecast's.

## Degrades OUT LOUD, three ways, and none of them is «calm»

- **No key** (`AEMET_API_KEY` empty, the state of every environment until the
  owner step in `docs/PENDIENTE-DUENO.md` is done): `reason="not_configured"`,
  and ONE `aemet_not_configured` line per process — not one per request.
- **The service did not answer, or answered nothing**: `reason="unavailable"`.
  Measured on 2026-09-23 before a key existed: the endpoint answers **200 with an
  EMPTY body** to a request with no key at all (and its documentation pages
  answered empty 200s the same hour, so it is also what AEMET does under load),
  401 with a JSON body naming a JWT to a bad key, and an expired `datos` link
  answers **200** with `{"estado": 404, "descripcion": "datos expirados"}` — an
  object where the table should be a list. None of those is «no stations»: an
  empty body, a body `estado` that is not 200 and a table that is not a list are
  all read as a failure. It also drops connections without answering.
- **No station close enough**: `reason="no_station"`. Past `MAX_DISTANCE_KM` a
  station does not speak for the point, and the block says the gap instead of
  printing a figure from another valley.

## Two calls per refresh, both counted

AEMET answers in two steps: the first request returns `{"estado", "datos",
"metadatos"}` and the second GETs the `datos` URL, which holds the observations
(encoded ISO-8859-15, per its content type). Both spend the key's quota, so both
are a `usage_events` row (`aemet_observation`) in a `finally`, charged to the
tenant whose request missed the cache — the Catastro's rule.

## The cache: one table for the process, ten minutes

The table is not per tenant and not per point: it is every station in Spain, so
one refresh answers every point for ten minutes. AEMET publishes hourly; ten
minutes keeps a reading at most that much staler than the service. **A failure
is remembered for one minute**, not ten: long enough that a page with three
panels does not ask three times into an outage, short enough that the block comes
back as soon as AEMET does.

## The key never reaches a URL or a log

AEMET takes it in the `api_key` HEADER (its OpenAPI document declares
`securitySchemes.api_key.in = "header"`), so it is never in a query string that
an access log or an error message could print. What is logged is the status and
the size, never the header.
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from math import asin, cos, radians, sin, sqrt

import httpx2
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.config import get_settings
from aerset_api.ratelimit import hit_limit, note_excess
from aerset_api.tenancy import AEMET_OBSERVATION, record_usage
from aerset_domain.rate_limits import AEMET_PER_MINUTE

log = structlog.get_logger()

OBSERVATIONS_URL = "https://opendata.aemet.es/opendata/api/observacion/convencional/todas"
#: The licence's own words, from the footer of opendata.aemet.es (read
#: 2026-09-23): «© Aemet. Autorizado el uso de la información y su reproducción
#: citando a Aemet como autora de la misma.»
ATTRIBUTION = "© AEMET"
SOURCE_URL = "https://opendata.aemet.es/"
#: Where the `datos` URL of the first answer has to point for the key to follow.
DATA_URL_PREFIX = "https://opendata.aemet.es/"

TIMEOUT_SECONDS = 15
TTL_SECONDS = 10 * 60
FAILURE_TTL_SECONDS = 60
#: Past this a station does not speak for the point. 25 km is the size of the
#: coarsest model cell in `forecast_models.py`: a station further away than one
#: model cell is comparing two different places.
MAX_DISTANCE_KM = 25.0
#: The whole table is ~9.000 rows (about 800 stations by 12 hours); anything past
#: this is not the answer to what was asked.
MAX_BYTES = 16 * 1024 * 1024


def _client() -> httpx2.AsyncClient:
    """The ONE construction site of an HTTP client here: a test substitutes this."""
    return httpx2.AsyncClient(timeout=TIMEOUT_SECONDS)


class Unavailable(Exception):
    """AEMET could not be asked, or what it answered could not be read."""


class Braked(Exception):
    """The platform's AEMET bucket is spent."""


@dataclass(frozen=True)
class Observation:
    """One station's latest reading, as AEMET publishes it (metric units)."""

    station_id: str
    name: str
    lat: float
    lon: float
    altitude_m: float | None
    observed_at: datetime
    wind_ms: float | None
    gusts_ms: float | None
    temperature_c: float | None
    humidity_pct: float | None
    pressure_hpa: float | None
    visibility_km: float | None


@dataclass(frozen=True)
class _Held:
    stations: tuple[Observation, ...] | None
    stored_at: float


_held: _Held | None = None
_said_not_configured = False


def forget() -> None:
    """Empty the process cache — for tests, and nothing else."""
    global _held, _said_not_configured
    _held = None
    _said_not_configured = False


def _number(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    except TypeError, ValueError:
        return None


def _moment(value: object) -> datetime | None:
    """`fint`, the END of the observed hour. AEMET documents it in UTC; a value
    with no offset is read as UTC and one with an offset is honoured."""
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith("+0000"):
        text = text[:-5] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def parse_observations(rows: object) -> tuple[Observation, ...]:
    """The latest reading per station out of AEMET's list of hourly rows.

    Rows with no id, no position or no time are dropped rather than guessed.
    """
    if not isinstance(rows, list):
        raise Unavailable("datos is not a list")
    latest: dict[str, Observation] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        station = row.get("idema")
        lat, lon = _number(row.get("lat")), _number(row.get("lon"))
        moment = _moment(row.get("fint"))
        if not station or lat is None or lon is None or moment is None:
            continue
        observation = Observation(
            station_id=str(station),
            name=str(row.get("ubi") or station),
            lat=lat,
            lon=lon,
            altitude_m=_number(row.get("alt")),
            observed_at=moment,
            wind_ms=_number(row.get("vv")),
            gusts_ms=_number(row.get("vmax")),
            temperature_c=_number(row.get("ta")),
            humidity_pct=_number(row.get("hr")),
            pressure_hpa=_number(row.get("pres")),
            visibility_km=_number(row.get("vis")),
        )
        held = latest.get(observation.station_id)
        if held is None or observation.observed_at > held.observed_at:
            latest[observation.station_id] = observation
    return tuple(latest.values())


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance, haversine, on a 6.371 km sphere."""
    p1, p2 = radians(lat1), radians(lat2)
    dp, dl = p2 - p1, radians(lon2 - lon1)
    a = sin(dp / 2) ** 2 + cos(p1) * cos(p2) * sin(dl / 2) ** 2
    return 2 * 6371.0 * asin(sqrt(a))


def nearest(
    stations: tuple[Observation, ...], lat: float, lon: float
) -> tuple[Observation, float] | None:
    """The closest station within `MAX_DISTANCE_KM`, with its distance."""
    best: tuple[Observation, float] | None = None
    for station in stations:
        km = distance_km(lat, lon, station.lat, station.lon)
        if best is None or km < best[1]:
            best = (station, km)
    if best is None or best[1] > MAX_DISTANCE_KM:
        return None
    return best


def key_expiry(key: str) -> datetime | None:
    """The `exp` of the key, which is a JWT (AEMET's 401 names it one).

    Read without verifying anything — it authenticates nothing here, it only lets
    the pod SAY that the key is past its date instead of failing every call with
    a 401 nobody reads. Unreadable is `None`, never «expired».
    """
    parts = key.split(".")
    if len(parts) != 3:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded))
    except ValueError, json.JSONDecodeError:
        return None
    exp = claims.get("exp") if isinstance(claims, dict) else None
    return datetime.fromtimestamp(exp, UTC) if isinstance(exp, int | float) else None


async def _brake(session: AsyncSession) -> None:
    mark = await hit_limit(session, AEMET_PER_MINUTE)
    if mark.exceeded:
        note_excess(mark)
        raise Braked


async def _get(
    client: httpx2.AsyncClient,
    url: str,
    *,
    key: str,
    session: AsyncSession,
    tenant_id: str,
    step: str,
) -> httpx2.Response:
    """One braked, counted call. The count goes in a `finally`, like `_open_meteo`."""
    await _brake(session)
    started = time.monotonic()
    try:
        response = await client.get(url, headers={"api_key": key, "Accept": "application/json"})
    except httpx2.HTTPError as exc:
        log.warning("aemet_upstream_failed", step=step, error=type(exc).__name__)
        raise Unavailable(type(exc).__name__) from None
    finally:
        await record_usage(session, tenant_id, AEMET_OBSERVATION)
    log.info(
        "aemet_upstream",
        step=step,
        status=response.status_code,
        bytes=len(response.content),
        ms=round((time.monotonic() - started) * 1000),
    )
    return response


def _body_of(response: httpx2.Response) -> str:
    """The text of a response in the charset it declares; AEMET's `datos` are
    ISO-8859-15, and read as UTF-8 every «ñ» of a station name breaks."""
    content_type = response.headers.get("content-type", "")
    charset = "iso-8859-15"
    if "charset=" in content_type:
        charset = content_type.split("charset=", 1)[1].split(";", 1)[0].strip() or charset
    try:
        return response.content.decode(charset)
    except LookupError, UnicodeDecodeError:
        return response.content.decode("iso-8859-15", errors="replace")


async def _fetch(key: str, *, session: AsyncSession, tenant_id: str) -> tuple[Observation, ...]:
    async with _client() as client:
        first = await _get(
            client, OBSERVATIONS_URL, key=key, session=session, tenant_id=tenant_id, step="index"
        )
        if first.status_code != 200 or not first.content.strip():
            # The empty 200 is the measured answer to a missing key: never read
            # it as «AEMET has no stations».
            raise Unavailable(f"index status {first.status_code}, {len(first.content)} bytes")
        try:
            index = json.loads(_body_of(first))
        except json.JSONDecodeError:
            raise Unavailable("index is not JSON") from None
        if not isinstance(index, dict) or index.get("estado") != 200 or not index.get("datos"):
            status_in_body = index.get("estado") if isinstance(index, dict) else "?"
            raise Unavailable(f"index estado {status_in_body}")
        data_url = str(index["datos"])
        # The second URL comes out of a THIRD PARTY's body and the key travels
        # with it: it is only followed on AEMET's own host, over TLS.
        if not data_url.startswith(DATA_URL_PREFIX):
            raise Unavailable("datos points outside opendata.aemet.es")
        second = await _get(
            client, data_url, key=key, session=session, tenant_id=tenant_id, step="datos"
        )
        if second.status_code != 200 or not second.content.strip():
            raise Unavailable(f"datos status {second.status_code}")
        if len(second.content) > MAX_BYTES:
            raise Unavailable("datos too big")
        try:
            rows = json.loads(_body_of(second))
        except json.JSONDecodeError:
            raise Unavailable("datos is not JSON") from None
    stations = parse_observations(rows)
    if not stations:
        raise Unavailable("no readable station")
    return stations


@dataclass(frozen=True)
class Reading:
    """What the nowcast block needs: the station and its distance, or why not."""

    available: bool
    reason: str | None = None
    observation: Observation | None = None
    distance_km: float | None = None


async def latest_near(lat: float, lon: float, *, session: AsyncSession, tenant_id: str) -> Reading:
    """The nearest station's latest reading. Never raises: every failure is a reason."""
    global _held, _said_not_configured
    key = get_settings().aemet_api_key
    if not key:
        if not _said_not_configured:
            log.warning("aemet_not_configured", reason="AEMET_API_KEY empty")
            _said_not_configured = True
        return Reading(available=False, reason="not_configured")
    expiry = key_expiry(key)
    if expiry is not None and expiry <= datetime.now(UTC):
        log.error("aemet_key_expired", expired_at=expiry.isoformat())
        return Reading(available=False, reason="key_expired")

    now = time.monotonic()
    held = _held
    fresh = held is not None and (
        now - held.stored_at < (TTL_SECONDS if held.stations is not None else FAILURE_TTL_SECONDS)
    )
    if fresh and held is not None:
        stations = held.stations
    else:
        try:
            stations = await _fetch(key, session=session, tenant_id=tenant_id)
        except Braked:
            return Reading(available=False, reason="rate_limited")
        except Unavailable as exc:
            log.warning("aemet_unavailable", detail=str(exc))
            stations = None
        _held = _Held(stations=stations, stored_at=now)
    if stations is None:
        return Reading(available=False, reason="unavailable")
    found = nearest(stations, lat, lon)
    if found is None:
        return Reading(available=False, reason="no_station")
    return Reading(available=True, observation=found[0], distance_km=round(found[1], 1))
