# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shoot evaluation: rule resolution + permit upsert + checklist regeneration.

Rule resolution is where the platform earns its subscription: Aerset keeps a
global catalog (tenant_id IS NULL) up to date; a tenant may disable a global
rule it does not need, or add its own. A tenant rule with the same code as a
global one overrides it.

Idempotent: re-evaluating never duplicates rows and never touches permit
requests already SUBMITTED or APPROVED.

The checklist this file regenerates is the REGULATORY one — which paperwork the
flight needs — and it is rebuilt from scratch on every evaluation. The
operational field checklists (preflight / postflight / preshoot) share the table
and are told apart by `checklist_items.origin`: they belong to the pilot, and
nothing here may delete or rewrite them.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.checklists import BASE_LINES
from aerset_domain.enums import (
    DRONE_CATEGORIES,
    ChecklistSection,
    ChecklistState,
    PermitRequestStatus,
    SpecSource,
    worst_spec_source,
)
from aerset_domain.permits.engine import (
    Rule,
    ShootContext,
    evaluate,
    unverified_facts,
    zone_applies_at_height,
)
from aerset_domain.permits.open_category import operation_subcategories
from aerset_domain.persistence.models import (
    ChecklistItem,
    ChecklistOrigin,
    PermitRequest,
    PermitRule,
    Shoot,
    TenantRuleOverride,
)

#: Derived from `checklists.BASE_LINES` since the i18n audit of 2026-10-31 (#521): the ten
#: lines are house prose with an English twin, and having them in two files is the second
#: copy somebody improves. The Spanish text — which is what is STORED and what carries a
#: tick between evaluations — is byte for byte what it always was.
BASE_CHECKLIST: list[tuple[ChecklistSection, str]] = [
    (ChecklistSection(section), spanish) for _, section, spanish, _ in BASE_LINES
]

UNTOUCHABLE = {PermitRequestStatus.SUBMITTED, PermitRequestStatus.APPROVED}


def build_context(shoot: Shoot) -> ShootContext:
    drones = [e for e in shoot.equipment if e.category in DRONE_CATEGORIES]
    drone_weights = [e.weight_g for e in drones if e.weight_g is not None]
    # Only a RECORDED absence of marking counts. A drone whose class was never
    # filled in is unknown, not legacy, and must not trigger a hard stop.
    unmarked = any(
        (e.eas_class or "").upper() == "LEGACY" and (e.weight_g or 0) >= 250 for e in drones
    )

    # Where those two facts came from. The WORST source of every aircraft that
    # contributed, not the source of the one that happened to win the max():
    #
    #   · The weight the engine uses is the heaviest, so a hand-typed 200 g on a
    #     drone that really weighs 900 g does not win the max() and yet is
    #     exactly what would hide the paperwork.
    #   · A hand-typed class marking on ANY assigned drone can keep the urban
    #     hard stop from firing, whichever drone is heaviest.
    #
    # Fail closed, same instinct as the unknown weight above: the harm is telling
    # somebody their flight is fine on evidence we cannot stand behind.
    #
    # A fact nobody recorded contributes no source at all — there is nothing to
    # qualify, and the "no drone assigned" notice already covers that.
    spec_sources: dict[str, SpecSource] = {}
    if weight_source := worst_spec_source(
        [e.specs_source for e in drones if e.weight_g is not None]
    ):
        spec_sources["weight"] = weight_source
    if class_source := worst_spec_source([e.specs_source for e in drones if e.eas_class]):
        spec_sources["class_marking"] = class_source

    loc = shoot.location
    # The subcategories the operation may fall under (wave 92): derived per
    # aircraft and UNIONED — a C2 and a C0 on the same shoot may fly A2 and A1,
    # and the engine fires on any of them. Fail closed twice over: no drone, or
    # one drone with no weight, is `None`, and then every subcategory rule
    # applies. `LEGACY` is what the inventory writes for a recorded absence of
    # marking, and the profile already reads it as «no class».
    subcategory: tuple[str, ...] | None = None
    if drones and all(e.weight_g is not None for e in drones):
        found: list[str] = []
        for e in drones:
            derived = operation_subcategories(e.weight_g, e.eas_class, loc.environment)
            if derived is None:
                found = []
                break
            found.extend(x for x in derived if x not in found)
        subcategory = tuple(found) or None
    # The aeronautical zones are volumes: a flight capped below the zone's floor
    # is not in it. Resolve that here so the engine keeps taking plain booleans.
    # Unknown height or unknown floor keeps the zone on — see zone_applies_at_height.
    return ShootContext(
        environment=loc.environment,
        in_ctr=zone_applies_at_height(loc.in_ctr, loc.ctr_floor_m, shoot.max_height_m),
        near_aerodrome=zone_applies_at_height(
            loc.near_aerodrome, loc.aerodrome_floor_m, shoot.max_height_m
        ),
        in_protected_area=loc.in_protected_area,
        is_night=shoot.is_night,
        max_drone_weight_g=max(drone_weights) if drone_weights else None,
        unmarked_drone_over_250g=unmarked,
        subcategory=subcategory,
        spec_sources=spec_sources,
    )


