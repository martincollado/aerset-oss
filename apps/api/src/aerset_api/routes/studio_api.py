# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's public REST API for third parties (issue #294, open core F4, ADR-067).

Read-only, behind a per-organization key (`aek_…`, `routes/api_keys.py`) and one scope per
resource: `read:shoots`, `read:flights`, `read:fleet`, `read:expirations`. Everything is mounted
under `/v1/studio`.

## How a request is authorized, in order, on EVERY request

`auth.api_key_principal(scope, pace=STUDIO_API_PER_MINUTE)`: the key resolves through
`app_use_api_key` (hash, revoked, expired, minter still a member), its scopes are checked, the
edition is asked for the `api_rest` capability (`get_extensions().entitlements`, nothing cached
here), the tenant context is set so RLS runs as `aerset_app` with the key's tenant, and the
per-key bucket is counted. Nothing in this router can be reached without passing that.

## What it answers

**Allow-listed DTOs, never the ORM row.** Each `*Out` names the fields a third party may read.
Free text a person typed for themselves (`notes`), tracks, storage keys and OCR payloads are not
in them: a new column on a table is therefore NOT published until somebody adds it here.

**Cursor pagination.** `limit` (1-100, default 50) and an opaque `cursor`; the order is a keyset
on `(sort column, id)` so a page never skips or repeats a row when others are written between
calls. `next_cursor` is `null` on the last page.

## Not here

