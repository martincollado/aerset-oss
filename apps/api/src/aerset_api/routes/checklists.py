# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operational field checklists — the ones the pilot runs, not the ones the
permit engine derives.

Two checklists live in `checklist_items` and they are complementary, never
competing:

- `origin = ENGINE`: which paperwork this flight needs. Derived by
  `evaluate_shoot`, rebuilt on every evaluation, not editable.
- `origin = OPERATIONAL`: preflight, postflight and preshoot. Instantiated from
  a template, ticked off in the field, personalised per shoot. `evaluate_shoot`
  never touches these.

Templates are both platform-provided and tenant-extensible, the same shape as
`permit_rules`: Aerset ships three global templates (`tenant_id IS NULL`) that
every tenant reads, and a tenant may add its own on top — and, since issue #229,
may switch off a house line ONE AT A TIME
(`tenant_checklist_item_overrides`, migration 0094), which is
`PUT /permit-rules/{code}/toggle` for checklist items and keyed the same way: on
the item's stable `key`, never on a row id.

## What backs a line, and why a tenant cannot declare it

Every item carries a `ChecklistBacking`. `SOURCED` promises a published text with
its `source_url` and the `reviewed_at` we read it on; everything else is an
operating criterion and says so. **A tenant's items are always `OPERATIONAL`, and
that is derived here rather than accepted from the body** — `reviewed_at` asserts
something about OUR review work, exactly like `equipment.specs_source` and
`permit_rules.lead_time_verified`, so it lives on the OUT model and not on the IN
one. The database holds the other half: a `CHECK` refuses a sourced line with no
source (migration 0094), so a caller that never asks the enum still cannot write
one.

## Three classes of text, and only one of them is translated (issue #248)

A checklist a pilot reads mixes three kinds of line, and this module is where the
difference becomes a response:

1. **House points** (`origin = OPERATIONAL`, keys `preshoot.` / `preflight.` /
   `postflight.`). Our operating criterion, stored as data. **Served in the
   account's language**, `principal.locale`, resolved on the way out.
2. **Engine-derived points** (`origin = ENGINE`). **Never translated, and that is
   the normative frontier of issue #226 rather than a gap.** Their text is
   `permit_rules.checklist_label` — what the product AFFIRMS about the
   regulation, and German regulation is ANOTHER regulation, not a translation of
   this one. A catalogue served in English is the fastest way for somebody to fly
   in Bavaria on AESA's deadlines. `test_i18n_frontier.py` holds that line, and
   nothing in this module touches an ENGINE row: every query here filters
   `origin = OPERATIONAL`, and the engine rows leave through
   `GET /v1/shoots/{id}` one module over.
3. **A tenant's own points** (`own.*`, and lines typed straight into a shoot).
   **Shown exactly as typed.** Translating somebody else's checklist is editing
   it.

**The wire does not move**: `label` stays `label` and carries whichever language
this reader gets, so `/studio/rodajes/[id]/operaciones.astro`, `/studio/normativa`
and the phone print exactly what they printed before. That is the decision, not a
coincidence — a `label_en` beside `label` would put the language choice in three
clients instead of one server, and `test_wire_field_names.py` would need a pair
edited in each of them.

**Two resolvers, because the two readers hold different things.** A template row
carries its own `label_i18n` (migration 0119), so it is read off the row being
served. An instantiated `checklist_items` row has no template to join to — the
copy is detached ON PURPOSE — so it resolves BY KEY against the house catalogue,
which is what lets a shoot instantiated months ago read in English and a re-worded
house point read current. The stored Spanish is the fallback in both.

## Who can (issue #186 audit)

**Any member.** An operational checklist is exactly the day's work: it is written
and ticked off by whoever is in the field, who is almost never the person signing
the invoices.

