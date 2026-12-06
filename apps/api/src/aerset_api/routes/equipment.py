# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tenant's inventory.

An aircraft does NOT have to be in the catalogue. That was the substance of issue
#78: an old drone, a home build or a brand we do not cover is registered by hand
and works for everything —flight log, maintenance, going out on a shoot— exactly
like any other.

The only thing that changes is what we can CLAIM about its two sensitive figures.
The weight and the class marking are read by the permit engine, so their
provenance (`specs_source`) is derived here, on the server, and is never accepted
from the request body: it is a claim about OUR verification work, not a form
field. See `aerset_domain.catalog.resolve_specs_source`.

## And of the two, the class marking is not the model's: it is the UNIT's (#232)

The catalogue's weight describes the aircraft; its class describes the
CERTIFICATION that exists for that model's current production. They are not the
same thing, and until this issue they were stored as if they were: picking «DJI
Mini 3 Pro» wrote `C0` onto a unit its owner may have bought in 2022, when that
reference left the factory with no label at all. With no physical label there is
no C0 — there is an aircraft under the transitional regime, which is another
regime.

So registration ASKS and the server requires the answer
(`_check_the_class_label_was_answered`). The screen's default is «sin marcado»,
which fails closed in the two directions that matter: below 250 g the
transitional regime coincides with what a C0 allows, and above it falls to A3, so
assuming a label that has not been confirmed never gives an operation away. What
the answer does NOT do is move `specs_source` to a third meaning: the
confirmation is a fact of its own with its own date
(`class_label_confirmed_at`), and the discarded options are in
`resolve_specs_source`.

## Who can (issue #186 audit)

**Any member.** The inventory is everyday work and it is also what the permit
engine reads in order to decide: a pilot who cannot register the aircraft they
are flying tomorrow cannot use the product.

"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, field_serializer
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.refusals import EquipmentConflict, InvalidEquipment
from aerset_api.routes._helpers import get_tenant_owned_or_404, wind_as_number
from aerset_api.routes.battery_health import (
    BatteriesSeenOut,
    batteries_from_the_records,
    relink_the_flights_of_this_studio,
)
from aerset_api.routes.logbook import FirmwareSighting, firmware_seen
from aerset_api.routes.repairs import count_parts_of_equipment
from aerset_api.tenancy import enforce_quota
from aerset_domain import equipment_code
from aerset_domain.catalog import (
    claims_a_class_label,
    normalize_eas_class,
    resolve_specs_source,
)
from aerset_domain.enums import DocumentKind, EquipmentCategory, EquipmentStatus, SpecSource
from aerset_domain.errors import NotFoundError
from aerset_domain.insurance_coverage import (
    BEST_FIRST,
    CoverageState,
    NamedPolicy,
    coverage_state,
    policy_state,
)
from aerset_domain.language import Locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import (
    Document,
    DocumentEquipment,
    Equipment,
    EquipmentModel,
)

router = APIRouter(prefix="/equipment", tags=["equipment"])

#: The zone «today» is read in for the purchase date. The product's, like the
#: `MADRID` of `logbook.py` and `shoots.py`: a person in the Canaries is an hour
#: behind it, so Madrid's date is never EARLIER than theirs and a purchase made
#: today there is never refused for being tomorrow.
MADRID = ZoneInfo("Europe/Madrid")

#: Body fields that are ANSWERS and not columns: they come in, they decide
#: something and they are not stored as-is. They are excluded from the
#: `model_dump()` of both write paths, in a single place, so that adding the
#: second one does not depend on somebody remembering both loops.
_ANSWERS = {"class_label_confirmed"}

#: How many times a new piece draws its short code before giving up. One draw in
#: 34 000 collides with a million pieces on the platform; three in a row is a bug.
CODE_DRAWS = 3
#: The index that decides a code is unique (0157). The translation is textual.
CODE_INDEX = "uq_equipment_code"


