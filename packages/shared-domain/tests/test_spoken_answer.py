# SPDX-License-Identifier: AGPL-3.0-or-later
"""The answer of «Preguntar» as it is heard (#341): no Markdown, units in full, no verdict.

Three things are pinned here, all pure:

- `plain_text` takes the Markdown out of an answer and keeps every word — the owner's
  capture of 2026-10-01 is the first case, verbatim;
- `speakable` spells the units after a number for the voice, and only those;
- the SPOKEN shapes of `no_promises` (the stricter rule of the spoken surface, on top of
  the #223 catalogue) bite on the owner's capture and let the owner's own destination
  form through.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from aerset_domain.no_promises import (
    CONSTRUCTIONS,
    FORBIDDEN_BY_LOCALE,
    SPOKEN,
    SPOKEN_CONSTRUCTIONS,
    SPOKEN_EN,
)
from aerset_domain.spoken_answer import plain_text, speakable

#: The owner's capture, word for word.
OWNER_CAPTURE = (
    "No, no hay viento fuerte hoy. El viento máximo previsto para todo el día es de "
    "**1,97 m/s** con rachas máximas de **3,8 m/s**, muy por debajo del límite de tu "
    "aeronave (**10,7 m/s**)."
)

#: The owner's destination form for the same question.
OWNER_FORM = (
    "La previsión de Open-Meteo para hoy da unos 2 metros por segundo, con rachas de "
    "casi 4; tu aeronave admite hasta 10,7."
)


# --- plain_text -----------------------------------------------------------------------


def test_the_owners_capture_loses_its_asterisks_and_keeps_its_words() -> None:
    assert plain_text(OWNER_CAPTURE) == (
        "No, no hay viento fuerte hoy. El viento máximo previsto para todo el día es de "
        "1,97 m/s con rachas máximas de 3,8 m/s, muy por debajo del límite de tu "
        "aeronave (10,7 m/s)."
    )


@pytest.mark.parametrize(
    ("markdown", "plain"),
    [
        ("**negrita** y __otra__", "negrita y otra"),
        ("*énfasis* y _otro_", "énfasis y otro"),
        ("***las dos***", "las dos"),
        ("~~tachado~~ queda", "tachado queda"),
        ("### Viento\nUnos 2 metros por segundo.", "Viento. Unos 2 metros por segundo."),
        (
            "Mira [el visor de ENAIRE](https://drones.enaire.es) antes.",
            "Mira el visor de ENAIRE antes.",
        ),
        ("Según el RD 517/2024 [2], hace falta.", "Según el RD 517/2024, hace falta."),
        ("El NOTAM `E1111/26` sigue activo.", "El NOTAM E1111/26 sigue activo."),
        ("- Viento: unos 2\n- Rachas: casi 4", "Viento: unos 2. Rachas: casi 4"),
        ("1. Primero esto\n2. Después aquello.", "Primero esto. Después aquello."),
        ("```\nE1111/26 ACTIVO\n```", "E1111/26 ACTIVO"),
        ("> Previsión de Open-Meteo", "Previsión de Open-Meteo"),
        ("| Hora | Viento |\n|---|---|\n| 17:00 | 5 m/s |", "Hora, Viento. 17:00, 5 m/s"),
        ("Arriba\n\n---\n\nAbajo", "Arriba. Abajo"),
        ("Un ** suelto y un * perdido", "Un suelto y un perdido"),
        ("La herramienta flight_requirements dice", "La herramienta flight requirements dice"),
    ],
)
def test_every_markdown_construction_comes_out_as_its_words(markdown: str, plain: str) -> None:
    assert plain_text(markdown) == plain


def test_plain_text_is_left_exactly_as_it_was() -> None:
    assert plain_text(OWNER_FORM) == OWNER_FORM
    assert plain_text("Rachas de 7,5 a las 17:00 (límite 10,7).") == (
        "Rachas de 7,5 a las 17:00 (límite 10,7)."
    )


def test_it_is_idempotent_and_never_drops_a_figure() -> None:
    once = plain_text(OWNER_CAPTURE)
    assert plain_text(once) == once
    for figure in ("1,97", "3,8", "10,7"):
        assert figure in once


def test_empty_in_empty_out() -> None:
    assert plain_text("") == ""
    assert plain_text("   \n  ") == ""


# --- speakable ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        (
            "unos 2 m/s, rachas de 3,8 m/s",
            "unos 2 metros por segundo, rachas de 3,8 metros por segundo",
        ),
        ("1 m/s", "1 metro por segundo"),
        ("a 120 m de altura", "a 120 metros de altura"),
        ("a 6 km del punto", "a 6 kilómetros del punto"),
        ("20 km/h", "20 kilómetros por hora"),
        ("ocaso en 2 h 01 min", "ocaso en 2 horas 01 minutos"),
        ("batería al 30 %", "batería al 30 por ciento"),
        ("118.705 MHz", "118.705 megahercios"),
        # Never a unit without a number in front of it.
        ("el límite en m/s", "el límite en m/s"),
        ("km y m sueltos", "km y m sueltos"),
        ("E1111/26", "E1111/26"),
    ],
)
def test_the_units_after_a_number_are_said_in_full(text: str, spoken: str) -> None:
    assert speakable(text, "es") == spoken


def test_the_english_units() -> None:
    assert speakable("about 2 m/s, limit 10.7 m/s", "en") == (
        "about 2 metres per second, limit 10.7 metres per second"
    )
    assert speakable("at 400 ft", "en") == "at 400 feet"


def test_an_unknown_locale_is_read_in_spanish() -> None:
    assert speakable("2 m/s", "fr") == "2 metros por segundo"


# --- what a SPOKEN answer may never say ---------------------------------------------


def _spoken_offences(text: str) -> list[str]:
    return [
        name
        for name, (shape, _form) in SPOKEN_CONSTRUCTIONS.items()
        if re.search(shape, text, re.IGNORECASE)
    ]


def test_the_owners_capture_is_refused_for_the_verdict_and_the_absence() -> None:
    found = _spoken_offences(OWNER_CAPTURE)
    assert "sí/no de entrada" in found
    assert "no hay" in found


def test_the_owners_destination_form_survives_every_spoken_shape() -> None:
    assert _spoken_offences(OWNER_FORM) == []


@pytest.mark.parametrize(
    "phrase",
    [
        "Sí, puedes volar tranquilo.",
        "No hay NOTAM activos sobre el punto.",
        "Ahora mismo es seguro despegar.",
        "Puedes salir sin ningún riesgo.",
        "Hoy es un buen día para volar.",
        "Las condiciones son buenas.",
        "Hay unas condiciones ideales.",
        "Yes, you can fly.",
        "There is no wind to worry about.",
        "It's safe right now.",
        "No risk with this forecast.",
        "Conditions are good.",
    ],
)
def test_the_probe_bites_on_every_spoken_shape(phrase: str) -> None:
    assert _spoken_offences(phrase), f"nothing caught «{phrase}»"


def test_every_spoken_shape_has_a_probe_and_a_surviving_destination_form() -> None:
    """Each shape bites on something and lets its own destination form through."""
    for name, (shape, form) in {**SPOKEN, **SPOKEN_EN}.items():
        assert not _spoken_offences(form), f"the destination form of {name!r} is itself refused"
        assert re.compile(shape, re.IGNORECASE), name


def test_the_spoken_rule_adds_to_the_catalogue_and_never_replaces_it() -> None:
    assert set(CONSTRUCTIONS) <= set(SPOKEN_CONSTRUCTIONS)
    assert len(SPOKEN_CONSTRUCTIONS) == len(CONSTRUCTIONS) + len(SPOKEN) + len(SPOKEN_EN)


def test_the_spoken_shapes_are_not_swept_over_the_served_copy() -> None:
    """«no hay» is honest on a page that says what it read; only a VOICE may not say it."""
    swept = {name for catalogue in FORBIDDEN_BY_LOCALE.values() for name in catalogue}
    assert not swept & (set(SPOKEN) | set(SPOKEN_EN))


# --- the twins: the browser's copy must say the same thing -------------------------------

GOLDEN = Path(__file__).parent / "fixtures" / "spoken_answer_golden.json"


def test_the_golden_cases_are_what_this_module_says() -> None:
    """`apps/web/src/lib/spoken-text.ts` reads the same file in `spoken-text.test.ts`,
    so the Python and the TypeScript halves cannot drift without one going red."""
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert golden["plain"] and golden["speakable"]
    for case in golden["plain"]:
        assert plain_text(case["in"]) == case["out"], case["in"]
    for case in golden["speakable"]:
        assert speakable(case["in"], case["locale"]) == case["out"], case["in"]