**And it carries no plan quota, on any of the four rungs.** Charging for a safety
list pushes people into skipping it, which is `entitlements.py`'s header applied
and not an exception to it. The absence is pinned in `test_entitlements.py`, like
the crew's (#114) and the repairs logbook's (#113).

"""

import uuid
from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from aerset_api.auth import CurrentPrincipal
from aerset_api.channel_hub import ring_shoot
from aerset_api.deps import DbSession
from aerset_api.refusals import InvalidChecklist
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_domain import kit_checklist
from aerset_domain.checklists import (
    TENANT_KEY_PREFIX,
    house_label,
    label_from_item,
    summarise,
    text_from_i18n,
)
from aerset_domain.enums import ChecklistBacking, ChecklistState
from aerset_domain.errors import NotFoundError
from aerset_domain.language import Locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import (
    ChecklistItem,
    ChecklistKind,
    ChecklistOrigin,
    ChecklistTemplate,
    Shoot,
    TenantChecklistItemOverride,
)

router = APIRouter(tags=["checklists"])

# Operational rows sort AFTER the engine's, which start at 0. They are shown on
# their own page, but the offset keeps the two blocks apart in any list that
# happens to read the table whole.
OPERATIONAL_SORT_BASE = 1000


class ChecklistTemplateItemIn(BaseModel):
    """One line of a template AS IT IS WRITTEN BY A TENANT. `section` is the block
    it belongs to ("Meteorología", "Revisiones de seguridad"…), free text on
    purpose: the blocks of an operational checklist are the operator's, not the
    platform's.

    It carries neither `key` nor `backing` nor a source, and that absence is the
    frontier: both are derived server-side (see this module's header). This is
    also why `ChecklistTemplateItemOut` does NOT inherit from it — the
    `PieceOut(PieceIn)` lesson, where a rule meant for what is being written got
    applied to everything already stored.
    """

    section: str = Field(max_length=60)
    label: str = Field(max_length=300)
    sort: int = 0


class ChecklistTemplateItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    section: str
    label: str
    sort: int = 0
    backing: ChecklistBacking = ChecklistBacking.OPERATIONAL
    source_url: str | None = None
    reviewed_at: date | None = None
    #: Computed per request, exactly like `PermitRuleOut.disabled_by_tenant`.
    disabled_by_tenant: bool = False


class ChecklistTemplateIn(BaseModel):
    kind: ChecklistKind
    title: str = Field(max_length=200)
    description: str | None = None
    items: list[ChecklistTemplateItemIn] = Field(default_factory=list)


class ChecklistTemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: ChecklistKind
    title: str
    description: str | None
    is_global: bool
    items: list[ChecklistTemplateItemOut]


class OperationalItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    section: str
    state: ChecklistState
    sort: int
    origin: ChecklistOrigin
    backing: ChecklistBacking | None = None
    source_url: str | None = None
    reviewed_at: date | None = None
    item_key: str | None = None


class OperationalItemIn(BaseModel):
    section: str = Field(max_length=60)
    label: str = Field(max_length=300)


class InstantiateIn(BaseModel):
    template_id: uuid.UUID


class ItemToggle(BaseModel):
    disabled: bool


def _template_out(
    row: ChecklistTemplate, disabled: set[str], locale: Locale
) -> ChecklistTemplateOut:
    """One template as this reader gets it.

    The label is resolved off the ROW: a global row carries `label_i18n` and a
    tenant's own row does not, so the third class of text comes out as typed
    without a single branch naming it. `model_validate` drops `label_i18n`
    itself — it is not a field of the OUT model and it must not become one: the
    browser has no business choosing a language the account already chose.
    """
    items = []
    for raw in sorted(row.items or [], key=lambda i: i.get("sort", 0)):
        item = ChecklistTemplateItemOut.model_validate(raw)
        item.label = label_from_item(raw, locale)
        item.disabled_by_tenant = item.key in disabled
        items.append(item)
    return ChecklistTemplateOut(
        id=row.id,
        kind=ChecklistKind(row.kind),
        title=text_from_i18n(row.title, row.title_i18n, locale),
        description=(
            text_from_i18n(row.description, row.description_i18n, locale)
            if row.description is not None
            else None
        ),
        is_global=row.tenant_id is None,
        items=items,
    )


async def _disabled_keys(session: DbSession, tenant_id: str) -> set[str]:
    return {
        key
        for (key,) in (
            await session.execute(
                select(TenantChecklistItemOverride.item_key).where(
                    TenantChecklistItemOverride.tenant_id == tenant_id,
                    TenantChecklistItemOverride.disabled.is_(True),
                )
            )
        ).all()
    }


async def _visible_templates(session: DbSession, tenant_id: str) -> list[ChecklistTemplate]:
    """The platform's templates plus this tenant's own.

    RLS already limits visibility to global rows + this tenant's; the explicit
    filter is the belt to that braces, per the project's tenancy rules.
    """
    rows = await session.execute(
        select(ChecklistTemplate)
        .where(
            ChecklistTemplate.active.is_(True),
            (ChecklistTemplate.tenant_id.is_(None)) | (ChecklistTemplate.tenant_id == tenant_id),
        )
        .order_by(ChecklistTemplate.sort, ChecklistTemplate.created_at)
    )
    return list(rows.scalars())


@router.get("/checklist-templates", response_model=list[ChecklistTemplateOut])
async def list_templates(
    session: DbSession, principal: CurrentPrincipal
) -> list[ChecklistTemplateOut]:
    rows = await _visible_templates(session, principal.tenant_id)
    disabled = await _disabled_keys(session, principal.tenant_id)
    return [_template_out(r, disabled, principal.locale) for r in rows]


@router.post("/checklist-templates", response_model=ChecklistTemplateOut, status_code=201)
async def create_template(
    body: ChecklistTemplateIn, session: DbSession, principal: CurrentPrincipal
) -> ChecklistTemplateOut:
    """A tenant's own template. Never global: `tenant_id` comes from the caller,
    and the RLS write policy rejects anything else anyway.

    The keys are minted HERE and never taken from the body. Two things follow
    from that and both are load-bearing: a tenant cannot forge a house key like
    `preflight.safety.rth` and thereby switch off, or shadow, a line of the
    catalogue; and every item comes out `OPERATIONAL`, which is the only backing a
    tenant can truthfully claim.
    """
    if not body.items:
        raise InvalidChecklist(
            refusal("checklist.template_needs_an_item", principal.locale),
            code="checklist.template_needs_an_item",
        )
    row = ChecklistTemplate(
        tenant_id=principal.tenant_id,
        kind=body.kind,
        title=body.title,
        description=body.description,
        items=[
            {
                **item.model_dump(),
                "key": f"{TENANT_KEY_PREFIX}{n}",
                "backing": ChecklistBacking.OPERATIONAL.value,
            }
            for n, item in enumerate(body.items)
        ],
        sort=100,
    )
    session.add(row)
    await session.flush()
    return _template_out(row, await _disabled_keys(session, principal.tenant_id), principal.locale)


@router.put("/checklist-templates/items/{item_key}/toggle", status_code=204)
async def toggle_item(
    item_key: str, body: ItemToggle, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Switch one line of a HOUSE template off for this tenant, or back on.

    The mirror of `PUT /permit-rules/{code}/toggle`, and ungated for the same
    reason written there: deciding which checks apply to your own operation is
    not a bespoke feature, and charging for it would be charging to fly safely.

    Only a line that exists in a GLOBAL template can be toggled. A tenant edits
    its own template by rewriting it — an override on a key nobody publishes
    would be a row that switches off nothing and that nothing ever cleans up. A
    key that is not in the catalogue is a 404, so this cannot be used to probe
    for keys either.
    """
    keys = {
        item.get("key")
        for template in await _visible_templates(session, principal.tenant_id)
        if template.tenant_id is None
        for item in template.items or []
    }
    if item_key not in keys:
        raise NotFoundError("ChecklistTemplateItem", item_key)

    override = (
        await session.execute(
            select(TenantChecklistItemOverride).where(
                TenantChecklistItemOverride.tenant_id == principal.tenant_id,
                TenantChecklistItemOverride.item_key == item_key,
            )
        )
    ).scalar_one_or_none()
    if override is None:
        session.add(
            TenantChecklistItemOverride(
                tenant_id=principal.tenant_id, item_key=item_key, disabled=body.disabled
            )
        )
    else:
        override.disabled = body.disabled
    await session.flush()


@router.delete("/checklist-templates/{template_id}", status_code=204)
async def delete_template(
    template_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Only a tenant's own. The global catalog is not the tenant's to delete —
    `get_tenant_owned_or_404` filters on tenant_id, so a global row is a 404."""
    await session.delete(
        await get_tenant_owned_or_404(session, ChecklistTemplate, principal.tenant_id, template_id)
    )


async def _operational_items(
    session: DbSession, tenant_id: str, shoot_id: uuid.UUID
) -> list[ChecklistItem]:
    rows = await session.execute(
        select(ChecklistItem)
        .where(
            ChecklistItem.tenant_id == tenant_id,
            ChecklistItem.shoot_id == shoot_id,
            ChecklistItem.origin == ChecklistOrigin.OPERATIONAL,
        )
        .order_by(ChecklistItem.sort)
    )
    return list(rows.scalars())


def _item_out(row: ChecklistItem, locale: Locale) -> OperationalItemOut:
    """One instantiated line, in this reader's language.

    The row is a frozen COPY of a template item and has no template to join to,
    so a house line is resolved BY KEY against the catalogue in
    `aerset_domain.checklists`. Two consequences, and both are the reason the
    key exists at all (migration 0094):

    - a shoot instantiated months ago reads in English without being rewritten,
      and nothing goes near a row somebody already ticked;
    - a house point WE re-word reads current, because the key is stable and the
      wording is not.

    `house_label` answers `None` for everything that is not a line of ours —
    `own.*`, a line typed by hand (`item_key IS NULL`), and a house key we have
    retired — and then the stored text is what is served. That last case is the
    honest one: a retired key says what the pilot actually ticked.

    **No new wire field.** `label_source` and `locale` were considered and left
    out: the account already chose the language, so a client that had to reason
    about it would be a second place where that choice lives.
    """
    out = OperationalItemOut.model_validate(row)
    out.label = house_label(row.item_key, locale) or row.label
    # A kit line (#371) keeps the piece's name as typed — it is the tenant's text —
    # and is filed under OUR section, which is served in the reader's language.
    if kit_checklist.is_kit_line(row.item_key):
        out.section = kit_checklist.section_in(locale)
    return out


async def _next_sort(session: DbSession, tenant_id: str, shoot_id: uuid.UUID) -> int:
    items = await _operational_items(session, tenant_id, shoot_id)
    return max((i.sort for i in items), default=OPERATIONAL_SORT_BASE - 1) + 1


@router.get("/shoots/{shoot_id}/operational-checklist", response_model=list[OperationalItemOut])
async def list_operational(
    shoot_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[OperationalItemOut]:
    await get_tenant_owned_or_404(session, Shoot, principal.tenant_id, shoot_id)
    rows = await _operational_items(session, principal.tenant_id, shoot_id)
    return [_item_out(row, principal.locale) for row in rows]


class ChecklistSummaryOut(BaseModel):
    total: int
    ticked: int
    pending: int
    percent: int
    moments: list[str]
    #: The sentence a completed checklist is allowed to say, SERVED rather than
    #: written in the screen. Same discipline as the waitlist consent text of
    #: #155: what is printed has to be byte for byte what the product decided,
    #: and a second copy in TypeScript is a second copy of a #223 promise.
    sentence: str
    sourced: int
    operational: int


@router.get("/shoots/{shoot_id}/operational-checklist/summary", response_model=ChecklistSummaryOut)
async def summarise_operational(
    shoot_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> ChecklistSummaryOut:
    """What this shoot's operational checklists say — and no more than that.

    The counts a screen could compute for itself; the SENTENCE it could not, and
    that is why this endpoint exists. `ChecklistSummary.sentence_in` is a #223
    promise, so it is served rather than transcribed into an `.astro` — a second
    copy in TypeScript is a second copy of the promise, and the two would drift
    the day somebody improves one of them.

    **It is served in the account's language too** (issue #248), and that is the
    same argument arriving from the other side: leaving the one sentence of this
    screen in Spanish under a list of English points reproduces the bug this
    issue exists to fix, in miniature. The two wordings live in one function for
    the reason above, and `test_house_checklists.py` runs both through the
    per-language catalogue of `test_no_promises.py`.

    **No label is served here**, so there is nothing else to resolve: this
    endpoint answers counts, the moments it saw, and the sentence.
    """
    await get_tenant_owned_or_404(session, Shoot, principal.tenant_id, shoot_id)
    rows = await _operational_items(session, principal.tenant_id, shoot_id)
    state = summarise(rows)
    return ChecklistSummaryOut(
        total=state.total,
        ticked=state.ticked,
        pending=state.pending,
        percent=state.percent,
        moments=list(state.moments),
        sentence=state.sentence_in(principal.locale),
        sourced=sum(1 for r in rows if r.backing == ChecklistBacking.SOURCED),
        operational=sum(1 for r in rows if r.backing != ChecklistBacking.SOURCED),
    )


@router.post("/shoots/{shoot_id}/operational-checklist", response_model=list[OperationalItemOut])
async def instantiate_template(
    shoot_id: uuid.UUID,
    body: InstantiateIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> list[OperationalItemOut]:
    """Copy a template into this shoot as OPERATIONAL items.

    A copy, not a link: the pilot personalises the list for THIS shoot, and a
    later edit of the template must not rewrite a checklist that was already
    run. Items already present (same section + label) are skipped, so adding the
    same checklist twice does not duplicate it or reset what is ticked.

    The backing travels WITH the copy — frozen on the row, like
    `usage_events.unit_prices` — so a list ticked in the field keeps saying what
    backed each of its lines on the day it was run, even if the catalogue moves
    afterwards. Lines this tenant has switched off are not copied at all: a
    disabled item that arrived anyway and had to be deleted by hand would be a
    switch that switches nothing.
    """
    await get_tenant_owned_or_404(session, Shoot, principal.tenant_id, shoot_id)
    template = (
        await session.execute(
            select(ChecklistTemplate).where(
                ChecklistTemplate.id == body.template_id,
                (ChecklistTemplate.tenant_id.is_(None))
                | (ChecklistTemplate.tenant_id == principal.tenant_id),
            )
        )
    ).scalar_one_or_none()
    if template is None:
        raise NotFoundError("ChecklistTemplate", body.template_id)

    existing = await _operational_items(session, principal.tenant_id, shoot_id)
    seen = {(i.section, i.label) for i in existing}
    sort = max((i.sort for i in existing), default=OPERATIONAL_SORT_BASE - 1) + 1
    disabled = await _disabled_keys(session, principal.tenant_id)

    for raw in sorted(template.items or [], key=lambda i: i.get("sort", 0)):
        item = ChecklistTemplateItemOut.model_validate(raw)
        # The SPANISH label is what gets copied onto the row, in every language.
        # The row is the frozen record of what was instantiated and the stored
        # column is the fallback of `_item_out`; writing the reader's language
        # into it would freeze one person's language onto a shoot the whole crew
        # reads, and would make the de-duplication below depend on who clicked.
        if item.key in disabled or (item.section, item.label) in seen:
            continue
        seen.add((item.section, item.label))
        session.add(
            ChecklistItem(
                tenant_id=principal.tenant_id,
                shoot_id=shoot_id,
                label=item.label,
                section=item.section,
                state=ChecklistState.TODO,
                sort=sort,
                origin=ChecklistOrigin.OPERATIONAL,
                backing=item.backing,
                source_url=item.source_url,
                reviewed_at=item.reviewed_at,
                item_key=item.key,
            )
        )
        sort += 1

    await session.flush()
    await ring_shoot(session, shoot_id, "checklist")
    rows = await _operational_items(session, principal.tenant_id, shoot_id)
    return [_item_out(row, principal.locale) for row in rows]


@router.post(
    "/shoots/{shoot_id}/operational-checklist/items",
    response_model=OperationalItemOut,
    status_code=201,
)
async def add_operational_item(
    shoot_id: uuid.UUID,
    body: OperationalItemIn,
    session: DbSession,
    principal: CurrentPrincipal,
) -> OperationalItemOut:
    """One extra line on top of the template — the other half of "tenant
    extensible": what this operator checks that nobody else does.

    `item_key` stays NULL: it came from no template, so there is nothing for a
    catalogue switch to reach. `backing` is `OPERATIONAL` and cannot be anything
    else here, for the reason in this module's header.
    """
    await get_tenant_owned_or_404(session, Shoot, principal.tenant_id, shoot_id)
    # A blank line is refused rather than stored (review #166). `max_length` was
    # the only bound on the label, so `""` and `"   "` both came back 201 and
    # left a tickable row with nothing written on it: measured on this shoot, the
    # screen read «0/2 MARCADOS» above two empty rows with their MARCAR and
    # QUITAR buttons. The check is `.strip()` and not `min_length=1` because the
    # whitespace-only one is the same mistake and is the one a form actually
    # sends.
    label = body.label.strip()
    if not label:
        raise InvalidChecklist(
            refusal("checklist.item_needs_a_label", principal.locale),
            code="checklist.item_needs_a_label",
        )
    item = ChecklistItem(
        tenant_id=principal.tenant_id,
        shoot_id=shoot_id,
        label=label,
        section=body.section,
        state=ChecklistState.TODO,
        sort=await _next_sort(session, principal.tenant_id, shoot_id),
        origin=ChecklistOrigin.OPERATIONAL,
        backing=ChecklistBacking.OPERATIONAL,
    )
    session.add(item)
    await session.flush()
    await ring_shoot(session, shoot_id, "checklist")
    # `item_key` is NULL here, so `_item_out` gives back exactly what was typed.
    # It goes through the same door anyway: two ways of building this response is
    # how the two stop agreeing.
    return _item_out(item, principal.locale)


async def _operational_item_or_404(
    session: DbSession, tenant_id: str, shoot_id: uuid.UUID, item_id: uuid.UUID
) -> ChecklistItem:
    """An engine row is NOT reachable through these endpoints: the derived
    checklist is not editable here, only through the shoot's own routes."""
    item = (
        await session.execute(
            select(ChecklistItem).where(
                ChecklistItem.id == item_id,
                ChecklistItem.shoot_id == shoot_id,
                ChecklistItem.tenant_id == tenant_id,
                ChecklistItem.origin == ChecklistOrigin.OPERATIONAL,
            )
        )
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("ChecklistItem", item_id)
    return item


@router.patch(
    "/shoots/{shoot_id}/operational-checklist/items/{item_id}",
    response_model=OperationalItemOut,
)
async def set_operational_state(
    shoot_id: uuid.UUID,
    item_id: uuid.UUID,
    state: ChecklistState,
    session: DbSession,
    principal: CurrentPrincipal,
) -> OperationalItemOut:
    item = await _operational_item_or_404(session, principal.tenant_id, shoot_id, item_id)
    item.state = state
    await session.flush()
    # A tick with no session open still reaches every device of the shoot (ADR-059).
    await ring_shoot(session, shoot_id, "checklist")
    # Through the same resolver as the listing: the phone re-renders one row from
    # this response, and a tick that flipped the line back into Spanish would be
    # the bug of #248 arriving one row at a time.
    return _item_out(item, principal.locale)


@router.delete("/shoots/{shoot_id}/operational-checklist/items/{item_id}", status_code=204)
async def delete_operational_item(
    shoot_id: uuid.UUID,
    item_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
) -> None:
    await session.delete(
        await _operational_item_or_404(session, principal.tenant_id, shoot_id, item_id)
    )
    await ring_shoot(session, shoot_id, "checklist")
