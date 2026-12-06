# SPDX-License-Identifier: AGPL-3.0-or-later
"""The spot verdict, with the fail-closed cases pinned first.

These tests exist because the expensive failure here is not a wrong label on a
map — it is a green pin over a CTR because a query timed out. Every test that
asserts `LIBRE` states explicitly that all three lookups succeeded.
"""

from dataclasses import fields

import pytest

from aerset_domain.spots import (
    AWARDS,
    Award,
    Difficulty,
    classify,
    level_for,
    maybe_in_coverage,
    unknown_terms,
)


def _clean(**overrides):
    """A point where every lookup succeeded and found nothing."""
    base = dict(
        airspace_available=True,
        zones=[],
        protected_available=True,
        protected_areas=[],
        nearest_aerodrome_km=None,
        aerodromes_available=True,
    )
    return {**base, **overrides}


# ─────────────────────────────────────────────────────────── fail closed ──


def test_enaire_being_down_is_never_clear():
    verdict = classify(**_clean(airspace_available=False))
    assert verdict.difficulty is Difficulty.DESCONOCIDO
    assert verdict.complete is False


def test_uncheckable_protected_areas_are_not_clear():
    """Half an answer is not an answer: airspace was clear but MITECO broke."""
    verdict = classify(**_clean(protected_available=False))
    assert verdict.difficulty is Difficulty.DESCONOCIDO
    assert verdict.complete is False


def test_an_uncheckable_aerodrome_lookup_is_not_clear_either():
    """The third lookup, which did NOT fail closed until wave 84.

    A broken aerodromes query used to arrive here as `nearest_aerodrome_km=None`,
    which is also what "nothing within 40 km" looks like, so the 8 km rule was
    skipped and the point came out `libre` with `complete=True`. Measured on the
    local stack: 3,1 km from LEXJ, served as a green pin. Availability is now its
    own argument and this is the test that says so.
    """
    verdict = classify(**_clean(aerodromes_available=False))
    assert verdict.difficulty is Difficulty.DESCONOCIDO
    assert verdict.complete is False
    assert any("aeródromo" in r.lower() for r in verdict.reasons)


def test_an_uncheckable_aerodrome_lookup_does_not_erase_the_distance_rule():
    """And the flag is not a way of turning the rule off: with the lookup
    available, 6,4 km still bites (see `test_a_nearby_aerodrome_is_restricted`).
    What is pinned here is that the two arguments cannot contradict each other
    into silence — unavailable wins, and unavailable is never `libre`."""
    verdict = classify(**_clean(aerodromes_available=False, nearest_aerodrome_km=6.4))
    assert verdict.difficulty is Difficulty.DESCONOCIDO


def test_a_zone_with_an_undecidable_height_counts():
    """`applies_at_height=None` is undecidable — an AMSL floor with no terrain
    figure. Undecidable must weigh, not be dismissed."""
    verdict = classify(
        **_clean(zones=[{"name": "LEXJ CTR", "kind": "CTR", "applies_at_height": None}])
    )
    assert verdict.difficulty is Difficulty.RESTRINGIDO


def test_a_zone_ruled_out_on_height_does_not_count():
    """The one case where a zone IS dismissed: it was checked and ruled out."""
    verdict = classify(
        **_clean(zones=[{"name": "Zona alta", "kind": "TMA", "applies_at_height": False}])
    )
    assert verdict.difficulty is Difficulty.LIBRE


# ───────────────────────────────────────────────────────────── veredictos ──


def test_a_clean_point_is_clear():
    verdict = classify(**_clean())
    assert verdict.difficulty is Difficulty.LIBRE
    assert verdict.complete is True
    assert verdict.reasons


def test_a_ctr_is_restricted():
    verdict = classify(**_clean(zones=[{"name": "LEXJ CTR", "kind": "CTR"}]))
    assert verdict.difficulty is Difficulty.RESTRINGIDO
    assert any("LEXJ" in r for r in verdict.reasons)


def test_a_nearby_aerodrome_is_restricted():
    verdict = classify(**_clean(nearest_aerodrome_km=6.4))
    assert verdict.difficulty is Difficulty.RESTRINGIDO


def test_a_distant_aerodrome_does_not_penalise():
    verdict = classify(**_clean(nearest_aerodrome_km=36.8))
    assert verdict.difficulty is Difficulty.LIBRE


