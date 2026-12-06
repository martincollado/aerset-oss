# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shoots: the studio's unit of work and what the engine evaluates.

A shoot brings together date, place, equipment and crew, and out of that comes
what the permit engine decides is needed. Ordinary tenant data: RLS by
`tenant_id`.

## Who can (issue #186 audit)

**Any member.** It is the day's work, and on top of that it is the critical
path: a pilot who cannot create tomorrow's shoot cannot use the product.
"""

import contextlib
import dataclasses
import time as _time
import uuid
from datetime import UTC, date, datetime, time
from types import MappingProxyType
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from aerset_api import geomagnetic as kp_source
from aerset_api import rule_titles, webhook_events
from aerset_api.auth import CurrentPrincipal
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.documents.available import all_available, named_aircraft
from aerset_api.dossier import Context, CrewOnShoot, ZoneOnPaper, compose, prepare_annexes
from aerset_api.ratelimit import RateExceeded
from aerset_api.refusals import InvalidShoot, ShootConflict
from aerset_api.routes import buildings as buildings_routes
from aerset_api.routes import geo as geo_routes
from aerset_api.routes._helpers import get_tenant_owned_or_404, operator_display_name
from aerset_api.routes.equipment import EquipmentOut

# The location's assessment, IMPORTED and never re-derived (wave 65c). `_assess`
# is the one crossing of a location's areas against what is published over them,
# and it is what `GET /v1/locations/{id}/assessment` serves — a second query here
# would be a second answer to the same question, drifting apart in silence. There
# is no cycle: `locations.py` imports nothing from this module.
from aerset_api.routes.locations import LocationAssessmentOut, _assess
from aerset_api.routes.preflight_video import preflight_on_paper
from aerset_api.services import build_context, evaluate_shoot, resolve_rules
from aerset_api.tenancy import enforce_shoot_quota
from aerset_api.voice_notes import forget_voice_notes, voice_note_keys
from aerset_domain import gnss as gnss_domain
from aerset_domain import mobile_coverage
from aerset_domain import viability as vb
from aerset_domain.checklists import base_line_label
from aerset_domain.dossier import ShootPilot, build_plan
from aerset_domain.entitlements import FORECAST_DAYS_EXTENDED
from aerset_domain.enums import (
    DRONE_CATEGORIES,
    ChecklistSection,
    ChecklistState,
    CrewRole,
    EquipmentStatus,
    OperationType,
    PermitRequestStatus,
    ShootStatus,
    SpecSource,
)
from aerset_domain.errors import NotFoundError
from aerset_domain.language import Locale
from aerset_domain.messages import equipment_warning_messages, refusal
from aerset_domain.mobile_coverage import ConnectivityNeed, CoverageObserved
from aerset_domain.on_record import RecordedProcedure, what_is_on_record
from aerset_domain.permits.engine import describe_facts, evaluate, unverified_facts
from aerset_domain.persistence.models import (
    ChecklistItem,
    ChecklistOrigin,
    CrewMember,
    Document,
    Equipment,
    FlightOperator,
    Location,
    PermitRequest,
    Project,
    Shoot,
    ShootCrew,
    TenantSettings,
)
from aerset_domain.persistence.storage import KIND_DOSSIER, build_key, get_storage
from aerset_domain.regime import CitedRegime, cited_regime
from aerset_domain.viability_notes import reason_sentence
from aerset_domain.webhooks import EVENT_SHOOT_UPDATED

log = structlog.get_logger()

#: The cover carries local time: the dossier is printed and shown in Spain, and
#: a UTC stamp makes whoever reads it do arithmetic.
MADRID = ZoneInfo("Europe/Madrid")

router = APIRouter(prefix="/shoots", tags=["shoots"])

SHOOT_LOAD = (
    selectinload(Shoot.location),
    selectinload(Shoot.project),
    selectinload(Shoot.equipment),
    selectinload(Shoot.operator),
    selectinload(Shoot.crew).selectinload(ShootCrew.member),
    selectinload(Shoot.permit_requests),
    selectinload(Shoot.checklist_items),
)


#: The order a crew list is read in: whoever flies first, and among the pilots
#: whoever signs first. It is not alphabetical on purpose — whoever looks at
#: this list is after «¿quién manda aquí?» before «¿quién es Ana?».
def _crew_order(row: ShootCrew) -> tuple[int, int, str]:
    return (
        0 if row.role == CrewRole.PILOT else 1,
        0 if row.signs else 1,
        (row.member.display_name if row.member else "").lower(),
    )


class ShootIn(BaseModel):
    project_id: uuid.UUID
    location_id: uuid.UUID
    scheduled_date: date
    is_night: bool = False
    status: ShootStatus = ShootStatus.PLANNED
    notes: str | None = None
    # Operation details the MIR communication asks for.
    start_time: time | None = None
    end_time: time | None = None
    max_height_m: int | None = None
    operation_type: OperationType | None = None
    #: Which operator this shoot flies under. `None` = the account holder, which
    #: is the usual thing and almost everybody's case (issue #114).
    operator_id: uuid.UUID | None = None


class PermitRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    rule_code: str
    title: str
    authority: str
    status: PermitRequestStatus
    deadline: date | None
    submitted_at: datetime | None
    reference: str | None
    notes: str | None
    # Aircraft facts THIS requirement rested on that the platform did not verify
    # ("weight", "class_marking"). Frozen when the requirement was computed, so a
    # request already SUBMITTED keeps the caveat it was filed under.
    unverified_inputs: list[str] = []


class ChecklistItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    section: ChecklistSection
    state: ChecklistState
    sort: int


class ShootOut(ShootIn):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class ShootCrewOut(BaseModel):
    """An assignment: who, in what role, and whether they sign the filing.

    **The surnames travel APART from the given name**, even though `name`
    already carries them together. The Ministry's form has three boxes
    —`nombreRazonPil`, `apellido1Pil`, `apellido2Pil`— and putting «Ana Ruiz» in
    the first while leaving the other two empty fills the paperwork in wrong. It
    was seen by looking at the real payload, not at the type.
    """

    id: uuid.UUID
    crew_member_id: uuid.UUID
    #: Given name and surnames already joined, for painting.
    name: str
    first_name: str
    first_surname: str | None = None
    second_surname: str | None = None
    role: CrewRole
    signs: bool
    doc_type: str | None = None
    doc_number: str | None = None
    province: str | None = None
    phone: str | None = None
    email: str | None = None
    competency_cert: str | None = None
    training_accreditation: str | None = None
    insurance_policy: str | None = None
    insurer: str | None = None
    insurance_valid_until: date | None = None
    notes: str | None = None


class CoverageMapLinkOut(BaseModel):
    """One page of the ministry's map: `5G` or `4G`, and its address."""

    technology: str
    url: str


class CoverageMapOut(BaseModel):
    """The ministry's official coverage map, as a thing we LINK and cite (#305).

    Phase 1 of dossier #291: the map is linked, never embedded, never read. What
    travels is the address centred on the shoot's point and the facts every
    screen needs to say what that map is — whose it is and as of when. The
    sentence itself («declared by the operators, at ground level, not a
    guarantee, nothing at altitude») is COPY and lives in each surface's
    catalogue; the facts it rests on live here, once, for the web, the manual
    and the phone.
    """

    #: One per technology, in the app's own order (5G is its default page).
    links: list[CoverageMapLinkOut]
    #: `False` when the location has no coordinates: the links open the national
    #: view and the screen says the point is missing instead of pretending.
    centred: bool
    name: str
    publisher: str
    #: The date the operators' declarations refer to.
    data_as_of: date
    #: The ministry's page that lists its broadband maps.
    source_page: str
    #: When the centred address was last checked in a browser.
    measured_on: date


