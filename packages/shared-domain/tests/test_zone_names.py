# SPDX-License-Identifier: AGPL-3.0-or-later
"""A UAS zone's NAME is third-party markup, and nothing served may carry a `<`.

Measured on 2026-10-19 against ENAIRE's `ZGUAS_Aero` (layer 2 of `SRV_UAS_ZG_data_V2`):
140 of its 1.672 zones (126 helipuertos, 14 aeródromos) have a `name` like
«Hospital General de La Palma <br><b>Datos NO AIP.</b>Fuente de la información: AESA.»,
and the map painted the markup literally. The fixture is that response, recorded with
`curl` and WITHOUT the `message` field (it carries the names and phone numbers of
people), so what runs here is the real shape and not an invented one.
"""

import json
from pathlib import Path

import pytest

from aerset_domain.location_areas import AERODROME_MARKERS, CTR_MARKERS
from aerset_domain.scene3d import zone_name
from aerset_domain.spots import clean_stored_zone_names

FIXTURE = Path(__file__).parent / "fixtures" / "enaire" / "zguas_aero_names.json"
FEATURES = json.loads(FIXTURE.read_text(encoding="utf-8"))["features"]
NAMES = [f["attributes"]["name"] for f in FEATURES]


def test_the_fixture_is_the_real_shape_so_this_file_is_not_vacuous() -> None:
    assert "<Null>" in NAMES and any("Datos NO AIP" in n for n in NAMES)
    assert all("<" in n for n in NAMES)  # the AESA tails and ENAIRE's `<Null>`
    assert {f["attributes"]["extendedProperties"] for f in FEATURES} >= {"Helipuerto", "Aeródromo"}
    assert not any("message" in f["attributes"] for f in FEATURES)


@pytest.mark.parametrize("raw", NAMES)
def test_no_name_that_comes_out_carries_an_angle_bracket(raw: str) -> None:
    cleaned = zone_name(raw)
    assert cleaned is None or ("<" not in cleaned and ">" not in cleaned)


def test_the_AESA_tail_becomes_a_short_readable_suffix() -> None:
    assert (
        zone_name(
            "Hospital General de La Palma <br><b>Datos NO AIP.</b>Fuente de la información: AESA."
        )
        == "Hospital General de La Palma · datos no AIP (fuente: AESA)"
    )
    assert (
        zone_name(
            "Aeródromo de Verín \u2013 Oimbra (Base Contraincendios de Támega) "
            "<br><b>Datos NO AIP.</b>Fuente de la información: AESA."
        )
        == "Aeródromo de Verín \u2013 Oimbra (Base Contraincendios de Támega) · datos no AIP (fuente: AESA)"
    )


def test_a_tail_with_no_source_keeps_only_what_it_says() -> None:
    assert zone_name("Gergal <br><b>Datos NO AIP.</b>") == "Gergal · datos no AIP"
    assert zone_name("<b>Datos NO AIP.</b>Fuente de la información: AESA.") == (
        "Datos no AIP (fuente: AESA)"
    )


def test_ENAIRE_null_and_empty_names_are_NONE_so_the_fallbacks_still_work() -> None:
    """`<Null>` is what ENAIRE writes on ENR 5.5 zone CGLD003. `None`, never `""`: the
    callers say `or identifier`, `or "Zona UAS"`."""
    assert zone_name("<Null>") is None
    assert zone_name("") is None
    assert zone_name("   ") is None
    assert zone_name(None) is None


def test_a_plain_name_passes_through_with_its_spaces_collapsed() -> None:
    assert zone_name("CTR SANTANDER") == "CTR SANTANDER"
    assert zone_name("  CTR   SANTANDER\n") == "CTR SANTANDER"
    assert zone_name("LECO &amp; LEVX") == "LECO & LEVX"


@pytest.mark.parametrize(
    "hostile",
    [
        "A &lt;script&gt;alert(1)&lt;/script&gt; B",
        "A &amp;lt;b&amp;gt;B&amp;lt;/b&amp;gt;",
        "A < B",
        "A <b",
        "<<b>>A<</b>>",
        "A &#60;i&#62; B",
    ],
)
def test_entities_cannot_smuggle_a_bracket_back_in(hostile: str) -> None:
    """Decoding last would turn `&lt;` into a `<` after the tags were gone."""
    cleaned = zone_name(hostile)
    assert cleaned is not None
    assert "<" not in cleaned and ">" not in cleaned