class EquipmentBase(BaseModel):
    """What is written AND read, without what only travels in one direction.

    `EquipmentOut` used to inherit from `EquipmentIn`, and that stopped working
    when `class_label_confirmed` arrived, which is an answer that comes in and
    never goes out: what goes out is its DATE. Inheriting would have published a
    field that is `None` on every read right beside the one that does answer,
    i.e. two ways of asking the same thing with one of them always blank.

    It is also the trap this repository already has written down the other way
    round (`PieceOut(PieceIn)`, `test_portfolio_limits.py`): a constraint added to
    the input was being applied to what was already stored on the way out. The
    common base is the way out of both.
    """

    category: EquipmentCategory
    brand: str | None = None
    model: str
    # Which catalog row this unit was picked from, when it was. Optional and
    # nothing depends on it being sent: an aircraft that is not in the catalog is
    # a first-class aircraft here. It is a hint, not a claim — the server checks
    # the numbers before believing it, and falls back to matching brand+model so
    # that typing "DJI Mini 4 Pro / 249 g / C0" by hand is recognised as the
    # catalog row it is instead of being punished for not using the picker.
    catalog_model_id: uuid.UUID | None = None
    serial: str | None = None
    # The day its owner says this unit was bought (issue #276, migration 0141).
    # Optional and never derived: `None` is «not recorded», not «bought when it
    # was registered». A date in the future is refused by
    # `_check_the_purchase_date`, on both write paths.
    purchased_on: date | None = None
    weight_g: int | None = None
    # EASA class marking: C0..C6, or LEGACY for an aircraft that has none.
    eas_class: str | None = None
    status: EquipmentStatus = EquipmentStatus.OPERATIONAL
    notes: str | None = None
    # Accessory → aircraft it lives with (controller, batteries, bags). One level only.
    parent_id: uuid.UUID | None = None
    # Manufacturer operating limits. Autofilled from the catalog when a model is
    # picked, and editable: the operator may fly to a tighter limit than the
    # datasheet, and their aircraft may not be in the catalog at all. NULL means
    # "not recorded", and the weather engine falls back to generic thresholds.
    max_wind_ms: Decimal | None = None
    temp_min_c: int | None = None
    temp_max_c: int | None = None
    ip_rating: str | None = None
    # UAS technical fields for the MIR communication (drones only).
    registration: str | None = None
    autonomy_min: int | None = None
    autopilot: str | None = None
    radio_band: str | None = None
    color: str | None = None
    lights: str | None = None
    payload: str | None = None
    vhf: str | None = None
    transponder_s: str | None = None
    emergency_equipment: str | None = None
    forward_vision: str | None = None


class EquipmentIn(EquipmentBase):
    # «¿Lleva tu aparato físicamente la etiqueta de clase?» (issue #232).
    #
    # It is not a spec-sheet field: it is the one answer the catalogue cannot
    # give, because the catalogue describes a model's current production and not
    # an airframe. Without it, picking «DJI Mini 3 Pro» in the dropdown wrote C0
    # onto a 2022 unit that carries no label, with `specs_source=CATALOG` on top,
    # and that pair enters the permit engine as if we had checked it ourselves.
    #
    # `None` is «no se ha contestado» and is NOT «no»: both end up in the same
    # safe place, but a form that leaves the field out and a client that claims
    # the class without answering are different things, and the second is a 422
    # out loud. See `_check_the_class_label_was_answered`.
    class_label_confirmed: bool | None = None


