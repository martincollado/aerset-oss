# SPDX-License-Identifier: AGPL-3.0-or-later
"""The arithmetic of the flight context, and the vocabulary of what it cannot say.

Issue **#244**. Two halves, and the second one is the one that would rot silently:

1. **The arithmetic** — sampling, point-in-polygon, the stretches, the limit. Pure
   functions with no I/O, tested the way the permit engine and `notam.py` are.
2. **The vocabulary** — `ContextReason` crossed against the catalogue in BOTH
   directions, and `CAVEATS` crossed against the two roles a reason can play. A key
   with no sentence renders as the key itself on somebody's screen, and a sentence
   with no key is copy a translator spends a morning on. Neither shows up as an
   error anywhere, which is why they are crossed here.

Plus the transcriptions: migration 0107 writes the contract string by hand
—deliberately, a migration does not import from the domain— and this is what stops
the two drifting. Same discipline the event vocabulary of 0105 is held to.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

from aerset_domain.flight_context import (
    CAVEATS,
    CONTEXT_CONTRACT,
    CONTEXT_VERSION,
    DEFAULT_HEIGHT_LIMIT_M,
    MAX_SAMPLES,
    SAMPLE_STEP_M,
    ContextReason,
    LimitBasis,
    height_max_m,
    inside_rings,
    located,
    lowest_zone_ceiling,
    sample_track,
    segments_of,
    track_length_m,
)
from aerset_domain.language import LOCALES
from aerset_domain.messages import FLIGHT_CONTEXT, context_reason

ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "apps/api/alembic/versions/0107_the_context_of_a_flight_is_computed_once.py"

#: Metres per degree of latitude ON THE SAME SPHERE the module measures with.
#:
#: **Derived from `_haversine_m`'s own radius and not from the 111.320 m everybody
#: quotes, and that difference is what made this file red the first time it ran.**
#: 111.320 is the equatorial degree of LONGITUDE; a meridian on a sphere of radius
#: 6.371 km is 111.194,93 m per degree, so a track laid out with the round number
#: comes out at **99,89 m** per step — just under a 100 m threshold, so every
#: single sample was discarded and a 1 km flight sampled to two points. A synthetic
#: geometry has to be built with the same arithmetic it is measured with, or the
#: test is about the constant and not about the code.
METRES_PER_DEGREE_LAT = 6_371_000.0 * math.pi / 180


def _straight(step_m: float, count: int, *, lat: float = 43.4623, lon: float = -3.8099):
    """`count` positions in a straight line north, `step_m` apart.

    **Never called with exactly `SAMPLE_STEP_M` when the test wants every point
    kept.** Accumulating `i * delta` lands a few of the gaps at 99,999999 m, which
    is under the threshold, so a synthetic track laid out at exactly the step keeps
    some points and drops others — the boundary, not a bug: a real track never sits
    on it. Where the assertion is «all of them survive», the spacing is 150 m.
    """
    delta = step_m / METRES_PER_DEGREE_LAT
    return [lat + i * delta for i in range(count)], [lon] * count


# ---------------------------------------------------------------------------
# 1 · Sampling: the step, the cap, and the tail that must not be cut
# ---------------------------------------------------------------------------


def test_a_fix_at_null_island_is_not_a_position() -> None:
    """(0, 0) is the samples before the GPS locked, and taking them as good turns a
    300 m flight into a 5.000 km one — `flightlog.py`'s own words."""
    assert not located(0.0, 0.0)
    assert not located(None, 1.0)
    assert located(43.4, -3.8)
    # A real position ON the equator or the prime meridian survives: only the pair
    # being zero is the unlocked fix.
    assert located(0.0, -3.8)
    assert located(43.4, 0.0)


def test_the_step_thins_the_track_to_one_sample_every_hundred_metres() -> None:
    lat, lon = _straight(10.0, 101)  # 1 km of flight sampled every 10 m
    samples, step = sample_track(lat, lon)
    assert step == SAMPLE_STEP_M
    # 1 km at 100 m: eleven positions including both ends.
    assert len(samples) == 11
    assert samples[0].point == 0
    assert samples[-1].point == 100


