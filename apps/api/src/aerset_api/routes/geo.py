# SPDX-License-Identifier: AGPL-3.0-or-later
"""Protected-area lookup for a coordinate.

Reference data from MITECO (see README ADR-013). The answer is deliberately a
list of designations with the authority that manages each one, not a boolean:
RD 1180/2018 art. 19.2 does not ban overflight of a protected space, it requires
authorisation from that space's manager. Who to ask is the useful output.

The result is a **suggestion the operator confirms**. Nothing here writes to a
location, and a failed lookup returns `available: false` rather than an empty
list — reporting "no protected areas" because a query broke is the one answer
this endpoint must never give.

## Who can (issue #186 audit)

**Any member**, and here with more reason than anywhere else: this is how you see
whether a point falls inside a UAS zone and what the weather is going to be. It
is the product's safety function and it is not rationed by role — the rung that
does exist is one of DEPTH and the plan sets it (`_por_plan`), never one of
access. `geo/public/zones` carries no principal because the public map paints it.

"""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from math import acos, cos, radians, sin
from time import monotonic
from typing import Literal
from zoneinfo import ZoneInfo

import httpx2
import structlog
from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api import aemet, gnss_sky, zone_cache
from aerset_api.auth import CurrentPrincipal
from aerset_api.config import get_settings
from aerset_api.deps import DbSession

# The planetary Kp (issue #240). A FOURTH provenance, and the only one in this
# file that is not about the coordinate being asked about: see `PlanetaryKp`.
#
# It lives in a module of its own because its cache is the exact OPPOSITE of the
# per-tenant counting and braking `_open_meteo` does below, and a global cache
# written inline here would read as an oversight next to that. The reasons are
# in that module's header.
from aerset_api.geomagnetic import PlanetaryKp, planetary_kp
from aerset_api.ratelimit import RateExceeded, hit_limit, note_excess
from aerset_api.refusals import InvalidMapQuery
from aerset_api.tenancy import (
    TERRAIN_ELEVATION,
    WEATHER_FORECAST,
    get_plan,
    opens_now,
    record_usage,
)

# The VOLMET service (dossier §4). A THIRD provenance next to the two frequency
# tables this router already serves: neither an airfield's stored table nor
# ENAIRE's live contact frequency for an airspace, but a national en-route
# broadcast transcribed by hand from the AIP.
#
# Imported as a MODULE and not as six names, deliberately: `VINTAGE`,
# `SOURCE_URL` and `REVIEWED_AT` are provenance, this file already serves three
# datasets with a provenance each (MITECO, Open-Meteo, OurAirports), and a bare
# `VINTAGE` here would name none of them. `volmet_catalogue.VINTAGE` says which.
from aerset_domain import aerodrome_frequencies as aerodrome_frequency_catalogue
from aerset_domain import aloft, gnss, scene3d, solar
from aerset_domain import volmet as volmet_catalogue
from aerset_domain.entitlements import FORECAST_DAYS_EXTENDED, forecast_horizon
from aerset_domain.flight_condition_notes import concern_note
from aerset_domain.flight_conditions import Aircraft, Conditions, Factor, assess, worst
from aerset_domain.forecast_models import (
    DAILY_VARIABLES,
    DEFAULT_MODEL,
    MODELS,
    hourly_variables,
    model_of,
)
from aerset_domain.language import DEFAULT_LOCALE, Locale, route_locale
from aerset_domain.messages import live_messages, refusal
from aerset_domain.notam import (
    FlightWindow,
    NotamRecord,
    NotamRelevance,
    Verdict,
    assess_notam,
)
from aerset_domain.notam_notes import notam_notes
from aerset_domain.rate_limits import (
    WEATHER_PER_HOUR,
    WEATHER_PER_MINUTE,
    ZONES_ENAIRE_PER_HOUR,
    ZONES_ENAIRE_PER_MINUTE,
)

router = APIRouter(prefix="/geo", tags=["geo"])
log = structlog.get_logger()


def _check_coordinates(lat: float, lon: float, *, locale: Locale) -> None:
    """Refuse a point that is not on the globe — the same refusal in five routes.

    It was five copies of one Spanish sentence until #236 keyed it. The sentence
    now lives in the catalogue and is composed here once, so the second language
    cannot drift apart from the first in four of the five places.
    """
    if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        raise InvalidMapQuery(
            refusal("map_query.coordinates_out_of_range", locale),
            code="map_query.coordinates_out_of_range",
        )


# The licence requires naming the source wherever the data is shown.
ATTRIBUTION = "Fuente: © Ministerio para la Transición Ecológica y Reto Demográfico (MITECO)"

# Open-Meteo: 16-day forecast by coordinate, no API key. Wind in m/s because that
# is the unit drone specs use — a Mavic's limit is "12 m/s", not "43 km/h".
#
# LICENCE (amended 2026-08-14, issue #182): the Standard commercial plan is
# CONTRACTED — 29 EUR/month, 1M calls/month. The gate below switches every call
# to the customer host when `open_meteo_api_key` is set, which stg and pro
# always do (the deployment makes the secret required). The free-tier hosts
# named here remain the fallback ONLY for a laptop with no key, where use is
# non-commercial by definition. The old sentence — free tier is non-commercial,
# move to a paid plan before charging — was true and is now resolved.
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_ATTRIBUTION = "Previsión: Open-Meteo"

# Terrain elevation, same provider and the SAME licence question as the forecast
# above: free tier is non-commercial. Copernicus DEM GLO-90, so 90 m cells —
# which is the number that shapes how this is used, not a footnote. See
# `TERRAIN_MARGIN_M`.
OPEN_METEO_ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
TERRAIN_ATTRIBUTION = "Elevación: Copernicus DEM GLO-90 vía Open-Meteo"


async def _open_meteo(
    client: httpx2.AsyncClient,
    url: str,
    params: dict,
    *,
    session: AsyncSession,
    tenant_id: str,
    kind: str,
) -> httpx2.Response:
    """The ONLY door to Open-Meteo, and every call that leaves through it is
    counted (issue #191).

    **What is counted is the call TO THE PROVIDER, not the request to our API**,
    and that is the whole decision. Open-Meteo bills its calls: one request of
    ours triggers one, two or none, by a factor that is not constant —
    `/v1/geo/weather` with `date=` asks for the full window even when the plan
    trims it, and `/v1/geo/airspace` additionally asks for the elevation, which
    is the same provider and the same licence. A counter upstream would give a
    wrong number that looks rigorous, and issues #182 (the licence) and #189 (the
    independence forecast) are going to multiply a tariff by it.

    - **The day this is cached, what is billable will still be this call**, not
      the response served. Counting here makes a cache show up as the saving it
      is instead of hiding it.
    - **It is a wrapper and not a loose `record_usage` beside each `get`**
      precisely so that this provider cannot be talked to without counting it: a
      new call site has to come through here, and here `session`, `tenant_id` and
      `kind` are mandatory.
    - **It goes in a `finally`, so an attempt that never even reached the
      provider is counted anyway.** From here it cannot be told apart from one
      that did reach them —a 500 response was served by them, a read timeout too—
      and over-counting shows up in the number; under-counting shows up nowhere.
      It is the same safe direction `costs.py` takes.
    - **The row goes with no model, no tokens and no cost.** What is counted here
      is CALLS, not euros: see `costs.NO_COST_ON_THE_ROW`, where it is written
      that today's zero is a real tariff (the free tier) and not a missing datum.

    What it does NOT cover, exactly as in `aerset_domain/retrieval.py` and for the same
    reason: if the whole request blows up afterwards, `get_session` does a
    `rollback` and the row goes with it. Written knowingly — a separate connection
    with its own RLS context for a row that today is worth zero does not pay off.

    ## And since issue #88 this door also BRAKES, not only counts

    It is the same argument by which it counts here: **what is billable —and what
    #182's non-commercial licence exposes— is the outbound call**, so the limit
    has to be where the exit is and not on the route. One request of ours triggers
    zero to two of their calls, by a factor that is not constant; limiting
    upstream would put a ceiling on a number that is not the one the provider
    counts.

    **It brakes, it does not degrade, and that is the hard decision.** The
    forecast feeds the verdict of whether a flight can go out: a rejection in
    front of somebody about to take off is exactly what `entitlements.py` forbids
    when it explains why this carries no quota. But there is nothing to degrade to
    —with no call there is no forecast, and there is no cache— so the way out is
    the other one: put the bar where a person does not reach and a loop does,
    measure it instead of estimating it, and **say so in the response with words
    that cannot be confused with a provider outage**. Both numbers and what was
    measured to choose them are in `aerset_domain.rate_limits`.
    """
    await _frenar_al_proveedor(session, tenant_id)
    # Commercial key (issue #182, Standard plan since 2026-08-14): every call
    # through this gate — forecast, elevation, and the classifier's terrain
    # lookup, which imports `_terrain_elevation` from here — moves to the
    # customer host and carries the key. Done INSIDE the single gate so a new
    # call site cannot reach the provider on the wrong licence, the same reason
    # the counter lives here. Open-Meteo's customer host is per-endpoint
    # (`customer-<endpoint>-api` for some products); the two endpoints this
    # product uses both live under `customer-api.open-meteo.com`, verified live
    # against both on 2026-08-14.
    key = get_settings().open_meteo_api_key
    if key:
        url = url.replace("https://api.open-meteo.com/", "https://customer-api.open-meteo.com/", 1)
        params = {**params, "apikey": key}
    try:
        return await client.get(url, params=params)
    finally:
        await record_usage(session, tenant_id, kind)


#: The text of the weather 429, kept apart because it has to be readable whole in
#: one go and because a test looks at it.
#:
#: It says THREE things and all three are needed: that it is not a provider
#: outage (which is what the screen shows when the query fails, and confusing the
#: two would send somebody to check the weather elsewhere believing we are
#: broken), that it is not a plan cap (there is nothing to buy and it does not
#: send anyone to `/precios`: the 429 carries no `upgradable`), and how many
#: seconds it is.
WEATHER_RATE_MESSAGE = (
    "Estás pidiendo previsiones muy deprisa. No es un fallo del servicio "
    "meteorológico ni un tope de tu plan: espera {seconds} s y vuelve a "
    "consultar."
)


async def _frenar_al_proveedor(session: AsyncSession, tenant_id: str) -> None:
    """Two windows, and the one-minute one is looked at first.

    **They are looked at in series on purpose**: if the burst has already been
    rejected, that call never existed for the provider and has no business
    spending the hour's allowance. That way the hourly counter keeps counting
    attempts that really would have gone out, which is what makes its number
    comparable with the rows of `usage_events`.
    """
    for limit in (WEATHER_PER_MINUTE, WEATHER_PER_HOUR):
        mark = await hit_limit(session, limit, tenant_id)
        if not mark.exceeded:
            continue
        note_excess(mark)
        raise RateExceeded(
            WEATHER_RATE_MESSAGE.format(seconds=mark.reset_seconds),
            retry_after=mark.reset_seconds,
            limit=limit.limit,
        )


class ProtectedAreaHit(BaseModel):
    source: str
    name: str
    designation: str | None
    designation_code: str | None
    authority: str | None
    region: str | None


class ProtectedAreaLookup(BaseModel):
    """`available=False` means the lookup could not be performed. It is NOT the
    same as an empty `areas`, and callers must not treat it as 'not protected'."""

    available: bool
    lat: float
    lon: float
    areas: list[ProtectedAreaHit]
    attribution: str = ATTRIBUTION
    dataset_vintage: str | None = None


class ForecastDay(BaseModel):
    date: str
    weather_code: int | None
    temp_min: float | None
    temp_max: float | None
    precipitation_mm: float | None
    precipitation_probability: int | None
    wind_max_ms: float | None
    wind_gusts_ms: float | None
    # Daylight bounds, so a planner can tell at a glance which hours turn the
    # flight into a night operation — the permit engine treats those differently.
    sunrise: str | None = None
    sunset: str | None = None


class ForecastHour(BaseModel):
    """One hour of the forecast, already judged.

    `worst` runs the SAME deterministic assessment the shoot window uses, on that
    single hour. Deriving it here rather than in the browser is what keeps the
    hourly grid and the shoot verdict from drifting into two different opinions
    about the same weather.
    """

    time: str  # ISO, local to the coordinate
    date: str
    hour: str  # HH:MM
    wind_ms: float | None = None
    gusts_ms: float | None = None
    precipitation_probability: int | None = None
    visibility_m: float | None = None
    temperature_c: float | None = None
    #: The wind at the published height that stands for the asked ceiling
    #: (`WeatherForecast.aloft`), and how much stronger it is than at 10 m
    #: (issue #287). `None` when no ceiling was asked for or the model did not
    #: publish that height for this hour.
    wind_aloft_ms: float | None = None
    shear_ms: float | None = None
    #: The density altitude of this hour, metres (`aloft.density_altitude_m`).
    #: INFORMATION: nothing is judged on it.
    density_altitude_m: float | None = None
    worst: str | None = None
    daylight: bool | None = None
    #: What the hourly timeline draws (#312): the sky (WMO 4677), where the wind
    #: blows FROM (degrees) and WHICH factors crossed a threshold this hour —
    #: the keys of `flight_conditions.Factor`, worst first. Drawn, never judged
    #: again: `worst` is still the only verdict.
    weather_code: int | None = None
    wind_direction_deg: float | None = None
    factors: list[str] = Field(default_factory=list)
    #: The subset of `factors` that reached the STOP threshold this hour.
    stop_factors: list[str] = Field(default_factory=list)


class Concern(BaseModel):
    """One reason these conditions are worth a second look.

    `message` is a SENTENCE and never a key: the engine answers with facts and a
    `ConcernNote`, and `flight_condition_notes.concern_note` composes the words in
    the language of whoever asked (#236). The wire did not move a byte when that
    happened — what changed is who writes the sentence and in what language.
    """

    factor: str
    severity: str
    message: str


class WindowAssessment(BaseModel):
    """Verdict for the shoot's OWN hours, not for "today". Empty concerns means
    nothing crossed a generic threshold — never that the flight is safe."""

    date: str
    start: str | None
    end: str | None
    worst: str | None
    concerns: list[Concern]
    sunrise: str | None = None
    sunset: str | None = None
    # True when the window runs past sunset: it turns the flight into a night
    # operation, which the permit engine treats differently.
    after_sunset: bool = False
    #: The worst of the window's hours at the shoot's height (issue #287): the
    #: strongest wind aloft, the largest shear and the highest density altitude.
    wind_aloft_max_ms: float | None = None
    shear_max_ms: float | None = None
    density_altitude_max_m: float | None = None
    #: `Factor` keys whose column the forecast did NOT carry for these hours, so
    #: the window was not judged on them (#287). An empty `concerns` with a
    #: non-empty `unjudged` is «not known», never «nothing crossed».
    unjudged: list[str] = []


class ForecastModelOut(BaseModel):
    """One model the weather page may ask for, as the catalogue measured it (#287).

    Served rather than copied into the page: a second list of models in
    TypeScript would drift from `forecast_models.MODELS` the first time a model is
    added, and the page would offer one the route refuses.
    """

    key: str
    name: str
    resolution_km: float | None
    horizon_days: int
    aloft_levels_m: list[int]
    unpublished: list[str]
    attribution: str


class AloftLevelOut(BaseModel):
    """Which published height stands for the asked ceiling (`aloft.level_for`)."""

    asked_m: float
    height_m: int
    #: The model publishes nothing as high as `asked_m`: the figure is from lower.
    below_ceiling: bool


class NowcastOut(BaseModel):
    """What the nearest AEMET station says NOW, beside the forecast's own hour (#287).

    `available=False` carries a `reason` KEY (`not_configured`, `key_expired`,
    `unavailable`, `rate_limited`, `no_station`, and `plan` since #306 — the
    station is part of the extended weather) that the page words; none of them
    is ever painted as calm. It DISPLAYS and never corrects: nothing here reaches
    a verdict.
    """

    available: bool
    reason: str | None = None
    station: str | None = None
    station_id: str | None = None
    distance_km: float | None = None
    station_altitude_m: float | None = None
    #: End of the observed hour, UTC, as AEMET stamps it.
    observed_at: datetime | None = None
    minutes_ago: int | None = None
    wind_ms: float | None = None
    gusts_ms: float | None = None
    temperature_c: float | None = None
    humidity_pct: float | None = None
    pressure_hpa: float | None = None
    visibility_km: float | None = None
    #: The forecast's figures for the hour that contains `observed_at`, so the two
    #: can be read side by side. `None` when the forecast has no such hour.
    forecast_wind_ms: float | None = None
    forecast_gusts_ms: float | None = None
    forecast_temperature_c: float | None = None
    attribution: str = aemet.ATTRIBUTION
    source_url: str = aemet.SOURCE_URL