@pytest.mark.parametrize("raw", [*NAMES, "CTR SANTANDER", "A &amp;lt;b&amp;gt; B", "", None])
def test_cleaning_is_idempotent(raw: str | None) -> None:
    """What lets it be applied wherever a name is READ, including to a name already
    clean: serving it twice changes nothing."""
    once = zone_name(raw)
    assert zone_name(once) == once


def test_the_suffix_does_not_trip_the_substring_matchers() -> None:
    """`location_areas._mentions` matches markers as SUBSTRINGS of the zone's words. The
    words this adds («datos», «no», «AIP», «fuente», «AESA») must not contain any of
    them, or every helipuerto would start to read as a CTR."""
    suffix = (zone_name(NAMES[0]) or "").split("·", 1)[1].lower()
    for marker in (*CTR_MARKERS, *AERODROME_MARKERS):
        assert marker not in suffix, marker


def test_a_stored_classification_is_cleaned_on_the_way_out() -> None:
    """`spots.classification` froze the dirty name AND the sentence built from it."""
    raw = NAMES[0]
    stored = {
        "zones": [{"name": raw, "identifier": " 90"}, {"name": "CTR SANTANDER"}],
        "reasons": [f"Zona UAS «{raw}» sobre el punto (ENAIRE)."],
        "complete": True,
    }
    shown = clean_stored_zone_names(stored)
    assert shown["zones"][0]["name"] == "Hospital General de La Palma · datos no AIP (fuente: AESA)"
    assert shown["zones"][1] == {"name": "CTR SANTANDER"}
    assert shown["reasons"] == [
        "Zona UAS «Hospital General de La Palma · datos no AIP (fuente: AESA)» sobre el punto (ENAIRE)."
    ]
    assert shown["complete"] is True  # the proof marks travel untouched
    assert "<" not in json.dumps(shown, ensure_ascii=False)
    # It does not mutate what it was given, and a clean one comes back as it came.
    assert stored["zones"][0]["name"] == raw
    assert clean_stored_zone_names(shown) is shown


def test_a_stored_null_name_falls_back_to_the_identifier_in_the_sentence() -> None:
    stored = {
        "zones": [{"name": "<Null>", "identifier": "CGLD003"}],
        "reasons": ["Zona UAS «<Null>» sobre el punto (ENAIRE)."],
    }
    shown = clean_stored_zone_names(stored)
    assert shown["zones"][0]["name"] is None
    assert shown["reasons"] == ["Zona UAS «CGLD003» sobre el punto (ENAIRE)."]


def test_a_stored_flight_context_is_cleaned_on_the_way_out() -> None:
    """`flight_context.payload` froze the zones' names (and the name of the zone that
    lowered the height limit) before they were cleaned; both readers clean on read."""
    from aerset_domain.flight_context import clean_stored_zone_names as clean_context

    raw = NAMES[0]
    sections = {
        "zones": {"available": True, "zones": [{"name": raw, "identifier": "90"}, {"name": None}]},
        "height": {"limit_zone": raw, "limit_basis": "ZONE"},
        "notam": {"available": True},
    }
    shown = clean_context(sections)
    assert shown["zones"]["zones"][0]["name"] == (
        "Hospital General de La Palma · datos no AIP (fuente: AESA)"
    )
    assert shown["zones"]["zones"][1] == {"name": None}
    assert shown["height"]["limit_zone"] == shown["zones"]["zones"][0]["name"]
    assert shown["notam"] is sections["notam"]
    assert sections["zones"]["zones"][0]["name"] == raw  # the argument is not mutated
    assert "<" not in json.dumps(shown, ensure_ascii=False)
    assert clean_context(shown) == shown  # idempotent


def test_the_suffix_does_not_trip_the_substring_markers_of_the_spot_verdict() -> None:
    """`spots.classify` matches `_RESTRICTED_MARKERS` as substrings of a label that carries
    the zone's NAME: the words the suffix adds must not contain any of them."""
    from aerset_domain.spots import _RESTRICTED_MARKERS

    suffix = (zone_name(NAMES[0]) or "").split("·", 1)[1].lower()
    for marker in _RESTRICTED_MARKERS:
        assert marker not in suffix, marker
