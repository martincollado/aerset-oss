# SPDX-License-Identifier: AGPL-3.0-or-later
"""Open-category profile: the deterministic city-vs-field + requirements map.

Pins the thresholds that decide what a drone can do, keyed on the same facts the
permit engine uses (weight + EASA class). These are the boundaries that must not
drift silently.
"""

from aerset_domain.permits.open_category import open_category_profile


def test_sub_250_is_a1_in_city():
    p = open_category_profile(249, "C0")
    assert p is not None
    assert p.subcategories == ["A1"]
    # The regime is named; permission is not granted (issue #223).
    assert "A1" in p.city
    # No pilot certificate for sub-250 g — stated as what the regime demands.
    assert any("no lo exige" in r for r in p.requirements)


def test_c1_is_a1_but_not_over_people():
    p = open_category_profile(720, "C1")
    assert p.subcategories == ["A1"]
    assert "no ampara sobrevolar" in p.city.lower()
    assert "Certificado de piloto A1/A3" in p.requirements
    assert "Identificación remota directa (DRI)" in p.requirements


def test_c2_offers_a2_at_30m_and_a3():
    p = open_category_profile(958, "C2")
    assert p.subcategories == ["A2", "A3"]
    assert "30 m" in p.city
    assert "150 m" in p.field


def test_legacy_heavy_is_a3_only_no_city():
    # ≥250 g without a class marking → A3 only, 150 m from urban.
    p = open_category_profile(907, None)
    assert p.subcategories == ["A3"]
    assert "no" in p.city.lower()
    assert "150 m" in p.city


def test_over_25kg_leaves_open_category():
    p = open_category_profile(26000, None)
    assert p.subcategories == []
    assert "específica" in p.field.lower()


def test_unknown_weight_returns_none():
    assert open_category_profile(None, "C1") is None


def test_no_profile_grants_permission():
    """Issue #223: this copy is printed on the catalogue screen a pilot reads.

    It may name the regime and what the regime demands; it may not say that this
    aircraft, at this moment, is allowed to do anything. The bare forms are
    enumerated here as well as in `test_no_promises.py` because this module is
    where they were written the first time.
    """
    banned = ("puedes volar", "sin problema", "ciudad: sí", "está permitido", "es legal")
    for weight, cls in (
        (100, "C0"),
        (249, None),
        (720, "C1"),
        (958, "C2"),
        (907, None),
        (26000, None),
    ):
        p = open_category_profile(weight, cls)
        assert p is not None
        copy = " ".join([p.summary, p.city, p.field, *p.requirements]).lower()
        for phrase in banned:
            assert phrase not in copy, f"{weight} g / {cls}: «{phrase}» grants permission"


# --- operation_subcategories: the profile plus the environment (wave 92) --------
# It is what the engine's `subcategory` key is derived from, in both callers.
# The owner's screenshot of 2026-09-17: a 249 g C0 over the Casino de Santander
# was told it owed the insurance that RD 517/2024 art. 8.2 reserves for A2, the
# specific and the certified categories.

from aerset_domain.enums import Environment  # noqa: E402
from aerset_domain.permits.open_category import operation_subcategories  # noqa: E402


def test_a_249g_c0_in_town_is_a1_and_nothing_else():
    assert operation_subcategories(249, "C0", Environment.URBAN) == ("A1",)
    assert operation_subcategories(249, "C0", "RURAL") == ("A1",)


def test_a_c1_stays_a1_everywhere():
    assert operation_subcategories(720, "C1", Environment.URBAN) == ("A1",)


def test_a_c2_in_town_can_only_be_a2_and_in_the_field_either():
    assert operation_subcategories(958, "C2", Environment.URBAN) == ("A2",)
    assert operation_subcategories(958, "C2", Environment.RURAL) == ("A2", "A3")


def test_an_a3_only_aircraft_in_town_is_a_specific_category_operation():
    """A3 demands 150 m from residential, commercial, industrial or recreational
    areas — which is what «urban» means — so the open category does not reach
    an unmarked 900 g in town: it is the declaration `SPECIFIC_CATEGORY_DECL`
    already describes, and art. 8.2 b) insures it."""
    assert operation_subcategories(907, None, Environment.URBAN) == ("SPECIFIC",)
    assert operation_subcategories(907, "LEGACY", Environment.URBAN) == ("SPECIFIC",)
    assert operation_subcategories(907, None, Environment.COASTAL) == ("A3",)


def test_over_25kg_is_outside_the_open_category_anywhere():
    assert operation_subcategories(26_000, None, Environment.RURAL) == ("SPECIFIC",)


def test_an_unknown_aircraft_is_none_so_the_engine_fails_closed():
    assert operation_subcategories(None, "C0", Environment.URBAN) is None


def test_the_insurance_line_hangs_only_where_article_8_puts_it():
    """The C1 and the A3-only profiles used to list the policy; art. 8.2 exempts
    both. The C2 profile keeps it because that aircraft may fly A2."""
    rc = "Seguro de responsabilidad civil"
    assert not any(rc in r for r in open_category_profile(720, "C1").requirements)
    assert not any(rc in r for r in open_category_profile(907, None).requirements)
    assert not any(rc in r for r in open_category_profile(249, "C0").requirements)
    assert any(rc in r and "A2" in r for r in open_category_profile(958, "C2").requirements)
