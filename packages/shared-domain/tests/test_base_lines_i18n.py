# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ten default lines of every shoot's ENGINE checklist speak the account's language (#521).

They are house prose (the audit's recommendation O4), stored as `origin = ENGINE` with no
key. The Spanish text is what is STORED and what carries a tick from one evaluation to the
next, so it must not move; the English is resolved at read time by the exact stored text.
The line a permit rule produces next to them is the catalogue's and is never translated.
"""

from __future__ import annotations

import re

from aerset_api.services import BASE_CHECKLIST
from aerset_domain.checklists import BASE_LINES, HOUSE_LABELS, base_line_label

#: Transcribed from `services.py` as it stood on `bb3f5441`, BEFORE it was derived.
SPANISH_BEFORE = [
    ("GEAR", "Baterías cargadas (dron + mandos + gafas)"),
    ("GEAR", "Tarjetas SD formateadas y con espacio"),
    ("GEAR", "Filtros ND según previsión de luz"),
    ("GEAR", "Hélices de repuesto"),
    ("GEAR", "Firmware del dron actualizado"),
    ("PREFLIGHT", "Mapa ENAIRE Drones revisado el día del vuelo"),
    ("PREFLIGHT", "Meteo verificada (viento, Kp, lluvia)"),
    ("PREFLIGHT", "NOTAMs de la zona revisados"),
    ("PREFLIGHT", "Plan de vuelo y zona de despegue definidos"),
    ("PREFLIGHT", "Documentación a mano: registro operador, seguro, permisos"),
]


def test_the_stored_spanish_did_not_move() -> None:
    assert [(s.value, label) for s, label in BASE_CHECKLIST] == SPANISH_BEFORE


def test_each_line_has_its_english_and_a_unique_key() -> None:
    keys = [k for k, *_ in BASE_LINES]
    assert len(keys) == len(set(keys)) == 10
    assert all(re.fullmatch(r"base\.(gear|preflight)\.[a-z_]+", k) for k in keys)
    for _, section, spanish, english in BASE_LINES:
        assert base_line_label(section, spanish, "en") == english != spanish
        assert base_line_label(section, spanish, "es") == spanish


def test_what_is_not_ours_comes_back_untouched() -> None:
    permit_line = "Comunicación de vuelo urbano enviada a Interior — antes del 2026-12-15"
    assert base_line_label("PERMITS", permit_line, "en") == permit_line
    # Same text in a section that is not the line's own: not ours.
    assert base_line_label("PERMITS", "Hélices de repuesto", "en") == "Hélices de repuesto"
    # A line a later release re-worded, or one typed by hand.
    assert base_line_label("GEAR", "Mis hélices", "en") == "Mis hélices"


def test_they_are_not_house_template_keys() -> None:
    """The operational checklists resolve by KEY against `HOUSE_LABELS`; these rows have
    none and must not be mistaken for those."""
    assert not set(k for k, *_ in BASE_LINES) & set(HOUSE_LABELS)