def test_a_protected_area_is_simple():
    """RD 1180/2018 art. 19.2 asks you to consult the manager, it does not ban
    overflight — paperwork, not a closed door."""
    verdict = classify(**_clean(protected_areas=[{"name": "Dunas de Liencres"}]))
    assert verdict.difficulty is Difficulty.SENCILLO


def test_a_generic_zone_is_simple():
    verdict = classify(**_clean(zones=[{"name": "Zona de avifauna", "kind": "NATURE"}]))
    assert verdict.difficulty is Difficulty.SENCILLO


def test_a_declared_urban_environment_raises_it_to_urban():
    verdict = classify(**_clean(environment=["ciudad"]))
    assert verdict.difficulty is Difficulty.URBANO


def test_the_most_severe_always_wins():
    """Urban AND inside a CTR: the pin must show what costs the most paperwork."""
    verdict = classify(
        **_clean(
            zones=[{"name": "LEXJ CTR", "kind": "CTR"}],
            protected_areas=[{"name": "Dunas"}],
            environment=["ciudad"],
        )
    )
    assert verdict.difficulty is Difficulty.RESTRINGIDO


def test_every_reason_cites_its_source():
    verdict = classify(
        **_clean(
            zones=[{"name": "LEXJ CTR", "kind": "CTR"}],
            protected_areas=[{"name": "Dunas de Liencres"}],
        )
    )
    sources = " ".join(verdict.reasons)
    assert "ENAIRE" in sources
    assert "MITECO" in sources


# ────────────────────────────────────────────────────── vocabulary and points ──


def test_the_vocabulary_rejects_invented_terms():
    assert unknown_terms("environment", ["playa", "marte"]) == ["marte"]
    assert unknown_terms("environment", ["playa", "costa"]) == []


def test_the_levels_are_monotonic():
    previo = -1
    for points in (0, 49, 50, 149, 150, 399, 400, 999, 1000, 5000):
        index, _name = level_for(points)
        assert index >= previo
        previo = index


@pytest.mark.parametrize("kind", ["spot_created", "spot_verified", "photo_added", "rating_given"])
def test_the_awards_are_positive(kind):
    award = AWARDS[kind]
    assert award.points > 0


def test_the_community_hands_out_ONE_currency_and_it_is_not_spent():
    """The absence of the credits, pinned (issue #77, migration 0079).

    Until 2026-08-12 every contribution also handed out credits, which were
    assistant queries and therefore real money in model calls. They were withdrawn
    whole: they did not go down to zero, they stopped existing.

    This is checked on the SHAPE of the data and not on a value, which is the
    difference between «today it is worth zero» and «it cannot be expressed».
    Restoring them forces deleting this test by hand, and that deletion is the
    conversation — same discipline as
    `test_the_custom_domain_is_no_longer_a_plan_capability`.
    """
    assert not hasattr(Award, "credits")
    assert "credits" not in {f.name for f in fields(Award)}
    for kind, award in AWARDS.items():
        assert not hasattr(award, "credits"), kind


def test_reviewing_requires_having_been_there_and_says_so():
    """Plain rating stopped paying: only a review by somebody who travelled.

    The label and the note are what whoever decides where to spend twenty minutes
    reads, so the condition has to be printed there and not only in the route that
    checks it (`_pay_review_if_due`).
    """
    award = AWARDS["rating_given"]
    assert "ido" in award.label.lower()
    assert award.note is not None
    assert "foto" in award.note.lower()
    assert "comentario" in award.note.lower()
    # And it stays low: it raises the bar, not the price.
    assert award.points <= AWARDS["photo_added"].points


def test_uploading_a_spot_pays_less_than_verifying_it():
    """Verification is the scarce, expensive signal — it has to be worth more
    than volume."""
    assert AWARDS["spot_verified"].points > AWARDS["spot_created"].points


# ──────────────────────────────────────────────────── geographic coverage ──
# The community uploads spots from ALL OVER THE WORLD; our engine only knows
# about Spain. Without these checks, a point under a French CTR came out `libre`,
# because asking ENAIRE about France returns a perfectly valid empty list.


@pytest.mark.parametrize(
    "place,lat,lon",
    [
        ("Santander", 43.46, -3.80),
        ("Sevilla", 37.39, -5.98),
        ("Mallorca", 39.57, 2.65),
        ("Tenerife", 28.29, -16.62),
    ],
)
def test_spain_deserves_the_country_query(place, lat, lon):
    assert maybe_in_coverage(lat, lon), place


