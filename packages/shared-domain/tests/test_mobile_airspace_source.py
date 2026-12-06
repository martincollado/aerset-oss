# SPDX-License-Identifier: AGPL-3.0-or-later
"""The phone's airspace source line is the API's, in Spanish, word for word.

`apps/mobile` prints the ENAIRE source line from its OWN catalogue
(`fly.airspaceSource`), because the API serves it in Spanish only and an English
screen printed it verbatim above the map. The Spanish entry must stay the API's
sentence, or the two surfaces say two different things about the same source;
this crosses them as text, since neither side can import the other.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GEO = ROOT / "apps/api/src/aerset_api/routes/geo.py"
ES = ROOT / "apps/mobile/src/i18n/es.ts"
EN = ROOT / "apps/mobile/src/i18n/en.ts"


def _api_sentence() -> str:
    match = re.search(r'^ENAIRE_ATTRIBUTION = "([^"]+)"', GEO.read_text(encoding="utf-8"), re.M)
    assert match, "ENAIRE_ATTRIBUTION moved: find it and update this guard"
    return match.group(1)


def _entry(path: Path, key: str) -> str:
    match = re.search(rf"^\s+{key}: '([^']+)',", path.read_text(encoding="utf-8"), re.M)
    assert match, f"{key} is missing from {path.name}"
    return match.group(1)


def test_the_spanish_line_is_the_apis():
    assert _entry(ES, "airspaceSource") == _api_sentence()


def test_the_english_line_is_english():
    line = _entry(EN, "airspaceSource")
    assert line != _api_sentence()
    assert "ENAIRE" in line
    assert not re.search(r"[áéíóúñ]|\bZonas\b|\bpalabra\b", line, re.I)


def test_the_aerodrome_type_is_named_in_both():
    assert _entry(ES, "zoneKindAerodrome") == "Aeródromo"
    assert _entry(EN, "zoneKindAerodrome") == "Aerodrome"
