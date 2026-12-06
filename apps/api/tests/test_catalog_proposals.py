# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is accepted as a catalog proposal, and what is not.

These rules end up in `weight_g` and `eas_class`, which are the two inputs the
permission engine decides with what may be done with an aircraft. A test that
only checked «it does not blow up» would be worth nothing here: what has to be
pinned is WHAT gets rejected.
"""

import pytest

from aerset_domain.catalog import InvalidProposal, clean_proposal

VALIDA = {
    "brand": "DJI",
    "model": "Mini 5 Pro",
    "category": "DRONE_STAB",
    "weight_g": "249",
    "eas_class": "c0",
    "source_url": "https://www.dji.com/mini-5-pro/specs",
}


def test_it_normalises_the_basics() -> None:
    p = clean_proposal(VALIDA)
    assert p.brand == "DJI"
    assert p.weight_g == 249
    # Uppercased even when it arrives lowercase: it is an identifier from the
    # regulation, not free text, and the engine compares against the exact string.
    assert p.eas_class == "C0"


def test_it_collapses_whitespace_without_gluing_words_together() -> None:
    """The bug that already slipped through once in the profile bio.

    Line breaks are category Cc: if they are removed along with the invisibles
    BEFORE collapsing, «Mini\\n\\nPro» comes out «MiniPro».
    """
    p = clean_proposal({**VALIDA, "model": "Mini\n\n5   Pro"})
    assert p.model == "Mini 5 Pro"


def test_invisibles_are_dropped() -> None:
    p = clean_proposal({**VALIDA, "brand": "D​JI"})
    assert p.brand == "DJI"


@pytest.mark.parametrize(
    ("field", "value", "chunk"),
    [
        ("brand", "", "marca"),
        ("model", "   ", "modelo"),
        ("category", "COHETE", "categoría"),
        ("weight_g", "", "peso"),
        ("weight_g", "0", "fuera de lo posible"),
        ("weight_g", "999999", "fuera de lo posible"),
        ("weight_g", "dos kilos", "número entero"),
        ("eas_class", "C9", "C0 a C6"),
        ("source_url", "", "enlace"),
        ("source_url", "www.dji.com", "empiece por http"),
    ],
)
def test_rejections(field: str, value: str, chunk: str) -> None:
    with pytest.raises(InvalidProposal) as e:
        clean_proposal({**VALIDA, field: value})
    assert chunk in str(e.value)


def test_a_camera_does_not_carry_an_easa_class() -> None:
    """Storing it would invent a fact somebody will read as if it said something."""
    with pytest.raises(InvalidProposal) as e:
        clean_proposal({**VALIDA, "category": "CAMERA", "eas_class": "C1"})
    assert "drones" in str(e.value)


def test_no_class_is_valid_and_is_not_c0() -> None:
    """An aircraft older than the class marking carries no class, and has its own
    regime."""
    p = clean_proposal({**VALIDA, "eas_class": ""})
    assert p.eas_class is None


def test_empty_is_none_and_never_zero() -> None:
    """«The manufacturer does not publish it» is not «it is worth zero»."""
    p = clean_proposal({**VALIDA, "flight_time_min": "", "max_speed_ms": None})
    assert p.flight_time_min is None
    assert p.max_speed_ms is None


def test_the_year_does_not_expire_with_the_calendar() -> None:
    """A ceiling set by hand would reject in three years a model that exists."""
    assert clean_proposal({**VALIDA, "year_released": "2031"}).year_released == 2031