@pytest.mark.parametrize(
    "place,lat,lon",
    [
        ("Nueva York", 40.71, -74.01),
        ("Sídney", -33.87, 151.21),
        ("Berlín", 52.52, 13.40),
    ],
)
def test_the_far_away_is_rejected_without_spending_a_query(place, lat, lon):
    assert not maybe_in_coverage(lat, lon), place


@pytest.mark.parametrize(
    "place,lat,lon",
    [("Lisboa", 38.72, -9.13), ("Oporto", 41.15, -8.61), ("Perpiñán", 42.70, 2.90)],
)
def test_the_rectangle_does_not_tell_countries_apart(place, lat, lon):
    """And that is why it decides nothing. Portugal and south-western France fall
    inside the Iberian box: the first version took Lisbon as covered. What decides
    is the country query in `community.classification`."""
    assert maybe_in_coverage(lat, lon), place


def test_a_foreign_point_is_never_clear():
    """THE bug. Out of coverage ENAIRE answers correctly and answers NOTHING, so
    without this branch the verdict was `libre` over airspace nobody looked at."""
    verdict = classify(
        airspace_available=True,
        zones=[],
        protected_available=True,
        protected_areas=[],
        nearest_aerodrome_km=None,
        aerodromes_available=True,
        covered=False,
    )
    assert verdict.difficulty is Difficulty.SIN_COBERTURA
    assert verdict.difficulty is not Difficulty.LIBRE


def test_out_of_coverage_says_whose_word_it_is():
    verdict = classify(
        airspace_available=True,
        zones=[],
        protected_available=True,
        protected_areas=[],
        nearest_aerodrome_km=None,
        aerodromes_available=True,
        covered=False,
    )
    text = " ".join(verdict.reasons).lower()
    assert "fuera de españa" in text
    assert "quien subió el spot" in text


def test_out_of_coverage_is_not_a_failure():
    """`complete=True`: there is nothing to retry. The worker must not reclassify
    a spot in Peru every half hour hoping for a different answer."""
    verdict = classify(
        airspace_available=True,
        zones=[],
        protected_available=True,
        protected_areas=[],
        nearest_aerodrome_km=None,
        aerodromes_available=True,
        covered=False,
    )
    assert verdict.complete is True


# --- «¿Dónde quieres volar?»: the order a hobbyist sees ----------------------


def test_driving_half_an_hour_more_to_save_a_form() -> None:
    """The trade-off the code's comment promises, checked.

    If this stops being a tie it means somebody touched the weights, and that has
    to be decided on purpose and not discovered in production.
    """
    from aerset_domain.spots import hobby_score

    assert hobby_score(difficulty="libre", distance_km=40) == hobby_score(
        difficulty="sencillo", distance_km=32
    )


def test_a_restricted_one_nearby_loses_to_a_clear_one_far_away() -> None:
    """What orders is not the distance: it is what it costs to fly there.

    To somebody who wants to fly on Saturday, an authorisation that takes weeks is
    no use even two kilometres away.
    """
    from aerset_domain.spots import hobby_score

    assert hobby_score(difficulty="restringido", distance_km=2) > hobby_score(
        difficulty="libre", distance_km=50
    )


def test_the_discounts_order_among_similar_ones_but_do_not_rescue() -> None:
    """Verified, with documented access and with a track the score goes down — but
    not even all of it together saves a restricted one, which is exactly what is
    wanted."""
    from aerset_domain.spots import hobby_score

    pelado = hobby_score(difficulty="libre", distance_km=30)
    completo = hobby_score(
        difficulty="libre",
        distance_km=30,
        verified=True,
        has_access=True,
        has_track=True,
        rating_avg=5.0,
    )
    assert completo < pelado

    restringido_perfecto = hobby_score(
        difficulty="restringido",
        distance_km=1,
        verified=True,
        has_access=True,
        has_track=True,
        rating_avg=5.0,
    )
    assert restringido_perfecto > pelado


def test_out_of_coverage_is_not_bad_but_goes_behind_what_is_checked() -> None:
    """We do not know what is over a point in Portugal, and that does not make it
    dangerous — it makes it unchecked. It is shown, but never in front."""
    from aerset_domain.spots import hobby_score

    at_the_same_distance = {"distance_km": 20}
    assert hobby_score(difficulty="sin_cobertura", **at_the_same_distance) > hobby_score(
        difficulty="libre", **at_the_same_distance
    )
    assert hobby_score(difficulty="sin_cobertura", **at_the_same_distance) < hobby_score(
        difficulty="restringido", **at_the_same_distance
    )
