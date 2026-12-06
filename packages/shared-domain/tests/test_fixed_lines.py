# SPDX-License-Identifier: AGPL-3.0-or-later
"""Our fixed lines: the catalogue, the real constants and the English, three in step.

Issue #521, the i18n audit of 2026-10-31. The provenance of a figure and the two fixed
sentences of the spot classifier are module constants that reach an English studio in
Spanish. `messages.FIXED_LINES` holds them in both languages by KEY and
`aerset_api/fixed_lines.py` swaps a whole string for its translation on the way out. This
file is what keeps the Spanish catalogue equal to what the producers REALLY emit.
"""

from __future__ import annotations

import re

import pytest

from aerset_api import building_tiles
from aerset_api.routes import flight_context, geo
from aerset_domain import (
    aerodrome_frequencies,
    buildings,
    geomagnetic,
    gnss,
    infrastructure,
    solar,
    spots,
    volmet,
)
from aerset_domain.forecast_models import MODELS
from aerset_domain.language import LOCALES
from aerset_domain.messages import FIXED_LINES, fixed_lines_for

#: key -> the constant a producer emits, imported and not transcribed.
PRODUCERS = {
    "provenance.miteco": geo.ATTRIBUTION,
    "provenance.forecast_open_meteo": MODELS["best_match"].attribution,
    "provenance.forecast_ecmwf_ifs": MODELS["ecmwf_ifs"].attribution,
    "provenance.forecast_ecmwf_aifs": MODELS["ecmwf_aifs025_single"].attribution,
    "provenance.weather_archive": flight_context.WEATHER_ARCHIVE_ATTRIBUTION,
    "provenance.terrain": geo.TERRAIN_ATTRIBUTION,
    "provenance.enaire": geo.ENAIRE_ATTRIBUTION,
    "provenance.enaire_infrastructure": infrastructure.ATTRIBUTION,
    "provenance.solar": solar.SOURCE,
    "provenance.gnss": gnss.SOURCE,
    "provenance.aerodromes": "Aeródromos: OurAirports · dominio público",
    "provenance.aerodromes_table": volmet.AERODROME_SOURCE,
    "provenance.aerodrome_frequencies": aerodrome_frequencies.ATTRIBUTION,
    "provenance.buildings_osm": building_tiles.ATTRIBUTION,
    "provenance.catastro": buildings.ATTRIBUTION,
    "provenance.kp": geomagnetic.ATTRIBUTION,
    "provenance.kp_archive": flight_context.KP_ARCHIVE_ATTRIBUTION,
    "spot_verdict.abroad": spots.REASON_OUT_OF_COVERAGE,
    "spot_verdict.airspace_unavailable": spots.REASON_AIRSPACE_UNAVAILABLE,
}

#: Publisher and dataset names: never translated (the owner's rule of 2026-10-31).
PUBLISHER_NAMES = (
    "Open-Meteo",
    "ECMWF",
    "ENAIRE",
    "OurAirports",
    "OpenStreetMap",
    "MITECO",
    "Ministerio para la Transición Ecológica y Reto Demográfico",
    "Dirección General del Catastro",
    "CelesTrak",
    "NOAA",
    "Copernicus",
    "GFZ",
)


def test_the_sweep_covers_every_line_of_the_catalogue() -> None:
    assert set(PRODUCERS) == set(FIXED_LINES["es"].lines) == set(FIXED_LINES["en"].lines)


@pytest.mark.parametrize("key", sorted(PRODUCERS))
def test_the_spanish_line_is_what_the_producer_emits(key: str) -> None:
    assert FIXED_LINES["es"].lines[key] == PRODUCERS[key]


@pytest.mark.parametrize("key", sorted(PRODUCERS))
def test_the_english_is_english_and_keeps_the_publishers_name(key: str) -> None:
    spanish, english = FIXED_LINES["es"].lines[key], FIXED_LINES["en"].lines[key]
    assert english != spanish
    for name in PUBLISHER_NAMES:
        assert (name in spanish) == (name in english), f"{key}: {name} must travel untouched"
    assert not re.search(r"\b(Previsión|Fuente|Aeródromos|Zonas|Cálculo|Elevación)\b", english)


def test_the_default_language_has_nothing_to_replace() -> None:
    assert fixed_lines_for("es") == {}
    assert len(fixed_lines_for("en")) == len(PRODUCERS)
    assert set(LOCALES) == set(FIXED_LINES), "a served language with no fixed lines"


def test_no_line_of_the_regulation_is_in_the_list() -> None:
    """A zone's own words, a rule's text and a citation are never in here: the frontier."""
    for lines in FIXED_LINES.values():
        for text in lines.lines.values():
            assert not re.search(r"Real Decreto|Reglamento|artículo|RD 517|2019/947", text)
