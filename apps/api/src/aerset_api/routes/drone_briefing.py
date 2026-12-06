# SPDX-License-Identifier: AGPL-3.0-or-later
"""The drone briefing of a point and a date, for a third party (issue #585).

`GET /v1/drones/briefing?lat=…&lon=…&date=YYYY-MM-DD` with a studio's read-only
API key (`Authorization: Bearer aek_…`, scope `drones:read`). Its first caller
is Lightwake's server (its ADR-047). No shoot is created and nothing is written
but the usage row that counts against the studio's monthly cap.

## It is the studio's own lookups, composed — not a second implementation

Each section is the very function a studio route runs, called with every
argument spelled out (a FastAPI handler called bare would receive the `Query`
objects of its defaults):

- `requirements` — `public_regulation.flight_requirements`: the permit engine
  over the global catalogue, the UAS zones it judged against, the protected
  areas and the nearest aerodrome. The same engine the shoot sheet runs.
- `airspace` — `geo.airspace`: the UAS zones and the NOTAMs over the point,
  narrowed to that date, plus the radio frequencies.
- `weather` — `geo.weather`: the forecast and the verdict of THAT day.
- `aerodromes` — `geo.aerodromes`: the airfields within 30 km, nearest first.

**No language model is called on this path, on any plan.** The shoot's own
«briefing» is a generated text over the corpus; what a third party gets is the
data that text is written from, each figure with its source and its date.
Rule F6 and the constitution's first principle: the engine decides WHAT, and a
legal deadline is never decided by a model.

## Each section can fail on its own, and says so

`available: false` and never an empty list read as «nothing here». A section
that raised comes back `null` (`reason="unavailable"`); one whose provider
answered with nothing, or a date beyond the forecast, comes back present with
empty lists and its reason in `sections` — the caller reads `sections`, never
the length of a list. The four run ONE AFTER THE OTHER — an `AsyncSession` cannot serve
two queries at once, and `public_regulation.py` measured what a `gather` there
does (a field silently `None` for ever). Each runs inside a SAVEPOINT so that a
failed statement in one does not poison the transaction for the next.

## Versioned

The path carries the major version (`/v1/`) and every response carries
`schema_version` (`aerset_domain.api_keys.BRIEFING_SCHEMA_VERSION`): a field
added keeps the date, a field that changes meaning or leaves gets a new one.
The contract is documented in `docs/api/briefing-de-dron.md`.

## Who can (issue #186 audit)

**A third party's server holding one of the studio's read-only API keys, and
nobody else.** There is no `CurrentPrincipal` here on purpose: a studio session
does not open this route (the studio has the shoot sheet), and an API key does
not open any studio route (`auth.current_principal` refuses `aek_` by shape).
The door is `auth.api_key_principal(SCOPE_DRONES_READ)`, which checks the scope,
sets the tenant context, and applies the per-key pace; the monthly cap per
studio is checked here, before the work, and recorded after it succeeds.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from aerset_api.auth import ApiKeyPrincipal, api_key_principal, set_tenant_context
from aerset_api.deps import DbSession
from aerset_api.refusals import InvalidBriefing
from aerset_api.routes.geo import (
    AerodromeLookup,
    AirspaceLookup,
    WeatherForecast,
    aerodromes,
    airspace,
    weather,
)
from aerset_api.routes.public_regulation import (
    DISCLAIMER,
    FlightRequirements,
    flight_requirements,
)
from aerset_api.tenancy import DRONE_BRIEFING, enforce_drone_briefing, monthly_usage, record_usage
from aerset_domain.api_keys import BRIEFING_SCHEMA_VERSION, SCOPE_DRONES_READ
from aerset_domain.enums import Environment
from aerset_domain.messages import refusal
from aerset_domain.scene3d import OPEN_CATEGORY_CEILING_M

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/drones", tags=["drones"])

#: How far ahead a briefing may be asked for. The catalogue's longest lead time
#: is 30 days and the forecast reaches 16; a year is room for planning without
#: inviting a caller to walk the calendar.
MAX_DAYS_AHEAD = 365

#: The radius the aerodrome section looks within, the studio route's default.
AERODROME_RADIUS_KM = 30.0

#: The environment assumed when the caller does not say one. URBAN, because it
#: is the side that DEMANDS more (an operation near people), and this product
#: fails closed: telling somebody less paperwork is demanded than really is, is
#: the failure with the real downside. The response says which one was assumed.
DEFAULT_ENVIRONMENT = Environment.URBAN

KeyPrincipal = Annotated[ApiKeyPrincipal, Depends(api_key_principal(SCOPE_DRONES_READ))]


class SectionStatus(BaseModel):
    available: bool
    #: Why not, when it is not: a short, stable word for a program to branch on.
    reason: str | None = None


class BriefingQuota(BaseModel):
    """The studio's monthly briefings by API key, after this one."""

    used: int
    limit: int | None


class DroneBriefing(BaseModel):
    schema_version: str = BRIEFING_SCHEMA_VERSION
    lat: float
    lon: float
    for_date: date = Field(serialization_alias="date")
    height_m: int
    environment: Environment
    #: `True` when `environment` was not given and the restrictive default was
    #: used. A program showing this should say so.
    environment_assumed: bool
    requirements: FlightRequirements | None = None
    airspace: AirspaceLookup | None = None
    weather: WeatherForecast | None = None
    aerodromes: AerodromeLookup | None = None
    sections: dict[str, SectionStatus]
    quota: BriefingQuota
    #: The provider of each section, as each one credits it.
    sources: list[str]
    disclaimer: str = DISCLAIMER
    checked_at: datetime