def test_the_last_located_point_always_survives() -> None:
    """A context that stopped short of the landing would answer about another
    flight. The end of a flight is also where the battery is low."""
    lat, lon = _straight(30.0, 40)  # 1.170 m, so the last point is not on a multiple
    samples, _ = sample_track(lat, lon)
    assert samples[-1].point == 39
    assert samples[-1].lat == pytest.approx(lat[-1])


def test_a_long_flight_widens_the_step_instead_of_losing_its_tail() -> None:
    """The cap is the PROVIDER's — 100 coordinates per elevation call, 101 is a
    400 — so exceeding it is not an option, and truncating would silently drop the
    end of the flight."""
    lat, lon = _straight(100.0, 400)  # 40 km at the nominal step would be 400 samples
    samples, step = sample_track(lat, lon)
    assert len(samples) <= MAX_SAMPLES
    assert step > SAMPLE_STEP_M, "the step has to widen, not the list to be cut"
    assert samples[-1].point == 399, "the last point of the flight was dropped"


def test_the_cap_holds_even_on_a_path_that_doubles_back() -> None:
    """The pathological shape for a distance-based walk: every position 200 m from
    the previous one and back again, so no step keeps the count linear. The even
    slice is the guarantee, and this is what proves it is one."""
    lat, lon = [], []
    for i in range(600):
        offset = (i % 2) * (200.0 / METRES_PER_DEGREE_LAT)
        lat.append(43.4623 + offset)
        lon.append(-3.8099)
    samples, _ = sample_track(lat, lon)
    assert len(samples) <= MAX_SAMPLES
    assert samples[-1].point == 599


def test_a_hovering_flight_is_its_take_off_and_its_landing() -> None:
    """Six hundred positions in the same place: a real flight, and the one a
    distance walk reduces to nothing.

    **Two samples and not one**, and the second is not a duplicate: it is the same
    position at the LANDING instant, which is what the window and the stretches are
    expressed in. One sample would say a hover happened at a point and not that it
    lasted.
    """
    samples, _ = sample_track([43.4623] * 600, [-3.8099] * 600, t_ms=[i * 100 for i in range(600)])
    assert [s.point for s in samples] == [0, 599]
    assert samples[0].t_ms == 0
    assert samples[-1].t_ms == 59_900


def test_a_track_with_no_located_point_samples_to_nothing() -> None:
    samples, _ = sample_track([0.0, 0.0], [0.0, 0.0])
    assert samples == []


def test_the_time_and_the_height_travel_with_the_sample() -> None:
    lat, lon = _straight(150.0, 5)
    samples, _ = sample_track(
        lat,
        lon,
        t_ms=[0, 100, 200, 300, 400],
        height=[0.0, 10.0, 20.0, 30.0, 40.0],
    )
    assert [s.t_ms for s in samples] == [0, 100, 200, 300, 400]
    assert [s.height_m for s in samples] == [0.0, 10.0, 20.0, 30.0, 40.0]


def test_a_missing_height_column_is_none_and_never_zero() -> None:
    """A CSV import has no height. Zero would be compared against a limit and
    printed as a measurement of a flight that stayed on the ground."""
    lat, lon = _straight(150.0, 3)
    samples, _ = sample_track(lat, lon)
    assert all(s.height_m is None for s in samples)
    assert height_max_m([]) is None
    assert height_max_m([None, None]) is None
    assert height_max_m([None, 12.0, 4.0]) == 12.0


def test_the_length_is_measured_over_the_points_and_not_guessed() -> None:
    lat, lon = _straight(100.0, 11)
    assert track_length_m(list(zip(lat, lon, strict=True))) == pytest.approx(1000, abs=5)


# ---------------------------------------------------------------------------
# 2 · Inside a polygon, and which stretch of the flight that is
# ---------------------------------------------------------------------------