def _coverage_map(lat: float | None, lon: float | None) -> CoverageMapOut:
    links = mobile_coverage.map_links(lat, lon)
    official = mobile_coverage.MINISTRY_MAP
    return CoverageMapOut(
        links=[CoverageMapLinkOut(technology=link.technology, url=link.url) for link in links],
        # Read off the address itself, so «centred» cannot disagree with the link.
        centred="#" in links[0].url,
        name=official.name,
        publisher=official.publisher,
        data_as_of=official.data_as_of,
        source_page=official.source_page,
        measured_on=mobile_coverage.MEASURED_ON,
    )


class ShootDetailOut(ShootOut):
    project_title: str
    location_name: str
    equipment: list[EquipmentOut]
    #: Who does what. Empty = no crew assigned, which inherits the default pilot
    #: from `tenant_settings` — the behaviour it always had.
    crew: list[ShootCrewOut]
    #: The operator's name when it is NOT the account holder. It travels already
    #: resolved so no screen has to ask for it again.
    operator_name: str | None = None
    operator_registration: str | None = None
    permit_requests: list[PermitRequestOut]
    checklist_items: list[ChecklistItemOut]
    # Every tracked fact of THIS shoot we did not verify, whether or not a rule
    # fired on it. The per-request list answers "why is this paperwork here?";
    # this one answers the dangerous direction — a hand-typed class marking can
    # keep a blocking rule from firing at all, and then no request would carry
    # the caveat. Computed live from the assigned aircraft, so it tracks the
    # inventory even between evaluations.
    unverified_specs: list[str] = []
    #: The assigned kit that is broken or retired today, already written out
    #: (issue #113). It is the third point of that issue's «hecho cuando»: a
    #: piece of kit with an open repair has to warn BEFORE it goes into a shoot.
    #:
    #: **It warns, it does not block.** Blocking the assignment would be
    #: deciding for the operator in the one place where they can know more than
    #: we do —fixing it that same morning and not having closed the report yet
    #: is normal—, and a product that stops people working is a product that
    #: gets filled in badly. Same family as `TenantOut.operator_warnings`: the
    #: warning travels inside the 200.
    #:
    #: It looks at TWO things and not one, because they are two different
    #: assertions: the open fault (`repairs`) and the state the operator
    #: declared (`equipment.status`). Neither is derived from the other — a
    #: piece of kit can be in the workshop for its scheduled service, with no
    #: fault at all.
    equipment_warnings: list[str] = []
    #: What is published over the AREAS of this shoot's location (wave 65c). It
    #: is the location's own assessment, read through the same function
    #: `GET /v1/locations/{id}/assessment` serves — never a second query, because
    #: two crossings of the same polygons are two answers that drift apart.
    #:
    #: **Only the DETAIL route fills it.** It calls ENAIRE, so a listing of
    #: twenty shoots would be twenty network round trips for a block no list
    #: paints. `None` therefore means two things and the screen must not read it
    #: as «nothing is published»: on a listing it means «not asked», and on the
    #: detail it means the crossing could not be made — the assessment carries
    #: its own `available` for the case where it could.
    zone_of_operation: LocationAssessmentOut | None = None
    #: Where the shoot's location is, in decimal degrees (wave **70**).
    #:
    #: Read-only and taken from the linked `locations` row, which is already
    #: eager-loaded (`SHOOT_LOAD`) for `location_name`: it costs no query on
    #: either route, and unlike `zone_of_operation` it therefore travels on the
    #: LISTING too. That is the whole point — the phone's «hoy» wanted to put the
    #: day's shoots on a map, and `location_id` alone means one more request per
    #: row to find out where each one is.
    #:
    #: **`None` is ordinary and is not a broken row.** The FK to a location is
    #: NOT NULL, so a shoot always HAS one; its `lat`/`lon` are nullable, and a
    #: location recorded by name and never pinned is a legitimate state of this
    #: product. A caller must skip the pin, never draw it at zero — which is a
    #: real place, in the Gulf of Guinea.
    #:
    #: The two travel as separate scalars, matching `LocationOut.lat`/`lon`
    #: rather than inventing a pair object for one use: `/v1/locations` has
    #: served them under those names since 0001, and a second spelling of a
    #: coordinate is how two screens come to disagree about which is which.
    location_lat: float | None = None
    location_lon: float | None = None
    #: What the crew needs a mobile network FOR at the pilot's point (issue
    #: #305, migration 0145). Empty = not said. It only changes what the shoot
    #: REMINDS the pilot of: never an engine input, never a traffic-light layer.
    #:
    #: **Not in `ShootIn`, on purpose.** The shoot's PATCH replaces the whole
    #: resource and its callers resend the fields they know (`[id].astro`, the
    #: phone); a new field there would be erased by every caller that predates
    #: it. It is written through `PUT /v1/shoots/{id}/connectivity` instead.
    connectivity_needs: list[ConnectivityNeed] = []
    #: After the shoot, the network the pilot found, and their note. Tenant data,
    #: never aggregated nor shared (dossier #291, decision 5 pending).
    mobile_coverage_observed: CoverageObserved | None = None
    mobile_coverage_note: str | None = None
    #: The ministry's map centred on this shoot's point. Always present: without
    #: coordinates it is the national view, and `centred` says so.
    mobile_coverage_map: CoverageMapOut