MODEL_CATALOGUE = [
    ForecastModelOut(
        key=m.key,
        name=m.name,
        resolution_km=m.resolution_km,
        horizon_days=m.horizon_days,
        aloft_levels_m=list(m.aloft_levels_m),
        unpublished=list(m.unpublished),
        attribution=m.attribution,
    )
    for m in MODELS.values()
]

#: The `?model=` values the route accepts, as a type, so an unknown one is a 422
#: before any call leaves.
ModelKey = Literal["best_match", "ecmwf_ifs", "ecmwf_ifs025", "ecmwf_aifs025_single"]


class WeatherForecast(BaseModel):
    """`available=False` means the forecast could not be fetched. It must never be
    rendered as good weather — the operator has to know we do not know."""

    available: bool
    lat: float
    lon: float
    days: list[ForecastDay]
    # Hour-by-hour, for planning. Open-Meteo only serves hourly detail for the
    # first few days, so this is shorter than `days` and the caller must not
    # assume every day in `days` has hours.
    hours: list[ForecastHour] = []
    window: WindowAssessment | None = None
    attribution: str = WEATHER_ATTRIBUTION
    #: The exploration horizon this plan reaches, in days (issue #98). It always
    #: travels, trimming or not, because the screen prints it («hasta el …») and
    #: a figure that only shows up when something is missing reads as a complaint
    #: rather than as a datum.
    horizon_days: int = FORECAST_DAYS_EXTENDED
    #: `True` when the plan has trimmed SOMETHING out of this response. It does
    #: not say which plan widens it: `capacidades.ts` in the web answers that,
    #: which is where the ladder lives. Duplicating the «which plan opens it»
    #: here would be a second copy of the plan table, which is issue #65's bug.
    limited_by_plan: bool = False
    #: Geomagnetic activity, for the PLANET (issue #240). The one figure in this
    #: envelope that is NOT a function of `lat`/`lon`, which is why it travels as
    #: an object that says so rather than as a bare `kp` beside the wind. It
    #: carries its own `available`: a NOAA outage costs this field and nothing
    #: else, so the forecast around it is unaffected either way.
    #:
    #: **No verdict is derived from it and it is not an input of `assess()`.**
    #: The threshold at which Kp degrades consumer GNSS at these latitudes is not
    #: measured, and this product does not publish figures it cannot stand
    #: behind — the same rule `flightlog.py` applies to height above sea level.
    planetary_kp: PlanetaryKp = PlanetaryKp(available=False)
    #: The model this forecast was asked from (issue #287) and the catalogue the
    #: page offers. `attribution` above is the model's own credit line.
    model: str = DEFAULT_MODEL
    models: list[ForecastModelOut] = MODEL_CATALOGUE
    #: What the chosen model does not publish, measured (`forecast_models.py`).
    #: Said on screen so an empty column is never read as a calm one.
    unpublished: list[str] = []
    #: The ground elevation Open-Meteo used for the point, metres, so the density
    #: altitude can be read against where the point actually is.
    elevation_m: float | None = None
    #: The published height that stands for the asked ceiling, or `None` when no
    #: ceiling was asked for (`height_m`) or it does not rise above 10 m.
    aloft: AloftLevelOut | None = None
    #: The nearest AEMET station, now. Its own `available`, like the Kp.
    nowcast: NowcastOut = NowcastOut(available=False, reason="not_configured")
    #: `True` when this answer is the FREE weather and not the extended one of
    #: #287 (issue #306): the default model whatever `?model=` asked, and no air
    #: at height, shear, density altitude or station hour by hour. **The verdict
    #: is NOT part of what is withheld** — `window`, each hour's `worst` and the
    #: concerns are computed with the wind at the shoot's height on every plan.
    #: Always `False` while `PLAN_GATES_ENFORCED` is off (the closed beta). Like
    #: `limited_by_plan`, it does not say which plan widens it: `capacidades.ts`
    #: answers that.
    advanced_limited_by_plan: bool = False


async def _shoot_aircraft(session, tenant_id: str, shoot_id: uuid.UUID | None) -> Aircraft | None:
    """The limits of the aircraft flying this shoot, or None to stay generic.

    WHEN A SHOOT CARRIES SEVERAL AIRCRAFT THE STRICTEST WINS. The verdict has to
    hold for the whole operation, and taking the toughest airframe's figure would
    clear conditions that ground one of the others. Per field, so a drone that
    publishes wind and one that publishes temperature each contribute what they
    know.

    Tenant-scoped explicitly on top of RLS, as every read in this codebase is.
    """
    if shoot_id is None:
        return None
    rows = (
        (
            await session.execute(
                text(
                    """
                SELECT e.brand, e.model, e.max_wind_ms, e.temp_min_c, e.temp_max_c, e.ip_rating
                FROM shoot_equipment se
                JOIN equipment e ON e.id = se.equipment_id
                JOIN shoots s ON s.id = se.shoot_id
                WHERE se.shoot_id = :shoot AND s.tenant_id = :tenant
                  AND e.category IN ('DRONE_FPV', 'DRONE_STAB')
                """
                ),
                {"shoot": str(shoot_id), "tenant": tenant_id},
            )
        )
        .mappings()
        .all()
    )
    if not rows:
        return None

    def tightest(key: str, pick):
        vals = [r[key] for r in rows if r[key] is not None]
        return pick(vals) if vals else None

    wind = tightest("max_wind_ms", min)  # lowest resistance limits the flight
    return Aircraft(
        # Named only when one aircraft is assigned: "tu Mavic 3 Pro" is precise,
        # and with three drones it would be a lie about which limit is shown.
        name=(f"{rows[0]['brand'] or ''} {rows[0]['model']}".strip() if len(rows) == 1 else None),
        max_wind_ms=float(wind) if wind is not None else None,
        temp_min_c=tightest("temp_min_c", max),  # highest floor
        temp_max_c=tightest("temp_max_c", min),  # lowest ceiling
        ip_rating=next((r["ip_rating"] for r in rows if r["ip_rating"]), None),
    )


def _por_plan(
    day_rows: list[ForecastDay],
    hour_rows: list[ForecastHour],
    *,
    horizon_days: int,
    horizon_hours: int | None,
    date: str | None,
) -> tuple[list[ForecastDay], list[ForecastHour], bool]:
    """Trim the EXPLORATION down to the plan's horizon (issue #98).

    REMAINDER OF #222, with its reason: the NAME of this function does not move.
    It is cited by name in `CLAUDE.md`, `aerset_domain/entitlements.py` (twice),
    `aerset_api/tenancy.py`, three dossiers under `docs/` and the page
    `apps/backoffice-web/src/pages/docs/meteo-proveedor.astro`. It is «la regla
    entera» of the per-plan tiering, so its name is a public reference: moving it
    means moving prose from three trees this pass does not touch.

    The whole safety rule of that issue is in this function, and it can
    deliberately be read whole at a glance:

      - **The day being consulted is never trimmed**, neither it nor its hours.
        It is the shoot day somebody is looking at, i.e. the question «¿puedo
        volar ese día?», and that one is not charged for on any plan. A plan
        whose horizon falls before the shoot gets that day ANYWAY, with all its
        hours.
      - **No FIELD is touched.** The gusts, the visibility, the temperature and
        each hour's `worst` verdict travel complete on all four plans. Showing
        five figures with the one that grabs the drone missing is the only way a
        plan trim could induce somebody to fly, and that is why it is not done —
        see the header of `entitlements.py`, where what was discarded and why is
        written down.
      - **The window verdict (`window`) does not come through here.** It is
        computed earlier, over the complete series the provider returned.

    What IS trimmed is the days that can be BROWSED through and how far the
    hour-by-hour grid reaches. That is planning depth, which is studio work and
    not compliance.
    """
    dates = [d.date for d in day_rows]
    visible = set(dates[:horizon_days])
    with_hours = set(dates) if horizon_hours is None else set(dates[:horizon_hours])
    if date:
        visible.add(date)
        with_hours.add(date)

    days_out = [d for d in day_rows if d.date in visible]
    hours_out = [h for h in hour_rows if h.date in with_hours]
    return days_out, hours_out, len(days_out) < len(day_rows) or len(hours_out) < len(hour_rows)


@router.get("/weather", response_model=WeatherForecast)
async def weather(
    lat: float,
    lon: float,
    principal: CurrentPrincipal,
    session: DbSession,
    days: int = 16,
    date: str | None = None,
    start: str | None = None,
    end: str | None = None,
    shoot_id: uuid.UUID | None = None,
    model: ModelKey | None = None,
    height_m: float | None = None,
) -> WeatherForecast:
    """Daily forecast for a coordinate. A forecast this far out is indicative,
    not a decision: it is shown so a shoot can be planned, never as a go/no-go.

    **`days` ASKS, it does not decide (issue #98).** The horizon is set by the
    plan through `entitlements.forecast_horizon`, and this parameter can only
    fall short: a `?days=16` from a base plan still returns seven. A plan cap
    that is lifted by editing the URL is not a cap, so the trim is applied AFTER
    building the response and not by choosing what to ask the provider for —
    with `date` set, the whole window is asked for anyway, because that day's
    verdict does not depend on the plan and has to exist even if it falls beyond
    the horizon that will be browsed.

    **`model` chooses the numerical model and `height_m` the ceiling (#287).**
    The default model is the only one that publishes every column the verdict
    reads (`forecast_models.py` has the measurement), and the shoot's traffic
    light always uses it. `height_m` picks the published height that stands for
    the ceiling (`aloft.level_for`); with it the wind up there and the shear
    enter each hour's verdict, without it they are not asked for.

    **Since #306 choosing the model and reading the air hour by hour are
    Piloto's (`advanced_weather`, deferred until the beta ends)**, and the rule
    of #98 decides the shape: a plan without them is shown LESS, never something
    different. `?model=` falls back to the default — the same answer the traffic
    light gives — and `height_m` STILL enters the verdict; only the figures and
    the station are withheld, with `advanced_limited_by_plan` saying so.
    """
    _check_coordinates(lat, lon, locale=principal.locale)
    plan = await get_plan(session, principal.tenant_id)
    # **The extended weather of #287 is Piloto's from the end of the beta**
    # (issue #306), and what a plan without it gets is LESS, never something
    # different: the default model whatever was asked — the one the traffic
    # light uses — and the same verdict, computed below with the wind at the
    # shoot's height exactly as for everybody. What is withheld is reading the
    # air hour by hour and the station (`_withhold_advanced`). With
    # `PLAN_GATES_ENFORCED` off this is `True` on every plan and nothing moves.
    advanced = opens_now(plan, "advanced_weather")
    forecast_model = model_of(model if advanced else None)
    level = aloft.level_for(height_m, forecast_model.aloft_levels_m)

    # ONE call site, ABOVE everything (issue #240). Three deliberate consequences:
    #
    #  - It is not passed `lat`, `lon`, the plan or the tenant, because it does
    #    not depend on any of them. Kp is planetary and free, so there is no
    #    plan gate here and no `record_usage`: this is safety information, and
    #    the rung this product does sell is one of DEPTH — see the header — of
    #    which a single global number has none to give.
    #  - It sits before the per-tenant brake on Open-Meteo on purpose. A caller
    #    who is about to be rate-limited costs NOAA nothing, because what they
    #    are served comes out of a cache that is shared by the whole process.
    #  - Both exits below carry it, the fail-closed one included: a broken
    #    forecast is not a reason to withhold a reading we already hold.
    kp = await planetary_kp()

    horizon_days, horizon_hours = forecast_horizon(plan)
    aircraft = await _shoot_aircraft(session, principal.tenant_id, shoot_id)

    params: dict[str, object] = {
        "latitude": lat,
        "longitude": lon,
        "daily": ",".join(DAILY_VARIABLES),
        # The common columns plus ONLY the heights this model publishes: every
        # variable weighs a tenth of a call (`forecast_models.request_weight`).
        "hourly": ",".join(hourly_variables(forecast_model)),
        "wind_speed_unit": "ms",
        "timezone": "auto",
        # With a specific date the provider's whole window is asked for even
        # though the plan will not browse it: that is what guarantees THAT day's
        # verdict exists on all four plans. With no date, what can be shown is
        # enough.
        "forecast_days": (FORECAST_DAYS_EXTENDED if date else max(1, min(days, horizon_days, 16))),
    }
    # The default is asked for WITHOUT `models=`, which is what Open-Meteo calls
    # `best_match`: the URL of every forecast before #287 does not move a byte.
    if forecast_model.key != DEFAULT_MODEL:
        params["models"] = forecast_model.key
    try:
        async with httpx2.AsyncClient(timeout=10) as client:
            # A request to this route is ONE forecast call, and with `date` set
            # it is the whole 16-day window even though the plan only browses
            # seven: `_por_plan`'s trim is ours, the call has already been made.
            # That is why it is counted here and not upstream (issue #191).
            r = await _open_meteo(
                client,
                OPEN_METEO_URL,
                params,
                session=session,
                tenant_id=principal.tenant_id,
                kind=WEATHER_FORECAST,
            )
            r.raise_for_status()
            payload = r.json() or {}
        d = payload.get("daily") or {}
        hourly = payload.get("hourly") or {}
        dates = d.get("time") or []
        if not dates:
            raise ValueError("respuesta sin serie diaria")
    except RateExceeded:
        # **The fail-closed branch is wider than the failure it was written for,
        # and this is the line that corrects it** (issue #88). Without it the
        # rate limiter's 429 falls into the `except Exception` below and comes out
        # as a 200 with `available: false`, which on screen means «no lo sabemos,
        # consulta otra fuente»: somebody who only has to wait a few seconds is
        # sent to check the weather somewhere else, and on top of that the limit
        # becomes invisible. A cap communicated as an outage reads as a broken
        # product — fourth time in this repository. `test_rate_limit_api.py` pins
        # it.
        raise
    except Exception:
        # Fail closed: unknown, never an empty forecast that reads as "all clear".
        # The Kp still travels: it comes from another provider entirely and it
        # carries its own `available`, so hiding it here would report a NOAA
        # outage that has not happened.
        return WeatherForecast(
            available=False,
            lat=lat,
            lon=lon,
            days=[],
            planetary_kp=kp,
            model=forecast_model.key,
            unpublished=list(forecast_model.unpublished),
            attribution=forecast_model.attribution,
            # The station does not depend on the forecast: an outage of one is
            # no reason to withhold the other, the Kp's rule.
            nowcast=(
                await _nowcast(lat, lon, {}, 0, session=session, tenant_id=principal.tenant_id)
                if advanced
                else NOWCAST_NOT_IN_PLAN
            ),
            advanced_limited_by_plan=not advanced,
        )

    def col(name: str) -> list:
        return d.get(name) or [None] * len(dates)

    # The verdict is computed over the COMPLETE series and before trimming
    # anything: it does not depend on the plan and it cannot (issue #98).
    window = (
        _assess_window(
            d, hourly, dates, date, start, end, aircraft, level=level, locale=principal.locale
        )
        if date
        else None
    )
    sunrise_by_date = dict(zip(dates, col("sunrise"), strict=False))
    sunset_by_date = dict(zip(dates, col("sunset"), strict=False))

    day_rows, hour_rows, limited = _por_plan(
        [
            ForecastDay(
                date=dates[i],
                weather_code=col("weather_code")[i],
                temp_min=col("temperature_2m_min")[i],
                temp_max=col("temperature_2m_max")[i],
                precipitation_mm=col("precipitation_sum")[i],
                precipitation_probability=col("precipitation_probability_max")[i],
                wind_max_ms=col("wind_speed_10m_max")[i],
                wind_gusts_ms=col("wind_gusts_10m_max")[i],
                sunrise=_hhmm(col("sunrise")[i]),
                sunset=_hhmm(col("sunset")[i]),
            )
            for i in range(len(dates))
        ],
        _hours(hourly, sunrise_by_date, sunset_by_date, aircraft, level=level),
        horizon_days=horizon_days,
        horizon_hours=horizon_hours,
        date=date,
    )

    # And now the parameter, which can only ask for LESS. It does not move
    # `limited_by_plan`: there what trims is the caller's own request and not
    # their plan, and confusing the two would make the screen accuse a plan of a
    # trim the caller asked for itself.
    if 0 < days < len(day_rows):
        keep = {d.date for d in day_rows[:days]} | ({date} if date else set())
        day_rows = [d for d in day_rows if d.date in keep]

    if not advanced:
        hour_rows, window = _withhold_advanced(hour_rows, window)

    return WeatherForecast(
        window=window,
        available=True,
        lat=lat,
        lon=lon,
        days=day_rows,
        hours=hour_rows,
        horizon_days=horizon_days,
        limited_by_plan=limited,
        planetary_kp=kp,
        model=forecast_model.key,
        unpublished=list(forecast_model.unpublished),
        attribution=forecast_model.attribution,
        elevation_m=payload.get("elevation"),
        aloft=(
            AloftLevelOut(
                asked_m=float(height_m), height_m=level.height_m, below_ceiling=level.below_ceiling
            )
            if level is not None and height_m is not None
            else None
        ),
        # Not asked at all without the plan: an AEMET call nobody may read is a
        # call spent on nothing, and the station's cap is the platform's.
        nowcast=(
            await _nowcast(
                lat,
                lon,
                hourly,
                int(payload.get("utc_offset_seconds") or 0),
                session=session,
                tenant_id=principal.tenant_id,
            )
            if advanced
            else NOWCAST_NOT_IN_PLAN
        ),
        advanced_limited_by_plan=not advanced,
    )


