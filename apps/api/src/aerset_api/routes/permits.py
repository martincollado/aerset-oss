# SPDX-License-Identifier: AGPL-3.0-or-later
"""Permit rule catalog.

Tenants see the platform-maintained global rules (tenant_id IS NULL) plus their
own. They may disable a global rule, or define custom rules if their plan
includes it. Global rules themselves are only editable by Aerset, out of band.

## What happens to `custom_permit_rules` when a plan is DOWNGRADED (issue #142)

Review #141 pointed out that this cap «solo se mira al crear, así que quien baja
de plan sigue usándolo». That is true, and **it is the decision, not an
oversight** — the same one as the member cap: *dropping a plan does not take
away what already exists, it only closes the door to adding more*.

So the rule, written once and applied here across the four operations:

- `POST` — **checks the plan**. It is where things get added, and it is the
  frontier.
- `PATCH` — **does not check it, on purpose**. A permit rule is a legal
  obligation on somebody's checklist. Freezing it with no way to correct it
  —changing a lead time, fixing a typo in what has to be filed— is worse than
  not having it: the product would keep showing a figure its owner knows is
  wrong and cannot touch. Nobody gets here «de gratis»:
  `get_tenant_owned_or_404` only lets through rules belonging to the tenant
  itself, and having one meant paying for the plan that creates them.
- `DELETE` — no either, and for the same reason inverted: it is the way out.
  Closing it would leave whoever downgrades with own rules they can neither edit
  nor remove.
- `PUT /{code}/toggle` — **is not gated for anyone, not even FREE, and that is
  deliberate too**. Enabling or disabling a rule from the GLOBAL catalogue is
  not a «regla a medida»: it is deciding which regulation applies to you, and
  that belongs to the compliance core, which is free on every plan (see the
  header of `entitlements.py`). Charging for it would be charging for planning a
  legal flight.

What the ladder sells, then, is **creating your own rules**, and that IS
checked. If one day the opposite is decided —that downgrading freezes or deletes
what was created—, it has to be decided for the members too: it is a single
policy, and it is written in `apps/web/src/lib/auth.ts`.

## Who can (issue #186 audit)

**Any member**, own rules included. This is compliance, not the studio's
identity or its accounting: the decision that enabling or disabling a GLOBAL
rule carries no door at all was already written below and for the same reason.
The only thing that bounds own rules is the plan (`custom_permit_rules`), which
is a quota and not a role.

"""

import uuid
from datetime import date, datetime

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import select

from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.refusals import InvalidPermitRule, PermitConflict, PermitForbidden
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_api.tenancy import enforce_feature
from aerset_domain.checklists import text_from_i18n
from aerset_domain.messages import refusal
from aerset_domain.permits.engine import KNOWN_CONDITION_KEYS
from aerset_domain.persistence.models import PermitRule, TenantRuleOverride

router = APIRouter(prefix="/permit-rules", tags=["permits"])


class PermitRuleIn(BaseModel):
    code: str
    title: str
    authority: str = ""
    description_md: str | None = None
    lead_time_days: int | None = None
    conditions: dict = {}
    checklist_label: str
    active: bool = True

    @field_validator("conditions")
    @classmethod
    def known_keys(cls, v: dict) -> dict:
        unknown = set(v) - KNOWN_CONDITION_KEYS
        if unknown:
            raise ValueError(f"Claves de condición desconocidas: {sorted(unknown)}")
        return v


class PermitRuleOut(PermitRuleIn):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    country: str
    source_url: str | None
    reviewed_at: date | None
    # Read-only on purpose, and that is why they live on the OUT model and not
    # on `PermitRuleIn`: they state whether WE checked the lead time against the
    # source, so a tenant declaring its own rule verified would be the same bug
    # as accepting `specs_source` from a request body. Migration 0064.
    lead_time_verified: bool = False
    lead_time_note: str | None = None
    created_at: datetime
    updated_at: datetime
    # Presentation flags, computed per request.
    is_global: bool = False
    disabled_by_tenant: bool = False