#: A square degree-aligned box around the Santander take-off point, `[lon, lat]`
#: per vertex — which is what ArcGIS emits and the OPPOSITE of what a mapping
#: library wants for a point. The swap is the bug this ordering is written down to
#: prevent, and the test below is what makes it fail rather than pass quietly.
BOX = [[[-3.82, 43.46], [-3.80, 43.46], [-3.80, 43.48], [-3.82, 43.48], [-3.82, 43.46]]]


def test_a_point_inside_the_ring_is_inside() -> None:
    assert inside_rings(43.47, -3.81, BOX)


def test_a_point_outside_is_outside_and_the_axes_are_not_swapped() -> None:
    assert not inside_rings(43.50, -3.81, BOX)
    # The decisive one: (lat, lon) read as (lon, lat) would put this point inside a
    # box it is nowhere near, and every zone would come back as crossed.
    assert not inside_rings(-3.81, 43.47, BOX)


def test_a_ring_too_short_to_close_a_polygon_contains_nothing() -> None:
    assert not inside_rings(43.47, -3.81, [[[-3.82, 43.46], [-3.80, 43.46]]])


def test_a_second_ring_is_a_second_ENCLOSURE_and_never_a_hole() -> None:
    """The direction of the error is chosen: between over-reporting a restriction
    and under-reporting one, this product over-reports. Treating the second ring as
    a hole would draw a zone as absent exactly where it is present."""
    far = [[[-3.70, 43.46], [-3.68, 43.46], [-3.68, 43.48], [-3.70, 43.48], [-3.70, 43.46]]]
    assert inside_rings(43.47, -3.69, BOX + far)


def test_the_stretches_are_runs_and_not_one_row_per_sample() -> None:
    lat, lon = _straight(150.0, 8)
    samples, _ = sample_track(lat, lon, t_ms=[i * 1000 for i in range(8)])
    hits = [False, True, True, True, False, False, True, False]
    segments = segments_of(samples, hits)
    assert [(s.from_index, s.to_index) for s in segments] == [(1, 3), (6, 6)]
    assert segments[0].from_t_ms == 1000
    assert segments[0].to_t_ms == 3000


def test_a_flight_that_never_entered_has_no_stretch() -> None:
    lat, lon = _straight(150.0, 4)
    samples, _ = sample_track(lat, lon)
    assert segments_of(samples, [False] * len(samples)) == []


def test_a_hit_list_that_is_not_per_sample_is_refused_out_loud() -> None:
    """The mis-pairing that would report the wrong stretch of the wrong flight.

    `hits[i]` is about `samples[i]`, and a list of a different length used to be an
    `IndexError` from inside a helper — a stack trace that names neither of the two
    lists. It is now the sentence, because this is the shape a caller gets wrong
    when it filters the samples for one section and forgets to filter them for the
    next.
    """
    lat, lon = _straight(150.0, 4)
    samples, _ = sample_track(lat, lon)
    with pytest.raises(ValueError, match="one flag per sample"):
        segments_of(samples, [True] * (len(samples) + 2))


def test_a_flight_that_was_inside_all_along_is_ONE_stretch() -> None:
    lat, lon = _straight(150.0, 4)
    samples, _ = sample_track(lat, lon)
    segments = segments_of(samples, [True] * len(samples))
    assert len(segments) == 1
    assert (segments[0].from_index, segments[0].to_index) == (0, len(samples) - 1)


# ---------------------------------------------------------------------------
# 3 · The height limit: whose it is, and what may not become one
# ---------------------------------------------------------------------------


def test_with_no_zone_ceiling_the_limit_is_the_general_one_and_says_so() -> None:
    limit = lowest_zone_ceiling([])
    assert limit.metres == DEFAULT_HEIGHT_LIMIT_M
    assert limit.basis is LimitBasis.CATALOGUE
    assert limit.zone is None


