# SPDX-License-Identifier: AGPL-3.0-or-later
"""Golden tests for the permit engine. These pin the semantics — do not weaken."""

from datetime import date

import pytest

from aerset_domain.enums import Environment, SpecSource
from aerset_domain.permits.engine import (
    Rule,
    ShootContext,
    describe_facts,
    evaluate,
    rule_applies,
    unverified_facts,
    unverified_inputs,
    zone_applies_at_height,
)

ALWAYS = Rule("AESA_OPERATOR", "Registro de operador", "AESA", None, {}, "Operador registrado")
URBAN = Rule(
    "URBAN_INTERIOR",
    "Comunicación vuelo urbano",
    "Ministerio del Interior",
    10,
    {"environment": ["URBAN"], "min_weight_g": 250},
    "Comunicación a Interior enviada",
)
CTR = Rule(
    "CTR_COORDINATION", "Coordinación CTR", "ENAIRE", 15, {"in_ctr": True}, "Coordinación CTR"
)
NIGHT = Rule("NIGHT_OPS", "Operación nocturna", "AESA", 5, {"is_night": True}, "Nocturno OK")
PROTECTED = Rule(
    "PROTECTED_AREA_AUTH",
    "Autorización espacio natural",
    "Órgano gestor",
    30,
    {"in_protected_area": True},
    "Autorización espacio natural",
)

RULES = [ALWAYS, URBAN, CTR, NIGHT, PROTECTED]

SHOOT_DATE = date(2026, 8, 20)


def ctx(**kw) -> ShootContext:
    return ShootContext(environment=kw.pop("environment", Environment.RURAL), **kw)


# --- rule_applies golden table -------------------------------------------------

GOLDEN = [
    # (context, rule, applies)
    (ctx(), ALWAYS, True),
    (ctx(environment=Environment.URBAN), ALWAYS, True),
    # Urban rule needs BOTH urban env and >=250g drone
    (ctx(environment=Environment.URBAN, max_drone_weight_g=895), URBAN, True),
    (ctx(environment=Environment.URBAN, max_drone_weight_g=250), URBAN, True),
    (ctx(environment=Environment.URBAN, max_drone_weight_g=249), URBAN, False),
    # No drone assigned yet: fail CLOSED. This used to be False, which meant a
    # shoot with no equipment was told it needed *less* paperwork than one with
    # a drone — the dangerous direction. Only a drone known to be under the
    # threshold clears the rule.
    (ctx(environment=Environment.URBAN, max_drone_weight_g=None), URBAN, True),
    (ctx(environment=Environment.RURAL, max_drone_weight_g=895), URBAN, False),
    (ctx(in_ctr=True), CTR, True),
    (ctx(in_ctr=False), CTR, False),
    (ctx(is_night=True), NIGHT, True),
    (ctx(), NIGHT, False),
    (ctx(in_protected_area=True), PROTECTED, True),
    (ctx(environment=Environment.PROTECTED_NATURAL), PROTECTED, False),  # flag drives it, not env
]


@pytest.mark.parametrize(("context", "rule", "expected"), GOLDEN)
def test_rule_applies_golden(context: ShootContext, rule: Rule, expected: bool) -> None:
    assert rule_applies(rule, context) is expected


# --- evaluate ------------------------------------------------------------------


def test_evaluate_deadlines_counted_backwards() -> None:
    context = ctx(environment=Environment.URBAN, in_ctr=True, max_drone_weight_g=895)
    reqs = evaluate(context, RULES, SHOOT_DATE)
    by_code = {r.rule.code: r for r in reqs}
    assert set(by_code) == {"AESA_OPERATOR", "URBAN_INTERIOR", "CTR_COORDINATION"}
    assert by_code["AESA_OPERATOR"].deadline is None
    assert by_code["URBAN_INTERIOR"].deadline == date(2026, 8, 10)
    assert by_code["CTR_COORDINATION"].deadline == date(2026, 8, 5)