async def resolve_rules(session: AsyncSession, tenant_id: str) -> list[Rule]:
    """Global catalog + tenant rules, with tenant codes overriding global ones
    and tenant-disabled codes removed."""
    rows = (
        (
            await session.execute(
                select(PermitRule)
                .where(PermitRule.active.is_(True))
                .order_by(PermitRule.sort, PermitRule.created_at)
            )
        )
        .scalars()
        .all()
    )

    disabled = {
        code
        for (code,) in (
            await session.execute(
                select(TenantRuleOverride.rule_code).where(
                    TenantRuleOverride.tenant_id == tenant_id,
                    TenantRuleOverride.disabled.is_(True),
                )
            )
        ).all()
    }

    by_code: dict[str, PermitRule] = {}
    for row in rows:
        # RLS already limits visibility to global rows + this tenant's rows.
        if row.code in by_code and row.tenant_id is None:
            continue  # never let a global rule overwrite a tenant override
        by_code[row.code] = row

    return [
        Rule(
            code=r.code,
            title=r.title,
            authority=r.authority,
            lead_time_days=r.lead_time_days,
            conditions=r.conditions,
            checklist_label=r.checklist_label,
            blocking=r.blocking,
            # The provenance travels with the rule since #235. The engine does
            # not read it and must not: it is what the flight manual PRINTS so
            # it can say what the regulation does not require, verification in
            # view.
            source_url=r.source_url,
            reviewed_at=r.reviewed_at,
            lead_time_verified=r.lead_time_verified,
            lead_time_note=r.lead_time_note,
        )
        for code, r in by_code.items()
        if code not in disabled
    ]


async def evaluate_shoot(session: AsyncSession, shoot: Shoot) -> dict:
    """Run the engine and sync permit_requests + checklist_items for the shoot."""
    ctx = build_context(shoot)
    rules = await resolve_rules(session, shoot.tenant_id)
    applicable = evaluate(ctx, rules, shoot.scheduled_date)
    applicable_codes = {req.rule.code for req in applicable}

    existing = {pr.rule_code: pr for pr in shoot.permit_requests}
    for req in applicable:
        pr = existing.get(req.rule.code)
        if pr is None:
            session.add(
                PermitRequest(
                    tenant_id=shoot.tenant_id,
                    shoot_id=shoot.id,
                    rule_code=req.rule.code,
                    title=req.rule.title,
                    authority=req.rule.authority,
                    status=PermitRequestStatus.PENDING,
                    deadline=req.deadline,
                    # Frozen with the requirement, like the deadline: this row is
                    # read days later, and what it rested on is part of the answer.
                    unverified_inputs=list(req.unverified_inputs),
                )
            )
        elif pr.status not in UNTOUCHABLE:
            pr.status = PermitRequestStatus.PENDING
            pr.deadline = req.deadline
            pr.title = req.rule.title
            pr.authority = req.rule.authority
            pr.unverified_inputs = list(req.unverified_inputs)
    for code, pr in existing.items():
        if code not in applicable_codes and pr.status not in UNTOUCHABLE:
            pr.status = PermitRequestStatus.NOT_REQUIRED

    desired: list[tuple[ChecklistSection, str]] = [
        (
            ChecklistSection.PERMITS,
            req.rule.checklist_label
            + (f" — antes del {req.deadline.isoformat()}" if req.deadline else ""),
        )
        for req in applicable
        if not req.rule.blocking  # an impediment is not a task you tick off
    ] + BASE_CHECKLIST

    # ONLY the engine's own rows are regenerated. The operational checklists
    # (preflight / postflight / preshoot) are the pilot's work, not a derivation
    # of the rules, and re-evaluating a shoot must leave them exactly as they
    # were — including the items already ticked. Scoping this delete is the
    # entire reason `origin` exists.
    engine_items = [i for i in shoot.checklist_items if i.origin == ChecklistOrigin.ENGINE]
    old_state = {(i.section, i.label): i.state for i in engine_items}
    for item in engine_items:
        await session.delete(item)
    for sort, (section, label) in enumerate(desired):
        session.add(
            ChecklistItem(
                tenant_id=shoot.tenant_id,
                shoot_id=shoot.id,
                label=label,
                section=section,
                state=old_state.get((section, label), ChecklistState.TODO),
                sort=sort,
                origin=ChecklistOrigin.ENGINE,
            )
        )

    await session.flush()
    return {
        "applicable_rules": sorted(applicable_codes),
        "context": ctx.model_dump(),
        "unverified_specs": list(unverified_facts(ctx)),
    }