@router.get("", response_model=list[PermitRuleOut])
async def list_rules(session: DbSession, principal: CurrentPrincipal) -> list[PermitRuleOut]:
    """Global catalog + this tenant's rules. RLS keeps other tenants out."""
    rows = (
        (await session.execute(select(PermitRule).order_by(PermitRule.sort, PermitRule.created_at)))
        .scalars()
        .all()
    )
    disabled = {
        code
        for (code,) in (
            await session.execute(
                select(TenantRuleOverride.rule_code).where(
                    TenantRuleOverride.tenant_id == principal.tenant_id,
                    TenantRuleOverride.disabled.is_(True),
                )
            )
        ).all()
    }
    listed = []
    for r in rows:
        out = PermitRuleOut.model_validate(r)
        # The TITLE is interface (owner's decision of 2026-10-31); the text, the
        # checklist line and the authority stay as stored. A tenant's own rule carries
        # `{}` and comes out as typed — see `rule_titles.py`.
        out.title = text_from_i18n(r.title, r.title_i18n, principal.locale)
        out.is_global = r.tenant_id is None
        out.disabled_by_tenant = r.code in disabled
        listed.append(out)
    return listed


@router.post("", response_model=PermitRuleOut, status_code=201)
async def create_rule(
    body: PermitRuleIn, session: DbSession, principal: CurrentPrincipal
) -> PermitRule:
    await enforce_feature(
        session, principal.tenant_id, "custom_permit_rules", locale=principal.locale
    )
    exists = await session.execute(
        select(PermitRule.id).where(
            PermitRule.tenant_id == principal.tenant_id, PermitRule.code == body.code
        )
    )
    if exists.first():
        raise PermitConflict(
            # `code` as a parameter does not collide with `refusal`'s own first
            # argument: that one is positional-only.
            refusal("permit.duplicate_code", principal.locale, code=repr(body.code)),
            code="permit.duplicate_code",
        )
    if body.lead_time_days is not None and body.lead_time_days < 0:
        raise InvalidPermitRule(
            refusal("permit.negative_lead_time", principal.locale),
            code="permit.negative_lead_time",
        )
    rule = PermitRule(tenant_id=principal.tenant_id, **body.model_dump())
    session.add(rule)
    await session.flush()
    return rule


@router.patch("/{rule_id}", response_model=PermitRuleOut)
async def update_rule(
    rule_id: uuid.UUID, body: PermitRuleIn, session: DbSession, principal: CurrentPrincipal
) -> PermitRule:
    rule = await get_tenant_owned_or_404(session, PermitRule, principal.tenant_id, rule_id)
    if rule.tenant_id is None:
        raise PermitForbidden(
            refusal("permit.global_rules_are_read_only", principal.locale),
            code="permit.global_rules_are_read_only",
        )
    for key, value in body.model_dump().items():
        setattr(rule, key, value)
    await session.flush()
    return rule


@router.delete("/{rule_id}", status_code=204)
async def delete_rule(rule_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal) -> None:
    rule = await get_tenant_owned_or_404(session, PermitRule, principal.tenant_id, rule_id)
    await session.delete(rule)


class RuleToggle(BaseModel):
    disabled: bool


@router.put("/{code}/toggle", status_code=204)
async def toggle_rule(
    code: str, body: RuleToggle, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Enable/disable a rule for this tenant without touching the catalog."""
    override = (
        await session.execute(
            select(TenantRuleOverride).where(
                TenantRuleOverride.tenant_id == principal.tenant_id,
                TenantRuleOverride.rule_code == code,
            )
        )
    ).scalar_one_or_none()
    if override is None:
        session.add(
            TenantRuleOverride(
                tenant_id=principal.tenant_id, rule_code=code, disabled=body.disabled
            )
        )
    else:
        override.disabled = body.disabled
    await session.flush()