async def _load_shoot(session: DbSession, tenant_id: str, shoot_id: uuid.UUID) -> Shoot:
    # populate_existing: after evaluate_shoot() mutates permit_requests/checklist_items,
    # the identity map still holds the pre-evaluation collections. Force a refresh.
    shoot = (
        await session.execute(
            select(Shoot)
            .options(*SHOOT_LOAD)
            .where(Shoot.id == shoot_id, Shoot.tenant_id == tenant_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if shoot is None:
        raise NotFoundError("Shoot", shoot_id)
    return shoot


#: Which states warn at all. `RETIRED` is in there because a retired piece of
#: kit assigned to a shoot is an assignment mistake, not a fault, and keeping
#: quiet would be worse: it has no repair to close.
#:
#: **The WORDS moved to the catalogue and this map kept the decision** (issue
#: #226): what is here is which of the six statuses says something, which is a
#: rule about the inventory and not a sentence; how each one reads is
#: `EquipmentWarningMessages`, one field per status, so a status added to the
#: enum without its wording is a `TypeError` at import rather than a silent gap.
_STATUS_THAT_WARNS = {
    EquipmentStatus.MAINTENANCE: "status_maintenance",
    EquipmentStatus.RETIRED: "status_retired",
}


def _equipment_warnings(shoot: Shoot, locale: Locale) -> list[str]:
    """The assigned kit that should not go out today without a second look.

    One sentence per item even when it has both reasons: whoever reads this is
    deciding whether to put that item in the van, and two lines about the same
    drone read as two problems. That is why the reasons are joined here rather
    than served as a list — and why the joiner is a field of the catalogue.

    **The item's NAME is not translated**: it is the brand and the model its
    owner typed into the inventory, i.e. a datum. The sort is by that same name
    and so does not move with the language, which is what keeps two people of one
    studio reading the same list in the same order.
    """
    copy = equipment_warning_messages(locale)
    warnings: list[str] = []
    for item in sorted(shoot.equipment, key=lambda e: f"{e.brand or ''} {e.model}".lower()):
        reasons: list[str] = []
        if item.open_repairs:
            reasons.append(
                copy.open_repairs_one
                if item.open_repairs == 1
                else copy.open_repairs_many.format(count=item.open_repairs)
            )
        if (state := _STATUS_THAT_WARNS.get(EquipmentStatus(item.status))) is not None:
            reasons.append(getattr(copy, state))
        if reasons:
            name = f"{item.brand or ''} {item.model}".strip()
            warnings.append(copy.sentence.format(name=name, reasons=copy.joiner.join(reasons)))
    return warnings


def _detail(
    shoot: Shoot, locale: Locale, titles: rule_titles.Titles = MappingProxyType({})
) -> ShootDetailOut:
    return ShootDetailOut(
        **ShootOut.model_validate(shoot).model_dump(),
        project_title=shoot.project.title,
        location_name=shoot.location.name,
        location_lat=shoot.location.lat,
        location_lon=shoot.location.lon,
        connectivity_needs=mobile_coverage.canonical_needs(shoot.connectivity_needs or ()),
        mobile_coverage_observed=shoot.mobile_coverage_observed,
        mobile_coverage_note=shoot.mobile_coverage_note,
        mobile_coverage_map=_coverage_map(shoot.location.lat, shoot.location.lon),
        equipment=[EquipmentOut.model_validate(e) for e in shoot.equipment],
        crew=[
            ShootCrewOut(
                id=row.id,
                crew_member_id=row.crew_member_id,
                name=row.member.display_name,
                first_name=row.member.first_name,
                first_surname=row.member.first_surname,
                second_surname=row.member.second_surname,
                role=CrewRole(row.role),
                signs=row.signs,
                doc_type=row.member.doc_type,
                doc_number=row.member.doc_number,
                province=row.member.province,
                phone=row.member.phone,
                email=row.member.email,
                competency_cert=row.member.competency_cert,
                training_accreditation=row.member.training_accreditation,
                insurance_policy=row.member.insurance_policy,
                insurer=row.member.insurer,
                insurance_valid_until=row.member.insurance_valid_until,
                notes=row.notes,
            )
            for row in sorted(shoot.crew, key=_crew_order)
        ],
        operator_name=shoot.operator.legal_name if shoot.operator else None,
        operator_registration=shoot.operator.registration_number if shoot.operator else None,
        unverified_specs=list(unverified_facts(build_context(shoot))),
        equipment_warnings=_equipment_warnings(shoot, locale),
        permit_requests=sorted(
            (
                PermitRequestOut.model_validate(p).model_copy(
                    update={"title": rule_titles.title_for(p.rule_code, p.title, titles)}
                )
                for p in shoot.permit_requests
            ),
            key=lambda p: (p.deadline is None, p.deadline or date.max),
        ),
        # The REGULATORY checklist only. The operational field checklists share
        # the table (told apart by `origin`) but are a different thing with a
        # different lifecycle, and they are served by /operational-checklist.
        checklist_items=sorted(
            (
                ChecklistItemOut.model_validate(c).model_copy(
                    # The ten default lines are ours (house prose); a permit rule's own
                    # line is the catalogue's and comes back untouched — `base_line_label`.
                    update={"label": base_line_label(c.section, c.label, locale)}
                )
                for c in shoot.checklist_items
                if c.origin == ChecklistOrigin.ENGINE
            ),
            key=lambda c: c.sort,
        ),
    )


@router.get("", response_model=list[ShootDetailOut])
async def list_shoots(session: DbSession, principal: CurrentPrincipal) -> list[ShootDetailOut]:
    rows = await session.execute(
        select(Shoot)
        .options(*SHOOT_LOAD)
        .where(Shoot.tenant_id == principal.tenant_id)
        .order_by(Shoot.scheduled_date)
    )
    titles = await rule_titles.translations(session, principal.locale)
    return [_detail(s, principal.locale, titles) for s in rows.scalars()]


async def _resolve_operator(
    session: DbSession, tenant_id: str, operator_id: uuid.UUID | None, *, locale: Locale
) -> None:
    """That an `operator_id` from a body belongs to THIS tenant.

    The composite FK of 0068 already makes the crossed row impossible to write,
    but it answers with an `IntegrityError` —i.e. a 500— and with a sentence
    from PostgreSQL. This turns it into a readable 422. Same role as
    `clients.resolve_client`.
    """
    if operator_id is None:
        return
    existing = (
        await session.execute(
            select(FlightOperator.id).where(
                FlightOperator.id == operator_id, FlightOperator.tenant_id == tenant_id
            )
        )
    ).first()
    if existing is None:
        raise InvalidShoot(refusal("shoot.unknown_operator", locale), code="shoot.unknown_operator")


@router.post("", response_model=ShootDetailOut, status_code=201)
async def create_shoot(
    body: ShootIn, session: DbSession, principal: CurrentPrincipal
) -> ShootDetailOut:
    await enforce_shoot_quota(
        session, principal.tenant_id, datetime.now(tz=UTC), locale=principal.locale
    )
    await get_tenant_owned_or_404(session, Project, principal.tenant_id, body.project_id)
    await get_tenant_owned_or_404(session, Location, principal.tenant_id, body.location_id)
    await _resolve_operator(session, principal.tenant_id, body.operator_id, locale=principal.locale)
    shoot = Shoot(tenant_id=principal.tenant_id, created_by=principal.user_id, **body.model_dump())
    session.add(shoot)
    await session.flush()
    shoot = await _load_shoot(session, principal.tenant_id, shoot.id)
    await evaluate_shoot(session, shoot)
    shoot = await _load_shoot(session, principal.tenant_id, shoot.id)
    await webhook_events.emit(
        session,
        principal.tenant_id,
        EVENT_SHOOT_UPDATED,
        webhook_events.shoot_data(shoot, "created"),
    )
    return _detail(
        shoot, principal.locale, await rule_titles.translations(session, principal.locale)
    )


async def _zone_of_operation(
    session: DbSession, principal: CurrentPrincipal, shoot: Shoot
) -> LocationAssessmentOut | None:
    """The areas of THIS shoot's location, crossed with what is published.

    Fails SOFT and says nothing rather than something: ENAIRE being dark is not a
    reason to refuse a shoot's own page, and the alternative —a 502 on the detail
    route— would take away the crew, the paperwork and the checklist over a third
    party's bad minute. The same direction `_rederive` already takes one floor
    down, and the reason the field is nullable.
    """
    try:
        document, _ = await _assess(session, principal, shoot.location)
    except Exception:
        log.exception("shoot_zone_of_operation_failed", shoot=str(shoot.id))
        return None
    return document


@router.get("/{shoot_id}", response_model=ShootDetailOut)
async def get_shoot(
    shoot_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ShootDetailOut:
    """One shoot, with the zone of operation of its location.

    The assessment is read HERE and not in `_detail`, which the listing also
    calls: it crosses polygons and asks ENAIRE, so twenty shoots would be twenty
    round trips for a block only this page paints.
    """
    shoot = await _load_shoot(session, principal.tenant_id, shoot_id)
    out = _detail(
        shoot, principal.locale, await rule_titles.translations(session, principal.locale)
    )
    out.zone_of_operation = await _zone_of_operation(session, principal, shoot)
    return out


@router.patch("/{shoot_id}", response_model=ShootDetailOut)
async def update_shoot(
    shoot_id: uuid.UUID, body: ShootIn, session: DbSession, principal: CurrentPrincipal
) -> ShootDetailOut:
    shoot = await _load_shoot(session, principal.tenant_id, shoot_id)
    await get_tenant_owned_or_404(session, Project, principal.tenant_id, body.project_id)
    await get_tenant_owned_or_404(session, Location, principal.tenant_id, body.location_id)
    await _resolve_operator(session, principal.tenant_id, body.operator_id, locale=principal.locale)
    for key, value in body.model_dump().items():
        setattr(shoot, key, value)
    await session.flush()
    shoot = await _load_shoot(session, principal.tenant_id, shoot_id)
    await evaluate_shoot(session, shoot)
    shoot = await _load_shoot(session, principal.tenant_id, shoot_id)
    await webhook_events.emit(
        session,
        principal.tenant_id,
        EVENT_SHOOT_UPDATED,
        webhook_events.shoot_data(shoot, "updated"),
    )
    return _detail(
        shoot,
        principal.locale,
        await rule_titles.translations(session, principal.locale),
    )


@router.delete("/{shoot_id}", status_code=204)
async def delete_shoot(
    shoot_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    shoot = await _load_shoot(session, principal.tenant_id, shoot_id)
    # The tower's voice notes (#372) go with the shoot by cascade; their OBJECTS are
    # named now, while the rows exist, and deleted after the commit.
    keys = await voice_note_keys(session, principal.tenant_id, shoot_id=shoot_id)
    await webhook_events.emit(
        session,
        principal.tenant_id,
        EVENT_SHOOT_UPDATED,
        webhook_events.shoot_data(shoot, "deleted"),
    )
    await session.delete(shoot)
    await session.commit()
    await forget_voice_notes(keys)


@router.put("/{shoot_id}/equipment", response_model=ShootDetailOut)
async def set_shoot_equipment(
    shoot_id: uuid.UUID,
    equipment_ids: list[uuid.UUID],
    session: DbSession,
    principal: CurrentPrincipal,
) -> ShootDetailOut:
    shoot = await _load_shoot(session, principal.tenant_id, shoot_id)
    items = (
        (
            await session.execute(
                select(Equipment).where(
                    Equipment.tenant_id == principal.tenant_id, Equipment.id.in_(equipment_ids)
                )
            )
        )
        .scalars()
        .all()
    )
    shoot.equipment = list(items)
    await session.flush()
    await evaluate_shoot(session, shoot)
    return _detail(
        await _load_shoot(session, principal.tenant_id, shoot_id),
        principal.locale,
        await rule_titles.translations(session, principal.locale),
    )


class ShootConnectivityIn(BaseModel):
    """The whole of a shoot's connectivity, replaced at once (issue #305).

    Three fields and one form, so a PUT that replaces the three cannot erase
    anything its caller did not show — the trap of the shoot's own PATCH. The
    note is stripped and an empty one is `None`: «I wrote nothing» is one state,
    not two.
    """

    #: Repeats are folded and the order is the vocabulary's. The cap only stops
    #: a silly payload; four values are all there are.
    needs: list[ConnectivityNeed] = Field(default_factory=list, max_length=16)
    observed: CoverageObserved | None = None
    note: str | None = Field(default=None, max_length=mobile_coverage.NOTE_MAX_CHARS)

    @field_validator("note")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


@router.put("/{shoot_id}/connectivity", response_model=ShootDetailOut)
async def set_shoot_connectivity(
    shoot_id: uuid.UUID,
    body: ShootConnectivityIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> ShootDetailOut:
    """What this shoot needs a network for, and what the pilot found (#305).

    Any member, like the rest of the shoot. **It does NOT re-evaluate**: none of
    the three fields is an input of the permit engine, and re-deriving the
    paperwork on a note about the signal would suggest it could change it.
    """
    shoot = await _load_shoot(session, principal.tenant_id, shoot_id)
    shoot.connectivity_needs = [str(n) for n in mobile_coverage.canonical_needs(body.needs)]
    shoot.mobile_coverage_observed = str(body.observed) if body.observed else None
    shoot.mobile_coverage_note = body.note
    await session.flush()
    return _detail(
        await _load_shoot(session, principal.tenant_id, shoot_id),
        principal.locale,
        await rule_titles.translations(session, principal.locale),
    )


class ShootCrewIn(BaseModel):
    crew_member_id: uuid.UUID
    role: CrewRole
    #: Whoever files the prior notification. At most one per shoot, and only a
    #: pilot — the database enforces it (0068), this only explains it.
    signs: bool = False
    notes: str | None = None


@router.post("/{shoot_id}/crew", response_model=ShootDetailOut, status_code=201)
async def add_shoot_crew(
    shoot_id: uuid.UUID,
    body: ShootCrewIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> ShootDetailOut:
    """Assigns a person to this shoot.

    **It carries no plan check, and that is `entitlements.py`'s header
    applied.** Naming the observers of an EVLOS is what makes the operation
    legal, not what makes a business grow; and a card grants access to nothing,
    so it does not substitute for a `members` seat, which is what does get
    charged. See ADR-030.
    """
    await _load_shoot(session, principal.tenant_id, shoot_id)
    await get_tenant_owned_or_404(session, CrewMember, principal.tenant_id, body.crew_member_id)
    if body.signs and body.role is not CrewRole.PILOT:
        raise InvalidShoot(
            refusal("shoot.only_a_pilot_signs", principal.locale),
            code="shoot.only_a_pilot_signs",
        )
    if body.signs:
        # One filing, one signature. The previous one is stood down instead of
        # refusing: marking somebody else is the natural way of saying «ahora
        # firma este», and a 409 would force an unmark first over a state that
        # has already been declared.
        await session.execute(
            update(ShootCrew)
            .where(
                ShootCrew.tenant_id == principal.tenant_id,
                ShootCrew.shoot_id == shoot_id,
                ShootCrew.signs.is_(True),
            )
            .values(signs=False)
        )
    session.add(
        ShootCrew(
            tenant_id=principal.tenant_id,
            shoot_id=shoot_id,
            crew_member_id=body.crew_member_id,
            role=body.role,
            signs=body.signs,
            notes=body.notes,
        )
    )
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ShootConflict(
            refusal("shoot.crew_already_assigned", principal.locale),
            code="shoot.crew_already_assigned",
        ) from exc
    return _detail(
        await _load_shoot(session, principal.tenant_id, shoot_id),
        principal.locale,
        await rule_titles.translations(session, principal.locale),
    )


@router.delete("/{shoot_id}/crew/{assignment_id}", status_code=204)
async def remove_shoot_crew(
    shoot_id: uuid.UUID,
    assignment_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
) -> None:
    """Takes somebody off the crew. **It deletes the assignment, never the card.**

    Whoever picks the wrong shoot does not want to delete the person, and
    confusing the two is how the record of who flew what gets lost.
    """
    row = (
        await session.execute(
            select(ShootCrew).where(
                ShootCrew.id == assignment_id,
                ShootCrew.shoot_id == shoot_id,
                ShootCrew.tenant_id == principal.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("ShootCrew", assignment_id)
    await session.delete(row)


@router.post("/{shoot_id}/evaluate", response_model=ShootDetailOut)
async def reevaluate_shoot(
    shoot_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ShootDetailOut:
    shoot = await _load_shoot(session, principal.tenant_id, shoot_id)
    await evaluate_shoot(session, shoot)
    return _detail(
        await _load_shoot(session, principal.tenant_id, shoot_id),
        principal.locale,
        await rule_titles.translations(session, principal.locale),
    )


@router.patch("/{shoot_id}/checklist/{item_id}", response_model=ShootDetailOut)
async def set_checklist_state(
    shoot_id: uuid.UUID,
    item_id: uuid.UUID,
    state: ChecklistState,
    session: DbSession,
    principal: CurrentPrincipal,
) -> ShootDetailOut:
    item = (
        await session.execute(
            select(ChecklistItem).where(
                ChecklistItem.id == item_id,
                ChecklistItem.shoot_id == shoot_id,
                ChecklistItem.tenant_id == principal.tenant_id,
                # This route is the regulatory checklist's. Operational items are
                # ticked through /operational-checklist so the two never mix.
                ChecklistItem.origin == ChecklistOrigin.ENGINE,
            )
        )
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("ChecklistItem", item_id)
    item.state = state
    await session.flush()
    return _detail(
        await _load_shoot(session, principal.tenant_id, shoot_id),
        principal.locale,
        await rule_titles.translations(session, principal.locale),
    )


class PermitRequestUpdate(BaseModel):
    status: PermitRequestStatus | None = None
    reference: str | None = None
    notes: str | None = None


@router.patch("/{shoot_id}/permits/{request_id}", response_model=ShootDetailOut)
async def update_permit_request(
    shoot_id: uuid.UUID,
    request_id: uuid.UUID,
    body: PermitRequestUpdate,
    session: DbSession,
    principal: CurrentPrincipal,
) -> ShootDetailOut:
    pr = (
        await session.execute(
            select(PermitRequest).where(
                PermitRequest.id == request_id,
                PermitRequest.shoot_id == shoot_id,
                PermitRequest.tenant_id == principal.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if pr is None:
        raise NotFoundError("PermitRequest", request_id)
    if body.status is not None:
        pr.status = body.status
        if body.status == PermitRequestStatus.SUBMITTED and pr.submitted_at is None:
            pr.submitted_at = datetime.now(tz=UTC)
    if body.reference is not None:
        pr.reference = body.reference
    if body.notes is not None:
        pr.notes = body.notes
    await session.flush()
    return _detail(
        await _load_shoot(session, principal.tenant_id, shoot_id),
        principal.locale,
        await rule_titles.translations(session, principal.locale),
    )


# --- Field dossier (issue #107) ----------------------------------------------

#: Where each aircraft's weight and class come from, said out loud in the
#: dossier. No euphemisms: whoever reads the paper out in the field has nobody
#: to ask, and «catálogo verificado» and «lo puso el operador» assert different
#: things.
PROCEDENCIA_ESPECIFICACIONES = {
    SpecSource.CATALOG: "Catálogo Aerset",
    SpecSource.USER: "Del operador",
    SpecSource.UNKNOWN: "Sin registrar",
}

ENTORNOS = {
    "URBAN": "Urbano",
    "RURAL": "Rural",
    "COASTAL": "Costero",
    "INDUSTRIAL": "Industrial",
    "PROTECTED_NATURAL": "Espacio natural protegido",
}


def _pilot_name(settings: TenantSettings | None) -> str | None:
    if settings is None:
        return None
    parts = [settings.pil_first_name, settings.pil_first_surname, settings.pil_second_surname]
    return " ".join(p for p in parts if p) or None


#: What each role is called on paper. The PDF does not translate enums: the
#: domain's vocabulary is English and the copy is Spanish (repository rule).
ROLE_LABELS_ON_PAPER = {CrewRole.PILOT: "Piloto", CrewRole.OBSERVER: "Observador"}


def _regime_of_the_shoot(shoot) -> CitedRegime | None:
    """The open-category regime the manual prints, and which aircraft it is for.

    **The heaviest aircraft of the shoot**, which is the same one that feeds the
    permit engine (`build_context`) and for the same reason: it is the one that
    decides, and taking another would mean printing the most permissive of the
    regimes on the table. With several assigned that means the manual describes
    the worst case's regime, and that is the right direction to be wrong in.

    With no aircraft at all, `None`: there is nothing to state the regime of.
    """
    drones = [e for e in shoot.equipment if e.category in DRONE_CATEGORIES]
    if not drones:
        return None
    # `-1` and not `0` so a piece of kit with no recorded weight never wins the
    # max() against one that has it; if ALL of them are without a weight,
    # `cited_regime` returns `None` and the manual prints the gap.
    heaviest = max(drones, key=lambda e: e.weight_g if e.weight_g is not None else -1)
    return cited_regime(
        heaviest.weight_g,
        heaviest.eas_class,
        marking_confirmed=heaviest.class_label_confirmed_at is not None,
    )


@router.get(
    "/{shoot_id}/dossier",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
async def shoot_dossier(
    shoot_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> Response:
    """A single PDF with what has to be shown if the authority turns up.

    **It carries no plan check, and that is deliberate.** The rule is written in
    `entitlements.py`: charging for what is needed to fly legally pushes people
    into flying without it, and somebody not being able to show their insurance
    because they did not pay is the opposite of what this product sells.

    **It is generated here and not in the worker**, and the decision is
    MEASURED, not estimated: with the seeded shoot and its real documents (2
    AESA PDFs, 310 KB in total) the whole generation —fetching the blobs,
    composing the cover twice and merging— takes ~40 ms against the local store.
    The cost is dominated by fetching the files, and the upload cap is 15 MB per
    document (`routes/documents.py`), so the realistic worst case stays well
    below an HTTP timeout. A worker job here would cost polling, a state and a
    wait to save tens of milliseconds. If a dossier ever goes past a few
    seconds, the place to move it to is the worker and this comment is the one
    to correct.
    """
    arranque = _time.perf_counter()
    shoot = await _load_shoot(session, principal.tenant_id, shoot_id)

    # What goes in is decided by the ENGINE, and it is run right now instead of
    # reading `permit_requests`: those rows are the tracking of the filing and
    # may have been touched by hand or come from an evaluation made before the
    # shoot was moved. The dossier has to reflect the flight as it stands today.
    ctx_motor = build_context(shoot)
    rules = await resolve_rules(session, principal.tenant_id)
    requirements = evaluate(ctx_motor, rules, shoot.scheduled_date)

    documents = (
        (await session.execute(select(Document).where(Document.tenant_id == principal.tenant_id)))
        .scalars()
        .all()
    )

    # THIS shoot's crew, in the order it is read in: pilots first and, among
    # them, whoever signs.
    crew = sorted(shoot.crew, key=_crew_order)
    # The plan only cares about the PILOTS: there is no requirement in the
    # catalog that an observer's paperwork accredits, and asking them for it
    # would invent a gap. See `dossier.ShootPilot`.
    pilots = [
        ShootPilot(
            id=str(f.crew_member_id),
            name=f.member.display_name,
            # The certificate travels only to be PRINTED as a reference in «lo
            # que consta presentado». The plan decides nothing with it: what
            # accredits a person is the document filed in their name, not a
            # number typed into their card.
            competency_cert=f.member.competency_cert,
        )
        for f in crew
        if f.role == CrewRole.PILOT
    ]
    foreign_operator = shoot.operator.legal_name if shoot.operator else None

    plan = build_plan(
        requirements,
        all_available(documents, await named_aircraft(session, principal.tenant_id)),
        shoot.scheduled_date,
        equipment_ids=[str(e.id) for e in shoot.equipment],
        pilots=pilots,
        foreign_operator=foreign_operator,
    )

    tenant_settings = await session.get(TenantSettings, principal.tenant_id)
    loc = shoot.location
    # The zones the shoot's AREAS cross (wave 65c). Read through the same
    # `_assess` the location's own page uses — the manual and the screen have to
    # say the same thing about the same polygons — and it fails soft: a manual
    # that refused to generate because ENAIRE was dark would be the one document
    # somebody needs on the day, withheld over a third party's bad minute.
    assessment = await _zone_of_operation(session, principal, shoot)
    context = Context(
        generated_at=datetime.now(tz=MADRID),
        shoot_date=shoot.scheduled_date,
        project=shoot.project.title,
        location=loc.name,
        environment=ENTORNOS.get(str(loc.environment), str(loc.environment)),
        lat=loc.lat,
        lon=loc.lon,
        start_time=shoot.start_time.strftime("%H:%M") if shoot.start_time else None,
        end_time=shoot.end_time.strftime("%H:%M") if shoot.end_time else None,
        max_height_m=shoot.max_height_m,
        is_night=shoot.is_night,
        # From the engine's context, not from the row: it is the verdict that
        # was really used to decide the paperwork, already resolved at the
        # planned height.
        in_ctr=ctx_motor.in_ctr,
        near_aerodrome=ctx_motor.near_aerodrome,
        in_protected_area=ctx_motor.in_protected_area,
        ctr_floor_m=loc.ctr_floor_m,
        aerodrome_floor_m=loc.aerodrome_floor_m,
        # WHO the flight is under. With a third-party operator, their data
        # replace the account holder's in the operator block and the holder is
        # named apart: both things are true and the sheet has to be able to say
        # both.
        operator=(
            shoot.operator.legal_name if shoot.operator else operator_display_name(tenant_settings)
        ),
        operator_document=(
            f"{shoot.operator.doc_type or ''} {shoot.operator.doc_number or ''}".strip() or None
            if shoot.operator
            else (
                f"{tenant_settings.op_doc_type or ''} {tenant_settings.op_doc_number or ''}".strip()
                or None
                if tenant_settings
                else None
            )
        ),
        operator_registration=(
            shoot.operator.registration_number
            if shoot.operator
            else (tenant_settings.op_registration_number if tenant_settings else None)
        ),
        foreign_operator=shoot.operator is not None,
        account_holder=operator_display_name(tenant_settings),
        pilot=_pilot_name(tenant_settings),
        crew=tuple(
            CrewOnShoot(
                role_label=ROLE_LABELS_ON_PAPER[CrewRole(f.role)],
                name=f.member.display_name,
                is_pilot=f.role == CrewRole.PILOT,
                document=(f"{f.member.doc_type or ''} {f.member.doc_number or ''}".strip() or None),
                signs=f.signs,
                # The dataclass calls it `competence`; the card's column is
                # `competency_cert`. A keyword that does not exist was a 500 on
                # EVERY shoot with a crew (found by #338's sweep).
                competence=f.member.competency_cert,
            )
            for f in crew
        ),
        aircraft=tuple(
            (
                f"{e.brand or ''} {e.model}".strip(),
                e.serial,
                e.registration,
                e.weight_g,
                e.eas_class,
                PROCEDENCIA_ESPECIFICACIONES.get(e.specs_source),
            )
            for e in shoot.equipment
            if e.category in DRONE_CATEGORIES
        ),
        crossed_zones=tuple(
            ZoneOnPaper(
                # A zone with no published name is printed by its identifier, and
                # by neither only as a last resort: an unnamed row on a paper
                # shown to an inspector is worse than a code they can look up.
                name=zone.name or zone.identifier or "Zona sin nombre publicado",
                coverage=zone.coverage,
                band=zone.band,
                limits=" - ".join(limit for limit in (zone.lower_limit, zone.upper_limit) if limit)
                or None,
            )
            for zone in (assessment.zones if assessment else ())
        ),
        # `None` from the assessment means the crossing could not be made at all;
        # an assessment that came back `available: false` means the same thing by
        # its own field. The two collapse here because the sheet has one sentence
        # for «no se pudo preguntar».
        zones_available=assessment is not None and assessment.available,
        unverified_specs=describe_facts(unverified_facts(ctx_motor)) or None,
        regime=_regime_of_the_shoot(shoot),
        # What the crew said it needs a network for (#305). The manual reminds the
        # pilot to check it ON SITE, with the ministry's map; it decides nothing.
        connectivity_needs=tuple(mobile_coverage.canonical_needs(shoot.connectivity_needs or ())),
        # What is ON RECORD as filed (issue #235). The `permit_requests` rows
        # are read HERE and not in the engine on purpose: the engine says what
        # is needed today, and this says what a person recorded about their own
        # filing. They are two different questions, and that is why the manual
        # prints them in two blocks.
        on_record=what_is_on_record(
            plan,
            procedures=[
                RecordedProcedure(
                    rule_code=pr.rule_code,
                    title=pr.title,
                    status=PermitRequestStatus(pr.status),
                    filed_on=pr.submitted_at.date() if pr.submitted_at else None,
                    reference=pr.reference,
                )
                for pr in shoot.permit_requests
            ],
            operator_registration=(
                shoot.operator.registration_number
                if shoot.operator
                else (tenant_settings.op_registration_number if tenant_settings else None)
            ),
            other_operator=foreign_operator,
            pilots=pilots,
            default_pilot=_pilot_name(tenant_settings),
        ),
    )

    settings = get_settings()
    storage = get_storage(
        settings.storage_backend,
        local_dir=settings.storage_local_dir,
        gcs_bucket=settings.gcs_bucket or None,
    )
    anexos = await prepare_annexes(storage, plan)
    # The pre-flight videos of the shoot's sessions (#370): read here, worded by
    # their own module, printed as one more section.
    context = dataclasses.replace(
        context,
        preflight_videos=await preflight_on_paper(session, principal.tenant_id, shoot_id, storage),
    )
    pdf = compose(context, plan, anexos)

    # The generated PDF is also stored as an EPHEMERAL blob. It carries no row:
    # it is a derivative of documents that remain intact, and storing it in the
    # database would be storing the result of a function. It exists for two
    # things: so that downloading again the dossier that was shown does not
    # depend on the engine returning the same thing today, and so that the
    # worker's sweep has something to clean instead of every press leaving
    # rubbish behind for ever. See `storage.KIND_DOSSIER` and
    # `jobs/storage_sweep.py`: it deletes itself after 24 h.
    #
    # And it cannot bring the download down: if the store fails on the write,
    # the operator gets their PDF all the same. The copy is our convenience,
    # not theirs.
    key = build_key(principal.tenant_id, KIND_DOSSIER, "dossier.pdf")
    with contextlib.suppress(Exception):
        await storage.put(key, pdf, "application/pdf")

    ms = round((_time.perf_counter() - arranque) * 1000, 1)
    log.info(
        "dossier_generado",
        shoot_id=str(shoot_id),
        requirements=len(plan.requirements),
        pilots=len(pilots),
        crew=len(crew),
        foreign_operator=shoot.operator is not None,
        sin_asignar=len(plan.personal_unassigned),
        other_aircraft=len(plan.other_aircraft),
        anexados=sum(1 for a in anexos if a.pdf is not None),
        expired=len(plan.expired),
        gaps=len(plan.gaps),
        bytes=len(pdf),
        ms=ms,
    )

    # The FILE NAME does get renamed with #235: it is what whoever receives it
    # by e-mail sees, and it is where a «dossier-…» next to a PDF titled «Manual
    # de vuelo» would be the one surface contradicting itself. The ROUTE is not
    # touched — it is an internal identifier, and a stored address does not
    # break because of a change of label.
    name = f"manual-de-vuelo-{shoot.scheduled_date.isoformat()}-{shoot_id.hex[:8]}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            # Never cached: the dossier depends on the expiry dates and on the
            # shoot's configuration, and serving yesterday's is exactly the
            # failure this function exists to avoid.
            "Cache-Control": "no-store",
        },
    )


# --- Viability: one advisory state over eight layers (#278, two more in #286) --


class ViabilityLayerOut(BaseModel):
    """One row of the viability panel: a layer, its state, why, and whose word it is.

    `reason_key` travels beside the sentence so a client can pick a glyph or a link
    by key without parsing prose; `reason` is composed in the reader's language by
    `viability_notes.py`. `checked_at` is when WE asked; `published` is the
    source's own date for what it answered — both travel, because a source
    without its date is an assertion.
    """

    layer: str
    state: str
    available: bool
    reason_key: str
    reason: str
    #: A `viability.Source` KEY. The name is the interface's to print.
    source: str
    checked_at: datetime | None = None
    published: str | None = None


class ShootViabilityOut(BaseModel):
    """What our sources say about a shoot, layer by layer, and the worst of it.

    `NOTHING_FLAGGED` is a statement about eight sources at their dates, never a
    permission (#223): the rows travel with it always, and it is impossible while
    any layer is `UNKNOWN` (`aerset_domain.viability`).

    **`forecast` is the weather lookup this answer was judged on, served whole**,
    and it exists to save a call and not for convenience: the shoot's page paints
    the hour-by-hour panel from it instead of asking Open-Meteo a second time for
    the same window. One page render stays one forecast call, which is what
    `WEATHER_PER_MINUTE`'s measured headroom assumes.
    """

    contract: str = vb.VIABILITY_CONTRACT
    shoot_id: uuid.UUID
    scheduled_date: date
    state: str
    #: The layers that could not speak, in reading order. Travels beside `state`
    #: so an overall `CONDITIONS` can never hide that a source was not consulted.
    unknown_layers: list[str]
    layers: list[ViabilityLayerOut]
    checked_at: datetime
    forecast: geo_routes.WeatherForecast | None = None
    #: The GNSS sky this answer's seventh layer was judged on (issue #288), served
    #: whole for the same reason as `forecast`: the page paints its GNSS section
    #: from it, so one render is one computation and at most ONE terrain call.
    gnss: geo_routes.GnssLookup | None = None


def _gnss_facts(located: bool, lookup: geo_routes.GnssLookup | None, now: datetime) -> vb.GnssFacts:
    """The GNSS lookup reduced to what the traffic light reads."""
    if not located or lookup is None:
        return vb.GnssFacts(located=located, checked_at=now)
    outcome = {
        "ok": vb.GnssOutcome.COMPUTED,
        "no_elements": vb.GnssOutcome.NO_ELEMENTS,
        "stale": vb.GnssOutcome.STALE,
        "beyond_horizon": vb.GnssOutcome.BEYOND_HORIZON,
        "no_zone": vb.GnssOutcome.NO_ZONE,
    }[lookup.reason]
    return vb.GnssFacts(
        located=True,
        outcome=outcome,
        worst_pdop=lookup.worst_pdop,
        worst_time=lookup.worst_time,
        no_fix_time=lookup.no_fix_time,
        fewest=lookup.fewest,
        terrain_applied=lookup.terrain.status == "applied",
        horizon_days=lookup.horizon_days,
        checked_at=now,
        published=lookup.orbits_epoch,
    )


def _procedure_status(row: PermitRequest | None) -> vb.ProcedureStatus:
    """The pilot's record of a procedure the engine asks for TODAY.

    No row, or a row the last evaluation left as `NOT_REQUIRED`, is `MISSING`:
    the engine asks for it now and nobody has recorded anything against that ask.
    """
    if row is None:
        return vb.ProcedureStatus.MISSING
    return {
        PermitRequestStatus.PENDING: vb.ProcedureStatus.PENDING,
        PermitRequestStatus.SUBMITTED: vb.ProcedureStatus.SUBMITTED,
        PermitRequestStatus.APPROVED: vb.ProcedureStatus.APPROVED,
        PermitRequestStatus.REJECTED: vb.ProcedureStatus.REFUSED,
    }.get(PermitRequestStatus(row.status), vb.ProcedureStatus.MISSING)


async def _paperwork_facts(
    session: DbSession, principal: CurrentPrincipal, shoot: Shoot, now: datetime
) -> vb.PaperworkFacts:
    """The engine run NOW, crossed with the pilot's own tracking rows.

    The engine is run here rather than `permit_requests` read, for the reason the
    manual de vuelo gives: those rows are the tracking of the filing and may come
    from an evaluation made before the shoot was moved. What the catalogue asks
    for is the engine's answer today; what has been done about it is the row's.
    """
    ctx = build_context(shoot)
    applicable = evaluate(
        ctx, await resolve_rules(session, principal.tenant_id), shoot.scheduled_date
    )
    recorded = {pr.rule_code: pr for pr in shoot.permit_requests}
    # The title is interface (translated); `Rule.title` itself stays Spanish for the
    # engine, the manual and the PDFs.
    titles = await rule_titles.translations(session, principal.locale)
    reviewed = [req.rule.reviewed_at for req in applicable if req.rule.reviewed_at]
    return vb.PaperworkFacts(
        procedures=tuple(
            vb.Procedure(
                code=req.rule.code,
                title=rule_titles.title_for(req.rule.code, req.rule.title, titles),
                status=_procedure_status(recorded.get(req.rule.code)),
                deadline=req.deadline,
                blocking=req.rule.blocking,
            )
            for req in applicable
        ),
        has_aircraft=any(e.category in DRONE_CATEGORIES for e in shoot.equipment),
        unverified=unverified_facts(ctx),
        checked_at=now,
        published=max(reviewed).isoformat() if reviewed else None,
    )


def _source_day(value: str | None) -> str | None:
    """The date part of a source's own stamp (`2026-06-08T10:30:47` → `2026-06-08`)."""
    return value[:10] if value else None


@router.get("/{shoot_id}/viability", response_model=ShootViabilityOut)
async def shoot_viability(
    shoot_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ShootViabilityOut:
    """One advisory state for the shoot, composed from what the product already computes.

    ## Every layer comes through its EXISTING door

    The zones and the NOTAM through `geo.airspace`, the protected areas through
    `geo.protected_areas`, the forecast through `geo.weather`, the areas of the
    location through the same `_assess` the detail route uses, the Kp through
    NOAA's process-wide cache, the satellites through `geo.gnss_sky_route` (#288),
    and the paperwork through the permit engine. They are CALLED, not copied:
    `_open_meteo`'s counting and braking, ENAIRE's own fail-closed answers and the
    per-plan trim all happen exactly as they do for the screens that call those
    routes directly. The one third-party call the GNSS layer can add is its
    terrain horizon — metered, braked, once per ~100 m cell and kept a month — and
    the page paints its GNSS section from `gnss` so it is not made twice.

    **Since #286 there is one more third-party call, and it is named**: ENAIRE's
    infrastructure layer (`buildings_routes.infrastructure_facts`), 0,13-0,19 s
    measured and cached in process. The A3 row does NOT call the Catastro — 5-20
    s over a town centre, and this answer is awaited before the page paints — it
    reads what the buildings page left in the cache (`buildings_routes.a3_facts`),
    and a miss is «sin consultar», never a clean row.

    **They are awaited one after the other**, because every one of them writes or
    reads through the request's `AsyncSession` (the Open-Meteo counter, the rate
    buckets, PostGIS), and a session cannot serve two operations at once — the
    trap `public_regulation.flight_requirements` measured and wrote down.

    ## It fails CLOSED and never refuses

    A provider gone dark makes its layer `UNKNOWN` and the rest of the answer
    still comes back; a weather 429 is `UNKNOWN` with the reason that says to
    wait, never a 429 for the whole panel. What cannot happen is a clean overall
    state over a layer that did not answer: `viability.compose` makes that
    impossible by construction.

    **Any member** can read it, like the shoot it describes (see this router's
    header).
    """
    shoot = await _load_shoot(session, principal.tenant_id, shoot_id)
    now = datetime.now(UTC)
    today = datetime.now(tz=MADRID).date()
    location = shoot.location
    located = location.lat is not None and location.lon is not None
    when = shoot.scheduled_date.isoformat()
    start = shoot.start_time.strftime("%H:%M") if shoot.start_time else None
    end = shoot.end_time.strftime("%H:%M") if shoot.end_time else None

    paperwork = await _paperwork_facts(session, principal, shoot, now)

    # The areas of the location, through the detail route's own door. `None`
    # back from it means the crossing raised, and that is «unknown», never «no
    # areas»; an assessment with no areas is the point-only case and says so.
    assessment = await _zone_of_operation(session, principal, shoot)
    if assessment is None or not assessment.available:
        areas_available: bool | None = False
    elif not assessment.areas:
        areas_available = None
    else:
        areas_available = True
    area_zones = (
        tuple(vb.ZoneFact(name=z.name or z.identifier, kind=z.kind) for z in assessment.zones)
        if assessment is not None and areas_available
        else ()
    )
    area_protected = (
        [p.name for p in assessment.protected_areas if p.name]
        if assessment is not None and areas_available
        else []
    )

    lookup: geo_routes.AirspaceLookup | None = None
    point_protected: geo_routes.ProtectedAreaLookup | None = None
    forecast: geo_routes.WeatherForecast | None = None
    rate_limited = False
    if located:
        lookup = await geo_routes.airspace(
            lat=location.lat,
            lon=location.lon,
            principal=principal,
            session=session,
            height_m=shoot.max_height_m,
            date=when,
            start=start,
            end=end,
            geometry=False,
        )
        point_protected = await geo_routes.protected_areas(
            lat=location.lat, lon=location.lon, session=session, principal=principal
        )
        try:
            forecast = await geo_routes.weather(
                lat=location.lat,
                lon=location.lon,
                principal=principal,
                session=session,
                days=FORECAST_DAYS_EXTENDED,
                date=when,
                start=start,
                end=end,
                shoot_id=shoot.id,
                # The traffic light is ALWAYS the default model (#287): the
                # model a page explores with is not the one the verdict uses.
                model=None,
                height_m=shoot.max_height_m,
            )
        except RateExceeded:
            # The brake on the provider is not an outage: the layer says to
            # wait, and the rest of the panel is served.
            rate_limited = True
    kp = await kp_source.planetary_kp()
    # The satellites over the shoot's own hours (#288): the orbits from our table
    # and, once per ~100 m cell and month, ONE metered terrain call — the only
    # third-party call this route can add, and one that degrades instead of
    # refusing (`geo._horizon`).
    gnss_lookup: geo_routes.GnssLookup | None = None
    if located:
        gnss_lookup = await geo_routes.gnss_sky_route(
            lat=location.lat,
            lon=location.lon,
            principal=principal,
            session=session,
            date=shoot.scheduled_date,
            start=start,
            end=end,
            mask_deg=gnss_domain.DEFAULT_MASK_DEG,
            terrain=True,
        )

    # Issue #286: ENAIRE's infrastructure zones (asked, quick, cached) and A3's
    # 150 m (the Catastro's caches ONLY).
    infrastructure = await buildings_routes.infrastructure_facts(
        session, location.lat, location.lon, now=now
    )
    reach = buildings_routes.a3_reach_of(
        [e for e in shoot.equipment if e.category in DRONE_CATEGORIES],
        str(location.environment) if location.environment else None,
    )
    a3 = await buildings_routes.a3_facts(session, location.lat, location.lon, reach=reach, now=now)

    zones_published = max(
        (z.updated for z in (lookup.zones if lookup else []) if z.updated), default=None
    ) or (assessment.zones_as_of if assessment is not None else None)
    window = forecast.window if forecast is not None else None
    viability = vb.assess_viability(
        paperwork=paperwork,
        airspace=vb.AirspaceFacts(
            located=located,
            available=lookup is not None and lookup.available,
            zones=tuple(
                vb.ZoneFact(name=z.name or z.identifier, kind=z.kind, applies=z.applies_at_height)
                for z in (lookup.zones if lookup else [])
            ),
            areas_available=areas_available,
            area_zones=area_zones,
            checked_at=now,
            published=_source_day(zones_published),
        ),
        infrastructure=infrastructure,
        a3=a3,
        protected=vb.ProtectedFacts(
            located=located,
            available=(
                point_protected is not None
                and point_protected.available
                and areas_available is not False
            ),
            names=tuple(
                dict.fromkeys(
                    [a.name for a in (point_protected.areas if point_protected else [])]
                    + area_protected
                )
            ),
            checked_at=now,
            published=(point_protected.dataset_vintage if point_protected else None)
            or (assessment.protected_as_of if assessment is not None else None),
        ),
        notam=vb.NotamFacts(
            located=located,
            available=lookup is not None and lookup.available,
            applying=sum(1 for n in (lookup.notams if lookup else []) if n.applies),
            total=len(lookup.notams) if lookup else 0,
            checked_at=now,
        ),
        weather=vb.WeatherFacts(
            located=located,
            available=forecast is not None and forecast.available,
            rate_limited=rate_limited,
            window_judged=window is not None,
            concern_factors=tuple(c.factor for c in window.concerns) if window else (),
            after_sunset=bool(window and window.after_sunset),
            unjudged_factors=tuple(window.unjudged) if window else (),
            sunset=window.sunset if window else None,
            horizon_days=FORECAST_DAYS_EXTENDED,
            checked_at=now,
        ),
        kp=vb.KpFacts(
            available=kp.available,
            kp=kp.kp,
            scale=kp.scale,
            observed_at=kp.observed_at,
            checked_at=now,
        ),
        gnss=_gnss_facts(located, gnss_lookup, now),
        shoot_date=shoot.scheduled_date,
        today=today,
    )
    log.info(
        "shoot_viability",
        shoot_id=str(shoot_id),
        state=viability.state.value,
        unknown=[layer.value for layer in viability.unknown_layers],
    )
    return ShootViabilityOut(
        shoot_id=shoot.id,
        scheduled_date=shoot.scheduled_date,
        state=viability.state.value,
        unknown_layers=[layer.value for layer in viability.unknown_layers],
        layers=[
            ViabilityLayerOut(
                layer=verdict.layer.value,
                state=verdict.state.value,
                available=verdict.available,
                reason_key=verdict.reason.value,
                reason=reason_sentence(verdict, principal.locale),
                source=verdict.source.value,
                checked_at=verdict.checked_at,
                published=verdict.published,
            )
            for verdict in viability.layers
        ],
        checked_at=now,
        forecast=forecast,
        gnss=gnss_lookup,
    )