def test_evaluate_preserves_rule_order() -> None:
    context = ctx(
        environment=Environment.URBAN,
        in_ctr=True,
        is_night=True,
        in_protected_area=True,
        max_drone_weight_g=500,
    )
    reqs = evaluate(context, RULES, SHOOT_DATE)
    assert [r.rule.code for r in reqs] == [
        "AESA_OPERATOR",
        "URBAN_INTERIOR",
        "CTR_COORDINATION",
        "NIGHT_OPS",
        "PROTECTED_AREA_AUTH",
    ]


def test_evaluate_bare_rural_shoot_only_universal_rules() -> None:
    reqs = evaluate(ctx(), RULES, SHOOT_DATE)
    assert [r.rule.code for r in reqs] == ["AESA_OPERATOR"]


def test_unknown_condition_key_applies_the_rule_and_is_logged() -> None:
    """Wave 92: a row newer than the code is a rollout window, not a 500.

    Until 2026-09-17 this raised. Rules are rows and the migration Job is
    ArgoCD's PreSync hook, so for the minute between the catalogue gaining a key
    and the pods rolling, the previous image evaluates a rule it cannot parse —
    on every shoot and every public requirements call. Applying the rule is the
    closed side (more paperwork, never less) and is exactly what the rule did
    before its conditions grew; the ERROR line is what makes the window
    countable, and `apps/api/tests/test_verified_lead_times.py` keeps a seeded
    key from being unknown to the code it ships with.
    """
    from structlog.testing import capture_logs

    bad = Rule("BAD", "Bad", "", None, {"weather": "sunny", "in_ctr": True}, "x")
    with capture_logs() as lines:
        assert rule_applies(bad, ctx(in_ctr=True)) is True
        # The known keys still decide: the unknown one is skipped, not the rule.
        assert rule_applies(bad, ctx(in_ctr=False)) is False
    shouted = [line for line in lines if line["event"] == "permit_rule_unknown_condition_key"]
    assert shouted and shouted[0]["rule"] == "BAD" and shouted[0]["key"] == "weather"
    assert shouted[0]["log_level"] == "error"


# --- subcategory: the key that lets INSURANCE_RC say what article 8 says --------
# The operation's subcategories are DERIVED by the caller (see
# `open_category.operation_subcategories`); here the engine only has to match
# them. Intersection, and `None` fails closed.

INSURANCE = Rule(
    "INSURANCE_RC",
    "Seguro de responsabilidad civil",
    "AESA",
    None,
    {"subcategory": ["A2", "SPECIFIC", "CERTIFIED"]},
    "Seguro RC",
)


@pytest.mark.parametrize(
    ("subcategory", "applies"),
    [
        (("A1",), False),  # a 249 g C0, or a C1: article 8 exempts it
        (("A3",), False),  # an unmarked 900 g in the countryside
        (("A2",), True),
        (("A2", "A3"), True),  # a C2 that may fly either: ANY of them fires it
        (("SPECIFIC",), True),
        (None, True),  # unknown aircraft: fail closed, and the answer says so
    ],
)
def test_subcategory_matches_on_intersection_and_fails_closed(
    subcategory: tuple[str, ...] | None, applies: bool
) -> None:
    assert rule_applies(INSURANCE, ctx(subcategory=subcategory)) is applies


def test_subcategory_inherits_the_caveat_of_weight_and_class() -> None:
    """A hand-typed 240 g reads as A1 and would clear the insurance rule as
    surely as a hand-typed C1 would, so a verdict resting on it says so."""
    context = ctx(
        subcategory=("A2",),
        spec_sources={"weight": SpecSource.USER, "class_marking": SpecSource.USER},
    )
    assert unverified_inputs(INSURANCE, context) == ("class_marking", "weight")
    context = ctx(subcategory=("A2",), spec_sources={"weight": SpecSource.CATALOG})
    assert unverified_inputs(INSURANCE, context) == ()