#: What a plan without the extended weather gets instead of the station (#306).
NOWCAST_NOT_IN_PLAN = NowcastOut(available=False, reason="plan")


def _withhold_advanced(
    hours: list[ForecastHour], window: WindowAssessment | None
) -> tuple[list[ForecastHour], WindowAssessment | None]:
    """What the plan withholds of the air: the density altitude, and nothing else (#306).

    The wind aloft and the shear are NOT withheld, and that is the owner's rule
    from #98 applied, not a courtesy: showing the 10 m wind while hiding the wind
    at 120 m is the «6 m/s beside a hidden 18 m/s gust» cut that `entitlements.py`
    refuses for safety — a picture that invites a flight. The first version of
    #306 withheld them and the lead reverted it at merge (2026-09-23). The
    density altitude is information that judges nothing, so it is depth; the
    model choice and the AEMET station are withheld where they are asked.
    """
    kept = [hour.model_copy(update={"density_altitude_m": None}) for hour in hours]
    if window is None:
        return kept, None
    return kept, window.model_copy(update={"density_altitude_max_m": None})


async def _nowcast(
    lat: float,
    lon: float,
    hourly: dict,
    utc_offset_seconds: int,
    *,
    session: AsyncSession,
    tenant_id: str,
) -> NowcastOut:
    """The nearest AEMET station now, beside the forecast's hour that contains it.

    Never raises: `aemet.latest_near` answers every failure with a reason, and a
    failure here must not cost the forecast around it.
    """
    try:
        reading = await aemet.latest_near(lat, lon, session=session, tenant_id=tenant_id)
    except Exception:  # a bug in the side block must not take the forecast down
        log.exception("aemet_nowcast_failed")
        return NowcastOut(available=False, reason="unavailable")
    if not reading.available or reading.observation is None:
        return NowcastOut(available=False, reason=reading.reason)
    obs = reading.observation
    now = datetime.now(UTC)
    # The forecast's clock is the point's local time (`timezone=auto`); the
    # station's is UTC. The observed hour ENDS at `observed_at`, so the forecast
    # row that describes it is the one stamped an hour earlier, local.
    local_start = (obs.observed_at - timedelta(hours=1)) + timedelta(seconds=utc_offset_seconds)
    stamp = local_start.strftime("%Y-%m-%dT%H:00")
    times = hourly.get("time") or []
    at = times.index(stamp) if stamp in times else None

    def forecast(name: str) -> float | None:
        if at is None:
            return None
        column = hourly.get(name) or []
        return column[at] if at < len(column) else None

    return NowcastOut(
        available=True,
        station=obs.name,
        station_id=obs.station_id,
        distance_km=reading.distance_km,
        station_altitude_m=obs.altitude_m,
        observed_at=obs.observed_at,
        minutes_ago=max(0, int((now - obs.observed_at).total_seconds() // 60)),
        wind_ms=obs.wind_ms,
        gusts_ms=obs.gusts_ms,
        temperature_c=obs.temperature_c,
        humidity_pct=obs.humidity_pct,
        pressure_hpa=obs.pressure_hpa,
        visibility_km=obs.visibility_km,
        forecast_wind_ms=forecast("wind_speed_10m"),
        forecast_gusts_ms=forecast("wind_gusts_10m"),
        forecast_temperature_c=forecast("temperature_2m"),
    )


#: Aeronautical VHF voice band, MHz. Reserved internationally for air-ground
#: communication, so a value inside it cannot be anything else.
VHF_MIN_MHZ, VHF_MAX_MHZ = 118.0, 137.0

#: Last two decimals of an 8.33 kHz CHANNEL designator. The scheme skips
#: .x20/.x45/.x70/.x95 entirely, which is what makes the two notations tellable
#: apart at a glance.
_CHANNEL_833_TAILS = frozenset(
    {"05", "10", "15", "30", "35", "40", "55", "60", "65", "80", "85", "90"}
)


def _frequency_notation(raw_value: str, declared: str | None) -> str | None:
    """`"MHZ"`, `"CHANNEL"`, or None when it cannot be stated.

    **`FREQ_UOM = "C"` means CHANNEL, not a broken unit field.** Since 8.33 kHz
    spacing, what the AIP prints is a channel DESIGNATOR, and the designator is
    not the carrier: channel 118.105 transmits on 118.100 MHz. Verified against
    all 20 CTRs that publish a frequency — the 9 marked `C` end in 8.33
    designator decimals (.105 .205 .405 .505 .555 .33 .88) and the 11 marked
    `MHz` are all multiples of 25 kHz. The field is right and the distinction is
    real.

    It also matters on the ground: someone reading "118.105 MHz" on a 25 kHz
    radio finds no such frequency, and someone reading "118.1" into an 8.33 radio
    is on the wrong channel. So the declared notation is honoured, and when it is
    missing the decimals decide. When neither settles it, nothing is printed —
    a wrong label on a frequency is worse than a bare number.
    """
    declared = (declared or "").strip().lower()
    if declared == "mhz":
        return "MHZ"
    if declared in {"c", "channel", "canal"}:
        return "CHANNEL"
    try:
        value = float(raw_value)
    except TypeError, ValueError:
        return None
    if not (VHF_MIN_MHZ <= value <= VHF_MAX_MHZ):
        return None
    decimals = raw_value.strip().partition(".")[2]
    if len(decimals) >= 2:
        tail = decimals[1:3].ljust(2, "0")
        if tail in _CHANNEL_833_TAILS:
            return "CHANNEL"
    return "MHZ"


def _multi(raw: str | None) -> list[str]:
    """ENAIRE packs several values into one field with `;` — LEXJ publishes
    `+34-942 202 111;+34-942 202 113`. Split, trim, drop the empties."""
    if not raw:
        return []
    return [part.strip() for part in str(raw).split(";") if part.strip()]


async def _frequencies(client: httpx2.AsyncClient, lon: float, lat: float) -> list[RadioFrequency]:
    """ATS contact frequencies for the airspaces over the point. `[]` on any
    failure, and that is the whole design of this function.

    The zones and NOTAM come from `SRV_UAS_ZG_data_V2`, which ENAIRE documents
    (servAIS APIDOC v2.2) and versions with a 28-day AIRAC migration window.
    VIGOR is NOT in that document — it is the viewer's own backend, and layer
    numbering is exactly the kind of thing that moves without notice. So it is
    queried separately and its failure is swallowed: an undocumented source must
    never be able to take down the documented one, and a frequency is a
    convenience while a UAS zone is the reason this endpoint exists.

    Empty is also the normal answer. Only 20 of the 48 published CTRs carry a
    frequency at all, so "no frequency" and "VIGOR is down" look identical here
    on purpose — neither is something the operator can act on differently.
    """
    try:
        ctr, atz = await asyncio.gather(
            client.get(ENAIRE_CTR_URL, params=_point_query(lon, lat)),
            client.get(ENAIRE_ATZ_URL, params=_point_query(lon, lat)),
        )
        cj, aj = ctr.json() or {}, atz.json() or {}
        if "error" in cj or "error" in aj:
            return []
        return _frequencies_from(cj.get("features", []), "CTR") + _frequencies_from(
            aj.get("features", []), "ATZ"
        )
    except Exception:
        return []


def _frequencies_from(features: list[dict], airspace: str) -> list[RadioFrequency]:
    out: list[RadioFrequency] = []
    for f in features:
        a = f.get("attributes") or {}
        value = (a.get("FREQTRANS_VAL") or "").strip() if a.get("FREQTRANS_VAL") else ""
        if not value:
            continue  # the airspace exists, it just publishes no frequency
        out.append(
            RadioFrequency(
                ident=(a.get("IDENT_TXT") or "").strip() or None,
                name=(a.get("NAME_TXT") or "").strip() or None,
                service=(a.get("TYPE_CODE_SERVICE") or "").strip() or None,
                value=value,
                notation=_frequency_notation(value, a.get("FREQ_UOM")),
                airspace=airspace,
            )
        )
    return out


class RadioFrequency(BaseModel):
    """A published contact frequency for an airspace over the point.

    ONE frequency per airspace — the "call this to enter" number, not the full
    AD 2.18 tune-in table. LEMD alone publishes APP, TWR, ATIS, GMC and more;
    those live only in the AIP text pages. What is here is what the machine
    interface publishes, and the UI links out for the rest.
    """

    #: ICAO of the airspace/aerodrome, e.g. LEXJ.
    ident: str | None
    name: str | None
    #: TWR · APP · AFIS · TACC — who answers on it.
    service: str | None
    value: str
    #: "MHZ" | "CHANNEL" | None. A CHANNEL is an 8.33 kHz designator, which is
    #: NOT the carrier — channel 118.105 transmits on 118.100 MHz. The UI must
    #: say which one it is showing. See `_frequency_notation`.
    notation: str | None
    #: CTR | ATZ/FIZ — which airspace publishes it.
    airspace: str


class ZoneContact(BaseModel):
    """Who to coordinate with for ONE zone, as that zone publishes it.

    This is the answer to the question an operator actually has, and it is not
    "the airport switchboard": it is the authority for the zone the flight falls
    in, which for an aerodrome environment is the one that can clear a flight
    above the 45 m floor. ED-318 calls it `Authority`, and servAIS carries it on
    the zone itself — `service`, `contactName`, `phone`, `email`, `siteURL`,
    `name_authority` — so this costs no extra request. It was being fetched and
    thrown away: the handler kept `email` and dropped the rest.

    Coverage, measured on the 1679 published aeronautical zones: phone on 488,
    email on 564, siteURL on 154. **Most zones publish nothing**, so absence is
    the normal case and the UI has to treat it as such.
    """

    authority: str | None = None
    #: Which service answers — ED-318 `Authority.service`.
    service: str | None = None
    #: Several values arrive in one field, `;`-separated. Split, never shown raw.
    phones: list[str] = []
    emails: list[str] = []
    url: str | None = None

    def known(self) -> bool:
        return bool(self.phones or self.emails or self.url)


class AerodromeFrequency(BaseModel):
    """One row of an airfield's communications table.

    Deliberately NOT the same type as `RadioFrequency`: that one is ENAIRE's
    live contact frequency for an airspace, this one is a stored row from a
    public-domain dataset. Same subject, different provenance and different
    freshness, and collapsing them into one shape would hide which is which
    exactly where an operator needs to know.
    """

    #: TWR · APP · GND · ATIS · AFIS · CTAF · RADIO — ICAO's vocabulary.
    kind: str
    #: The call sign where it differs from `kind` ("Santander Information").
    description: str | None
    value: str
    #: MHZ | CHANNEL. See `_frequency_notation` for why the two are not the same.
    notation: str | None


class Aerodrome(BaseModel):
    icao: str | None
    iata: str | None
    name: str
    #: AD (aerodrome/airport) · HP (heliport) · LS · ABANDONED
    kind: str
    city: str | None
    lat: float
    lon: float
    elevation_m: float | None
    distance_km: float
    #: Everything published for this airfield, approach services first. Empty on
    #: most of them — 96 of 582 carry any frequency at all — and an empty list is
    #: "not published in our source", never "this airfield has no radio".
    frequencies: list[AerodromeFrequency] = []


class AerodromeLookup(BaseModel):
    """Airfields near a point.

    An EMPTY list means none within the radius — a real answer, unlike the
    protected-area lookup where an empty result had to be distinguished from a
    failed query. This one reads local reference data, so it either works or the
    request fails outright.
    """

    lat: float
    lon: float
    radius_km: float
    aerodromes: list[Aerodrome]
    attribution: str
    dataset_vintage: str | None = None


@router.get("/aerodromes", response_model=AerodromeLookup)
async def aerodromes(
    lat: float,
    lon: float,
    principal: CurrentPrincipal,
    session: DbSession,
    radius_km: float = 30,
    limit: int = 6,
) -> AerodromeLookup:
    """What airfields sit near this point, nearest first.

    Reference data, so no tenant filter: the location of an airport is the same
    for everyone. Closed facilities are excluded — showing an operator a
    disused airstrip as if it were live would be worse than showing nothing.

    Distance is great-circle over the stored lat/lon rather than PostGIS: these
    are points, the radius is tens of kilometres, and the index on (lat, lon)
    plus a bounding box does the filtering before the trigonometry runs.
    """
    _check_coordinates(lat, lon, locale=principal.locale)
    radius_km = max(1.0, min(radius_km, 200.0))
    near = await _nearby_aerodromes(session, lat, lon, radius_km=radius_km, limit=limit)
    return AerodromeLookup(
        lat=lat,
        lon=lon,
        radius_km=radius_km,
        aerodromes=[
            Aerodrome(
                **{
                    k: v
                    for k, v in r.items()
                    if k not in ("source", "dataset_vintage", "frequency_imported_at")
                }
            )
            for r in near
        ],
        # Naming the source is not a licence obligation here — the data is public
        # domain — but it is how an operator judges whether to trust a row.
        attribution="Aeródromos: OurAirports · dominio público",
        dataset_vintage=(near[0]["dataset_vintage"] if near else None),
    )


async def _nearby_aerodromes(
    session: AsyncSession,
    lat: float,
    lon: float,
    *,
    radius_km: float,
    limit: int,
    only_with_frequencies: bool = False,
) -> list[dict]:
    """The airfields within `radius_km`, nearest first, each with its frequencies.

    ONE reading shared by `/aerodromes` and `/frequencies` (#341): the same box, the
    same haversine and the same service order, so the two screens cannot disagree
    about which airfield is nearest. `only_with_frequencies` is the only
    difference — the frequency list asks «what can I tune», and an airfield that
    publishes nothing in our source would crowd out one that does.

    Distance is great-circle over the stored lat/lon rather than PostGIS: these
    are points, the radius is tens of kilometres, and the index on (lat, lon)
    plus a bounding box does the filtering before the trigonometry runs.
    """
    # ~111 km per degree of latitude; longitude shrinks with the cosine. The box
    # is a cheap prefilter, and the haversine below is what actually decides.
    deg_lat = radius_km / 111.0
    deg_lon = radius_km / (111.0 * max(0.1, cos(radians(lat))))

    rows = (
        (
            await session.execute(
                text(
                    """
                SELECT id, icao, iata, name, kind, city, lat, lon, elevation_m,
                       6371 * acos(least(1, greatest(-1,
                           cos(radians(:lat)) * cos(radians(lat))
                           * cos(radians(lon) - radians(:lon))
                           + sin(radians(:lat)) * sin(radians(lat))
                       ))) AS distance_km,
                       source, dataset_vintage
                FROM aerodromes a
                WHERE kind <> 'ABANDONED'
                  AND lat BETWEEN :lat_min AND :lat_max
                  AND lon BETWEEN :lon_min AND :lon_max
                  AND (NOT :only_with OR EXISTS (
                      SELECT 1 FROM aerodrome_frequencies f WHERE f.aerodrome_id = a.id
                  ))
                ORDER BY distance_km
                LIMIT :limit
                """
                ),
                {
                    "lat": lat,
                    "lon": lon,
                    "lat_min": lat - deg_lat,
                    "lat_max": lat + deg_lat,
                    "lon_min": lon - deg_lon,
                    "lon_max": lon + deg_lon,
                    "limit": limit,
                    "only_with": only_with_frequencies,
                },
            )
        )
        .mappings()
        .all()
    )

    near = [dict(r) for r in rows if r["distance_km"] <= radius_km]

    # One query for every airfield in the answer rather than one per airfield.
    # APP first, then TWR, then the rest: approach is where the traffic talk is,
    # and it is the frequency an operator monitors most — ENAIRE's own viewer
    # publishes only one per CTR and it is often not this one, which is the
    # whole reason this table exists.
    if near:
        freq_rows = (
            (
                await session.execute(
                    text(
                        """
                    SELECT aerodrome_id, kind, description, frequency, notation,
                           dataset_vintage, imported_at
                    FROM aerodrome_frequencies
                    WHERE aerodrome_id = ANY(:ids)
                    ORDER BY CASE kind
                                 WHEN 'APP' THEN 0 WHEN 'TWR' THEN 1
                                 WHEN 'AFIS' THEN 2 WHEN 'ATIS' THEN 3
                                 ELSE 4
                             END,
                             kind, frequency
                    """
                    ),
                    {"ids": [r["id"] for r in near]},
                )
            )
            .mappings()
            .all()
        )
        by_aerodrome: dict[uuid.UUID, list[AerodromeFrequency]] = {}
        vintages: dict[uuid.UUID, tuple[str | None, datetime | None]] = {}
        for row in freq_rows:
            by_aerodrome.setdefault(row["aerodrome_id"], []).append(
                AerodromeFrequency(
                    kind=row["kind"],
                    description=row["description"],
                    value=row["frequency"],
                    notation=row["notation"],
                )
            )
            vintages.setdefault(row["aerodrome_id"], (row["dataset_vintage"], row["imported_at"]))
        for row in near:
            row["frequencies"] = by_aerodrome.get(row["id"], [])
            row["frequency_vintage"], row["frequency_imported_at"] = vintages.get(
                row["id"], (None, None)
            )
    return near


class VolmetStationOut(BaseModel):
    """One VOLMET station of the AIP, with how far the point is from it.

    A THIRD provenance, and the type is separate for the same reason
    `AerodromeFrequency` and `RadioFrequency` are separate from each other: this
    is a national EN-ROUTE broadcast transcribed by hand from the AIP, not an
    airfield's stored table and not ENAIRE's live contact frequency for an
    airspace. Three sources, three shapes, and the screen keeps them apart.

    Nobody answers on this one. It is a continuous broadcast of aeronautical
    weather — the METAR of the main airports, plus QNH and TREND — so it is
    served as INFORMATION and never as a contact.
    """

    #: The station's name as the AIP prints it, in capitals.
    name: str
    #: The call sign of the broadcast, e.g. «Madrid VOLMET A3E».
    call_sign: str
    value: str
    #: MHZ | CHANNEL. Derived from the AIP's own marking column by the same rule
    #: as `_frequency_notation` — see `aerset_domain.volmet.notation_of`, and
    #: `test_volmet.py`, which crosses the two over these six figures.
    notation: str
    #: Hours of service and broadcast period, as printed. All six are H24/CNS.
    schedule: str
    broadcast: str
    #: What goes out on it, as printed: «Informe MET, QNH y TREND».
    content: str
    #: The aerodromes whose report it carries, WITH THE AIP'S OWN SPELLING —
    #: names, never location indicators.
    aerodromes_broadcast: list[str]
    #: DERIVED BY US: the indicator of the aerodrome the station is named after,
    #: which is what «nearest» is measured against. The AIP publishes no
    #: indicator anywhere in this table. See the module header of
    #: `aerset_domain.volmet`.
    icao: str
    #: Great circle from the flight's point to THAT AERODROME. It is not a
    #: coverage radius: see `coverage_caveat` on the lookup.
    distance_km: float


class VolmetLookup(BaseModel):
    """The nearest VOLMET station to a point, and the other five.

    All six travel, and that is the design rather than generosity. The distance
    is measured to the aerodrome the station is NAMED AFTER, and VHF coverage is
    line of sight from a transmitter whose position the AIP does not publish — so
    a station that is not the nearest is not a wrong answer, and hiding the other
    five would present a distance as if it were reception.

    Its provenance rides with it (`source_url`, `vintage`, `reviewed_at`), the way
    `permit_rules` carries its own: these are hand-transcribed figures and a
    frequency nobody verified is exactly what migration 0064 exists to prevent.
    """

    lat: float
    lon: float
    nearest: VolmetStationOut
    #: The other five, next-nearest first.
    others: list[VolmetStationOut]
    #: The document, the AIRAC amendment and the day the six rows were contrasted
    #: against it. Printed on screen, not kept for us.
    source_url: str
    vintage: str
    reviewed_at: date
    #: Where the coordinates «nearest» is measured against come from. A different
    #: source from the frequencies, so it is named separately instead of being
    #: folded into one attribution that would cover neither honestly.
    aerodrome_attribution: str
    aerodrome_vintage: str


def _volmet_out(measured: volmet_catalogue.StationDistance) -> VolmetStationOut:
    s = measured.station
    return VolmetStationOut(
        name=s.name,
        call_sign=s.call_sign,
        value=s.frequency,
        notation=volmet_catalogue.notation_of(s.aip_marking),
        schedule=s.schedule,
        broadcast=s.broadcast,
        content=volmet_catalogue.CONTENT,
        aerodromes_broadcast=list(s.aerodromes_broadcast),
        icao=s.icao,
        distance_km=measured.km,
    )


@router.get("/volmet", response_model=VolmetLookup)
async def volmet(lat: float, lon: float, principal: CurrentPrincipal) -> VolmetLookup:
    """Where the aeronautical weather bulletin is on the air, nearest first.

    Reference data curated in code, so there is no tenant filter and no database
    read: a broadcast frequency is the same for everyone. It cannot fail the way
    the ENAIRE lookups can — an empty answer is not reachable, because the table
    is a constant of six rows.

    It carries a principal like every other route of this router, which is what
    puts the request under the ordinary rate limit and the RLS context even
    though it reads nothing (see `test_gates_by_role.py`: a route with no
    principal skips that context, and that is the failure that returns zero rows
    in silence elsewhere).
    """
    _check_coordinates(lat, lon, locale=principal.locale)

    ordered = volmet_catalogue.stations_by_distance(lat, lon)
    return VolmetLookup(
        lat=lat,
        lon=lon,
        nearest=_volmet_out(ordered[0]),
        others=[_volmet_out(m) for m in ordered[1:]],
        source_url=volmet_catalogue.SOURCE_URL,
        vintage=volmet_catalogue.VINTAGE,
        reviewed_at=volmet_catalogue.REVIEWED_AT,
        aerodrome_attribution=volmet_catalogue.AERODROME_SOURCE,
        aerodrome_vintage=volmet_catalogue.AERODROME_VINTAGE,
    )


class ServiceFrequencyOut(BaseModel):
    """One frequency of an airfield, with the service it names (#341).

    `kind` is the source's own label, verbatim (`TWR`, `LEZG_APP`, `Info`…); `service`
    is that label folded CONSERVATIVELY onto the six services a pilot looks for, or
    `OTHER` — see `aerset_domain.aerodrome_frequencies.service_of` for why a guess
    is never made.
    """

    service: str
    kind: str
    description: str | None
    value: str
    #: MHZ | CHANNEL. OurAirports publishes 25 kHz notation throughout: 118.1 where
    #: the AIP prints channel 118.105 (migration 0019).
    notation: str | None


class AerodromeFrequenciesOut(BaseModel):
    icao: str | None
    name: str
    #: AD · HP · LS (a closed airfield is never listed).
    kind: str
    city: str | None
    lat: float
    lon: float
    distance_km: float
    #: The six services first, in `aerodrome_frequencies.SERVICES` order.
    frequencies: list[ServiceFrequencyOut]


class FrequenciesOut(BaseModel):
    """The radio near a point: the airfields' tables, and the VOLMET (#341).

    **Not the AIP, and it says so in every answer** (`verify_note`, in the reader's
    language, with `aip_url`). Two provenances travel side by side and are never
    merged: the airfields' frequencies from OurAirports (public domain, refreshed
    daily by the worker, `dataset_vintage` = the source's own date and
    `imported_at` = when we fetched it) and the VOLMET transcribed from AIP GEN 3.5
    with its own vintage (`volmet`). An empty `aerodromes` is «none within the
    radius publishes a frequency IN OUR SOURCE», never «no radio here».
    """

    lat: float
    lon: float
    radius_km: float
    aerodromes: list[AerodromeFrequenciesOut]
    source: str = "OurAirports"
    attribution: str = aerodrome_frequency_catalogue.ATTRIBUTION
    licence: str = aerodrome_frequency_catalogue.LICENCE
    source_url: str = aerodrome_frequency_catalogue.SOURCE_URL
    data_page_url: str = aerodrome_frequency_catalogue.DATA_PAGE_URL
    dataset_vintage: str | None = None
    imported_at: datetime | None = None
    verify_note: str
    aip_url: str = aerodrome_frequency_catalogue.AIP_URL
    volmet: VolmetLookup


def _service_frequency(f: AerodromeFrequency) -> ServiceFrequencyOut:
    return ServiceFrequencyOut(
        service=aerodrome_frequency_catalogue.service_of(f.kind),
        kind=f.kind,
        description=f.description,
        value=f.value,
        notation=f.notation,
    )


async def nearby_frequencies(
    session: AsyncSession, principal, lat: float, lon: float, *, radius_km: float, limit: int
) -> FrequenciesOut:
    """The body of `/frequencies`, callable from the live view without a second copy."""
    _check_coordinates(lat, lon, locale=principal.locale)
    radius_km = max(1.0, min(radius_km, 200.0))
    limit = max(1, min(limit, 10))
    near = await _nearby_aerodromes(
        session, lat, lon, radius_km=radius_km, limit=limit, only_with_frequencies=True
    )
    aerodromes = [
        AerodromeFrequenciesOut(
            icao=r["icao"],
            name=r["name"],
            kind=r["kind"],
            city=r["city"],
            lat=r["lat"],
            lon=r["lon"],
            distance_km=round(float(r["distance_km"]), 1),
            frequencies=[
                _service_frequency(f)
                for f in sorted(
                    r["frequencies"],
                    key=lambda f: aerodrome_frequency_catalogue.service_rank(f.kind),
                )
            ],
        )
        for r in near
    ]
    imported = [r["frequency_imported_at"] for r in near if r.get("frequency_imported_at")]
    vintages = [r["frequency_vintage"] for r in near if r.get("frequency_vintage")]
    return FrequenciesOut(
        lat=lat,
        lon=lon,
        radius_km=radius_km,
        aerodromes=aerodromes,
        # The OLDEST of what is shown: a list is as current as its least current row.
        dataset_vintage=min(vintages) if vintages else None,
        imported_at=min(imported) if imported else None,
        verify_note=live_messages(principal.locale).frequencies_verify,
        volmet=await volmet(lat=lat, lon=lon, principal=principal),
    )


@router.get("/frequencies", response_model=FrequenciesOut)
async def frequencies(
    lat: float,
    lon: float,
    principal: CurrentPrincipal,
    session: DbSession,
    radius_km: float = 50,
    limit: int = 5,
) -> FrequenciesOut:
    """The airfields near a point with their TWR/APP/AFIS/ATIS/GND/CTAF, and the VOLMET.

    Reference data read from our own tables (`aerodrome_frequencies`, refreshed daily
    by the worker from OurAirports), so no tenant filter and no third-party call: the
    frequency of an airfield is the same for everyone. It carries a principal like
    the rest of this router, which is what puts it under the ordinary rate limit.
    """
    return await nearby_frequencies(session, principal, lat, lon, radius_km=radius_km, limit=limit)


class SunSampleOut(BaseModel):
    """The sun at one local instant of the day (issue #279).

    `elevation_deg` is the APPARENT elevation (refraction-corrected), which is
    where a camera sees the sun. `shadow_ratio` is shadow length over object
    height and `shadow_azimuth_deg` the way it points; both are `null` with the
    sun at or below the horizon, where there is no shadow to measure.
    """

    #: HH:MM in the civil time of the point (`DayLightOut.timezone`).
    time: str
    elevation_deg: float
    #: Degrees clockwise from TRUE north.
    azimuth_deg: float
    shadow_ratio: float | None
    shadow_azimuth_deg: float | None


class LightIntervalOut(BaseModel):
    """A stretch of the day, local HH:MM at both ends."""

    start: str
    end: str
    #: Which half of the day: an interval with a missing end is omitted, so the
    #: position in the list does not say it.
    part: Literal["morning", "evening"]


class ShootLightWindowOut(BaseModel):
    """The light inside the shoot's own slot. It INFORMS and decides nothing:
    whether the operation is a night one is `shoots.is_night`, set by a person,
    and the permit engine reads that and nothing from here."""

    start: str
    end: str
    samples: list[SunSampleOut]
    starts_before_sunrise: bool
    ends_after_sunset: bool
    starts_before_civil_dawn: bool
    ends_after_civil_dusk: bool
    golden_overlap: bool
    blue_overlap: bool


class DayLightOut(BaseModel):
    """What the light does on one day at one point: arithmetic, not a provider.

    `available=False` means we could not place the point in a civil time — the
    product knows Spain's two zones and guesses no other — so no hour is given.
    It is never «no light»: it is «we cannot say at what time».

    Sunrise and sunset HERE are the astronomical calculation (NOAA's method, the
    upper limb on a sea-level horizon); the weather panel's come from Open-Meteo.
    They agree to the minute (`test_solar.py` crosses them) and the screen names
    which one it is printing.
    """

    available: bool
    lat: float
    lon: float
    date: str
    timezone: str | None = None
    sunrise: str | None = None
    sunset: str | None = None
    solar_noon: str | None = None
    noon_elevation_deg: float | None = None
    civil_dawn: str | None = None
    civil_dusk: str | None = None
    #: Morning first, evening second; an interval with a missing end is omitted.
    golden_hours: list[LightIntervalOut] = []
    blue_hours: list[LightIntervalOut] = []
    #: The whole local day every `solar.SAMPLE_STEP_MINUTES` minutes.
    samples: list[SunSampleOut] = []
    window: ShootLightWindowOut | None = None
    #: The conventions, served so the screen never writes a copy of them.
    golden_low_deg: float = solar.GOLDEN_LOW_DEG
    golden_high_deg: float = solar.GOLDEN_HIGH_DEG
    blue_low_deg: float = solar.BLUE_LOW_DEG
    source: str = solar.SOURCE
    source_url: str = solar.SOURCE_URL


def _clock(moment: datetime | None) -> str | None:
    """Local HH:MM, rounded to the NEAREST minute as an almanac prints it."""
    if moment is None:
        return None
    return (moment + timedelta(seconds=30)).strftime("%H:%M")


def _sample_out(sample: solar.LightSample) -> SunSampleOut:
    return SunSampleOut(
        time=sample.at.strftime("%H:%M"),
        elevation_deg=round(sample.elevation_deg, 1),
        azimuth_deg=round(sample.azimuth_deg, 1),
        shadow_ratio=None if sample.shadow_ratio is None else round(sample.shadow_ratio, 2),
        shadow_azimuth_deg=(
            None if sample.shadow_azimuth_deg is None else round(sample.shadow_azimuth_deg, 1)
        ),
    )


def _intervals_out(intervals: tuple[solar.Interval, ...]) -> list[LightIntervalOut]:
    return [
        LightIntervalOut(
            start=_clock(i.start) or "",
            end=_clock(i.end) or "",
            part="morning" if i.part == "morning" else "evening",
        )
        for i in intervals
    ]


def _hhmm_or_none(value: str | None) -> time | None:
    """A shoot's `HH:MM[:SS]`, or `None` when absent or unreadable — an
    unreadable slot leaves the day whole rather than inventing one."""
    if not value:
        return None
    try:
        return time.fromisoformat(value[:5])
    except ValueError:
        return None


@router.get("/light", response_model=DayLightOut)
async def light(
    lat: float,
    lon: float,
    principal: CurrentPrincipal,
    date: date,
    start: str | None = None,
    end: str | None = None,
) -> DayLightOut:
    """The light of a day at a point: golden and blue hours, the sun's arc, the
    shadows — and, with `start`/`end`, the same narrowed to the shoot's slot.

    Issue #279. Pure computation (`aerset_domain.solar`): no provider, no
    database, no cost, so no quota and no per-tenant brake beyond the ordinary
    one. It carries a principal for the same reason `/volmet` does — that is what
    puts the request under the rate limit and the RLS context (see
    `test_gates_by_role.py`). Any date, any distance ahead: unlike the forecast,
    astronomy has no horizon.
    """
    _check_coordinates(lat, lon, locale=principal.locale)
    zone = solar.spain_zone_of(lat, lon)
    if zone is None:
        return DayLightOut(available=False, lat=lat, lon=lon, date=date.isoformat())

    day = solar.day_light(date, lat, lon, zone)
    window = None
    begin, finish = _hhmm_or_none(start), _hhmm_or_none(end)
    if begin is not None and finish is not None:
        narrowed = solar.window_light(day, begin, finish)
        window = ShootLightWindowOut(
            start=begin.strftime("%H:%M"),
            end=finish.strftime("%H:%M"),
            samples=[_sample_out(s) for s in narrowed.samples],
            starts_before_sunrise=narrowed.starts_before_sunrise,
            ends_after_sunset=narrowed.ends_after_sunset,
            starts_before_civil_dawn=narrowed.starts_before_civil_dawn,
            ends_after_civil_dusk=narrowed.ends_after_civil_dusk,
            golden_overlap=narrowed.golden_overlap,
            blue_overlap=narrowed.blue_overlap,
        )
    return DayLightOut(
        available=True,
        lat=lat,
        lon=lon,
        date=date.isoformat(),
        timezone=zone,
        sunrise=_clock(day.sunrise),
        sunset=_clock(day.sunset),
        solar_noon=_clock(day.solar_noon),
        noon_elevation_deg=round(day.noon_elevation_deg, 1),
        civil_dawn=_clock(day.civil_dawn),
        civil_dusk=_clock(day.civil_dusk),
        golden_hours=_intervals_out(day.golden_hours),
        blue_hours=_intervals_out(day.blue_hours),
        samples=[_sample_out(s) for s in day.samples],
        window=window,
    )


# --- GNSS: satellites in view and DOP, hour by hour (issue #288) -------------


class GnssHourOut(BaseModel):
    """The sky at one local instant: how many satellites per constellation, and DOP.

    `counts` is keyed by constellation (`GPS`, `GALILEO`, `GLONASS`, `BEIDOU`) and
    counts only what is above the mask AND not hidden by the terrain. The DOPs are
    `null` when there is no fix — fewer than four satellites or a degenerate
    geometry — never an infinity printed as a number.
    """

    #: HH:MM in the civil time of the point.
    time: str
    counts: dict[str, int]
    total: int
    #: Above the elevation mask but behind the terrain.
    hidden_by_terrain: int
    pdop: float | None = None
    hdop: float | None = None
    vdop: float | None = None


class GnssSatelliteOut(BaseModel):
    constellation: str
    norad_id: int
    #: As CelesTrak publishes it (`GPS BIIRM-6 (PRN 07)`): data, never translated.
    name: str
    #: Degrees clockwise from TRUE north.
    azimuth_deg: float
    elevation_deg: float
    hidden_by_terrain: bool


class GnssSkyPlotOut(BaseModel):
    """Every satellite above the mask at ONE hour — the hour of the worst geometry
    among those asked for, because that is the one worth looking at."""

    time: str
    satellites: list[GnssSatelliteOut]


class GnssTerrainOut(BaseModel):
    """What the terrain mask is based on, served so the screen never writes a copy.

    `status` says whether it was applied: `applied`, `off` (not asked for),
    `rate_limited`, `unavailable` or `plan` (asked for, and the terrain is not in
    this plan — issue #306) — in the last three the hours are OPEN-SKY geometry
    and the screen says so.
    """

    status: Literal["applied", "off", "rate_limited", "unavailable", "plan"]
    #: The highest terrain angle per azimuth bin, degrees, every `azimuth_step_deg`
    #: from north. Empty unless applied.
    horizon_deg: list[float] = []
    azimuth_step_deg: int = gnss.HORIZON_AZIMUTH_STEP_DEG
    distances_m: list[int] = list(gnss.HORIZON_DISTANCES_M)
    resolution_m: int = gnss.HORIZON_DEM_RESOLUTION_M
    source: str = TERRAIN_ATTRIBUTION


class GnssLookup(BaseModel):
    """Satellites and DOP over a day (or a slot) at a point. Issue #288.

    `available=False` carries WHY in `reason` and no hour at all: the orbits have
    not been downloaded yet (`no_elements`), are too old to trust (`stale`), the
    date is too far from them (`beyond_horizon`), or the point cannot be placed
    in a civil time (`no_zone`). Never an empty sky.

    `pdop_threshold`, `mask_deg` and `min_satellites` are OURS and are served so
    the screen prints them next to the figures; none of them is a norm's.
    """

    available: bool
    reason: Literal["ok", "no_elements", "stale", "beyond_horizon", "no_zone"]
    lat: float
    lon: float
    date: str
    timezone: str | None = None
    mask_deg: float
    constellations: list[str] = [c.value for c in gnss.CONSTELLATIONS]
    hours: list[GnssHourOut] = []
    sky: GnssSkyPlotOut | None = None
    #: The worst hour with a fix, and the first hour without one.
    worst_time: str | None = None
    worst_pdop: float | None = None
    no_fix_time: str | None = None
    fewest: int | None = None
    terrain: GnssTerrainOut
    #: When the worker downloaded the orbits, and their median epoch (ISO date).
    fetched_at: datetime | None = None
    orbits_epoch: str | None = None
    pdop_threshold: float = gnss.PDOP_CONDITIONS_ABOVE
    min_satellites: int = gnss.MIN_SATELLITES
    horizon_days: int = gnss.HORIZON_DAYS
    source: str = gnss.SOURCE
    source_url: str = gnss.SOURCE_URL


async def _horizon(
    lat: float, lon: float, *, session: AsyncSession, tenant_id: str
) -> tuple[gnss.HorizonProfile | None, Literal["applied", "rate_limited", "unavailable"]]:
    """The terrain's horizon around a point: the cache, or ONE metered call.

    Through `_open_meteo`, so it is counted (`terrain_elevation`) and braked like
    every other call to that provider — and like `_terrain_elevation`, the brake
    DEGRADES here: without a horizon there is still an open-sky answer, which is
    most of what is useful, so a 429 over the terrain must not throw it away.
    """
    key = gnss_sky.horizon_key(lat, lon)
    cached = gnss_sky.cached_horizon(key)
    if cached is not None:
        return cached, "applied"
    points = gnss.horizon_samples(*key)
    try:
        # A SAVEPOINT, because `_open_meteo` writes (the brake and the usage row)
        # through the request's session: a database error in there would abort the
        # whole transaction, and the viability route that calls this still has to
        # commit — the degrade below would turn into a 500 on the way out.
        async with session.begin_nested(), httpx2.AsyncClient(timeout=10) as client:
            r = await _open_meteo(
                client,
                OPEN_METEO_ELEVATION_URL,
                {
                    "latitude": ",".join(f"{p[0]:.5f}" for p in points),
                    "longitude": ",".join(f"{p[1]:.5f}" for p in points),
                },
                session=session,
                tenant_id=tenant_id,
                kind=TERRAIN_ELEVATION,
            )
        payload = r.json() or {}
        values = payload.get("elevation") if r.status_code == 200 else None
        profile = gnss.horizon_from_elevations(values or [])
    except RateExceeded:
        # A decision, written apart from the `except` below for the reason
        # `_terrain_elevation` gives: degrading is not an oversight here.
        log.warning("gnss_horizon_rate_limited", lat=key[0], lon=key[1])
        return None, "rate_limited"
    except Exception as exc:
        log.warning("gnss_horizon_failed", lat=key[0], lon=key[1], error=type(exc).__name__)
        return None, "unavailable"
    if profile is None:
        log.warning("gnss_horizon_incomplete", lat=key[0], lon=key[1])
        return None, "unavailable"
    gnss_sky.keep_horizon(key, profile)
    return profile, "applied"


def _dop_or_none(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


@router.get("/gnss", response_model=GnssLookup)
async def gnss_sky_route(
    lat: float,
    lon: float,
    principal: CurrentPrincipal,
    session: DbSession,
    date: date,
    start: str | None = None,
    end: str | None = None,
    mask_deg: float = Query(gnss.DEFAULT_MASK_DEG, ge=0, le=45),
    terrain: bool = True,
) -> GnssLookup:
    """Satellites in view per constellation and PDOP/HDOP/VDOP, hour by hour.

    Issue #288. The orbits come from our own table (the worker downloads them from
    CelesTrak twice a day — this route never talks to CelesTrak); the terrain, when
    asked for, from the metered Open-Meteo elevation door, once per ~100 m cell and
    kept a month (`gnss_sky.py`). Everything else is arithmetic
    (`aerset_domain.gnss`). It carries a principal for the reasons `/light` does,
    and because the terrain call is charged to the tenant who caused it.

    `start`/`end` narrow the hours to a shoot's slot (its two ends and the full
    hours between); without them, every local hour of the day.
    """
    _check_coordinates(lat, lon, locale=principal.locale)
    zone = solar.spain_zone_of(lat, lon)
    now = datetime.now(UTC)
    stored = await gnss_sky.orbits(session)
    base = {"lat": lat, "lon": lon, "date": date.isoformat(), "mask_deg": mask_deg}
    if stored is None:
        return GnssLookup(
            available=False, reason="no_elements", terrain=GnssTerrainOut(status="off"), **base
        )
    status = gnss.elements_status(stored.element_sets, stored.fetched_at, now=now, target=date)
    orbit_facts = {
        "fetched_at": stored.fetched_at,
        "orbits_epoch": status.median_epoch.date().isoformat() if status.median_epoch else None,
    }
    if status.state is not gnss.ElementsState.OK:
        reason = {
            gnss.ElementsState.MISSING: "no_elements",
            gnss.ElementsState.STALE: "stale",
            gnss.ElementsState.BEYOND_HORIZON: "beyond_horizon",
        }[status.state]
        return GnssLookup(
            available=False,
            reason=reason,
            terrain=GnssTerrainOut(status="off"),
            **base,
            **orbit_facts,
        )
    if zone is None:
        return GnssLookup(
            available=False,
            reason="no_zone",
            terrain=GnssTerrainOut(status="off"),
            **base,
            **orbit_facts,
        )

    profile: gnss.HorizonProfile | None = None
    terrain_status: Literal["applied", "off", "rate_limited", "unavailable", "plan"] = "off"
    # The terrain is Piloto's from the end of the beta (issue #306); the open-sky
    # count, its DOP and its traffic-light row are everybody's. Without the plan
    # the terrain call is not made at all — the degraded path that already
    # existed for a rate-limited or unreachable elevation, with its own status so
    # the screen can say WHY the sky is open. Off while `PLAN_GATES_ENFORCED` is.
    if terrain and not opens_now(await get_plan(session, principal.tenant_id), "gnss_terrain"):
        terrain_status = "plan"
    elif terrain:
        profile, terrain_status = await _horizon(
            lat, lon, session=session, tenant_id=principal.tenant_id
        )

    instants = gnss.hours_of(date, zone, _hhmm_or_none(start), _hhmm_or_none(end))
    skies = [
        gnss.sky_at(at, lat, lon, stored.satellites, mask_deg=mask_deg, horizon=profile)
        for at in instants
    ]
    hours = [
        GnssHourOut(
            time=sky.at.strftime("%H:%M"),
            counts={c.value: sky.counts[c] for c in gnss.CONSTELLATIONS},
            total=sky.total,
            hidden_by_terrain=sky.hidden_by_terrain,
            pdop=_dop_or_none(sky.dop.pdop if sky.dop else None),
            hdop=_dop_or_none(sky.dop.hdop if sky.dop else None),
            vdop=_dop_or_none(sky.dop.vdop if sky.dop else None),
        )
        for sky in skies
    ]
    no_fix = next((sky for sky in skies if sky.dop is None), None)
    with_fix = [sky for sky in skies if sky.dop is not None]
    worst = max(with_fix, key=lambda sky: sky.dop.pdop) if with_fix else None  # pyright: ignore[reportOptionalMemberAccess]  # ty: ignore[unresolved-attribute]
    plotted = no_fix or worst or (skies[0] if skies else None)
    return GnssLookup(
        available=True,
        reason="ok",
        timezone=zone,
        hours=hours,
        sky=(
            GnssSkyPlotOut(
                time=plotted.at.strftime("%H:%M"),
                satellites=[
                    GnssSatelliteOut(
                        constellation=s.constellation.value,
                        norad_id=s.norad_id,
                        name=s.name,
                        azimuth_deg=round(s.azimuth_deg, 1),
                        elevation_deg=round(s.elevation_deg, 1),
                        hidden_by_terrain=s.hidden_by_terrain,
                    )
                    for s in plotted.sightings
                ],
            )
            if plotted is not None
            else None
        ),
        worst_time=worst.at.strftime("%H:%M") if worst else None,
        worst_pdop=_dop_or_none(worst.dop.pdop) if worst and worst.dop else None,
        no_fix_time=no_fix.at.strftime("%H:%M") if no_fix else None,
        fewest=min((sky.total for sky in skies), default=None),
        terrain=GnssTerrainOut(
            status=terrain_status,
            horizon_deg=[round(e, 1) for e in profile.elevations_deg] if profile else [],
        ),
        **base,
        **orbit_facts,
    )


@router.get("/protected-areas", response_model=ProtectedAreaLookup)
async def protected_areas(
    lat: float, lon: float, session: DbSession, principal: CurrentPrincipal
) -> ProtectedAreaLookup:
    _check_coordinates(lat, lon, locale=principal.locale)

    try:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT source, name, designation, designation_code, authority,
                           region, dataset_vintage
                    FROM protected_areas
                    WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))
                    ORDER BY source, name
                    """
                ),
                {"lat": lat, "lon": lon},
            )
        ).all()
    except Exception:
        # Fail closed: unknown, never "no areas found".
        return ProtectedAreaLookup(available=False, lat=lat, lon=lon, areas=[])

    return ProtectedAreaLookup(
        available=True,
        lat=lat,
        lon=lon,
        areas=[
            ProtectedAreaHit(
                source=r[0],
                name=r[1],
                designation=r[2],
                designation_code=r[3],
                authority=r[4],
                region=r[5],
            )
            for r in rows
        ],
        dataset_vintage=rows[0][6] if rows else None,
    )


def _hhmm(value: str | None) -> str | None:
    """Open-Meteo returns ISO timestamps; the UI only ever shows the clock part."""
    return value.split("T")[1][:5] if value and "T" in value else None


def _aloft_column(level: aloft.Level | None) -> str | None:
    """The Open-Meteo column that holds the wind at `level`, or `None`."""
    return f"wind_speed_{level.height_m}m" if level is not None else None


def _hours(
    hourly: dict,
    sunrise_by_date: dict[str, str | None],
    sunset_by_date: dict[str, str | None],
    aircraft: Aircraft | None = None,
    *,
    level: aloft.Level | None = None,
) -> list[ForecastHour]:
    """Turn the hourly series into judged rows.

    Each hour goes through the same `assess()` the shoot window uses, so an hour
    marked STOP here and a shoot marked STOP there mean exactly the same thing.
    An hour with no data at all is dropped rather than emitted as a green row.

    With a `level` (issue #287) the wind at that height and the shear enter the
    same `assess()`; the density altitude is computed for every hour and judged
    on none.
    """
    times = hourly.get("time") or []
    if not times:
        return []

    def col(name: str | None) -> list:
        return (hourly.get(name) if name else None) or [None] * len(times)

    wind, gusts = col("wind_speed_10m"), col("wind_gusts_10m")
    rain, vis, temp = col("precipitation_probability"), col("visibility"), col("temperature_2m")
    dew, pressure = col("dew_point_2m"), col("surface_pressure")
    sky, direction = col("weather_code"), col("wind_direction_10m")
    high = col(_aloft_column(level))

    out: list[ForecastHour] = []
    for i, iso in enumerate(times):
        if "T" not in iso:
            continue
        day, clock = iso.split("T")[0], iso.split("T")[1][:5]
        conditions = Conditions(
            wind_ms=wind[i],
            gusts_ms=gusts[i],
            precipitation_probability=rain[i],
            visibility_m=vis[i],
            temperature_c=temp[i],
            aircraft=aircraft,
            wind_aloft_ms=high[i],
            aloft_height_m=level.height_m if level is not None else None,
        )
        if all(
            v is None
            for v in (
                conditions.wind_ms,
                conditions.gusts_ms,
                conditions.precipitation_probability,
                conditions.visibility_m,
                conditions.temperature_c,
            )
        ):
            continue
        concerns = assess(conditions)
        w = worst(concerns)
        up, down = _hhmm(sunrise_by_date.get(day)), _hhmm(sunset_by_date.get(day))
        out.append(
            ForecastHour(
                time=iso,
                date=day,
                hour=clock,
                wind_ms=conditions.wind_ms,
                gusts_ms=conditions.gusts_ms,
                precipitation_probability=conditions.precipitation_probability,
                visibility_m=conditions.visibility_m,
                temperature_c=conditions.temperature_c,
                wind_aloft_ms=high[i],
                shear_ms=aloft.shear_ms(high[i], wind[i]),
                density_altitude_m=aloft.density_altitude_m(temp[i], dew[i], pressure[i]),
                worst=w.value if w else None,
                daylight=(up <= clock <= down) if up and down else None,
                weather_code=int(sky[i]) if isinstance(sky[i], (int, float)) else None,
                wind_direction_deg=direction[i],
                factors=list(
                    dict.fromkeys(
                        c.factor.value for c in concerns if c.severity.value in ("CAUTION", "STOP")
                    )
                ),
                stop_factors=list(
                    dict.fromkeys(c.factor.value for c in concerns if c.severity.value == "STOP")
                ),
            )
        )
    return out


def _assess_window(
    daily: dict,
    hourly: dict,
    dates: list,
    date: str,
    start: str | None,
    end: str | None,
    aircraft: Aircraft | None = None,
    *,
    level: aloft.Level | None = None,
    locale: Locale = DEFAULT_LOCALE,
) -> WindowAssessment | None:
    """Run the deterministic assessment over the shoot's own hours.

    The window is reduced to its WORST values — the strongest gust, the lowest
    visibility — because a flight is limited by its worst moment, not its
    average. With no hours given, the whole day is the window.

    `locale` carries a default for the doubles that call this with a dict and
    nothing else; what stops the route from leaning on it is the sweep of
    `test_refusal_catalogue.py::test_no_route_decides_a_language_by_omission`.
    """
    if date not in dates:
        return None
    times = hourly.get("time") or []
    lo = (start or "00:00")[:5]
    hi = (end or "23:59")[:5]
    idx = [i for i, t in enumerate(times) if t.startswith(date) and lo <= t.split("T")[1][:5] <= hi]
    if not idx:
        return None

    def column(name: str | None) -> list:
        series = (hourly.get(name) if name else None) or [None] * len(times)
        return [series[i] for i in idx]

    def pick(name: str | None, fn):
        vals = [v for v in column(name) if v is not None]
        return fn(vals) if vals else None

    high_name = _aloft_column(level)
    # The worst shear is the worst HOUR's difference, not the difference of two
    # maxima that may belong to different hours (#287).
    shears = [
        s
        for s in (
            aloft.shear_ms(a, w)
            for a, w in zip(column(high_name), column("wind_speed_10m"), strict=True)
        )
        if s is not None
    ]
    densities = [
        d
        for d in (
            aloft.density_altitude_m(t, dp, p)
            for t, dp, p in zip(
                column("temperature_2m"),
                column("dew_point_2m"),
                column("surface_pressure"),
                strict=True,
            )
        )
        if d is not None
    ]
    concerns = assess(
        Conditions(
            wind_ms=pick("wind_speed_10m", max),
            gusts_ms=pick("wind_gusts_10m", max),
            precipitation_probability=pick("precipitation_probability", max),
            visibility_m=pick("visibility", min),
            temperature_c=pick("temperature_2m", max),
            aircraft=aircraft,
            wind_aloft_ms=pick(high_name, max),
            aloft_height_m=level.height_m if level is not None else None,
            shear_ms=max(shears) if shears else None,
        )
    )
    # A column with no value in ANY of the window's hours was not judged. Said,
    # so an empty `concerns` beside it cannot read as calm (#287).
    judged_on = {
        Factor.WIND.value: "wind_speed_10m",
        Factor.GUSTS.value: "wind_gusts_10m",
        Factor.RAIN.value: "precipitation_probability",
        Factor.VISIBILITY.value: "visibility",
    }
    if high_name is not None:
        judged_on[Factor.WIND_ALOFT.value] = high_name
    unjudged = [factor for factor, name in judged_on.items() if pick(name, max) is None]
    di = dates.index(date)
    sunset = _hhmm((daily.get("sunset") or [None] * len(dates))[di])
    return WindowAssessment(
        date=date,
        start=start,
        end=end,
        worst=(w.value if (w := worst(concerns)) else None),
        concerns=[
            Concern(
                factor=c.factor,
                severity=c.severity.value,
                message=concern_note(c, locale=locale),
            )
            for c in concerns
        ],
        sunrise=_hhmm((daily.get("sunrise") or [None] * len(dates))[di]),
        sunset=sunset,
        after_sunset=bool(end and sunset and end[:5] > sunset),
        wind_aloft_max_ms=pick(high_name, max),
        shear_max_ms=max(shears) if shears else None,
        density_altitude_max_m=max(densities) if densities else None,
        unjudged=unjudged,
    )


# --- ENAIRE: UAS geographical zones and NOTAM --------------------------------
#
# Queried LIVE on every request. The zones follow a 28-day AIRAC cycle and NOTAMs
# change daily, so a stored copy is a copy that lies — and this is the one place
# where being out of date means telling someone a flight is clear when it is not.
#
# **Amendment of 2026-09-11 (#261, carril D1): «never cached» stopped being true
# for ONE of these, and only for that one.** `/public/zones` — the PUBLIC map, the
# one with no session, the one about to be reachable from the internet — now
# answers a repeated viewport out of `zone_cache.py` for ten minutes. Everything
# else in this section, `/airspace` included, still goes out on every request.
#
# The distinction is not «public vs private», it is WHAT THE ANSWER IS FOR. The
# point lookup is the verdict somebody is about to fly on, and it costs one call
# per person about to fly. `/public/zones` paints polygons on a map that says on
# its face that ENAIRE's viewer has the last word, it is asked for once per
# viewport rather than once per decision, and unlike the point lookup it can be
# asked for by anybody in a loop. Ten minutes against a dataset whose own
# published date was ninety-five days old when this was measured is not a copy
# that lies; an unlimited proxy in front of a service we hold no authorisation
# from is a copy that gets taken away from us.
#
# LICENCE: this is ENAIRE data. Their legal notice asks for written
# authorisation to reuse it, which has NOT been obtained (see README ADR-012).
# The product therefore attributes the source, shows ENAIRE's own update date,
# and links out so the operator confirms there. Revisit before selling this.
ENAIRE_ZONES_URL = (
    "https://servais.enaire.es/insigniads/rest/services/NSF_SRV/"
    "SRV_UAS_ZG_data_V2/MapServer/2/query"
)
ENAIRE_NOTAM_URL = (
    "https://servais.enaire.es/insignias/rest/services/NOTAM/NOTAM_UAS_APP_V3/MapServer/1/query"
)
# VIGOR is the drone/VFR viewer backend, and the only machine interface that
# publishes an ATS contact frequency. Layer 131 = CTR, 129 = ATZ/FIZ.
ENAIRE_CTR_URL = (
    "https://servais.enaire.es/insigniads/rest/services/INSIGNIA_SRV/"
    "Aero_SRV_VIGOR_data_V4/MapServer/131/query"
)
ENAIRE_ATZ_URL = (
    "https://servais.enaire.es/insigniads/rest/services/INSIGNIA_SRV/"
    "Aero_SRV_VIGOR_data_V4/MapServer/129/query"
)
# Aerodrome contact details live on the AIRAC service, not on the airspace one.
ENAIRE_ADHP_URL = (
    "https://servais.enaire.es/insigniads/rest/services/INSIGNIA_SRV/"
    "Aero_SRV_AIRAC_data_V3/MapServer/3/query"
)
# Surveyed obstacles: masts, cranes, chimneys, tall buildings, even trees.
ENAIRE_OBSTACLES_URL = (
    "https://servais.enaire.es/insigniads/rest/services/INSIGNIA_SRV/"
    "Aero_SRV_VIGOR_data_V4/MapServer/43/query"
)

ENAIRE_ATTRIBUTION = "Zonas y NOTAM: ENAIRE. La última palabra la tiene su visor oficial."
ENAIRE_VIEWER = "https://drones.enaire.es/"


#: Metres around the point. Two kilometres, not five: a drone operation is local,
#: and Bilbao returns 379 obstacles inside 2 km against 2709 inside 5. A list
#: nobody finishes reading protects nobody.
OBSTACLE_RADIUS_M = 2000
#: How many reach the caller. The rest are counted, never silently dropped —
#: `Obstacles.total` always reports the true figure so the UI can say so.
OBSTACLE_LIMIT = 12


class Obstacle(BaseModel):
    """One surveyed obstacle: a mast, crane, chimney, tall building, even a tree.

    `top_m` is the elevation of its TOP above sea level, on the Alicante datum,
    which is the same reference the AMSL zone floors use. `height_m` is the
    structure's own height above its base. Both are published; neither is derived.
    """

    #: Building · Antenna · Crane · Chimney · Tree · Pole · Transmission Line …
    kind: str | None
    #: ENAIRE's identifier (`LEXJ-OBS-00713-002-2022`) or, for the handful
    #: surveyed outside an aerodrome, a real name ("TORRE ROSALEDA").
    name: str | None
    top_m: float | None
    height_m: float | None
    distance_m: int | None
    lighted: bool | None
    marked: bool | None
    #: Metres this obstacle's top stands ABOVE the flight's own ceiling, so a
    #: positive number is one you cannot overfly and a negative one is your
    #: clearance over it. None when there is no planned height or no terrain
    #: figure to build the ceiling from.
    #:
    #: A NUMBER RATHER THAN A VERDICT, on purpose. A boolean here needed a margin
    #: for the terrain estimate, and at 60 m of margin against a 60 m flight
    #: every tree in Santander came back as "reaches you" — a flag that is always
    #: on tells nobody anything. The difference carries its own nuance, and the
    #: elevation it rests on is shown next to it so the operator can judge both.
    above_ceiling_m: float | None = None


class Obstacles(BaseModel):
    """Surveyed obstacles near the point.

    **AN EMPTY LIST DOES NOT MEAN CLEAR, AND THE UI MUST NEVER SAY IT DOES.**
    ENAIRE surveys obstacles around aerodromes (areas 2/3/4) plus a thin scatter
    of individually named tall structures. Measured: 147 within 5 km of Santander
    airport, 2709 within 5 km of central Bilbao — and exactly 1 in rural León.
    That last number is not a safe sky, it is an unsurveyed one, and there is no
    way to tell the two apart: the survey-area layer that would say so returns
    nothing for every point tested.

    So this reports what is published and says nothing about what is not.
    """

    available: bool
    radius_m: int = OBSTACLE_RADIUS_M
    #: Every obstacle inside the radius, before the cap. `len(obstacles) < total`
    #: means the list was truncated, and the caller has to say so.
    total: int = 0
    obstacles: list[Obstacle] = []


class AirspaceZone(BaseModel):
    name: str | None
    identifier: str | None
    kind: str | None
    reasons: str | None
    message: str | None
    #: METRES over `lower_reference`/`upper_reference`, converted from feet when
    #: ENAIRE published the zone in feet (`uom` FT, measured on 119 of 1.678 zones on
    #: 2026-09-23). Each limit has its OWN reference: an ATZ runs from 60 m AGL to
    #: 1.372 m AMSL, so printing one reference for the pair is wrong half the time.
    lower: float | None
    lower_reference: str | None
    upper: float | None
    upper_reference: str | None
    contact: ZoneContact | None = None
    updated: str | None = None
    # Whether the planned height puts the flight inside this volume. None means
    # undecidable — an AMSL floor needs terrain elevation we do not have — and
    # undecidable is shown as "check it", never as "clear".
    applies_at_height: bool | None = None
    # Outline as [[[lon, lat], ...], ...] — one list per ring, holes included,
    # in the order ENAIRE returns them. LON FIRST: that is what ArcGIS emits and
    # what GeoJSON expects, and it is the opposite of what mapping libraries want
    # for a point. The same swap silently returned zero rows from MITECO once, so
    # the order is stated here rather than left to be rediscovered.
    # Only populated when the caller asks for it (`geometry=true`).
    rings: list[list[list[float]]] | None = None


class NotamArea(BaseModel):
    """One NOTAM, reported verbatim plus the narrow judgement of whether it can
    reach this flight. See `aerset_domain.notam` for why that judgement is
    deliberately narrow — nothing here interprets what a NOTAM *means*."""

    notam_id: str | None
    aerodrome: str | None
    valid_from: str | None
    valid_to: str | None
    daily_schedule: str | None
    text: str | None
    # Items F and G verbatim: `GND`, `SFC`, `00120M AGL`, `FL065`. These carry
    # the unit AND the vertical reference, which is why they are what gets
    # compared — and what the UI shows.
    lower_text: str | None = None
    upper_text: str | None = None
    # The Q-line limits, in FEET, rounded outward to the next hundred. A NOTAM
    # whose item G is `00100M AGL` (328 ft) arrives here as 400. They carry no
    # vertical reference at all, so they are passed through for completeness and
    # never used to decide anything — reading them as metres inflates every
    # ceiling by a factor of three.
    lower_ft: float | None = None
    upper_ft: float | None = None
    # False only when the published period, daily schedule or floor puts this
    # NOTAM out of reach of the planned flight. Undecidable stays true.
    applies: bool = True
    period: str = Verdict.UNKNOWN.value
    schedule: str = Verdict.UNKNOWN.value
    height: str = Verdict.UNKNOWN.value
    # Why it was kept, or why it was set aside — meant to be shown, in the
    # language of whoever asked (issue #226). The engine hands over facts and a
    # key; `notam_notes` composes these. The wire key did not move with that
    # refactor and neither did the shape: it is a list of finished sentences.
    notes: list[str] = []


class AirspaceLookup(BaseModel):
    """`available=False` means ENAIRE could not be reached. It is NOT "no zones":
    reporting a clear sky because a query broke is the answer this must never give."""

    available: bool
    lat: float
    lon: float
    zones: list[AirspaceZone]
    notams: list[NotamArea]
    # ATS contact frequencies over the point. Empty is the COMMON case (only 20
    # of 48 CTRs publish one) and it is also what an unreachable VIGOR returns,
    # which is deliberate: a missing frequency is a blank, never a failure the
    # operator has to act on. Zones and NOTAM are what `available` speaks for.
    frequencies: list[RadioFrequency] = []
    # Ground elevation used to resolve AMSL floors, metres. None means it could
    # not be fetched, and those zones stay undecidable rather than guessed. It is
    # returned so the operator can sanity-check the figure the verdict rests on.
    terrain_elevation_m: float | None = None
    terrain_attribution: str = TERRAIN_ATTRIBUTION
    # Surveyed obstacles near the point. An empty list is NOT a clear sky — the
    # survey only covers aerodrome surroundings. See `Obstacles`.
    obstacles: Obstacles = Obstacles(available=False)
    attribution: str = ENAIRE_ATTRIBUTION
    viewer_url: str = ENAIRE_VIEWER


def _point_query(lon: float, lat: float, *, geometry: bool = False) -> dict:
    """Which published zones contain this point.

    `geometry` is off by default and asked for only when something is going to
    DRAW the zones: a single zone outline runs to a few hundred vertices, and
    the answer to "does this apply to my flight" needs none of them.

    `outSR=4326` is not optional when geometry is requested — the service
    projects to Web Mercator otherwise, and metres-from-the-origin plotted as
    degrees land the polygon in the Gulf of Guinea.
    """
    params = {
        "geometry": f"{lon},{lat}",
        "geometryType": "esriGeometryPoint",
        "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "*",
        "returnGeometry": "true" if geometry else "false",
        "f": "json",
    }
    if geometry:
        params["outSR"] = 4326
    return params


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    """Great-circle distance in whole metres. Sub-metre precision would be a
    fiction here: the survey's own horizontal accuracy is coarser than that."""
    inner = cos(radians(lat1)) * cos(radians(lat2)) * cos(radians(lon2) - radians(lon1)) + sin(
        radians(lat1)
    ) * sin(radians(lat2))
    return int(6371000 * acos(max(-1.0, min(1.0, inner))))


async def _obstacles(
    client: httpx2.AsyncClient,
    lat: float,
    lon: float,
    *,
    ceiling_m: float | None,
) -> Obstacles:
    """Surveyed obstacles around the point, tallest first.

    `available=False` on any failure — the same discipline the zones use, and for
    the same reason: "the query broke" must not render as "nothing in the way".
    VIGOR is undocumented, so this cannot be allowed to take down the endpoint;
    it is awaited alongside the rest and swallows its own errors.

    **Sorting and truncation happen here, not on the server.** ArcGIS honours
    `orderByFields` but returns fewer rows than `resultRecordCount` asks for once
    a distance filter is in play — 3 rows for a request of 5, 10 for a request of
    20, against a true 379. Trusting that would silently drop obstacles from a
    list sorted by how dangerous they are. Fetching the filtered set and cutting
    it here costs a few tens of kilobytes and is correct.
    """
    params = {
        "geometry": f"{lon},{lat}",
        "geometryType": "esriGeometryPoint",
        "inSR": 4326,
        "outSR": 4326,
        "distance": OBSTACLE_RADIUS_M,
        "units": "esriSRUnit_Meter",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "NOMBRE,TYPE,ELEVATION,VERTICALEXTENT,LIGHTED,MARKED",
        "orderByFields": "ELEVATION DESC",
        "returnGeometry": "true",  # points only: two floats each, and the
        "f": "json",  # distance is what makes the list readable
    }
    try:
        r = await client.get(ENAIRE_OBSTACLES_URL, params=params)
        payload = r.json() or {}
        if "error" in payload:
            return Obstacles(available=False)
        features = payload.get("features", [])
    except Exception:
        return Obstacles(available=False)

    rows: list[Obstacle] = []
    for f in features:
        a = f.get("attributes") or {}
        g = f.get("geometry") or {}
        top = a.get("ELEVATION")
        rows.append(
            Obstacle(
                kind=(a.get("TYPE") or "").strip() or None,
                name=(a.get("NOMBRE") or "").strip() or None,
                top_m=round(top, 1) if top is not None else None,
                height_m=(
                    round(a["VERTICALEXTENT"], 1) if a.get("VERTICALEXTENT") is not None else None
                ),
                distance_m=(
                    _haversine_m(lat, lon, g["y"], g["x"])
                    if g.get("x") is not None and g.get("y") is not None
                    else None
                ),
                # 0/1 in the source. None stays None: "not surveyed" is not "unlit".
                lighted=bool(a["LIGHTED"]) if a.get("LIGHTED") is not None else None,
                marked=bool(a["MARKED"]) if a.get("MARKED") is not None else None,
                above_ceiling_m=(
                    None if (ceiling_m is None or top is None) else round(top - ceiling_m, 1)
                ),
            )
        )

    # Tallest first: at a fixed flight height the top is what decides whether an
    # obstacle is in the way, and the nearest one is rarely the dangerous one.
    rows.sort(key=lambda o: (-(o.top_m or 0), o.distance_m or 0))
    return Obstacles(available=True, total=len(rows), obstacles=rows[:OBSTACLE_LIMIT])


def _rings(feature: dict) -> list[list[list[float]]] | None:
    """Zone outline, as ENAIRE gives it: `[[[lon, lat], ...], ...]`.

    A ring shorter than 4 vertices cannot close a polygon, so it is dropped
    rather than handed to a renderer that would draw a line or nothing at all.
    Returns None when there is nothing usable, which the caller renders as "no
    outline" instead of an empty shape that would read as "no zone".
    """
    rings = (feature.get("geometry") or {}).get("rings") or []
    usable = [r for r in rings if isinstance(r, list) and len(r) >= 4]
    return usable or None


#: Metres of terrain uncertainty absorbed before an AMSL floor is declared clear.
#:
#: Copernicus DEM GLO-90 averages a 90 m cell, so a coastal peninsula or a valley
#: wall reads far from the truth. Measured on this project's own dev location:
#: the Magdalena headland in Santander returns 0 m where the ground is roughly
#: 30 m — an UNDERestimate, which is the dangerous direction, because it makes
#: the flight look lower than it is and would clear a zone it actually enters.
#: 60 m is twice the largest error observed, and it also covers the ground
#: sloping across the operating area, since the pilot's height is AGL from a
#: single take-off point.
#:
#: The cost of being generous is nil in practice: AMSL floors that matter are
#: hundreds of metres up, so the margin only ever bites near a boundary — which
#: is exactly where guessing is not allowed.
TERRAIN_MARGIN_M = 60


async def _terrain_elevation(
    client: httpx2.AsyncClient,
    lat: float,
    lon: float,
    *,
    session: AsyncSession,
    tenant_id: str,
) -> float | None:
    """Ground elevation in metres AMSL, or None when it could not be fetched.

    None is not a failure to report: it simply leaves AMSL floors undecidable,
    which is exactly how they behaved before this existed.

    `session` and `tenant_id` are mandatory and have no default on purpose (issue
    #191, same discipline as `aerset_domain/retrieval.py`): this is a call to Open-Meteo,
    i.e. to the same provider and under the same licence as the forecast, and a
    new place that asks for it cannot forget to count it. Two ask for it today:
    `/v1/geo/airspace` and the classification of a spot.

    **And here the rate limit DEGRADES, whereas on the forecast it CUTS** (issue
    #88). It is the same limiter, the same provider and the same licence, and the
    answer is different because what is on the other side is different: with no
    call there is no forecast at all, but there IS an airspace answer — the
    zones, the NOTAM, the obstacles and the protected areas come from ENAIRE and
    from our own database, and they are most of what is useful. A 429 over the
    terrain figure would throw all of that away.

    It can only be degraded because `None` is **already** a first-class state the
    screen paints as «comprobar» and never as «libre» (see `_zone_applies`). The
    price, said out loud: down this path the cap is only visible in the log, with
    its `request_id`.
    """
    try:
        # A SAVEPOINT, exactly as `_horizon` (#288) does and for its reason (#302):
        # `_open_meteo` writes the brake and the usage row through the REQUEST's
        # session, so a database error in there would abort the whole transaction.
        # The `except` below would still answer `None` — and then the next
        # statement of the caller, or `get_session`'s commit, would 500: the
        # traffic light (`/shoots/{id}/viability` calls `airspace` with its own
        # session) and a spot's classification would die over a figure this
        # function exists to be allowed to lose. The HTTP call rides inside the
        # savepoint; rolling it back undoes only the brake and the row, which is
        # the price already written in `_open_meteo`'s header for a failed call.
        async with session.begin_nested():
            r = await _open_meteo(
                client,
                OPEN_METEO_ELEVATION_URL,
                {"latitude": lat, "longitude": lon},
                session=session,
                tenant_id=tenant_id,
                kind=TERRAIN_ELEVATION,
            )
        payload = r.json() or {}
        if payload.get("error"):
            # Degrades like every other failure here, but SAYS why: the provider's
            # `reason` (a 429 limit reads differently from a 400) is the one thing
            # that tells an incident apart from a bad minute.
            log.warning(
                "terrain_elevation_error_body",
                status=r.status_code,
                reason=payload.get("reason"),
            )
            return None
        values = payload.get("elevation") or []
        return float(values[0]) if values else None
    except RateExceeded:
        # Written separately even though the `except` below would already swallow
        # it: degrading here is a DECISION (see the header), and a decision that
        # only exists as a side effect of an `except Exception` is not a
        # decision, it is an oversight that has not yet shown its face.
        return None
    except Exception:
        return None


def _zone_applies(
    lower: float | None,
    reference: str | None,
    height_m: int | None,
    terrain_m: float | None = None,
) -> bool | None:
    """A zone is a volume: below its floor the flight is not in it. Returns None
    when it cannot be decided, which the UI must render as "check", not "clear".

    For an AMSL floor the flight's own AMSL ceiling is `height AGL + terrain`,
    and the comparison is deliberately ASYMMETRIC: the zone is only ruled out
    when the flight clears it by `TERRAIN_MARGIN_M`. Anything closer than that
    stays inside. Terrain here is a 90 m-cell estimate, and the way it fails —
    reading a headland as sea level — pushes the flight DOWN, so an exact
    comparison would hand out false all-clears precisely where the terrain is
    complex.

    For an AGL floor the zone applies when the flight goes ABOVE it, not when it
    reaches it (`>`, 2026-10-19): RD 517/2024 art. 42.2.a exempts a VLOS operation
    in controlled airspace «a una altura máxima de 60 metros», so a CTR published
    from 60 m AGL does not reach a flight planned AT 60. Same line as
    `permits.engine.zone_applies_at_height`, which this must not part ways with.
    The AMSL branch is not touched: its margin is the whole of its decision and an
    equality there decides nothing. The floor arrives in centimetres, not rounded
    to the decimetre (`scene3d.metres_of`), so 200 ft = 60,96 m is not read as 61.
    """
    if height_m is None or lower is None:
        return True  # unknown height keeps the zone on: fail closed
    if (reference or "").upper() == "AGL":
        return height_m > lower
    if terrain_m is None:
        return None  # AMSL with no terrain figure: undecidable, do not guess
    return not (height_m + terrain_m + TERRAIN_MARGIN_M < lower)


# The shoot's hours are local; ENAIRE's NOTAM times are UTC. Spain runs two
# civil times, and the Canaries are a full hour off the peninsula, so the zone
# is picked from the coordinate rather than assumed. Getting this wrong is a
# one-to-two hour error in the direction that hides a NOTAM which is in force.
_CANARY_TZ = "Atlantic/Canary"
_PENINSULAR_TZ = "Europe/Madrid"


def _local_zone(lat: float, lon: float) -> ZoneInfo | None:
    """Civil time at the point, or None when it cannot be established.

    A None here disables the time comparison entirely — the NOTAM keeps its
    schedule flagged as unbounded — rather than falling back to a guess.
    """
    name = _CANARY_TZ if (27.0 <= lat <= 29.6 and -18.5 <= lon <= -13.0) else _PENINSULAR_TZ
    try:
        return ZoneInfo(name)
    except Exception:
        return None


def _flight_window(
    lat: float,
    lon: float,
    date: str | None,
    start: str | None,
    end: str | None,
    height_m: int | None,
) -> FlightWindow | None:
    """The shoot's own hours as UTC instants, or None when we cannot place them.

    With no hours recorded the whole local day is the window, which is the
    honest input for "we do not know when": it keeps essentially every NOTAM,
    and the operator is told the hours are what would narrow the list.
    """
    zone = _local_zone(lat, lon)
    if not date or zone is None:
        return None
    try:
        day = datetime.strptime(date, "%Y-%m-%d").date()
        lo = time.fromisoformat(start[:5]) if start else time(0, 0)
        hi = time.fromisoformat(end[:5]) if end else time(23, 59)
    except ValueError:
        return None
    begin = datetime.combine(day, lo, tzinfo=zone)
    finish = datetime.combine(day, hi, tzinfo=zone)
    # A window recorded as 22:00-02:00 runs into the next day. Reading it as a
    # negative-length window would silently rule out every NOTAM.
    if finish < begin:
        finish += timedelta(days=1)
    return FlightWindow(
        start=begin.astimezone(UTC), end=finish.astimezone(UTC), max_height_m_agl=height_m
    )


# No date, no coordinates we can place in time, or an unparseable one: every
# dimension is undecided, so nothing is ruled out. Exactly the pre-filter
# behaviour, reached by the same code path instead of a special case.
_UNASSESSED = NotamRelevance(
    applies=True,
    period=Verdict.UNKNOWN,
    schedule=Verdict.UNKNOWN,
    height=Verdict.UNKNOWN,
)


def _notam_instant(value: str | None) -> datetime | None:
    """ENAIRE's `dd/mm/yyyy HH:MM:SS` as a UTC instant.

    UTC is not an assumption: the raw ICAO item (`itemBIcaro`, `2606040800`)
    matches this string exactly, and ICAO items B) and C) are UTC by definition.
    Anything that does not parse — `PERM`, an EST suffix, a missing value —
    returns None, which the domain treats as an unbounded period and keeps.
    """
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%d/%m/%Y %H:%M:%S").replace(tzinfo=UTC)
    except ValueError:
        return None


@router.get("/airspace", response_model=AirspaceLookup)
async def airspace(
    lat: float,
    lon: float,
    principal: CurrentPrincipal,
    session: DbSession,
    height_m: int | None = None,
    date: str | None = None,
    start: str | None = None,
    end: str | None = None,
    geometry: bool = False,
) -> AirspaceLookup:
    """UAS zones and NOTAM areas over a point, from ENAIRE, fetched live.

    NOTAMs are reported, never interpreted. Most of the ones that hit a drone
    point are warnings about OTHER unmanned activity, not prohibitions, and
    reading their codes is a discipline of its own — so the text and the dates
    are shown and the judgement stays with the pilot.

    `date`, `start`, `end` (local hours) and `height_m` narrow the list to the
    NOTAMs that can actually reach the flight. Narrowing is one-directional:
    a NOTAM is only ever set aside on a published, structured field we fully
    read, and everything set aside comes back in the response with the reason,
    so the caller can show it. See `aerset_domain.notam`.
    """
    _check_coordinates(lat, lon, locale=principal.locale)

    frequencies: list[RadioFrequency] = []
    terrain_m: float | None = None
    obstacles = Obstacles(available=False)
    try:
        async with httpx2.AsyncClient(timeout=15) as client:
            zr, nr, frequencies, terrain_m = await asyncio.gather(
                # Outlines only for the zones, and only when asked: a NOTAM is
                # rendered as text, so its polygon would be bytes nobody draws.
                client.get(ENAIRE_ZONES_URL, params=_point_query(lon, lat, geometry=geometry)),
                client.get(ENAIRE_NOTAM_URL, params=_point_query(lon, lat)),
                _frequencies(client, lon, lat),
                # Only needed for AMSL floors, but asking always keeps the call
                # in the same round trip instead of adding one on a second pass.
                # **It is an Open-Meteo call in its own right**: a request to this
                # route spends one of the provider's even when the caller only
                # came for the zones, and that is why it is counted (issue #191).
                _terrain_elevation(
                    client, lat, lon, session=session, tenant_id=principal.tenant_id
                ),
            )
            # Second round trip on purpose: whether an obstacle reaches the
            # flight is judged against a ceiling built from the terrain figure
            # above, so this cannot start until that one has landed. Every
            # obstacle still comes back with its published height either way —
            # only the "reaches you" flag depends on it.
            obstacles = await _obstacles(
                client,
                lat,
                lon,
                ceiling_m=(
                    terrain_m + height_m if terrain_m is not None and height_m is not None else None
                ),
            )
        zj, nj = zr.json() or {}, nr.json() or {}
        # A missing ArcGIS service answers HTTP 200 with a JSON error body, so
        # status codes alone would read an outage as "no zones found".
        if "error" in zj or "error" in nj:
            raise ValueError("ArcGIS error body")
    except Exception:
        return AirspaceLookup(available=False, lat=lat, lon=lon, zones=[], notams=[])

    zones = []
    for f in zj.get("features", []):
        a = f.get("attributes", {})
        contact = ZoneContact(
            authority=(a.get("name_authority") or "").strip() or None,
            service=(a.get("service") or "").strip() or None,
            phones=_multi(a.get("phone")),
            emails=_multi(a.get("email")),
            url=(a.get("siteURL") or "").strip() or None,
        )
        zones.append(
            AirspaceZone(
                name=scene3d.zone_name(a.get("name")),
                identifier=a.get("Identifier") or a.get("identifier"),
                kind=a.get("extendedProperties"),
                reasons=a.get("reasons"),
                message=a.get("message"),
                # METRES, whatever ENAIRE published them in (#292): 119 zones come
                # in FEET (`uom` FT, every RVF, 0 to 3.000 ft) and this route used to
                # serve the bare number, which the two screens printed as metres.
                lower=scene3d.metres_of(a.get("lower"), a.get("uom")),
                lower_reference=a.get("lowerReference"),
                upper=scene3d.metres_of(a.get("upper"), a.get("uom")),
                upper_reference=a.get("upperReference"),
                contact=contact if contact.known() else None,
                updated=a.get("updateDateTime"),
                applies_at_height=_zone_applies(
                    scene3d.metres_of(a.get("lower"), a.get("uom")),
                    a.get("lowerReference"),
                    height_m,
                    terrain_m,
                ),
                rings=_rings(f) if geometry else None,
            )
        )

    window = _flight_window(lat, lon, date, start, end, height_m)
    notams = []
    for f in nj.get("features", []):
        a = f.get("attributes", {})
        frm, to = a.get("itemBstr"), a.get("itemCstr")
        record = NotamRecord(
            notam_id=a.get("notamId"),
            valid_from=_notam_instant(frm),
            valid_to=_notam_instant(to),
            schedule=a.get("itemD"),
            lower_text=a.get("itemF"),
            upper_text=a.get("itemG"),
        )
        # With no window there is nothing to compare against, so nothing may be
        # ruled out: the whole list stays, exactly as before this existed.
        verdict = assess_notam(record, window) if window else _UNASSESSED
        notams.append(
            NotamArea(
                notam_id=record.notam_id,
                aerodrome=a.get("itemA"),
                valid_from=frm,
                valid_to=to,
                daily_schedule=record.schedule,
                text=a.get("itemE"),
                lower_text=record.lower_text,
                upper_text=record.upper_text,
                lower_ft=a.get("LOWER_VAL"),
                upper_ft=a.get("UPPER_VAL"),
                applies=verdict.applies,
                period=verdict.period.value,
                schedule=verdict.schedule.value,
                height=verdict.height.value,
                # The engine answers with facts and the KEY of each reason; the
                # words are composed here, in the language of whoever asked
                # (issue #226). The wire key does not move: what travels is the
                # same list of sentences it always was.
                notes=list(notam_notes(verdict, principal.locale)),
            )
        )
    # Everything that could be ruled out sinks to the bottom: the caller keeps
    # them, counted and reachable, but they stop competing for attention with
    # the ones that can actually reach the flight.
    notams.sort(key=lambda n: not n.applies)

    return AirspaceLookup(
        available=True,
        lat=lat,
        lon=lon,
        zones=zones,
        notams=notams,
        frequencies=frequencies,
        terrain_elevation_m=terrain_m,
        obstacles=obstacles,
    )


# ---------------------------------------------------------------------------
# The zones of a VIEWPORT, so they can be drawn
# ---------------------------------------------------------------------------
#
# ## Why this only exists inside the wizard
#
# ENAIRE already has a zone map, it is official and it will always be more up to
# date than ours; copying it would be offering a worse version of something free.
# Here the polygon is not a query: it is the REASON a place is ruled out and the
# reason the one ten minutes further on is proposed instead. They do not do that,
# because they have neither people's spots nor how you get there.
#
# ## And the licence is still unresolved
#
# ENAIRE's legal notice asks for written authorisation to reuse their data and it
# has NOT been obtained (README ADR-012). Answering «esta zona te aplica» is one
# thing; drawing their geometry on our map is quite a lot more. The attribution,
# their own update date and the link to confirm there are kept, but this has to be
# resolved before charging for it.

#: A viewport bigger than this is not «mirar dónde volar», it is looking at a
#: whole autonomous community — and fetching its zones is megabytes of polygons to
#: draw one smudge. The wizard has its own zoom floor in front of this.
MAX_ZONE_BBOX_DEGREES = 1.5

#: Cap on polygons per response. On reaching it the response is incomplete and it
#: SAYS SO, instead of leaving a half-painted map that looks complete.
MAX_ZONES = 120


def _limit_of(attributes: dict, edge: str) -> str | None:
    """«0 m AGL» out of the three loose fields servAIS returns.

    The value, its unit and its reference arrive separately (`lower`,
    `lowerReference`, `uom`), and assembling it here rather than in the client
    stops every screen from recomposing it its own way. With no reference nothing
    is invented: a limit that does not say whether it is above the terrain or
    above the sea means nothing.
    """
    value = attributes.get(edge)
    if value is None:
        return None
    unit = attributes.get("uom") or "m"
    reference = attributes.get(f"{edge}Reference")
    number = f"{value:g}" if isinstance(value, int | float) else str(value)
    return f"{number} {unit}{f' {reference}' if reference else ''}"


class ZonePolygon(BaseModel):
    name: str
    #: Rings in [lon, lat], which is how servAIS returns them with outSR=4326 and
    #: how Google Maps wants them after flipping them round in the client.
    rings: list[list[list[float]]]
    #: `REQ_AUTHORIZATION`, `PROHIBITED`, `REQ_NOTIFICATION`, `INFORMATION`…
    #: It is what decides the polygon's COLOUR: painting every zone the same turns
    #: the map into a smudge that does not say whether permission has to be asked
    #: for or something merely has to be known about.
    kind: str | None = None
    #: Already assembled and legible («0 m AGL»), not three loose fields the
    #: client has to recompose — and recompose wrongly, sooner or later.
    lower_limit: str | None = None
    upper_limit: str | None = None
    message: str | None = None
    #: ENAIRE's date, not ours. The licence asks for their own currency to be
    #: shown, and besides it is what lets us say «esto es de tal día» instead of
    #: letting it look as though we knew it ourselves.
    updated_at: str | None = None


class ZonesInBox(BaseModel):
    zones: list[ZonePolygon] = []
    truncated: bool = False
    #: False when the query did not go through. It is NEVER painted as «no hay
    #: zonas»: an empty map caused by a network failure is the worst lie this
    #: screen can tell.
    available: bool = True
    attribution: str = ENAIRE_ATTRIBUTION
    viewer_url: str = ENAIRE_VIEWER


#: One parsed zone plus the bounding box of its own rings.
#:
#: The box is computed ONCE, when the polygon is parsed, and travels with it into
#: the cache: what is served back is filtered against the viewport that was asked
#: for (the cached answer covers the snapped superset, see `zone_cache.py`), and
#: recomputing 11.731 vertices' worth of minima on every cache hit would give the
#: cache back the work it exists to save.
@dataclass(frozen=True)
class _ZoneWithBox:
    zone: ZonePolygon
    west: float
    south: float
    east: float
    north: float
    vertices: int
    #: The two limits as NUMBERS with their unit and reference (#292). The public
    #: map serves them assembled as text (`lower_limit`), which is all it paints;
    #: the shoot's 3D view extrudes them, so it needs the parts — and they are kept
    #: here, in the cached entry, rather than on `ZonePolygon`, so the public
    #: route's answer does not change by a byte.
    lower: scene3d.VerticalLimit | None = None
    upper: scene3d.VerticalLimit | None = None
    identifier: str | None = None
    #: ENAIRE's `extendedProperties` («CTR», «ATZ», «RVF», «P-Prohibida»…).
    family: str | None = None
    #: The name AS PUBLISHED, which is often empty (every RVF zone): the public
    #: map writes «Zona UAS» in its place, and a screen in English must be able to
    #: say it its own way.
    published_name: str | None = None

    def touches(self, *, north: float, south: float, east: float, west: float) -> bool:
        """Whether this polygon's BOX overlaps the requested one.

        A box test and not a polygon test, deliberately, and the asymmetry is the
        point: it can keep a zone whose box overlaps while its outline does not —
        which paints a polygon slightly outside the viewport, and the map clips it
        — but it can never drop one that really is inside. The expensive, exact
        version could only ever buy bytes, and the cheap one is the one that
        cannot lie.
        """
        return not (
            self.east < west or self.west > east or self.north < south or self.south > north
        )


def _ring_box(rings: list[list[list[float]]]) -> tuple[float, float, float, float, int]:
    """`(west, south, east, north, vertices)` of a zone's rings.

    LON FIRST inside each pair, which is what servAIS returns with `outSR=4326`
    and what the rest of this module already says twice.
    """
    west = south = float("inf")
    east = north = float("-inf")
    vertices = 0
    for ring in rings:
        for point in ring:
            if len(point) < 2:
                continue
            lon, lat = point[0], point[1]
            vertices += 1
            west = min(west, lon)
            east = max(east, lon)
            south = min(south, lat)
            north = max(north, lat)
    if not vertices:
        return (0.0, 0.0, 0.0, 0.0, 0)
    return (west, south, east, north, vertices)


def _parse_zones(payload: dict) -> tuple[list[_ZoneWithBox], int]:
    """servAIS's answer turned into zones, plus how many features it carried.

    **Nothing is truncated here**, which is the one behaviour that moved with the
    cache. It used to cut at `MAX_ZONES` on the way in; now the cap is applied on
    the way OUT, after filtering back to the viewport that was asked for. With a
    snapped superset the old order would have been a bug and not a saving: the
    first 120 features of a box bigger than yours can be 120 zones that are not
    over your viewport at all, so a zone you are standing in would silently stop
    being painted.
    """
    parsed: list[_ZoneWithBox] = []
    features = payload.get("features", [])
    for f in features:
        attributes = f.get("attributes", {}) or {}
        anillos = (f.get("geometry", {}) or {}).get("rings")
        if not anillos:
            continue
        west, south, east, north, vertices = _ring_box(anillos)
        if not vertices:
            continue
        parsed.append(
            _ZoneWithBox(
                zone=ZonePolygon(
                    # servAIS's fields are lowercase (`name`, `lower`, `upper`…).
                    # With the keys capitalised EVERY zone came out named «Zona UAS»
                    # and with no limits: it shows up when looking at the raw
                    # response, not when reading the code.
                    name=scene3d.zone_name(attributes.get("name")) or "Zona UAS",
                    rings=anillos,
                    kind=attributes.get("type"),
                    lower_limit=_limit_of(attributes, "lower"),
                    upper_limit=_limit_of(attributes, "upper"),
                    message=(attributes.get("message") or "").strip() or None,
                    updated_at=(attributes.get("updateDateTime") or "").strip() or None,
                ),
                west=west,
                south=south,
                east=east,
                north=north,
                vertices=vertices,
                lower=scene3d.vertical_limit(
                    attributes.get("lower"), attributes.get("lowerReference"), attributes.get("uom")
                ),
                upper=scene3d.vertical_limit(
                    attributes.get("upper"), attributes.get("upperReference"), attributes.get("uom")
                ),
                identifier=attributes.get("identifier") or attributes.get("Identifier"),
                family=(attributes.get("extendedProperties") or "").strip() or None,
                published_name=scene3d.zone_name(attributes.get("name")),
            )
        )
    return parsed, len(features)


def _answer(
    cached: list[_ZoneWithBox], *, north: float, south: float, east: float, west: float
) -> ZonesInBox:
    """What a cached superset looks like for the viewport that was asked for.

    The cap is applied here, over what MATCHES, so `truncated` keeps saying what it
    has always said: the caller's own box has more zones than fit in one answer.
    """
    matching = [
        held.zone for held in cached if held.touches(north=north, south=south, east=east, west=west)
    ]
    return ZonesInBox(zones=matching[:MAX_ZONES], truncated=len(matching) > MAX_ZONES)


async def _zones_from_servais(key: zone_cache.BoxKey) -> list[_ZoneWithBox] | None:
    """One call to servAIS for a snapped box. `None` is «no lo sé», never «no hay».

    The failure is swallowed here and reported as `None` rather than raised,
    exactly as before — but it is now the ONLY thing this `except` covers, which is
    the trap CLAUDE.md wrote down about the forecast: a closed failure wider than
    the failure it was written for swallowed a 429 and served it as «no lo sabemos».
    The rate limit does not pass through here at all.
    """
    north, south, east, west = zone_cache.degrees(key)
    params = {
        # `esriGeometryEnvelope` and not `esriGeometryPoint`: here nothing is
        # asked about a point, everything a rectangle touches is asked for.
        "geometry": f"{west},{south},{east},{north}",
        "geometryType": "esriGeometryEnvelope",
        "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "*",
        "returnGeometry": "true",
        # Without this servAIS projects to Web Mercator and the
        # metres-from-the-origin drawn as degrees land in the Gulf of Guinea.
        "outSR": 4326,
        "f": "json",
    }
    try:
        async with httpx2.AsyncClient(timeout=12) as client:
            response = await client.get(ENAIRE_ZONES_URL, params=params)
            response.raise_for_status()
            payload = response.json()
    except Exception:
        log.warning("public_zones_upstream_failed", box=list(key))
        return None
    parsed, features = _parse_zones(payload)
    log.info(
        "public_zones_upstream",
        box=list(key),
        zones=len(parsed),
        features=features,
        vertices=sum(held.vertices for held in parsed),
    )
    return parsed


@router.get("/public/zones", response_model=ZonesInBox)
async def zones_in_box(
    response: Response,
    session: DbSession,
    north: float = Query(ge=-90, le=90),
    south: float = Query(ge=-90, le=90),
    east: float = Query(ge=-180, le=180),
    west: float = Query(ge=-180, le=180),
    locale: str = DEFAULT_LOCALE,
) -> ZonesInBox:
    """The published UAS zones over a viewport, for the PUBLIC map.

    ## The order of the three steps is the whole of carril D1

    1. **The cache first** (`zone_cache.py`). A repeated viewport never reaches
       ENAIRE and never touches the traffic light either: an answer that does not
       leave this process costs nobody anything, and charging it against a cap
       would refuse people for work that was not done.
    2. **The traffic light second, and only on a miss.** What the bucket counts is
       therefore the OUTBOUND call, which is the thing being bounded — see
       `ZONES_ENAIRE_PER_MINUTE`. Swapping steps 1 and 2, or removing the cache,
       turns it into a cap on requests and `test_public_zones_cache.py` goes red.
    3. **The fetch last**, of the SNAPPED box, so the answer that lands in the
       cache is the one the next viewport nearby will be able to reuse.

    ## Past the cap it DEGRADES, in the two ways the map already understands

    Never a 429: a global cut on the public map is this product's off switch handed
    to whoever wants to press it, which is the argument `NO_LIMIT_WITH_REASON` has
    carried since #88. So the answer is the last known one for that box when there
    is one — real ENAIRE polygons carrying ENAIRE's own date — and `available:
    false` when there is not, which the map paints as «no lo sé» and never as «no
    hay zonas». `Retry-After` rides on that 200 because it is true and because the
    day a client wants to back off politely, it is the only thing here that says
    when to come back.

    ## `locale` is a query parameter, and it closes an asymmetry rather than
    adding a feature (wave 82, lane c)

    This route has exactly ONE refusal — `map_query.area_too_wide` — and until
    today it was written in `DEFAULT_LOCALE` **because the route carries no
    principal**, which is true and was never a reason. Its sister
    `GET /v1/public/spots` has no principal either and has taken `locale` as a
    query parameter since #226, under the rule appendix F5 states in capitals: **a
    public surface takes its language from the PAGE and never from
    `Accept-Language`.** Two sessionless public routes answering the same kind of
    caller in two different languages is one rule with two implementations, which
    is the shape of drift and not of a decision.

    **`route_locale` and not `resolve`**, so anything we do not serve folds to
    Spanish IN SILENCE. What arrives here is a query string on an unauthenticated
    address, i.e. attacker-controllable, and a line per unknown value would be a
    knob for filling the error log — `language.route_locale` argues it in full and
    `routes/spots.py::public_spots` already relies on it.

    **The CACHE KEY does not include it, and that is the half worth pinning.** The
    payload is ENAIRE's geometry, which has no language in it: only the refusal's
    words differ, and the refusal happens BEFORE the cache is consulted. A locale
    in `zone_cache.snap` would multiply every entry of a memory-bounded cache by
    the number of languages to store byte-identical answers, i.e. it would halve
    the hit rate the three-step order exists to produce.
    """
    if north - south > MAX_ZONE_BBOX_DEGREES or east - west > MAX_ZONE_BBOX_DEGREES:
        # Refused before anything is snapped, cached or counted, which is why the
        # locale can travel on this route without ever reaching `zone_cache`.
        raise InvalidMapQuery(
            refusal("map_query.area_too_wide", route_locale(locale)),
            code="map_query.area_too_wide",
        )

    read = await zones_for_box(session, north=north, south=south, east=east, west=west)
    if read.retry_after is not None:
        response.headers["Retry-After"] = str(read.retry_after)
    if read.zones is None:
        return ZonesInBox(available=False)
    return _answer(read.zones, north=north, south=south, east=east, west=west)


@dataclass(frozen=True)
class BoxRead:
    """What the cache and servAIS know about a box, before it is cut to a viewport.

    `zones` is the cached SUPERSET for the snapped cell (callers filter it with
    `_ZoneWithBox.touches`), or `None` when there is nothing to serve — which is
    «no lo sé», never «no hay zonas». `stale` says the answer is the last known one
    because a brake is on or servAIS failed; `retry_after` rides with a brake.
    """

    zones: list[_ZoneWithBox] | None
    stale: bool = False
    #: `rate_limited` or `enaire_unavailable` when the answer is stale or missing.
    reason: str | None = None
    retry_after: int | None = None


async def zones_for_box(
    session: AsyncSession, *, north: float, south: float, east: float, west: float
) -> BoxRead:
    """The cache first, the traffic light second, servAIS last — the three steps
    of `zones_in_box`, which was their only caller until the shoot's 3D view
    (#292) needed the same zones for the same reasons and the same brakes.

    Moved here whole rather than copied: a second copy of this order is exactly
    what `test_public_zones_cache.py` exists to catch drifting.
    """
    key = zone_cache.snap(north=north, south=south, east=east, west=west)
    now = monotonic()
    held = zone_cache.ZONES.look_up(key, now=now)
    if held is not None and held.is_fresh(now):
        # DEBUG because this is the ordinary case and the volume of a public map
        # would drown the log — the same reason `observability.py` puts the
        # cluster probes there. What is written at INFO is the miss, which is the
        # line that says how often ENAIRE is really being asked.
        log.debug(
            "public_zones_cache_hit",
            box=list(key),
            age_s=round(held.age_s(now)),
            zones=len(held.zones),
        )
        return BoxRead(zones=held.zones)

    for limit in (ZONES_ENAIRE_PER_MINUTE, ZONES_ENAIRE_PER_HOUR):
        mark = await hit_limit(session, limit)
        if not mark.exceeded:
            continue
        note_excess(mark)
        if held is not None:
            log.warning("public_zones_served_stale", box=list(key), limit=limit.prefix)
            return BoxRead(
                zones=held.zones,
                stale=True,
                reason="rate_limited",
                retry_after=mark.reset_seconds,
            )
        return BoxRead(zones=None, reason="rate_limited", retry_after=mark.reset_seconds)

    fetched = await _zones_from_servais(key)
    if fetched is None:
        # Fails towards «no lo sé», never towards «no hay nada» — and towards the
        # last answer ENAIRE gave us when there is one, which is better than both.
        if held is not None:
            log.warning("public_zones_served_stale", box=list(key), limit="upstream")
            return BoxRead(zones=held.zones, stale=True, reason="enaire_unavailable")
        return BoxRead(zones=None, reason="enaire_unavailable")

    zone_cache.ZONES.store(key, fetched, vertices=sum(one.vertices for one in fetched), now=now)
    return BoxRead(zones=fetched)