def _only_that_day(forecast: WeatherForecast, day: str) -> WeatherForecast:
    """The forecast of the requested day, its hours and its verdict — not the fortnight."""
    return forecast.model_copy(
        update={
            "days": [d for d in forecast.days if d.date == day],
            "hours": [h for h in forecast.hours if h.date == day],
        }
    )


@router.get("/briefing", response_model=DroneBriefing, response_model_by_alias=True)
async def drone_briefing(
    session: DbSession,
    principal: KeyPrincipal,
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
    for_date: Annotated[
        date | None,
        Query(alias="date", description="The planned date (YYYY-MM-DD). Defaults to today."),
    ] = None,
    height_m: int = Query(
        default=OPEN_CATEGORY_CEILING_M,
        ge=1,
        le=OPEN_CATEGORY_CEILING_M,
        description="Planned height above ground, metres. Defaults to the 120 m ceiling.",
    ),
    environment: Environment | None = None,
) -> DroneBriefing:
    """Everything the studio's sources say about flying a drone here on that day.

    Advice with its sources, never a permission: see `disclaimer`.
    """
    today = datetime.now(UTC).date()
    when = for_date or today
    if not (today - timedelta(days=1) <= when <= today + timedelta(days=MAX_DAYS_AHEAD)):
        raise InvalidBriefing(
            refusal("briefing.date_out_of_range", principal.locale, days=MAX_DAYS_AHEAD),
            code="briefing.date_out_of_range",
        )
    now = datetime.now(UTC)
    limit = await enforce_drone_briefing(session, principal.tenant_id, now, locale=principal.locale)

    env = environment or DEFAULT_ENVIRONMENT
    day = when.isoformat()
    sections: dict[str, SectionStatus] = {}
    results: dict[str, Any] = {}

    async def _section(name: str, call) -> None:
        try:
            async with session.begin_nested():
                results[name] = await call()
        except Exception as exc:
            await set_tenant_context(session, principal.tenant_id)
            log.warning(
                "drone_briefing_section_failed",
                section=name,
                error=type(exc).__name__,
                exc_info=True,
            )
            results[name] = None
            sections[name] = SectionStatus(available=False, reason="unavailable")
            return
        # The studio's lookups are not all tenant-scoped: `flight_requirements`
        # judges against the GLOBAL catalogue and clears `app.tenant_id` on
        # purpose (`public_regulation.public_rules`). A released SAVEPOINT keeps
        # that `set_config`, so without this line every section after it — and
        # the usage row — ran with no tenant and RLS refused their writes.
        await set_tenant_context(session, principal.tenant_id)
        available = getattr(results[name], "available", True)
        sections[name] = SectionStatus(
            available=bool(available), reason=None if available else "provider_unavailable"
        )

    await _section(
        "requirements",
        lambda: flight_requirements(
            session,
            lat=lat,
            lon=lon,
            for_date=when,
            drone_weight_g=None,
            class_marking=None,
            night=False,
            environment=env,
            height_m=height_m,
        ),
    )
    await _section(
        "airspace",
        lambda: airspace(
            lat,
            lon,
            principal,
            session,
            height_m=height_m,
            date=day,
            start=None,
            end=None,
            geometry=False,
        ),
    )
    await _section(
        "weather",
        lambda: weather(
            lat,
            lon,
            principal,
            session,
            days=16,
            date=day,
            start=None,
            end=None,
            shoot_id=None,
            model=None,
            height_m=float(height_m),
        ),
    )
    await _section(
        "aerodromes",
        lambda: aerodromes(lat, lon, principal, session, radius_km=AERODROME_RADIUS_KM, limit=6),
    )

    requirements = results.get("requirements")
    if requirements is not None and not requirements.zones_available:
        sections["requirements"] = SectionStatus(available=True, reason="zones_unavailable")
    forecast = results.get("weather")
    if forecast is not None:
        forecast = _only_that_day(forecast, day)
        if forecast.available and not forecast.days:
            # Beyond what the provider forecasts: an answer, not a fault. Only
            # when the provider DID answer: an outage is also `days=[]`, and it
            # keeps its `provider_unavailable`.
            sections["weather"] = SectionStatus(available=False, reason="beyond_forecast_horizon")

    # A briefing where nothing answered is not charged: the studio's monthly
    # allowance pays for data, and an all-`unavailable` response carries none.
    if any(s.available for s in sections.values()):
        await record_usage(session, principal.tenant_id, DRONE_BRIEFING)
    used = await monthly_usage(session, principal.tenant_id, DRONE_BRIEFING, now)

    sources = [
        s
        for s in (
            getattr(requirements, "attribution", None),
            getattr(results.get("airspace"), "attribution", None),
            getattr(forecast, "attribution", None),
            getattr(results.get("aerodromes"), "attribution", None),
        )
        if s
    ]
    log.info(
        "drone_briefing_served",
        sections={k: v.available for k, v in sections.items()},
        # Not `api_key_id`: the log redacts any field named like a credential,
        # and a redacted id says nothing. The id is not a secret; the hash is.
        issued_ref=principal.api_key_id,
    )
    return DroneBriefing(
        lat=lat,
        lon=lon,
        for_date=when,
        height_m=height_m,
        environment=env,
        environment_assumed=environment is None,
        requirements=requirements,
        airspace=results.get("airspace"),
        weather=forecast,
        aerodromes=results.get("aerodromes"),
        sections=sections,
        quota=BriefingQuota(used=used, limit=limit),
        sources=list(dict.fromkeys(sources)),
        checked_at=now,
    )