def test_a_lower_AGL_ceiling_becomes_the_limit_and_names_its_zone() -> None:
    limit = lowest_zone_ceiling([("CTR SANTANDER", 100.0, "AGL"), ("ATZ SANTANDER", 60.0, "AGL")])
    assert limit.metres == 60.0
    assert limit.basis is LimitBasis.ZONE
    assert limit.zone == "ATZ SANTANDER"


def test_a_ceiling_ABOVE_the_general_limit_does_not_raise_it() -> None:
    """`SANTANDER/Seve Ballesteros` really publishes `900 AGL`. Answering «the limit
    here was 900 m» would use a zone's extent as a permission."""
    limit = lowest_zone_ceiling([("SANTANDER/Seve Ballesteros-Santander", 900.0, "AGL")])
    assert limit.metres == DEFAULT_HEIGHT_LIMIT_M
    assert limit.basis is LimitBasis.CATALOGUE


def test_an_AMSL_or_flight_level_ceiling_is_NOT_comparable_and_is_ignored() -> None:
    """Both are real values from the Santander query. The flown height in this
    product is metres above the TAKE-OFF POINT, so an AMSL ceiling needs the terrain
    under the aircraft, and converting it with a guessed ground level is not an
    option this codebase takes — `notam.parse_level_m_agl`'s own rule."""
    for reference in ("AMSL", "MSL", "", None, "FL"):
        limit = lowest_zone_ceiling([("TMA SANTANDER", 60.0, reference)])
        assert limit.basis is LimitBasis.CATALOGUE, reference
        assert limit.metres == DEFAULT_HEIGHT_LIMIT_M


def test_a_zero_or_missing_ceiling_is_not_a_limit_of_zero() -> None:
    """A zone that publishes no upper limit, or publishes zero, would otherwise turn
    into «the limit was 0 m», i.e. a sentence saying no flight was possible."""
    for upper in (None, 0.0, -5.0):
        assert lowest_zone_ceiling([("Z", upper, "AGL")]).basis is LimitBasis.CATALOGUE


# ---------------------------------------------------------------------------
# 4 · The vocabulary, crossed in BOTH directions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_every_reason_has_a_sentence_in_every_language(locale: str) -> None:
    """A key with no sentence renders as the key on somebody's screen and raises
    nothing. That is the failure this crossing exists to make impossible."""
    missing = sorted(
        r.value for r in ContextReason if r.value not in FLIGHT_CONTEXT[locale].reasons
    )
    assert not missing, f"{locale}: reasons with no words: {missing}"


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_the_catalogue_carries_nothing_nobody_can_report(locale: str) -> None:
    """The other direction: copy for a reason that does not exist is dead copy, and
    dead copy is what a translator spends a morning on."""
    live = {r.value for r in ContextReason}
    orphans = sorted(set(FLIGHT_CONTEXT[locale].reasons) - live)
    assert not orphans, f"{locale}: sentences for reasons nothing can raise: {orphans}"


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_no_sentence_is_empty(locale: str) -> None:
    blank = sorted(k for k, v in FLIGHT_CONTEXT[locale].reasons.items() if not v.strip())
    assert not blank, f"{locale}: empty reasons {blank}"


def test_the_english_is_not_the_spanish() -> None:
    """The signal for «copied and never translated» is coincidence, which is the
    only one a review cannot see — `test_message_catalogue.py`'s own argument."""
    same = sorted(
        key
        for key, value in FLIGHT_CONTEXT["en"].reasons.items()
        if value == FLIGHT_CONTEXT["es"].reasons[key]
    )
    assert not same, f"byte for byte the Spanish: {same}"


def test_no_reason_interpolates_anything() -> None:
    """The block's own rule: the figures of this panel are formatted by `@numbers` in
    the browser, so a `{hole}` here would be a number formatted on the server — the
    Spanish decimal rule (#178) broken where nothing would notice. `context_reason`
    takes no parameters, so a hole would also ship as literal braces on screen."""
    holes = {
        (locale, key): re.findall(r"\{[a-z_]+\}", value)
        for locale in LOCALES
        for key, value in FLIGHT_CONTEXT[locale].reasons.items()
        if re.search(r"\{[a-z_]+\}", value)
    }
    assert not holes, f"these reasons interpolate something: {holes}"


