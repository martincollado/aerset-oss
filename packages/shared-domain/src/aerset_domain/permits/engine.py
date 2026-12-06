# SPDX-License-Identifier: AGPL-3.0-or-later
"""Permit rule evaluation.

Pure and deterministic: no I/O, no clock reads. Rules come from the DB
(`permit_rules`); this module only decides which rules apply to a shoot
context and what their deadlines are.

## Two of the inputs are only as good as their source

`max_drone_weight_g` and `unmarked_drone_over_250g` come from the aircraft in the
inventory, and since migration 0055 an aircraft does not have to be in our
catalog: an old drone, a home build or a brand we never covered is typed in by
hand and works everywhere. That was the point — a catalog that exists to help was
turning into a locked door.

What it costs is that those two numbers may now be the operator's word rather
than a spec sheet we checked. The engine keeps working exactly the same — the
rules do not change, the golden tests do not move — but a verdict that RESTED on
an unverified number says so, per requirement, in `ApplicableRequirement
.unverified_inputs`. Same discipline as the GIS verdict on a spot: it is stored
with what produced it and it never dresses up a guess as a finding.

Only the requirements whose conditions actually READ those facts carry the
caveat. A CTR coordination has nothing to do with the weight, and hanging a
warning on it would teach people to ignore the warning.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

import structlog
from pydantic import BaseModel

from aerset_domain.enums import Environment, SpecSource

log = structlog.get_logger()

# Condition keys a rule may use. Anything else is a seeding error — and since
# wave 92 a seeding error the engine SURVIVES (see `rule_applies`).
#
# `subcategory` (wave 92): the open-category subcategories the OPERATION may fall
# under, derived by the caller from the aircraft's weight, its class marking and
# the environment (`open_category.operation_subcategories`). A rule lists the
# ones that trigger it and matches on INTERSECTION — «any of these» — because a
# C2 in the countryside may fly A2 or A3 and the engine does not know which the
# operator will choose: listing both and firing on either is the closed side.
# It is what lets `INSURANCE_RC` say what RD 517/2024 art. 8 says (A2, specific,
# certified) instead of firing on every flight of every 249 g C0.
KNOWN_CONDITION_KEYS = frozenset(
    {
        "environment",
        "in_ctr",
        "near_aerodrome",
        "in_protected_area",
        "is_night",
        "min_weight_g",
        "unmarked_drone_over_250g",
        "subcategory",
    }
)

#: Aircraft facts whose provenance we track, and the condition keys that read
#: them. A rule inherits the caveat of every fact its conditions consult.
#:
#: `unmarked_drone_over_250g` is derived from BOTH the class marking and the
#: weight, so it depends on the two of them: a hand-typed 240 g suppresses the
#: urban hard stop just as effectively as a hand-typed class marking does.
CONDITION_INPUTS: dict[str, tuple[str, ...]] = {
    "min_weight_g": ("weight",),
    "unmarked_drone_over_250g": ("class_marking", "weight"),
    # Derived from the same two facts: a hand-typed 240 g reads as A1 and would
    # clear the insurance rule just as effectively as a hand-typed C1 would.
    "subcategory": ("class_marking", "weight"),
}

#: What to call each fact in front of a person. Spanish, like the rule titles and
#: the spot verdicts — this text is read, not logged.
FACT_LABELS: dict[str, str] = {
    "weight": "el peso de la aeronave",
    "class_marking": "el marcado de clase EASA",
}


class ShootContext(BaseModel):
    """Everything the engine needs to know about a shoot, precomputed by the caller."""

    environment: Environment
    in_ctr: bool = False
    near_aerodrome: bool = False
    in_protected_area: bool = False
    is_night: bool = False
    # Heaviest drone assigned to the shoot; None when no drone is assigned yet.
    max_drone_weight_g: int | None = None
    # An assigned drone is KNOWN to carry no EASA class marking and weighs 250 g
    # or more. Deliberately not true when the marking simply was not recorded:
    # blocking a flight is a hard stop, so it must rest on a recorded fact.
    unmarked_drone_over_250g: bool = False
    # The open-category subcategories this OPERATION may fall under — `A1`,
    # `A2`, `A3` — or `SPECIFIC` when the open category does not reach it, as
    # `open_category.operation_subcategories` derives them from the aircraft
    # and the environment. `None` when the aircraft is unknown, and then every
    # rule conditioned on it applies: same fail-closed instinct as the weight.
    subcategory: tuple[str, ...] | None = None
    # Where the two aircraft facts above came from: fact name → SpecSource.
    # A fact nobody recorded is simply absent, and then there is no claim to
    # qualify — the "no drone assigned" notice already covers that case.
    #
    # When several aircraft feed one fact the caller passes the WORST source, not
    # an average: one hand-typed aircraft in the shoot is enough to make the
    # answer rest on the operator's word.
    spec_sources: dict[str, SpecSource] = {}


@dataclass(frozen=True)
class Rule:
    code: str
    title: str
    authority: str
    lead_time_days: int | None  # None = checklist-only, no deadline
    conditions: dict
    checklist_label: str
    # An impediment, not a procedure: nothing to file, the operation as planned
    # is not legal. Shown apart from the paperwork so it cannot be ticked off.
    blocking: bool = False
    # --- Provenance. Read by nothing in this module, on purpose ---------------
    # The engine decides WHICH rules apply; it never reads these four and never
    # will — a verdict that changed with the freshness of a note would be a
    # different engine. They travel because `permit_rules` already stores them
    # (migration 0064) and because the flight manual PRINTS them: a rule whose
    # lead time was verified as ABSENT is the only thing in this product that can
    # say what the regulation does NOT demand, quoting its own note (issue #235).
    #
    # Optional with defaults so every existing construction — the golden tests,
    # the preview's fake catalogue — keeps working unchanged, and so that a rule
    # with nothing verified is simply a rule the manual says nothing about.
    source_url: str | None = None
    reviewed_at: date | None = None
    lead_time_verified: bool = False
    lead_time_note: str | None = None


@dataclass(frozen=True)
class ApplicableRequirement:
    rule: Rule
    deadline: date | None = field(default=None)
    # Facts this requirement's conditions read that we have NOT verified (see
    # `unverified_inputs`). Empty is the normal case and means every input the
    # rule consulted came from the catalog — or that the rule reads none of them.
    unverified_inputs: tuple[str, ...] = field(default=())


def zone_applies_at_height(
    in_zone: bool, floor_m_agl: int | None, max_height_m: int | None
) -> bool:
    """Whether a UAS geographical zone actually constrains a flight at its height.

    A zone is a volume, not a footprint: CTR Santander is 60-305 m AGL and the
    Seve Ballesteros aerodrome zone starts at 45 m AGL, so a flight capped below
    those floors is not inside them and does not need the coordination. Treating
    the zone as a flat boolean over-restricts.

    **The zone applies when the flight goes ABOVE the floor, not when it reaches
    it** (`>`, 2026-10-19; it was `>=`). RD 517/2024 art. 42.2.a lets a VLOS
    operation in controlled airspace and FIZ go ahead without coordination «a una
    altura máxima de 60 metros»: the 60 is inside the exemption, and the CTR
    SANTANDER that ENAIRE publishes from 60 m AGL is that same line drawn as a
    volume. With `>=` a shoot planned at exactly 60 m, the legal maximum without
    coordinating, ticked `CTR_COORDINATION`. The aerodrome zones tile the column
    (art. 41: «hasta los 45 metros» is a volume of its own, floor 0, and the one
    «por encima de los 45 metros» starts where it ends), so a flight AT 45 m is
    still inside the lower one and the strict comparison loses nothing there.

    The floor arrives rounded DOWN to whole metres (`location_areas.floor_over_ground`:
    200 ft = 60,96 m is stored as 60). For a height in whole metres that is exact
    and not merely safe: `h > 60,96` and `h > 60` say the same thing for every
    integer `h`, so the rounding neither opens nor closes anything.

    Fails closed on purpose: an unknown height or an unknown floor keeps the zone
    applicable. Telling someone no paperwork is needed is the failure mode with
    real downside.

    What this does NOT know is whether the flight is VLOS. The exemption of art.
    42.2.a is for VLOS operations only: a BVLOS flight inside the CTR needs
    coordination at 30 m as much as at 90, and this function (like the engine) has
    no BVLOS key. The text of `CTR_COORDINATION` says it; the key is the owner's
    to add.
    """
    if not in_zone:
        return False
    if floor_m_agl is None or max_height_m is None:
        return True
    return max_height_m > floor_m_agl


def rule_applies(rule: Rule, ctx: ShootContext) -> bool:
    """All predicates present in the rule's conditions must match (AND). Empty ⇒ always.

    ## An UNKNOWN key applies the rule and shouts, it does not raise (wave 92)

    Rules are rows, and a row can be newer than the code reading it: the
    migration Job is ArgoCD's PreSync hook, so for the minute between the catalogue
    gaining a condition key and the pods rolling, every pod still running the
    previous image evaluates a rule it cannot parse — for every shoot and for
    every public requirements call. Raising there is a 500 on the whole product
    for a rollout window; applying the rule is the closed side (the operator is
    told about MORE paperwork, never less), and it is exactly what the rule did
    before the key existed, because before the key existed its conditions were
    fewer. The ERROR line is what makes the window countable, and
    `apps/api/tests/test_verified_lead_times.py` is what keeps a seeded key from
    being unknown to the code shipped with it. Tenant rules cannot carry one at
    all: `routes/permits.py` refuses them with a 422.
    """
    for key, expected in rule.conditions.items():
        if key not in KNOWN_CONDITION_KEYS:
            log.error(
                "permit_rule_unknown_condition_key",
                rule=rule.code,
                key=key,
                known=sorted(KNOWN_CONDITION_KEYS),
                hint="the row is newer than this code; the rule is applied (fail closed)",
            )
            continue
        match key:
            case "environment":
                if ctx.environment.value not in expected:
                    return False
            case "subcategory":
                # Unknown aircraft → unknown subcategory → the rule applies,
                # for the reason `min_weight_g` gives below. Known → any of the
                # subcategories the operation may fall under is enough.
                if ctx.subcategory is not None and not (set(ctx.subcategory) & set(expected)):
                    return False
            case "min_weight_g":
                # Unknown weight fails CLOSED. With no drone assigned yet we cannot
                # prove the flight is under the threshold, and dropping the
                # requirement would tell the operator they need *less* paperwork
                # than they do — the failure mode with real downside. Assigning a
                # lighter drone is what clears it, not leaving the shoot empty.
                if ctx.max_drone_weight_g is not None and ctx.max_drone_weight_g < expected:
                    return False
            case _:
                if getattr(ctx, key) is not bool(expected):
                    return False
    return True


def unverified_inputs(rule: Rule, ctx: ShootContext) -> tuple[str, ...]:
    """Which of the facts this rule READ are not ours to vouch for.

    Deliberately keyed on the rule's own conditions and not on the context as a
    whole: the caveat has to travel with the answer that depends on it. A rule
    about being inside a CTR does not become doubtful because somebody typed a
    weight, and saying otherwise is how a warning stops being read.

    A fact with no recorded source produces no caveat — there is nothing to
    qualify, and the "no drone assigned" case is already handled by the engine
    failing closed on an unknown weight.
    """
    facts: list[str] = []
    for key in rule.conditions:
        for fact in CONDITION_INPUTS.get(key, ()):
            source = ctx.spec_sources.get(fact)
            if source is not None and source is not SpecSource.CATALOG:
                facts.append(fact)
    # dict.fromkeys and not set(): the order has to be stable, because this ends
    # up stored on a row and compared between evaluations.
    return tuple(dict.fromkeys(facts))


def unverified_facts(ctx: ShootContext) -> tuple[str, ...]:
    """Every tracked fact of this shoot that we did not verify, rule or no rule.

    The per-requirement list answers "why is this paperwork here?". This one
    answers the other direction, which is the dangerous one: a hand-typed class
    marking can keep a BLOCKING rule from firing at all, and a caveat attached
    only to the requirements that DID fire would never mention it. Callers show
    this once, next to the verdict as a whole.
    """
    return tuple(
        fact
        for fact in FACT_LABELS
        if (source := ctx.spec_sources.get(fact)) is not None and source is not SpecSource.CATALOG
    )


def describe_facts(facts: tuple[str, ...]) -> str:
    """The fact names as a Spanish enumeration, for a sentence someone reads."""
    labels = [FACT_LABELS.get(f, f) for f in facts]
    if not labels:
        return ""
    if len(labels) == 1:
        return labels[0]
    return f"{', '.join(labels[:-1])} y {labels[-1]}"


def evaluate(ctx: ShootContext, rules: list[Rule], shoot_date: date) -> list[ApplicableRequirement]:
    """Return the requirements applicable to this shoot, deadlines counted
    backwards from the shoot date. Order follows the input rule order."""
    result: list[ApplicableRequirement] = []
    for rule in rules:
        if not rule_applies(rule, ctx):
            continue
        deadline = (
            shoot_date - timedelta(days=rule.lead_time_days)
            if rule.lead_time_days is not None
            else None
        )
        result.append(
            ApplicableRequirement(
                rule=rule,
                deadline=deadline,
                unverified_inputs=unverified_inputs(rule, ctx),
            )
        )
    return result
