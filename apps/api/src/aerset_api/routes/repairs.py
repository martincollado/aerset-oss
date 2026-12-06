# SPDX-License-Identifier: AGPL-3.0-or-later
"""The repair record (issue #113, migration 0072, ADR-034).

The MAINTENANCE book already existed: it is the preventive plan. This is the
other thing —what actually broke— and they are two different things: maintenance
is planned, a breakdown happens. It hangs off the whole of `equipment` and not
just the aircraft, because a swollen battery is exactly what has to be recorded.

## What relation this has with the next service threshold

None automatic, and that is the decision. `GET /equipment/{id}/hours` decides
`service_due` by reading the LAST row of `maintenance_logs`; this route does not
write there. Changing a broken propeller is not the 100-hour service, and a
counter that resets with any repair silences a service that was actually due —a
failure nobody sees, because what is missing is a warning that never arrives.

What does exist is the opposite case: the workshop that takes the breakdown as
the chance to do the scheduled service. That is recorded as what it is —a
service— and carries `maintenance_logs.repair_id` saying which breakdown it came
out of. **What moves the threshold is still `maintenance_logs`, a single
writer.** And the equipment screen closes the gap from the other side: with a
service pending and a repair closed AFTER the last recorded service, it ASKS
whether that one included it, instead of deciding on its own.

## What it does NOT write

Neither `weight_g` nor `eas_class`. The permit engine reads them and they have a
single writer —`routes/equipment.py`, which also DERIVES `specs_source` and never
accepts it from a body—. `affects_specs` is the checkbox that says «esto cambió
el peso o el marcado», and what it does is send you to correct it in the place
where `specs_source` drops to `USER`. A repair that wrote those two numbers would
be a second path to a legal verdict with the provenance computed by whoever does
not compute it.

Nor does it write `equipment.status`. See `Equipment.open_repairs`.

## What is left OUT, with its reason

**Attaching the invoice or the workshop report to the document store.** It is in
the issue's prose and not in its «hecho cuando» list, and what it costs is not
the column: `DocumentCategory` has two folders —`PILOT` and `FLIGHT_PERMIT`— and
a workshop invoice is neither of the two. Putting it in one of them would mean
filing it under `FLIGHT_PERMIT/OTHER`, which **backs `PROTECTED_AREA_AUTH` in
`dossier.DOCUMENTS_BY_RULE`**: an invoice uploaded there would record as supplied
an authorisation over a protected area that nobody holds, which is literally the
bug issue #82 fixed. And opening new vocabulary is not free: that same issue
measured the OCR prompt going from 197 to 733 tokens when it learned to classify,
and left it written that whoever adds a value measures that number again.
Meanwhile what is stored is the report's REFERENCE (`invoice_ref`), which is what
is needed to ask the workshop for it.

## Who can (issue #186 audit)

**Any member.** What breaks is recorded by whoever was there when it broke.

"""

import uuid
from datetime import date, datetime

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import selectinload

from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.refusals import InvalidRepair
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_domain.enums import RepairedBy
from aerset_domain.errors import NotFoundError
from aerset_domain.language import Locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import (
    CrewMember,
    Equipment,
    MaintenanceLog,
    Repair,
    RepairPart,
)

router = APIRouter(tags=["repairs"])

#: The column widths of 0072. Written here so that an over-long string is
#: refused with a 422 in Spanish instead of travelling all the way to PostgreSQL
#: and coming back as `StringDataRightTruncationError`, i.e. a 500 (same lesson
#: as `test_portfolio_limits.py`).
TALLER_MAX = 200
INVOICE_REF_MAX = 120
PART_MAX = 200
SERIE_MAX = 100


class RepairPartBase(BaseModel):
    """A part. `part_equipment_id` LINKS it when it is inventory with a record."""

    description: str
    part_equipment_id: uuid.UUID | None = None
    serial: str | None = None


class RepairPartIn(RepairPartBase):
    description: str = Field(min_length=1, max_length=PART_MAX)
    serial: str | None = Field(default=None, max_length=SERIE_MAX)