Writes. There is no write scope in the studio API: «draft» endpoints only validate and echo
(`persisted` is always `false`), because a third party that creates rows would fill the book with
shoots nobody reviewed (the argument of `routes/logbook.py`'s importer).

## Who can (issue #186 audit)

**Nobody with a session, and a key per scope.** These routes carry no `CurrentPrincipal` on purpose:
the door is `auth.api_key_principal(scope)`, which refuses anything that is not a studio's `aek_`
key with that scope, asks the edition for `api_rest`, sets the tenant context (so RLS runs as
that studio) and counts the per-key pace. A studio session does not open them and a key opens no
studio route. All of it is read-only (the draft never writes), so there is no role question: the
decision is made once, when an administrator mints the key and picks its scopes.
"""

import base64
import json
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select

from aerset_api.auth import ApiKeyPrincipal, api_key_principal
from aerset_api.deps import DbSession
from aerset_api.refusals import InvalidApiKey
from aerset_api.routes import shoots as shoots_routes
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_domain.api_keys import (
    SCOPE_READ_EXPIRATIONS,
    SCOPE_READ_FLEET,
    SCOPE_READ_FLIGHTS,
    SCOPE_READ_SHOOTS,
)
from aerset_domain.enums import OperationType, ShootStatus
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import (
    Document,
    Equipment,
    Flight,
    Location,
    Project,
    Shoot,
)
from aerset_domain.rate_limits import STUDIO_API_PER_MINUTE

router = APIRouter(prefix="/studio", tags=["studio-api"])

MAX_LIMIT = 100
DEFAULT_LIMIT = 50

ShootsKey = Annotated[
    ApiKeyPrincipal,
    Depends(api_key_principal(SCOPE_READ_SHOOTS, pace=STUDIO_API_PER_MINUTE)),
]
FlightsKey = Annotated[
    ApiKeyPrincipal,
    Depends(api_key_principal(SCOPE_READ_FLIGHTS, pace=STUDIO_API_PER_MINUTE)),
]
FleetKey = Annotated[
    ApiKeyPrincipal,
    Depends(api_key_principal(SCOPE_READ_FLEET, pace=STUDIO_API_PER_MINUTE)),
]
ExpirationsKey = Annotated[
    ApiKeyPrincipal,
    Depends(api_key_principal(SCOPE_READ_EXPIRATIONS, pace=STUDIO_API_PER_MINUTE)),
]

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
Cursor = Annotated[str | None, Query(max_length=300)]


# ---------------------------------------------------------------------------
# Cursor
# ---------------------------------------------------------------------------


def encode_cursor(sort_value: str, row_id: uuid.UUID) -> str:
    raw = json.dumps([sort_value, str(row_id)], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor[V](cursor: str, locale: Any, parse: Callable[[str], V]) -> tuple[V, uuid.UUID]:
    """`(sort value, id)` of a cursor, or a 422: a cursor that does not decode is never read as
    «the first page»."""
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        value, raw_id = json.loads(base64.urlsafe_b64decode(padded.encode()))
        return parse(str(value)), uuid.UUID(str(raw_id))
    except ValueError, TypeError, json.JSONDecodeError:
        raise InvalidApiKey(
            refusal("api_key.cursor_invalid", locale), code="api_key.cursor_invalid"
        ) from None


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None = None


# ---------------------------------------------------------------------------
# Shoots
# ---------------------------------------------------------------------------


class StudioShootOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    location_id: uuid.UUID
    location_name: str | None = None
    lat: float | None = None
    lon: float | None = None
    scheduled_date: date
    start_time: time | None = None
    end_time: time | None = None
    is_night: bool
    status: str
    max_height_m: int | None = None
    operation_type: str | None = None
    created_at: datetime
    updated_at: datetime


def _shoot_out(shoot: Shoot, location: Location | None) -> StudioShootOut:
    return StudioShootOut(
        id=shoot.id,
        project_id=shoot.project_id,
        location_id=shoot.location_id,
        location_name=location.name if location else None,
        lat=location.lat if location else None,
        lon=location.lon if location else None,
        scheduled_date=shoot.scheduled_date,
        start_time=shoot.start_time,
        end_time=shoot.end_time,
        is_night=shoot.is_night,
        status=str(shoot.status),
        max_height_m=shoot.max_height_m,
        operation_type=str(shoot.operation_type) if shoot.operation_type else None,
        created_at=shoot.created_at,
        updated_at=shoot.updated_at,
    )


@router.get("/shoots", response_model=Page[StudioShootOut])
async def list_shoots(
    session: DbSession,
    principal: ShootsKey,
    limit: Limit = DEFAULT_LIMIT,
    cursor: Cursor = None,
    status: ShootStatus | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Page[StudioShootOut]:
    """Shoots, newest date first."""
    stmt = (
        select(Shoot, Location)
        .join(Location, Location.id == Shoot.location_id)
        .where(Shoot.tenant_id == principal.tenant_id)
    )
    if status is not None:
        stmt = stmt.where(Shoot.status == status.value)
    if date_from is not None:
        stmt = stmt.where(Shoot.scheduled_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(Shoot.scheduled_date <= date_to)
    if cursor:
        at, row_id = decode_cursor(cursor, principal.locale, date.fromisoformat)
        stmt = stmt.where(
            or_(
                Shoot.scheduled_date < at,
                and_(Shoot.scheduled_date == at, Shoot.id < row_id),
            )
        )
    rows = (
        await session.execute(
            stmt.order_by(Shoot.scheduled_date.desc(), Shoot.id.desc()).limit(limit + 1)
        )
    ).all()
    more = len(rows) > limit
    rows = rows[:limit]
    items = [_shoot_out(s, loc) for s, loc in rows]
    nxt = (
        encode_cursor(rows[-1][0].scheduled_date.isoformat(), rows[-1][0].id)
        if more and rows
        else None
    )
    return Page[StudioShootOut](items=items, next_cursor=nxt)


@router.get("/shoots/{shoot_id}", response_model=StudioShootOut)
async def get_shoot(
    shoot_id: uuid.UUID, session: DbSession, principal: ShootsKey
) -> StudioShootOut:
    shoot = await get_tenant_owned_or_404(session, Shoot, principal.tenant_id, shoot_id)
    location = await session.get(Location, shoot.location_id)
    return _shoot_out(shoot, location)


@router.get("/shoots/{shoot_id}/viability", response_model=shoots_routes.ShootViabilityOut)
async def get_shoot_viability(
    shoot_id: uuid.UUID, session: DbSession, principal: ShootsKey
) -> shoots_routes.ShootViabilityOut:
    """The same advisory answer the studio's shoot page paints (`shoots.shoot_viability`).

    Called through its own function, so every layer's braking, metering and fail-closed
    behaviour is the one the screens have. `NOTHING_FLAGGED` is never a permission.
    """
    return await shoots_routes.shoot_viability(shoot_id, session, principal)


class DraftShootIn(BaseModel):
    """A shoot somebody WOULD like to plan. Nothing is written."""

    project_id: uuid.UUID
    location_id: uuid.UUID
    scheduled_date: date
    start_time: time | None = None
    end_time: time | None = None
    is_night: bool = False
    max_height_m: int | None = Field(default=None, ge=0, le=500)
    operation_type: OperationType | None = None


class DraftIssue(BaseModel):
    field: str
    code: str


class DraftShootOut(BaseModel):
    persisted: bool = False
    valid: bool
    issues: list[DraftIssue]
    draft: DraftShootIn


@router.post("/shoots/draft", response_model=DraftShootOut)
async def draft_shoot(
    body: DraftShootIn, session: DbSession, principal: ShootsKey
) -> DraftShootOut:
    """Checks a proposed shoot against the studio's data and echoes it. NEVER writes.

    The studio's own `POST /v1/shoots` is the only door that creates one, from a person's
    session. Here the answer is `persisted: false` and a list of issues, so an integration (or
    the studio MCP) can prepare a proposal a human then confirms.
    """
    issues: list[DraftIssue] = []
    project = await session.scalar(
        select(Project.id).where(
            Project.id == body.project_id, Project.tenant_id == principal.tenant_id
        )
    )
    if project is None:
        issues.append(DraftIssue(field="project_id", code="not_found"))
    location = await session.scalar(
        select(Location.id).where(
            Location.id == body.location_id, Location.tenant_id == principal.tenant_id
        )
    )
    if location is None:
        issues.append(DraftIssue(field="location_id", code="not_found"))
    if body.scheduled_date < datetime.now(UTC).date():
        issues.append(DraftIssue(field="scheduled_date", code="in_the_past"))
    if body.start_time and body.end_time and body.end_time <= body.start_time:
        issues.append(DraftIssue(field="end_time", code="before_start"))
    return DraftShootOut(valid=not issues, issues=issues, draft=body)


# ---------------------------------------------------------------------------
# Flights
# ---------------------------------------------------------------------------


class StudioFlightOut(BaseModel):
    id: uuid.UUID
    equipment_id: uuid.UUID
    shoot_id: uuid.UUID | None = None
    flown_on: date
    place: str | None = None
    start_time: time | None = None
    end_time: time | None = None
    duration_min: int
    activity: str | None = None
    pilot_name: str | None = None
    max_altitude_m: int | None = None
    max_distance_m: int | None = None
    created_at: datetime


def _flight_out(f: Flight) -> StudioFlightOut:
    return StudioFlightOut(
        id=f.id,
        equipment_id=f.equipment_id,
        shoot_id=f.shoot_id,
        flown_on=f.flown_on,
        place=f.place,
        start_time=f.start_time,
        end_time=f.end_time,
        duration_min=f.duration_min,
        activity=f.activity,
        pilot_name=f.pilot_name,
        max_altitude_m=f.max_altitude_m,
        max_distance_m=f.max_distance_m,
        created_at=f.created_at,
    )


@router.get("/flights", response_model=Page[StudioFlightOut])
async def list_flights(
    session: DbSession,
    principal: FlightsKey,
    limit: Limit = DEFAULT_LIMIT,
    cursor: Cursor = None,
    date_from: date | None = None,
    date_to: date | None = None,
    equipment_id: uuid.UUID | None = None,
    shoot_id: uuid.UUID | None = None,
) -> Page[StudioFlightOut]:
    """Logged flights, newest first. No track, no notes."""
    stmt = select(Flight).where(Flight.tenant_id == principal.tenant_id)
    if date_from is not None:
        stmt = stmt.where(Flight.flown_on >= date_from)
    if date_to is not None:
        stmt = stmt.where(Flight.flown_on <= date_to)
    if equipment_id is not None:
        stmt = stmt.where(Flight.equipment_id == equipment_id)
    if shoot_id is not None:
        stmt = stmt.where(Flight.shoot_id == shoot_id)
    if cursor:
        at, row_id = decode_cursor(cursor, principal.locale, date.fromisoformat)
        stmt = stmt.where(
            or_(Flight.flown_on < at, and_(Flight.flown_on == at, Flight.id < row_id))
        )
    rows = list(
        (
            await session.execute(
                stmt.order_by(Flight.flown_on.desc(), Flight.id.desc()).limit(limit + 1)
            )
        ).scalars()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    nxt = encode_cursor(rows[-1].flown_on.isoformat(), rows[-1].id) if more and rows else None
    return Page[StudioFlightOut](items=[_flight_out(f) for f in rows], next_cursor=nxt)


# ---------------------------------------------------------------------------
# Fleet
# ---------------------------------------------------------------------------


class FleetItemOut(BaseModel):
    id: uuid.UUID
    category: str
    brand: str | None = None
    model: str
    serial: str | None = None
    weight_g: int | None = None
    eas_class: str | None = None
    status: str
    created_at: datetime


@router.get("/fleet", response_model=Page[FleetItemOut])
async def list_fleet(
    session: DbSession,
    principal: FleetKey,
    limit: Limit = DEFAULT_LIMIT,
    cursor: Cursor = None,
) -> Page[FleetItemOut]:
    """The studio's equipment, oldest first (a stable order for a keyset)."""
    stmt = select(Equipment).where(Equipment.tenant_id == principal.tenant_id)
    if cursor:
        at, row_id = decode_cursor(cursor, principal.locale, datetime.fromisoformat)
        stmt = stmt.where(
            or_(
                Equipment.created_at > at,
                and_(Equipment.created_at == at, Equipment.id > row_id),
            )
        )
    rows = list(
        (
            await session.execute(
                stmt.order_by(Equipment.created_at.asc(), Equipment.id.asc()).limit(limit + 1)
            )
        ).scalars()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    items = [
        FleetItemOut(
            id=e.id,
            category=str(e.category),
            brand=e.brand,
            model=e.model,
            serial=e.serial,
            weight_g=e.weight_g,
            eas_class=e.eas_class,
            status=str(e.status),
            created_at=e.created_at,
        )
        for e in rows
    ]
    nxt = encode_cursor(rows[-1].created_at.isoformat(), rows[-1].id) if more and rows else None
    return Page[FleetItemOut](items=items, next_cursor=nxt)


# ---------------------------------------------------------------------------
# Expirations
# ---------------------------------------------------------------------------


class ExpirationOut(BaseModel):
    document_id: uuid.UUID
    category: str
    kind: str
    title: str
    equipment_id: uuid.UUID | None = None
    crew_member_id: uuid.UUID | None = None
    expires_on: date
    days_left: int
    confirmed: bool


@router.get("/expirations", response_model=Page[ExpirationOut])
async def list_expirations(
    session: DbSession,
    principal: ExpirationsKey,
    limit: Limit = DEFAULT_LIMIT,
    cursor: Cursor = None,
    within_days: Annotated[int, Query(ge=0, le=365)] = 90,
    include_expired: bool = False,
) -> Page[ExpirationOut]:
    """Documents that expire inside `within_days`, soonest first.

    Only the metadata: no file, no OCR payload, no holder's name. `confirmed` says whether the
    date was verified by a person or is still a reading suggestion.
    """
    today = datetime.now(UTC).date()
    stmt = select(Document).where(
        Document.tenant_id == principal.tenant_id,
        Document.expires_on.is_not(None),
        Document.expires_on <= today + timedelta(days=within_days),
    )
    if not include_expired:
        stmt = stmt.where(Document.expires_on >= today)
    if cursor:
        at, row_id = decode_cursor(cursor, principal.locale, date.fromisoformat)
        stmt = stmt.where(
            or_(Document.expires_on > at, and_(Document.expires_on == at, Document.id > row_id))
        )
    rows = list(
        (
            await session.execute(
                stmt.order_by(Document.expires_on.asc(), Document.id.asc()).limit(limit + 1)
            )
        ).scalars()
    )
    more = len(rows) > limit
    # The query keeps only documents with a date; the explicit check is for the type checker.
    items: list[ExpirationOut] = []
    last: tuple[date, uuid.UUID] | None = None
    for d in rows[:limit]:
        due = d.expires_on
        if due is None:
            continue
        last = (due, d.id)
        items.append(
            ExpirationOut(
                document_id=d.id,
                category=d.category,
                kind=d.kind,
                title=d.title,
                equipment_id=d.equipment_id,
                crew_member_id=d.crew_member_id,
                expires_on=due,
                days_left=(due - today).days,
                confirmed=d.confirmed,
            )
        )
    nxt = encode_cursor(last[0].isoformat(), last[1]) if more and last else None
    return Page[ExpirationOut](items=items, next_cursor=nxt)