class EquipmentOut(EquipmentBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    # When its owner said that this unit carries the physical class label.
    # DERIVED from the answer, never accepted as a date in the body: whoever
    # could date it by hand could date in 2019 the confirmation of an aircraft
    # they bought yesterday. `None` = nobody has answered yet.
    class_label_confirmed_at: datetime | None
    # Derived, never echoed back from the request: CATALOG only while the weight
    # and the class marking are still the catalog's, USER when the operator put
    # them there, UNKNOWN for rows written before migration 0055.
    specs_source: SpecSource
    # How many faults it has open right now (issue #113). DERIVED: it comes from
    # `Equipment.open_repairs`, which counts the repairs with no closing date,
    # and it is never accepted from a body. It travels here and not in a separate
    # call because it is the only way a broken aircraft warns on EVERY screen
    # that shows it — the inventory and the shoot's ficha included — without each
    # of them deciding on its own whether to ask.
    #
    # It does not replace `status`, nor the other way round: that one is the
    # operator's declaration, and an aircraft can be in the workshop for its
    # scheduled service with no fault at all. Whoever warns looks at both.
    #
    # NO DEFAULT VALUE, and that is half of issue #181. It had a `= 0` that saved
    # nothing —the failure was in EXTRACTING the attribute, not in it being
    # absent— and which is on top of that the worst number that can be invented
    # here: zero open faults is exactly the figure that reads as «este aparato
    # puede volar». A datum like that is measured or it is not answered; it is not
    # filled in for convenience.
    open_repairs: int
    # The SHORT code its label's QR carries, `<origin>/q/<code>` (issue #371,
    # migration 0157). Drawn by the database on insert and never accepted from a
    # body: it is on the OUT model only, like `specs_source`.
    code: str
    # The side of the square label its owner chose, in mm; `None` = automatic
    # (`apps/web/src/lib/label-size.ts`). Written only by
    # `PUT /v1/equipment/{id}/label-size`: the `PATCH` below writes every field of
    # its body, so a client that did not know this one would reset it.
    label_size_mm: int | None = None

    # The `Decimal` travels as a number and not as a string (review #166, B2).
    # It goes on the OUTPUT model and not on `EquipmentIn`, which it inherits
    # from: moving the annotation would move what is ACCEPTED when writing too —
    # the trap this repository already has written down for `PieceOut(PieceIn)`.
    # See `wind_as_number`.
    @field_serializer("max_wind_ms", when_used="json")
    def _wind(self, v: Decimal | None) -> float | None:
        return wind_as_number(v)


class CoveringPolicyOut(BaseModel):
    """One `INSURANCE` paper that NAMES this unit (migration 0142, issue #281).

    Copied from the document at read time and never stored twice: the insurer,
    the policy number and the expiry are the document's columns, so correcting
    them on `/studio/documentos` corrects every chip that shows them.
    """

    document_id: uuid.UUID
    title: str
    #: The insurer. `documents.issuer`, which on an insurance is the company.
    issuer: str | None
    #: The policy number. `documents.doc_number`.
    doc_number: str | None
    expires_on: date | None
    #: `False` while the expiry is the automatic reading's suggestion and nobody
    #: has confirmed it — the state is computed on it all the same, exactly as
    #: strictly as the flight manual does, and the screen says so beside it.
    confirmed: bool
    #: This policy on its own against today. Never `NONE`.
    state: CoverageState


class InsuranceCoverageOut(BaseModel):
    """What the policies ON FILE say about a unit, and nothing more (#223).

    `NONE` is «ninguna póliza registrada nombra esta pieza», never «no está
    asegurada»: a policy can exist in a drawer and not in the studio. `state` is
    the BEST policy's (see `aerset_domain.insurance_coverage`) and every policy
    travels in `policies` with its own, so an expired one is never hidden behind
    a valid one.
    """

    state: CoverageState
    #: The day the states were computed against: Madrid's today, like the
    #: purchase date's. A screen that caches the payload can say how old it is.
    as_of: date
    #: Best first, then the most recent expiry.
    policies: list[CoveringPolicyOut]


class EquipmentInventoryOut(EquipmentOut):
    """A row of the inventory, with what the policies on file say about it (#281).

    A subclass and not a field on `EquipmentOut` because `EquipmentOut` is also
    what a SHOOT carries (`routes/shoots.py`), and the coverage there would be a
    second query nobody reads. Here it is ONE query for the whole inventory
    (`coverage_of`), not one per row.

    NO DEFAULT, like `open_repairs`: a coverage that failed to be computed must
    not come out as «nothing names it», which is the reading a default would
    produce.
    """

    coverage: InsuranceCoverageOut


class EquipmentDetailOut(EquipmentInventoryOut):
    """One piece of kit, plus what only its FLIGHTS can say about it (#245).

    ## Why a subclass and not two more fields on the list's model

    Because `EquipmentInventoryOut` (and `EquipmentOut` under it) is also the
    list's model, and these two fields cost a
    `GROUP BY` over `flights` per row: on the list they would be one query per
    piece of kit, which is the N+1 this module already avoided once by answering
    through `_releer`. A studio with forty items would pay forty grouped scans of
    its logbook to paint a table that does not show firmware.

    **It is NOT the trap this file has written down about `EquipmentOut(EquipmentIn)`.**
    That one was an OUTPUT model inheriting an INPUT model, so a constraint added to
    what is accepted silently became a constraint on what is already stored. This is
    an output extending an output: nothing here is ever validated on the way in, and
    `EquipmentIn` is untouched.

    ## Why firmware and not «the aircraft's current firmware»

    Because we do not know that, and the difference matters on a maintenance
    screen. What we know is what the RECORDS said, flight by flight: `last_firmware`
    is the version on the most recent flight that reported one, which is a fact with
    a date behind it and not a claim about the aircraft sitting in the bag. An
    aircraft updated yesterday and not flown since still reads as the old version
    here, and that is correct — nothing has measured the new one.
    """

    #: The version on the most recent flight that reported one, or `None` when no
    #: flight of this aircraft came off a DJI record. `None` is not «no firmware»:
    #: only a DJI record carries it, so a book of typed rows and Litchi CSVs has
    #: nothing to show, and that is what the empty list beside it says.
    last_firmware: str | None = None
    #: Every distinct version, newest sighting first, with the window of flights it
    #: was seen on. The shape is `logbook.FirmwareSighting`, computed by the one
    #: `GROUP BY` that both routes call — `logbook.firmware_seen`, which lives there
    #: because that module owns `flights`.
    firmware_seen: list[FirmwareSighting] = []


def _check_the_class_label_was_answered(body: EquipmentIn, *, locale: Locale) -> None:
    """A form is a courtesy; the frontier is this (issue #232).

    The rule leans on the CLASS and not on the link to the catalogue, and that is
    the part to read slowly: the label belongs to the unit wherever the number
    came from, so a `C1` typed by hand onto an aircraft that is not in the
    catalogue claims exactly the same thing as one inherited from the dropdown.
    Tying it to `catalog_model_id` would have left half the hole open.

    Both directions, because they are two different lies:

    - Claiming a class without having answered yes. The screen can no longer get
      here —leaving the checkbox unticked stores `LEGACY`, which is the safe
      side— so only another client reaches this, and that one is told out loud
      what is missing instead of having its datum quietly degraded behind its
      back. Degrading in silence would mean writing `LEGACY` for somebody who
      claimed `C1`, and `LEGACY` above 250 g FORBIDS flying in a city: a change
      that decides a verdict cannot happen without anybody saying so.
    - Confirming a label on an aircraft recorded as unmarked. There is no label
      to confirm, so the answer means nothing and storing it would leave a date
      backing a void.
    """
    confirmed = body.class_label_confirmed is True
    if claims_a_class_label(body.eas_class):
        if not confirmed:
            raise InvalidEquipment(
                refusal("equipment.class_label_unconfirmed", locale),
                code="equipment.class_label_unconfirmed",
            )
    elif confirmed:
        raise InvalidEquipment(
            refusal("equipment.confirmed_without_a_class", locale),
            code="equipment.confirmed_without_a_class",
        )


def _check_the_purchase_date(body: EquipmentIn, *, locale: Locale) -> None:
    """A unit cannot have been bought on a day that has not happened yet (#276).

    The rule is the route's and not a `CHECK` in the table: a constraint that
    reads the clock is not immutable, so it would answer differently on the day
    a dump is restored than on the day the row was written (see migration 0141).
    «Today» is Madrid's, which is never behind any Spanish zone.

    There is no lower bound on purpose. An old airframe bought second-hand
    decades ago is still a date its owner can give, and inventing a floor would
    refuse a true one.
    """
    if body.purchased_on is not None and body.purchased_on > datetime.now(MADRID).date():
        raise InvalidEquipment(
            refusal("equipment.purchased_in_the_future", locale),
            code="equipment.purchased_in_the_future",
        )


def _confirmed_at(body: EquipmentIn, previous: Equipment | None, now: datetime) -> datetime | None:
    """When the label was confirmed, keeping the date that was already there.

    It is stamped again only when the answer goes from not given to given, or
    when the confirmed class CHANGES — a C1 is not backed by the look that backed
    a C0. Re-stamping on every save would turn «confirmada el 12 de marzo» into
    «confirmada hoy» for somebody who only came to correct the wind figure, i.e.
    a date that person never gave.
    """
    if not claims_a_class_label(body.eas_class) or body.class_label_confirmed is not True:
        return None
    if (
        previous is not None
        and previous.class_label_confirmed_at is not None
        and normalize_eas_class(previous.eas_class) == normalize_eas_class(body.eas_class)
    ):
        return previous.class_label_confirmed_at
    return now


async def _resolve_specs(
    session: AsyncSession, body: EquipmentIn
) -> tuple[uuid.UUID | None, SpecSource]:
    """Which catalog model this is, and whether its specs are still that model's.

    Two questions on purpose, and the second is the one the permit engine cares
    about. Picking a model and then correcting the weight — which the form
    invites, because the engine keys on the aircraft that flies and not on the
    brochure — keeps the link and drops the provenance to USER.

    A `catalog_model_id` that does not resolve is NOT an error: the row may have
    been retired from the catalog since. It just stops backing any claim.
    """
    catalog_row: EquipmentModel | None = None
    if body.catalog_model_id is not None:
        catalog_row = await session.get(EquipmentModel, body.catalog_model_id)
    if catalog_row is None and body.brand and body.model:
        catalog_row = await session.scalar(
            select(EquipmentModel)
            .where(
                func.lower(func.btrim(EquipmentModel.brand)) == body.brand.strip().lower(),
                func.lower(func.btrim(EquipmentModel.model)) == body.model.strip().lower(),
            )
            .limit(1)
        )
    source = resolve_specs_source(
        catalog_weight_g=catalog_row.weight_g if catalog_row else None,
        catalog_eas_class=catalog_row.eas_class if catalog_row else None,
        weight_g=body.weight_g,
        eas_class=body.eas_class,
        # The catalogue row backs the weight and the existence of the
        # certification; that THIS unit carries the label can only be claimed by
        # whoever has it in front of them, and that is why it travels separately
        # all the way here.
        class_label_confirmed=body.class_label_confirmed is True,
    )
    return (catalog_row.id if catalog_row else None), source


async def _validate_parent(
    session: AsyncSession,
    tenant_id: str,
    parent_id: uuid.UUID | None,
    item_id: uuid.UUID | None = None,
    *,
    locale: Locale,
) -> None:
    """Keep the accessory → aircraft link flat and inside the tenant.

    A parent from another tenant is indistinguishable from one that does not
    exist: the tenant-scoped lookup 404s either way, leaking nothing.
    """
    if parent_id is None:
        return
    if parent_id == item_id:
        raise InvalidEquipment(
            refusal("equipment.cannot_belong_to_itself", locale),
            code="equipment.cannot_belong_to_itself",
        )
    parent = await get_tenant_owned_or_404(session, Equipment, tenant_id, parent_id)
    if parent.parent_id is not None:
        raise InvalidEquipment(
            refusal("equipment.parent_already_belongs", locale),
            code="equipment.parent_already_belongs",
        )
    if item_id is not None:
        child = await session.scalar(
            select(Equipment.id)
            .where(Equipment.parent_id == item_id, Equipment.tenant_id == tenant_id)
            .limit(1)
        )
        if child is not None:
            raise InvalidEquipment(
                refusal("equipment.already_has_accessories", locale),
                code="equipment.already_has_accessories",
            )


async def _releer(session: AsyncSession, tenant_id: str, item_id: uuid.UUID) -> Equipment:
    """Return the row AS IT IS READ, never as it has just been built (issue #181).

    A freshly created object has been through no `select()`, so its relationships
    are not loaded: `EquipmentOut.open_repairs` walks `Equipment.repairs` while
    serialising and that, inside asynchronous code, is not one query too many —
    it is a `MissingGreenlet`, i.e. a 500 on creation. The model's
    `lazy="selectin"` covers every READ path and only that one; the warning
    written in `models.py` described this exact failure.

    This is the shape `repairs.py::_load` and `shoots.py::_load_shoot` already use
    —the two sibling routes of the same issue #113— and the reason for choosing
    it over the other three is that this one ANSWERS BY READING. That a new
    aircraft has zero open faults is a figure measured against the database, not
    a claim of ours; and since the POST's body comes out of the same `select()` as
    the GET's, the two say the same thing by construction and not because
    somebody squared them up.

    What was discarded, with its reason:

    - `session.refresh(item, ["repairs"])` — fixes today's field by naming the
      relationship in a second place. The day another derived field appears, the
      500 comes back and nobody remembers this list.
    - Initialising the collection on the new object (`item.repairs = []`) — it is
      `viewonly`, so SQLAlchemy does not accept it without complaining; and above
      all it CLAIMS the zero instead of reading it. On a creation it is right by
      accident, and the same line copied into the edit path would lie.
    - Letting Pydantic's default value answer — it was already there and it
      prevented nothing, because the error happens while extracting the
      attribute. See `EquipmentOut`.

    `populate_existing`: the row is already in this session's identity map and
    without this the loading strategies are not guaranteed to be applied again.
    Same reason as in the two routes cited above.
    """
    return (
        await session.execute(
            select(Equipment)
            .where(Equipment.id == item_id, Equipment.tenant_id == tenant_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


def _today() -> date:
    """Madrid's today, the product's (see `MADRID`)."""
    return datetime.now(MADRID).date()


async def coverage_of(
    session: AsyncSession,
    tenant_id: str,
    equipment_ids: list[uuid.UUID],
    *,
    today: date,
) -> dict[uuid.UUID, InsuranceCoverageOut]:
    """What the policies on file say about each of these units, in ONE query.

    The join is on BOTH columns of the composite key and filters the tenant
    explicitly as well as running under RLS — the belt `document_expiry` wears
    since a superuser on a laptop read every studio's papers.

    **`kind = INSURANCE` is filtered here again**, although the route refuses to
    name kit on any other paper and the `PATCH` that moves a paper off
    `INSURANCE` drops its links: a row written by any other path (a restore, a
    direct write) must not make a manual read as a policy on a chip.
    """
    found: dict[uuid.UUID, list[CoveringPolicyOut]] = {i: [] for i in equipment_ids}
    if not equipment_ids:
        return {}
    rows = await session.execute(
        select(
            DocumentEquipment.equipment_id,
            Document.id,
            Document.title,
            Document.issuer,
            Document.doc_number,
            Document.expires_on,
            Document.confirmed,
        )
        .join(
            Document,
            (Document.id == DocumentEquipment.document_id)
            & (Document.tenant_id == DocumentEquipment.tenant_id),
        )
        .where(
            DocumentEquipment.tenant_id == tenant_id,
            DocumentEquipment.equipment_id.in_(equipment_ids),
            Document.kind == DocumentKind.INSURANCE.value,
        )
    )
    for equipment_id, doc_id, title, issuer, number, expires_on, confirmed in rows:
        found[equipment_id].append(
            CoveringPolicyOut(
                document_id=doc_id,
                title=title,
                issuer=issuer,
                doc_number=number,
                expires_on=expires_on,
                confirmed=confirmed,
                state=policy_state(expires_on, today),
            )
        )
    out: dict[uuid.UUID, InsuranceCoverageOut] = {}
    for equipment_id, policies in found.items():
        # Best first, then the latest expiry; the undated sort as «latest» inside
        # their own rank, which is only a tiebreak and decides nothing.
        policies.sort(
            key=lambda p: (
                BEST_FIRST.index(p.state),
                -(p.expires_on.toordinal() if p.expires_on else 0),
                p.title,
            )
        )
        out[equipment_id] = InsuranceCoverageOut(
            state=coverage_state(
                (NamedPolicy(str(p.document_id), p.expires_on) for p in policies), today
            ),
            as_of=today,
            policies=policies,
        )
    return out


@router.get("", response_model=list[EquipmentInventoryOut])
async def list_equipment(
    session: DbSession, principal: CurrentPrincipal
) -> list[EquipmentInventoryOut]:
    rows = await session.execute(
        select(Equipment)
        .where(Equipment.tenant_id == principal.tenant_id)
        .order_by(Equipment.category, Equipment.model)
    )
    items = list(rows.scalars())
    coverage = await coverage_of(
        session, principal.tenant_id, [i.id for i in items], today=_today()
    )
    return [
        EquipmentInventoryOut(
            **EquipmentOut.model_validate(item).model_dump(), coverage=coverage[item.id]
        )
        for item in items
    ]


@router.post("", response_model=EquipmentDetailOut, status_code=201)
async def create_equipment(
    body: EquipmentIn, session: DbSession, principal: CurrentPrincipal
) -> EquipmentDetailOut:
    await enforce_quota(session, principal.tenant_id, "equipment", locale=principal.locale)
    _check_the_class_label_was_answered(body, locale=principal.locale)
    _check_the_purchase_date(body, locale=principal.locale)
    await _validate_parent(session, principal.tenant_id, body.parent_id, locale=principal.locale)
    model_id, source = await _resolve_specs(session, body)
    confirmed_at = _confirmed_at(body, None, datetime.now(UTC))
    # The short code is drawn by the DATABASE (0157). A draw that collides with any
    # piece on the platform is the unique index's to catch, and it is drawn again
    # inside a SAVEPOINT — a failed statement aborts the whole transaction in
    # PostgreSQL, so without `begin_nested()` the second try would never run.
    for draw in range(CODE_DRAWS):
        item = Equipment(
            tenant_id=principal.tenant_id,
            # `exclude`: the answer is not a column, its DATE is. Without this the
            # `**` would pass it as a model attribute and blow up while building it.
            **{**body.model_dump(exclude=_ANSWERS), "catalog_model_id": model_id},
            specs_source=source,
            class_label_confirmed_at=confirmed_at,
        )
        try:
            async with session.begin_nested():
                session.add(item)
                await session.flush()
        except IntegrityError as exc:
            if CODE_INDEX not in str(exc.orig) or draw == CODE_DRAWS - 1:
                raise
            continue
        break
    await _reach_the_flights_it_already_flew(session, item)
    return await _detail(
        session, principal.tenant_id, await _releer(session, principal.tenant_id, item.id)
    )


async def _reach_the_flights_it_already_flew(
    session: AsyncSession, item: Equipment, *, was: tuple[str, str | None] | None = None
) -> None:
    """A pack registered today gets the flights it ALREADY flew (#245, migration 0123).

    **This is the write that closes the gap wave 76d could only publish as a
    number.** `flights.battery_id` is written when an import is confirmed, so a
    studio that confirms its records first and registers the pack afterwards — the
    normal order, measured: of the owner's 35 real records the packs they name are
    in the inventory zero times until somebody types them in — left every one of
    those flights unlinked for ever. `GET /equipment/{id}/battery-health` joins on
    that column, so the pack's own screen showed an empty series.

    **It runs on a CATEGORY and a SERIAL and nothing else.** A camera has no
    `battery_sn` to match and a pack registered with the serial field blank is a row
    that matches every record that carried no serial — which is why
    `logbook.battery_in_inventory` refuses the empty string, and why this refuses to
    even ask.

    **On an edit it runs only when one of those two CHANGED** (`was`). The
    statement is idempotent — it fills a `NULL` and finds nothing the second time —
    so running it on every edit would be correct and merely wasteful; not running it
    when the serial is corrected would be a silent hole, which is the expensive half.
    Renaming a pack is by far the commonest edit and it has no flights to reach.

    Nothing is created and nothing is decided: see `relink_the_flights_of_this_studio`.
    """
    serial = (item.serial or "").strip()
    if item.category != EquipmentCategory.BATTERY or not serial:
        return
    if was is not None and was == (item.category, serial):
        return
    await relink_the_flights_of_this_studio(session)


async def _detail(session: AsyncSession, tenant_id: str, item: Equipment) -> EquipmentDetailOut:
    """The row plus what only its own FLIGHTS can say about it.

    The base fields go through `model_validate` off the row rather than being handed
    back as the ORM object, because two of the fields are not on the row at all. It
    is the same `from_attributes` path FastAPI would have taken; doing it here is
    what lets the derived pair be attached without inventing attributes on a mapped
    instance — the failure `_releer` documents from the other side.

    **All THREE write-or-read routes go through it, and that is not tidiness.**
    `test_equipment_create.py::test_the_creation_answers_the_SAME_as_the_read`
    asserts that the body of a POST equals the body of the GET, and it caught this
    the moment the two fields existed on one of them only. That property is this
    module's own rule (see `_releer`), and the cost of keeping it is one grouped
    query over a logbook that, for a piece of kit somebody has just created, has no
    rows at all.
    """
    seen = await firmware_seen(session, tenant_id, item.id)
    coverage = await coverage_of(session, tenant_id, [item.id], today=_today())
    return EquipmentDetailOut(
        **EquipmentOut.model_validate(item).model_dump(),
        coverage=coverage[item.id],
        # The first row is the newest sighting (`logbook.firmware_seen` orders by
        # `max(flown_on)` descending), so «the last one» is read and not computed a
        # second time here.
        last_firmware=seen[0].firmware if seen else None,
        firmware_seen=seen,
    )


@router.get("/batteries", response_model=BatteriesSeenOut)
async def batteries_seen(session: DbSession, principal: CurrentPrincipal) -> BatteriesSeenOut:
    """Every battery the studio's flight records name, registered or not (#245).

    **It is declared HERE and above `/{equipment_id}`, and that placement is the
    whole of it.** This router carries `GET /equipment/{equipment_id}` with a
    `uuid.UUID` parameter and is included in `main.py` BEFORE the module that owns
    the battery arithmetic, so the same path declared there would never be reached:
    the literal would be matched by the UUID parameter and answered with a 422
    about a malformed id. Route shadowing produces no error and no log line — it
    produces a wrong answer, and this repository has already paid for it once (the
    twelve-day outage `test_route_precedence.py` was written for). The only order
    an edit to `main.py` cannot break is the declaration order INSIDE one router.

    The arithmetic stays in `routes/battery_health.py` with the rest of the
    battery's, exactly as `firmware_seen` stays in `logbook.py` although two
    routers publish it: one query, one shape, and two copies of a `GROUP BY`
    drift.

    Any member, like the inventory it is read beside.
    """
    return await batteries_from_the_records(session, principal.tenant_id)


class ScannedEquipmentOut(BaseModel):
    """The piece a short code names — only what a scan needs to say «this is it»."""

    id: uuid.UUID
    code: str
    category: EquipmentCategory
    brand: str | None
    model: str
    serial: str | None


@router.get("/by-code/{code}", response_model=ScannedEquipmentOut)
async def equipment_by_code(
    code: str, session: DbSession, principal: CurrentPrincipal
) -> ScannedEquipmentOut:
    """The piece behind a label's short code (`/q/<code>`, issue #371).

    **Unknown, malformed and ANOTHER studio's code are the same 404**, by
    construction and not by an `if`: the code is folded by
    `equipment_code.normalize` and looked up UNDER RLS with this studio's context
    (plus the explicit `tenant_id`, the belt), so a code that exists elsewhere on
    the platform simply is not there. Telling «not yours» from «nobody's» would be
    an oracle for enumerating other studios' kit.

    Declared above `/{equipment_id}` like `/batteries`: the declaration order inside
    one router is the only one an edit to `main.py` cannot break.
    """
    folded = equipment_code.normalize(code)
    item = None
    if folded is not None:
        item = (
            await session.execute(
                select(Equipment).where(
                    Equipment.code == folded, Equipment.tenant_id == principal.tenant_id
                )
            )
        ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("Equipment", code)
    return ScannedEquipmentOut(
        id=item.id,
        code=item.code,
        category=EquipmentCategory(item.category),
        brand=item.brand,
        model=item.model,
        serial=item.serial,
    )


class LabelSizeIn(BaseModel):
    """The side of the square label, in mm, or `null` for automatic."""

    size_mm: int | None = Field(default=None, ge=10, le=100)


@router.put("/{equipment_id}/label-size", status_code=204)
async def set_label_size(
    equipment_id: uuid.UUID, body: LabelSizeIn, session: DbSession, principal: CurrentPrincipal
) -> None:
    """The owner's choice of label size for this piece (issue #371).

    Its own route because the inventory's `PATCH` REPLACES the resource: every
    client that does not know this field would reset it on its next save. Any
    member, like the inventory. The range is the `CHECK` of 0157; which standard
    format a size is, is the label sheet's business (`lib/label-size.ts`).
    """
    item = await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, equipment_id)
    item.label_size_mm = body.size_mm
    await session.flush()


@router.get("/{equipment_id}", response_model=EquipmentDetailOut)
async def get_equipment(
    equipment_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> EquipmentDetailOut:
    """One piece of kit, with the firmware its own flights have reported (#245)."""
    item = await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, equipment_id)
    return await _detail(session, principal.tenant_id, item)


@router.patch("/{equipment_id}", response_model=EquipmentDetailOut)
async def update_equipment(
    equipment_id: uuid.UUID, body: EquipmentIn, session: DbSession, principal: CurrentPrincipal
) -> EquipmentDetailOut:
    item = await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, equipment_id)
    _check_the_class_label_was_answered(body, locale=principal.locale)
    _check_the_purchase_date(body, locale=principal.locale)
    await _validate_parent(
        session, principal.tenant_id, body.parent_id, equipment_id, locale=principal.locale
    )
    # Recomputed on every edit, and that is the point: correcting the weight of
    # an aircraft that came from the catalog has to stop it being presented as a
    # figure we checked. A provenance that only got written on creation would go
    # stale exactly where it matters.
    model_id, source = await _resolve_specs(session, body)
    confirmed_at = _confirmed_at(body, item, datetime.now(UTC))
    # Read BEFORE the loop below overwrites the row: what the relink needs to know
    # is whether the pair (category, serial) moved, and after the walk there is no
    # copy of the old one left to compare against.
    was = (item.category, (item.serial or "").strip())
    # `_ANSWERS` out of the walk for the same reason as on creation, and here
    # with one extra edge: this loop writes EVERY field of the model, so an answer
    # slipped in here would stop being an answer and become a column the body
    # writes — which is literally what `specs_source` cannot be. It is the trap
    # #211 measured in `PATCH /v1/crew/{id}`.
    for key, value in body.model_dump(exclude=_ANSWERS).items():
        setattr(item, key, value)
    item.catalog_model_id = model_id
    item.specs_source = source
    item.class_label_confirmed_at = confirmed_at
    await session.flush()
    await _reach_the_flights_it_already_flew(session, item, was=was)
    # This row DID arrive through a `select()`, so today the collection is loaded
    # and this re-read fixes no present bug. It goes in anyway, and on purpose:
    # this file's rule becomes «every write route answers by the same path as the
    # GET», one shape instead of two, so nobody has to work out which of the two
    # was the safe one. It is what `repairs.py::update_repair` already does, which
    # also re-reads a row it already had.
    return await _detail(
        session, principal.tenant_id, await _releer(session, principal.tenant_id, equipment_id)
    )


@router.delete("/{equipment_id}", status_code=204)
async def delete_equipment(
    equipment_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Hard delete, with a brake the database enforces and this message explains.

    Its own repairs go with it (`CASCADE` from 0072, like the maintenance): an
    aircraft's fault history means nothing without the aircraft. What does NOT go
    is the line in which this aircraft is recorded as the **part fitted in
    another one's repair** — there the FK is `NO ACTION`, so without this check
    the `DELETE` would blow up against the key with a 500 on a screen that does
    not talk about repairs. It is exactly the trap 0065 measured, one floor down.

    It is refused instead of unlinked because a battery recorded as the one that
    went into a repair is the answer to «¿qué pieza le pusisteis?», and deleting
    it from the inventory does not delete that it was that one.
    """
    item = await get_tenant_owned_or_404(session, Equipment, principal.tenant_id, equipment_id)
    parts = await count_parts_of_equipment(session, principal.tenant_id, equipment_id)
    # Two codes and two `raise`s, not a `{count}` with a noun glued on. Spanish
    # agrees the noun with the number INSIDE the sentence, so one template can
    # only be right for one of the two; and the key has to be a literal at the
    # raise site (`test_error_codes.py`), so choosing it into a variable is not
    # available either. Each language writes its own two.
    if parts == 1:
        raise EquipmentConflict(
            refusal("equipment.used_as_a_replaced_part_one", principal.locale, count=parts),
            code="equipment.used_as_a_replaced_part_one",
        )
    if parts:
        raise EquipmentConflict(
            refusal("equipment.used_as_a_replaced_part_many", principal.locale, count=parts),
            code="equipment.used_as_a_replaced_part_many",
        )
    await session.delete(item)