# --- Vertical bands: a zone is a volume, not a footprint ---------------------
# ENAIRE publishes CTR Santander as 60-305 m AGL and the Seve Ballesteros
# aerodrome zone from 45 m AGL. A flight capped below the floor is not in the
# zone, so demanding the coordination there over-restricts. These pin that, and
# pin that anything unknown keeps the zone applicable.


def test_zone_does_not_apply_below_its_floor() -> None:
    assert zone_applies_at_height(True, 60, 40) is False


def test_zone_applies_only_ABOVE_its_floor_not_at_it() -> None:
    """The golden of RD 517/2024 art. 42.2.a (2026-10-19; this pinned `>=` before).

    In controlled airspace a VLOS operation is exempt from coordinating «a una
    altura máxima de 60 metros»: the 60 is inside the exemption. CTR SANTANDER is
    published from 60 m AGL, so a shoot planned AT 60 m is exactly the one that
    must NOT tick `CTR_COORDINATION`, and one at 61 m is the first that does.
    """
    assert zone_applies_at_height(True, 60, 60) is False
    assert zone_applies_at_height(True, 60, 61) is True
    assert zone_applies_at_height(True, 60, 100) is True


def test_a_floor_stored_rounded_down_decides_the_same_as_the_published_one() -> None:
    """200 ft = 60,96 m is stored as 60 (`floor_over_ground` rounds DOWN). For a
    height in whole metres `h > 60` and `h > 60,96` are the same statement."""
    for height in range(0, 200):
        assert zone_applies_at_height(True, 60, height) == (height > 60.96)


def test_the_ctr_santander_case_end_to_end() -> None:
    """Published 60-305 m AGL: nothing to coordinate at 60, coordination above."""
    for height, expected in ((60, []), (61, ["CTR_COORDINATION"])):
        context = ctx(in_ctr=zone_applies_at_height(True, 60, height))
        got = [a.rule.code for a in evaluate(context, [CTR], SHOOT_DATE)]
        assert got == expected, (height, got)


def test_zone_outside_the_footprint_never_applies() -> None:
    assert zone_applies_at_height(False, 60, 10) is False


def test_unknown_height_or_floor_fails_closed() -> None:
    # Telling someone no paperwork is needed is the failure mode with downside.
    assert zone_applies_at_height(True, 60, None) is True
    assert zone_applies_at_height(True, None, 10) is True
    assert zone_applies_at_height(True, None, None) is True


# --- Blocking rules: impediments, not procedures -----------------------------
# A drone with no class marking at 250 g or more cannot operate in an urban
# environment. "Not recorded" is not the same as "has none": a hard stop must
# rest on a recorded fact, so unknown never blocks.

BLOCK = Rule(
    "URBAN_CLASS_MARKING",
    "Dron sin marcado de clase",
    "AESA",
    None,
    {"environment": ["URBAN"], "unmarked_drone_over_250g": True},
    "Aeronave apta",
    blocking=True,
)


def test_unmarked_drone_over_250g_blocks_urban() -> None:
    c = ctx(environment=Environment.URBAN, unmarked_drone_over_250g=True)
    assert rule_applies(BLOCK, c) is True


def test_unmarked_drone_does_not_block_outside_urban() -> None:
    c = ctx(environment=Environment.RURAL, unmarked_drone_over_250g=True)
    assert rule_applies(BLOCK, c) is False


def test_unrecorded_marking_never_blocks() -> None:
    # The default is False: nobody said the aircraft lacks a marking.
    assert rule_applies(BLOCK, ctx(environment=Environment.URBAN)) is False


def test_blocking_defaults_to_false_so_existing_rules_are_procedures() -> None:
    assert ALWAYS.blocking is False


# --- Provenance of the machine's data (issue #78) ------------------------------
#
# A machine does NOT have to be in the catalog. What these tests pin is that this
# changes NOT ONE verdict, and that the caveat travels attached to the answer that
# depends on the fact — not hung off whatever requirement happened to pass by.