class RepairPartOut(RepairPartBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    #: DERIVED: the API resolves it by reading the inventory and it is never
    #: sent in a body. It is what allows showing «DJI Mavic 3 · batería» without
    #: the screen having to ask again who that row is.
    part_equipment_name: str | None = None


class RepairBase(BaseModel):
    equipment_id: uuid.UUID
    reported_on: date
    #: NULL = open. That is all the state needed.
    closed_on: date | None = None
    failure: str
    work_done: str | None = None
    repaired_by: RepairedBy = RepairedBy.OPERATOR
    crew_member_id: uuid.UUID | None = None
    workshop: str | None = None
    cost_cents: int | None = None
    invoice_ref: str | None = None
    affects_specs: bool = False
    notes: str | None = None


class RepairIn(RepairBase):
    """What is ACCEPTED. Strict, and only in this direction."""

    failure: str = Field(min_length=1)
    workshop: str | None = Field(default=None, max_length=TALLER_MAX)
    invoice_ref: str | None = Field(default=None, max_length=INVOICE_REF_MAX)
    cost_cents: int | None = Field(default=None, ge=0)
    #: The parts travel with the repair when it is created, because whoever
    #: records a breakdown has in front of them what was changed. Afterwards they
    #: are edited one by one.
    parts: list[RepairPartIn] = []


class RepairOut(RepairBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    parts: list[RepairPartOut] = []
    #: DERIVED, all three. None of them is sent in a body.
    open: bool = True
    equipment_name: str | None = None
    #: The name of the person who did it, resolved from their record. It is
    #: resolved and not stored: a copy survives the deletion of the record.
    crew_member_name: str | None = None


def _name_of(item: Equipment | None) -> str | None:
    return f"{item.brand or ''} {item.model}".strip() if item is not None else None


def _out(row: Repair) -> RepairOut:
    """A repair with everything that has to be shown already resolved.

    The three relationships it reads are `lazy="selectin"` or viewonly loaded by
    the query, so this fires no lazy load — which in asynchronous code would not
    be a slower query, it would be a `MissingGreenlet`.
    """
    out = RepairOut.model_validate(row)
    out.open = row.closed_on is None
    out.equipment_name = _name_of(row.equipment)
    out.crew_member_name = row.member.display_name if row.member is not None else None
    out.parts = []
    for part in sorted(row.parts, key=lambda p: p.description.lower()):
        line = RepairPartOut.model_validate(part)
        line.part_equipment_name = _name_of(part.part_equipment)
        out.parts.append(line)
    return out


_EAGER = (
    selectinload(Repair.parts).selectinload(RepairPart.part_equipment),
    selectinload(Repair.equipment),
    selectinload(Repair.member),
)


async def _load(session: DbSession, tenant_id: str, repair_id: uuid.UUID) -> Repair:
    row = (
        await session.execute(
            select(Repair)
            .options(*_EAGER)
            .where(Repair.id == repair_id, Repair.tenant_id == tenant_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Repair", repair_id)
    return row


async def _validate_who(
    session: DbSession, tenant_id: str, body: RepairBase, *, locale: Locale
) -> None:
    """That the trio `repaired_by` / person / workshop is coherent and this tenant's.

    The `CHECK` of 0072 imposes the same thing in the database, in both
    directions, and this exists so that the message is a sentence in Spanish
    instead of an `IntegrityError`. Both layers stay: the one here is the
    treatment, the one in the database is the guarantee — and without it a new
    path could skip it.
    """
    if body.repaired_by == RepairedBy.CREW:
        if body.crew_member_id is None:
            raise InvalidRepair(
                refusal("repair.crew_member_required", locale),
                code="repair.crew_member_required",
            )
        await get_tenant_owned_or_404(session, CrewMember, tenant_id, body.crew_member_id)
    elif body.crew_member_id is not None:
        raise InvalidRepair(
            refusal("repair.crew_member_without_crew", locale),
            code="repair.crew_member_without_crew",
        )
    if body.repaired_by == RepairedBy.WORKSHOP:
        if not (body.workshop or "").strip():
            raise InvalidRepair(
                refusal("repair.workshop_required", locale), code="repair.workshop_required"
            )
    elif (body.workshop or "").strip():
        raise InvalidRepair(
            refusal("repair.workshop_without_workshop", locale),
            code="repair.workshop_without_workshop",
        )
    if body.closed_on is not None and body.closed_on < body.reported_on:
        raise InvalidRepair(
            refusal("repair.closed_before_reported", locale),
            code="repair.closed_before_reported",
        )


async def _validate_part(session: DbSession, tenant_id: str, part: RepairPartIn) -> None:
    if part.part_equipment_id is not None:
        await get_tenant_owned_or_404(session, Equipment, tenant_id, part.part_equipment_id)


@router.get("/repairs", response_model=list[RepairOut])
async def list_repairs(
    session: DbSession,
    principal: CurrentPrincipal,
    equipment_id: uuid.UUID | None = None,
    open: bool | None = None,
) -> list[RepairOut]:
    """The history. `?open=true` is what the studio asks for before a shoot.

    Order: the open ones first —which is what has to be looked at today— and
    within each half by descending date. A list of breakdowns ordered by date
    alone buries the unclosed one as soon as there is any history.
    """
    q = select(Repair).options(*_EAGER).where(Repair.tenant_id == principal.tenant_id)
    if equipment_id is not None:
        q = q.where(Repair.equipment_id == equipment_id)
    if open is True:
        q = q.where(Repair.closed_on.is_(None))
    elif open is False:
        q = q.where(Repair.closed_on.is_not(None))
    rows = (
        await session.execute(
            q.order_by(
                Repair.closed_on.is_not(None), Repair.reported_on.desc(), Repair.created_at.desc()
            )
        )
    ).scalars()
    return [_out(r) for r in rows]


@router.get("/equipment/{equipment_id}/repairs", response_model=list[RepairOut])
async def list_equipment_repairs(
    equipment_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[RepairOut]:
    """The full history of ONE device, which is the issue's second point."""
    await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, equipment_id)
    return await list_repairs(session, principal, equipment_id=equipment_id)


@router.post("/repairs", response_model=RepairOut, status_code=201)
async def create_repair(
    body: RepairIn, session: DbSession, principal: CurrentPrincipal
) -> RepairOut:
    """Record a breakdown.

    **No plan gate and no quota**, just like the flight log and the maintenance
    book: charging for recording what broke pushes people not to record it, and
    that is exactly what gets shown when there is an investigation. Besides, the
    cap on how big this can get already exists and is called `equipment` — a
    repair hangs off a device, so a second quota would charge twice for the same
    thing under two names, which is #114's argument. There is no model, no third
    party and no bucket: there is no spend to protect anyone from.
    """
    await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, body.equipment_id)
    await _validate_who(session, principal.tenant_id, body, locale=principal.locale)
    for part in body.parts:
        await _validate_part(session, principal.tenant_id, part)

    row = Repair(
        tenant_id=principal.tenant_id,
        created_by=principal.user_id,
        **body.model_dump(exclude={"parts"}),
    )
    session.add(row)
    await session.flush()
    for part in body.parts:
        session.add(
            RepairPart(tenant_id=principal.tenant_id, repair_id=row.id, **part.model_dump())
        )
    await session.flush()
    return _out(await _load(session, principal.tenant_id, row.id))


@router.get("/repairs/{repair_id}", response_model=RepairOut)
async def get_repair(
    repair_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> RepairOut:
    return _out(await _load(session, principal.tenant_id, repair_id))


@router.patch("/repairs/{repair_id}", response_model=RepairOut)
async def update_repair(
    repair_id: uuid.UUID, body: RepairIn, session: DbSession, principal: CurrentPrincipal
) -> RepairOut:
    """Correct a repair. The body carries the whole repair.

    **The parts do NOT travel here**, and it is the same rule as `update_flight`:
    the correction form does not have them in front of it, so if they travelled
    in this body, fixing a typo in the date would wipe the entire list of what
    was changed. They are added and removed one by one through their own route.
    """
    row = await _load(session, principal.tenant_id, repair_id)
    await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, body.equipment_id)
    await _validate_who(session, principal.tenant_id, body, locale=principal.locale)
    for key, value in body.model_dump(exclude={"parts"}).items():
        setattr(row, key, value)
    await session.flush()
    return _out(await _load(session, principal.tenant_id, repair_id))


class RepairCloseIn(BaseModel):
    #: From when it can fly again.
    closed_on: date


@router.post("/repairs/{repair_id}/close", response_model=RepairOut)
async def close_repair(
    repair_id: uuid.UUID, body: RepairCloseIn, session: DbSession, principal: CurrentPrincipal
) -> RepairOut:
    """Put the device back into service.

    Its own route and not a `PATCH` with the whole body, because it is a
    different ACT from editing: it is the one that removes the «no lo metas en un
    rodaje» warning. A button that had to resend the entire breakdown in order to
    close it can silently rewrite what failed with whatever was on the screen at
    that moment.

    Reopening IS an edit and goes through the `PATCH`: breaking again is a new
    breakdown, and reopening the old one is correcting a closure made by mistake.
    """
    row = await _load(session, principal.tenant_id, repair_id)
    if body.closed_on < row.reported_on:
        # The SAME rule as in `_validate_who`, so it comes out of the same
        # catalogue entry — see `SHARED_ON_PURPOSE`. Closing is a different ACT
        # from editing (this route exists for exactly that reason), and a second
        # key would say that a date before the breakdown means two different
        # things depending on which button reached it.
        raise InvalidRepair(
            refusal("repair.closed_before_reported", principal.locale),
            code="repair.closed_before_reported",
        )
    row.closed_on = body.closed_on
    await session.flush()
    return _out(await _load(session, principal.tenant_id, repair_id))


@router.post("/repairs/{repair_id}/parts", response_model=RepairOut, status_code=201)
async def add_repair_part(
    repair_id: uuid.UUID, body: RepairPartIn, session: DbSession, principal: CurrentPrincipal
) -> RepairOut:
    await _load(session, principal.tenant_id, repair_id)
    await _validate_part(session, principal.tenant_id, body)
    session.add(RepairPart(tenant_id=principal.tenant_id, repair_id=repair_id, **body.model_dump()))
    await session.flush()
    return _out(await _load(session, principal.tenant_id, repair_id))


@router.delete("/repairs/{repair_id}/parts/{part_id}", status_code=204)
async def delete_repair_part(
    repair_id: uuid.UUID, part_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    row = (
        await session.execute(
            select(RepairPart).where(
                RepairPart.id == part_id,
                RepairPart.repair_id == repair_id,
                RepairPart.tenant_id == principal.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("RepairPart", part_id)
    await session.delete(row)


@router.delete("/repairs/{repair_id}", status_code=204)
async def delete_repair(
    repair_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Hard delete, with the parts behind it (`CASCADE` from 0072).

    What is NOT deleted is the service that came out of this breakdown: the
    service was done, and deleting the breakdown report does not undo it. The
    reference is UNTIED —`repair_id` to NULL— and the maintenance row keeps its
    threshold, which is the number that moves the panel. It goes before the
    `DELETE` on purpose: the FK is `NO ACTION`, so the other way round this would
    be an `IntegrityError`, i.e. a 500 on a screen that does not talk about
    maintenance.
    """
    row = await _load(session, principal.tenant_id, repair_id)
    await session.execute(
        update(MaintenanceLog)
        .where(
            MaintenanceLog.tenant_id == principal.tenant_id,
            MaintenanceLog.repair_id == repair_id,
        )
        .values(repair_id=None)
    )
    await session.delete(row)


async def count_repairs_by_person(session: DbSession, tenant_id: str, member_id: uuid.UUID) -> int:
    """How many repairs carry this person's name.

    It lives here and `routes/crew.py` calls it, because the deletion brake
    belongs there and the datum belongs here. Without this brake, deleting a
    record with repairs in that person's name would blow up against the
    `NO ACTION` FK with a 500 on a screen that does not talk about repairs —
    which is exactly the trap 0065 measured.
    """
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(Repair)
                .where(Repair.tenant_id == tenant_id, Repair.crew_member_id == member_id)
            )
        ).scalar_one()
    )


async def unlink_person(session: DbSession, tenant_id: str, member_id: uuid.UUID) -> None:
    """Take the name off their repairs, leaving them as the operator's.

    What is suppressed is WHOSE the name was; the breakdown happened all the same
    and its report stays. `repaired_by` goes back to `OPERATOR` in the same
    statement because the `CHECK` of 0072 does not admit a `CREW` with no person
    — the two columns are a single assertion.
    """
    await session.execute(
        update(Repair)
        .where(Repair.tenant_id == tenant_id, Repair.crew_member_id == member_id)
        .values(crew_member_id=None, repaired_by=RepairedBy.OPERATOR)
    )


async def count_parts_of_equipment(
    session: DbSession, tenant_id: str, equipment_id: uuid.UUID
) -> int:
    """In how many repairs this device is recorded as a replaced part.

    Same reason as above: the FK of `repair_parts` is `NO ACTION`, so without
    this brake deleting a battery recorded as a part would be a 500.
    """
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(RepairPart)
                .where(
                    RepairPart.tenant_id == tenant_id,
                    RepairPart.part_equipment_id == equipment_id,
                )
            )
        ).scalar_one()
    )