def test_every_key_names_the_surface_it_belongs_to() -> None:
    """A bare `unreachable` read out of a `payload` a year from now names nothing.
    Every reason is prefixed, which is what makes it legible in a log line too."""
    for reason in ContextReason:
        assert reason.value.startswith("flight_context."), reason
        assert reason.value == reason.value.lower(), reason


def test_a_caveat_is_a_caveat_and_a_failure_is_a_failure() -> None:
    """`CAVEATS` is what stops a section that could NOT be consulted being marked
    available with a soft sentence — which would print an absence as an answer."""
    assert set(ContextReason) >= CAVEATS
    assert ContextReason.ZONES_PUBLISHED_TODAY in CAVEATS
    assert ContextReason.AIRCRAFT_LIMIT_NOT_RECORDED in CAVEATS
    assert ContextReason.WINDOW_HOURS_NOT_RECORDED in CAVEATS
    # The four that name a source we could not reach can never be caveats: a
    # section that says «available» over one of these is a lie with a date on it.
    for reason in (
        ContextReason.ZONES_UNREACHABLE,
        ContextReason.NOTAM_UNREACHABLE,
        ContextReason.PROTECTED_AREAS_UNREACHABLE,
        ContextReason.TERRAIN_UNREACHABLE,
        ContextReason.WEATHER_UNREACHABLE,
        ContextReason.KP_UNREACHABLE,
        ContextReason.NO_TRACK,
    ):
        assert reason not in CAVEATS, reason


def test_an_unknown_key_answers_with_the_key_and_does_not_raise() -> None:
    """A `KeyError` here would turn «what could you not establish about my flight»
    into a 500, which is the one answer worse than «we could not establish it»."""
    assert context_reason("flight_context.does.not.exist", "es") == "flight_context.does.not.exist"


def test_an_unknown_locale_falls_back_and_does_not_raise() -> None:
    assert (
        context_reason(ContextReason.NO_TRACK.value, "de")
        == FLIGHT_CONTEXT["es"].reasons[ContextReason.NO_TRACK.value]
    )


# ---------------------------------------------------------------------------
# 5 · The transcriptions, so the migration and the domain cannot drift
# ---------------------------------------------------------------------------


def test_the_migration_transcribes_the_same_contract() -> None:
    """0107 writes the contract by hand on purpose — a migration does not import
    from a domain that moves under it — so something has to cross the two."""
    source = MIGRATION.read_text(encoding="utf-8")
    assert f'_CONTRACT = "{CONTEXT_CONTRACT}"' in source, (
        "migration 0107 and `flight_context.CONTEXT_CONTRACT` disagree about the "
        "contract string. Its `CHECK` would then reject every row the API writes."
    )


def test_the_migration_documents_the_payload_it_stores() -> None:
    """The docstring of 0107 IS the contract for the flight sheet and the browser,
    and neither of them imports the Pydantic model. A section added to the payload
    without a line there is a field two readers cannot know about."""
    source = MIGRATION.read_text(encoding="utf-8")
    for section in (
        "window",
        "track",
        "zones",
        "notam",
        "protected_areas",
        "height",
        "terrain",
        "weather",
        "kp",
    ):
        assert f'"{section}"' in source, f"0107 does not document the `{section}` section"
    for field in ("available", "reason_key", "sources"):
        assert field in source, f"0107 does not document the `{field}` of the envelope"


def test_the_calculation_version_is_a_positive_integer() -> None:
    """The `CHECK` of 0107 refuses anything else, so a zero here would make every
    write fail — and the whole point of the column is that a row says which code
    computed it."""
    assert isinstance(CONTEXT_VERSION, int)
    assert CONTEXT_VERSION > 0