def test_provenance_never_changes_a_verdict() -> None:
    """First, because it is what cannot break.

    The engine decides with the numbers, not with their origin. A 895 g drone
    weighs 895 g whoever typed it: if the verdict changed with the provenance,
    entering your own equipment would stop being usable — which is exactly the
    closed door #78 comes to open.
    """
    numbers = {"environment": Environment.URBAN, "max_drone_weight_g": 895}
    for source in (SpecSource.CATALOG, SpecSource.USER, SpecSource.UNKNOWN):
        c = ctx(**numbers, spec_sources={"weight": source})
        assert rule_applies(URBAN, c) is True
        assert [r.rule.code for r in evaluate(c, RULES, SHOOT_DATE)] == [
            r.rule.code for r in evaluate(ctx(**numbers), RULES, SHOOT_DATE)
        ]


def test_only_the_requirements_that_read_the_fact_carry_the_caveat() -> None:
    """The caveat goes where it rests, and nowhere else.

    A CTR coordination does not become doubtful because somebody typed a weight,
    and putting the warning on it anyway is how people are taught not to read
    warnings.
    """
    c = ctx(
        environment=Environment.URBAN,
        in_ctr=True,
        max_drone_weight_g=895,
        spec_sources={"weight": SpecSource.USER},
    )
    porcodigo = {r.rule.code: r.unverified_inputs for r in evaluate(c, RULES, SHOOT_DATE)}
    assert porcodigo["URBAN_INTERIOR"] == ("weight",)
    assert porcodigo["CTR_COORDINATION"] == ()
    assert porcodigo["AESA_OPERATOR"] == ()


def test_catalog_data_carries_no_caveat() -> None:
    c = ctx(
        environment=Environment.URBAN,
        max_drone_weight_g=895,
        spec_sources={"weight": SpecSource.CATALOG},
    )
    assert unverified_inputs(URBAN, c) == ()


def test_unknown_provenance_is_treated_as_unverified() -> None:
    """`UNKNOWN` is not promoted to verified for want of knowing. Fail-closed, just
    as the GIS verdict lands on «desconocido» and never on «libre»."""
    c = ctx(
        environment=Environment.URBAN,
        max_drone_weight_g=895,
        spec_sources={"weight": SpecSource.UNKNOWN},
    )
    assert unverified_inputs(URBAN, c) == ("weight",)


def test_the_blocking_rule_depends_on_both_class_and_weight() -> None:
    """The urban impediment comes from the class AND the weight: a hand-typed 240 g
    switches it off just as well as an invented class."""
    c = ctx(
        environment=Environment.URBAN,
        unmarked_drone_over_250g=True,
        spec_sources={"class_marking": SpecSource.USER, "weight": SpecSource.CATALOG},
    )
    assert unverified_inputs(BLOCK, c) == ("class_marking",)


def test_shoot_level_caveat_survives_a_rule_that_never_fires() -> None:
    """The dangerous direction.

    A hand-typed class marking can PREVENT the impediment from firing. If the
    caveat only hung off the requirements that did come out, that case —the one
    that really matters— would carry it nowhere at all.
    """
    c = ctx(
        environment=Environment.URBAN,
        unmarked_drone_over_250g=False,
        max_drone_weight_g=249,
        spec_sources={"class_marking": SpecSource.USER},
    )
    assert [r.rule.code for r in evaluate(c, [BLOCK], SHOOT_DATE)] == []
    assert unverified_facts(c) == ("class_marking",)


def test_a_fact_nobody_recorded_produces_no_caveat() -> None:
    """With no drone assigned there is no provenance to qualify, and the engine
    already fails closed on its own. A warning here would be noise on top of a
    warning that is already there."""
    assert unverified_facts(ctx(environment=Environment.URBAN)) == ()


def test_facts_are_described_in_spanish_and_in_order() -> None:
    assert describe_facts(()) == ""
    assert describe_facts(("weight",)) == "el peso de la aeronave"
    assert (
        describe_facts(("weight", "class_marking"))
        == "el peso de la aeronave y el marcado de clase EASA"
    )
