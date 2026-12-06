# SPDX-License-Identifier: AGPL-3.0-or-later
"""Community flight spots: the controlled vocabularies and the difficulty verdict.

## What this module decides, and what it must never claim

It turns three GIS lookups — published UAS zones, protected areas, nearby
aerodromes — into ONE word a map pin can be coloured with. That word is a
**navigational hint about paperwork**, not a legal finding:

    libre         nothing published over the point, outside built-up areas
    sencillo      something applies, and it is the ordinary kind (protected
                  area notice, generic UAS zone with conditions)
    restringido   an aerodrome environment or a zone that needs a specific
                  authorisation
    urbano        a built-up area: open-category flight there is A1 territory
                  with its own prior-communication duties
    desconocido   the lookups could not be completed
    sin_cobertura the point is outside the area our sources describe at all

`desconocido` and `sin_cobertura` are the important ones, and they are NOT the
same thing: the first means we asked and could not get an answer, the second
that there was never anybody to ask. Spots exist worldwide — the community puts
them wherever it flies — while ENAIRE and MITECO publish Spain. Treating a
foreign point's empty answer as "nothing published" would paint a French CTR
green, so coverage is checked first and the verdict says whose word it is.

Inside coverage the same caution applies to failure: a broken query, a timeout
or a partial answer lands on `desconocido` and never on `libre` — reporting a
clear sky because a service was down is the one answer this product must not
give. Same fail-closed rule as `ProtectedAreaLookup.
available` and the NOTAM verdicts.

The verdict is computed once, stored on the row with its timestamp, and shown
WITH that timestamp. Airspace changes; a nine-month-old "libre" that presents
itself as current would be a lie with our logo on it.

## And a STORED verdict has to prove itself before it is shown (issue #221)

`classify()` fails closed, and that was never in doubt. What was missing is the
other end: a row can carry `libre` without ever having been through `classify()`
at all — seeded, imported, or written by an older version of this code — and
every screen painted it green. Measured in local: «Faro del Caballo», stored
`{"reasons": [], "complete": true}`, sitting inside FIVE overlapping protected
areas.

So a permissive verdict is only displayable while its stored detail carries the
positive statements the real classifier always leaves. One function,
`displayable_verdict`, is what every reader calls; `check_storable` is what every
writer calls; migration 0086 fixes the rows written before either existed, and
its `CHECK` is what makes the write refusal a property of the database rather
than a habit of the routes.

## Why the vocabularies live here

The web renders them, the API validates against them and the worker reads them.
One list, imported by all three, is the only way those three stay in agreement —
the same reason `entitlements.py` exists.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, NamedTuple

from aerset_domain.errors import Coded
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import refusal
from aerset_domain.scene3d import zone_name

# ─────────────────────────────────────────────────────────── vocabularies ──
# Stored values are stable slugs; the label is what a person reads. Renaming a
# label is a copy change, renaming a slug is a migration — keep them apart.

ENVIRONMENT: dict[str, str] = {
    # Outside a built-up area
    "costa": "Costa / Mar",
    "acantilado": "Acantilado",
    "playa": "Playa",
    "lago": "Lago / embalse / pantano",
    "rio": "Río",
    "montana": "Montaña",
    "bosque": "Bosque",
    "canon": "Cañón / desfiladero",
    "penas": "Peñas / formaciones geológicas",
    "volcan": "Volcán",
    "mirador": "Mirador",
    "edificio_singular": "Edificio singular",
    "castillo": "Castillo",
    "iglesia": "Iglesia / ermita",
    "ruinas_arqueologicas": "Ruinas arqueológicas",
    "edificio_ruinas": "Edificio en ruinas",
    "campo_eolico": "Campo eólico",
    "puente": "Puente",
    "circuito_bicis": "Circuito de bicis",
    "circuito_motocross": "Circuito de motocross",
    "circuito_asfalto": "Circuito asfaltado",
    "paisaje": "Paisaje singular y campos",
    "deportes_accion": "Deportes de acción",
    # Built-up area
    "ciudad": "Ciudad",
    "poblacion_rural": "Población rural",
    "poligono_industrial": "Polígono industrial",
    "parque": "Parque",
    "monumento": "Monumento",
    "mirador_urbano": "Mirador urbano",
    "edificio_religioso": "Edificio religioso",
    "edificio_historico": "Edificio histórico",
}

#: Which environments describe a built-up area. Used as a CORROBORATION of the
#: GIS verdict, never as a substitute: someone tagging "playa" does not make a
#: CTR disappear, but someone tagging "ciudad" over a point the zones say
#: nothing about is telling us something the zones do not publish.
ENVIRONMENT_URBAN = frozenset(
    {
        "ciudad",
        "poblacion_rural",
        "poligono_industrial",
        "parque",
        "monumento",
        "mirador_urbano",
        "edificio_religioso",
        "edificio_historico",
    }
)

DRONE_TYPES: dict[str, str] = {
    "estabilizado": "Dron estabilizado",
    "micro_fpv": "Micro FPV",
    "long_range": "Long range",
    "freestyle": "Freestyle",
    "ala_fija": "Ala fija",
}

OBSTACLES: dict[str, str] = {
    "ninguno": "No hay grandes obstáculos",
    "tendidos_electricos": "Tendidos eléctricos",
    "cableado": "Cableado",
    "antenas": "Antenas",
    "aerogeneradores": "Aerogeneradores",
    "arboles": "Árboles altos y ramas",
    "arbustos_despegue": "Arbustos en zona de despegue",
    "edificios": "Edificios",
    "otros": "Otros",
}

CAUTIONS: dict[str, str] = {
    "ninguna": "No hay precauciones reseñables",
    "restricciones_cerca": "Zona con restricciones de vuelo cerca",
    "sin_satelites": "Sin señal de satélites (modo Attitude)",
    "satelites_limitados": "Satélites limitados",
    "aves": "Posibles aves",
    "interferencias_magneticas": "Posibles interferencias magnéticas (brújula, IMU)",
    "interferencias_senal": "Posibles interferencias en la señal",
    "entrada_personas": "Posible entrada de personas (parques, playas)",
    "geologia_senal": "Geología o elementos que limitan la señal",
    "recinto_privado": "Recinto privado",
    "casas_cercanas": "Casas o propiedades cercanas",
    "sobre_agua": "Vuelo sobre zonas de agua",
    "muy_ventosa": "Zona habitualmente muy ventosa",
}

BEST_TIME: dict[str, str] = {
    "cualquiera": "Cualquier época",
    "puesta_sol": "Ideal para puesta de sol",
    "amanecer": "Ideal para amanecer",
    "noche": "Ideal de noche",
    "otono": "Ideal en otoño",
    "verano": "Ideal en verano",
    "primavera": "Ideal en primavera",
    "invierno": "Ideal en invierno",
}

TAKEOFF_FLAGS: dict[str, str] = {
    "landing_pad": "Recomendado landing pad",
    "terreno_inclinado": "Terreno inclinado",
    "desde_la_mano": "Despegue desde la mano (arbustos, arena, nieve)",
}

ACCESS_MODES: dict[str, str] = {
    "coche_hasta_el_punto": "Se llega en coche hasta el punto",
    "coche_y_caminata": "Coche y luego caminata",
    "pista_4x4": "Pista que pide 4x4 o altura libre",
    "caminata": "Solo a pie",
    "bici": "Se puede llegar en bici",
    "transporte_publico": "Llega el transporte público",
}

#: The difficulty of GETTING THERE, from 1 to 5, and always with its sentence
#: beside it.
#:
#: A number on its own compares nothing: the «3» of somebody who climbs mountains
#: is not the «3» of somebody carrying a tripod and a backpack. The scale is
#: calibrated for what is done here —carrying gear to a take-off point— and the
#: web has to SHOW the description next to the number, in the form and on the
#: page. A 1-to-5 selector with no explanation is a field everybody fills in with
#: their own criterion.
ACCESS_DIFFICULTY: dict[int, tuple[str, str]] = {
    1: ("Sin esfuerzo", "Se aparca al lado y el terreno es llano. Con cualquier equipo."),
    2: ("Fácil", "Menos de 15 minutos por camino claro y sin desnivel apreciable."),
    3: (
        "Moderado",
        "Hasta 45 minutos, con desnivel o terreno irregular. Con la mochila cargada se nota.",
    ),
    4: (
        "Exigente",
        "Más de 45 minutos o desnivel fuerte. Hay que ir con calzado y agua, y calcular la vuelta.",
    ),
    5: (
        "Difícil",
        "Terreno técnico, trepada o hay que orientarse. Ni con prisa ni en solitario.",
    ),
}


def difficulty_label(level: int | None) -> str:
    """`3 · Moderado`, or a dash when none was declared."""
    if level is None or level not in ACCESS_DIFFICULTY:
        return "—"
    return f"{level} · {ACCESS_DIFFICULTY[level][0]}"


VOCABULARIES: dict[str, dict[str, str]] = {
    "environment": ENVIRONMENT,
    "drone_types": DRONE_TYPES,
    "obstacles": OBSTACLES,
    "cautions": CAUTIONS,
    "best_time": BEST_TIME,
    "takeoff_flags": TAKEOFF_FLAGS,
    "access_modes": ACCESS_MODES,
}


def unknown_terms(field_name: str, values: list[str]) -> list[str]:
    """Values not in the vocabulary. Callers reject rather than store them: a
    typo'd slug is invisible in every filter and silently drops the spot out of
    searches that should have found it."""
    vocabulary = VOCABULARIES.get(field_name, {})
    return [v for v in values if v not in vocabulary]


# ─────────────────────────────────────────── the same vocabulary, in English ──
#
# Issue **#226**, 2026-08-24. The two spot forms and the card were the last
# screens of the studio whose remaining Spanish was not ours to move: the labels
# are SERVED, out of the tables above, so `/en` could paint an English form full
# of Spanish checkboxes and nothing anywhere would say so.
#
# ## Why the translation sits BESIDE the source table and not inside it
#
# This is the shape `apps/web/src/lib/forms.ts` already uses for the eleven
# vocabularies that mirror `enums.py`, and it was taken for the same measured
# reason: things READ these tables with their shape hard-coded.
# `scripts/gen_docs_spots.py` renders `VOCABULARIES` and `AWARDS` into the
# panel's documentation and `test_docs_spots_generated.py` fails if the render
# moves a character; `routes/spots.py` splats `**VOCABULARIES` into a response
# model. Nesting them per locale would make every one of those read `en` as if
# it were a field name — a guard that stops seeing, which is the failure this
# whole wave exists to remove.
#
# So `VOCABULARIES` does not move a byte, the Spanish stays the source, and the
# other languages hang off it by KEY. `test_spot_vocabulary.py` crosses the two
# in both directions.
#
# ## What is NOT translated here, and each absence is a decision
#
#   - **The slugs.** They are stored values: renaming one is a migration and
#     translating one would be a migration nobody wrote.
#   - **`ENVIRONMENT_URBAN`.** It is a set of slugs used as CORROBORATION of the
#     GIS verdict; it holds no words.
#   - **The difficulty VERDICT** (`Difficulty`, `_SEVERITY`, the reasons the
#     classifier writes). That is what the product affirms about the airspace and
#     it is the frontier of `test_i18n_frontier.py`, not a vocabulary.
#   - **`ACCESS_DIFFICULTY`.** Its five rungs and their calibrating sentences are
#     not served by the API at all: the form paints them from the web catalogue
#     (`StudioSpotFormMessages.scale`), because the stored value is the NUMBER
#     and the words around it are the screen's.

#: The vocabularies in every language that is not the source one.
#:
#: Keyed by locale first and then by field, so adding a language is one block;
#: `test_spot_vocabulary.py` requires every field and every term of the Spanish
#: source to be present in each, because a half-filled table is a form with two
#: languages in one column.
VOCABULARY_BY_LOCALE: dict[Locale, dict[str, dict[str, str]]] = {
    "en": {
        "environment": {
            "costa": "Coast / sea",
            "acantilado": "Cliff",
            "playa": "Beach",
            "lago": "Lake / reservoir",
            "rio": "River",
            "montana": "Mountain",
            "bosque": "Forest",
            "canon": "Canyon / gorge",
            "penas": "Crags / rock formations",
            "volcan": "Volcano",
            "mirador": "Viewpoint",
            "edificio_singular": "Landmark building",
            "castillo": "Castle",
            "iglesia": "Church / chapel",
            "ruinas_arqueologicas": "Archaeological ruins",
            "edificio_ruinas": "Derelict building",
            "campo_eolico": "Wind farm",
            "puente": "Bridge",
            "circuito_bicis": "Bike track",
            "circuito_motocross": "Motocross track",
            "circuito_asfalto": "Tarmac circuit",
            "paisaje": "Striking landscape and open country",
            "deportes_accion": "Action sports",
            "ciudad": "City",
            "poblacion_rural": "Village",
            "poligono_industrial": "Industrial estate",
            "parque": "Park",
            "monumento": "Monument",
            "mirador_urbano": "City viewpoint",
            "edificio_religioso": "Religious building",
            "edificio_historico": "Historic building",
        },
        "drone_types": {
            # Three of these five are the same word in both languages, and they
            # stay that way: they are what the hobby calls them everywhere,
            # including in Spanish. `test_spot_vocabulary.py` carries them in
            # `IDENTICAL_ON_PURPOSE`, the list that may only shrink.
            "estabilizado": "Stabilised drone",
            "micro_fpv": "Micro FPV",
            "long_range": "Long range",
            "freestyle": "Freestyle",
            "ala_fija": "Fixed wing",
        },
        "obstacles": {
            "ninguno": "No major obstacles",
            "tendidos_electricos": "Power lines",
            "cableado": "Cabling",
            "antenas": "Masts and antennas",
            "aerogeneradores": "Wind turbines",
            "arboles": "Tall trees and branches",
            "arbustos_despegue": "Bushes on the take-off spot",
            "edificios": "Buildings",
            "otros": "Other",
        },
        "cautions": {
            "ninguna": "Nothing worth flagging",
            "restricciones_cerca": "Flight restrictions nearby",
            "sin_satelites": "No satellite signal (Attitude mode)",
            "satelites_limitados": "Few satellites",
            "aves": "Birds about",
            "interferencias_magneticas": "Possible magnetic interference (compass, IMU)",
            "interferencias_senal": "Possible signal interference",
            "entrada_personas": "People may wander in (parks, beaches)",
            "geologia_senal": "Terrain or features that limit the signal",
            "recinto_privado": "Private grounds",
            "casas_cercanas": "Houses or property nearby",
            "sobre_agua": "Flying over water",
            "muy_ventosa": "Usually very windy",
        },
        "best_time": {
            "cualquiera": "Any time of year",
            "puesta_sol": "Best at sunset",
            "amanecer": "Best at sunrise",
            "noche": "Best at night",
            "otono": "Best in autumn",
            "verano": "Best in summer",
            "primavera": "Best in spring",
            "invierno": "Best in winter",
        },
        "takeoff_flags": {
            "landing_pad": "Landing pad recommended",
            "terreno_inclinado": "Sloping ground",
            "desde_la_mano": "Hand launch (bushes, sand, snow)",
        },
        "access_modes": {
            "coche_hasta_el_punto": "You can drive right up to it",
            "coche_y_caminata": "Drive, then walk",
            "pista_4x4": "Track that needs a 4x4 or ground clearance",
            "caminata": "On foot only",
            "bici": "You can get there by bike",
            "transporte_publico": "Public transport reaches it",
        },
    },
}


def vocabularies_in(locale: Locale) -> dict[str, dict[str, str]]:
    """The seven vocabularies in one language, the source language's as the floor.

    A language with no table answers the Spanish one rather than nothing, which
    is the direction the whole product falls: a label in the wrong language is
    recoverable — the slug underneath it is the same — and half a form in each
    language is not. It cannot happen for a locale the product serves;
    `test_spot_vocabulary.py` is what keeps that true.

    A term missing from a translated table falls back **per term**, so the gap is
    one checkbox and never a whole group.
    """
    if locale == DEFAULT_LOCALE:
        return VOCABULARIES
    table = VOCABULARY_BY_LOCALE.get(locale)
    if table is None:
        return VOCABULARIES
    return {
        field: {value: table.get(field, {}).get(value, label) for value, label in terms.items()}
        for field, terms in VOCABULARIES.items()
    }


def label_in(field_name: str, value: str, locale: Locale) -> str:
    """One stored slug turned into what a person reads, in one language.

    The last resort is the slug with its underscores opened out, which is what
    `spot_panel` already did: a value stored by an older version of this code
    still has to paint as something, and `puesta sol` is louder than a blank.
    """
    return vocabularies_in(locale).get(field_name, {}).get(value, value.replace("_", " "))


# ───────────────────────────────────────────────────────────── difficulty ──


class Difficulty(StrEnum):
    LIBRE = "libre"
    SENCILLO = "sencillo"
    RESTRINGIDO = "restringido"
    URBANO = "urbano"
    DESCONOCIDO = "desconocido"
    #: Outside the area our sources cover. NOT a synonym for `libre`, and the
    #: distinction is the whole reason this value exists — see `COVERED_COUNTRY`.
    SIN_COBERTURA = "sin_cobertura"


#: Severity order, worst first. Used to pick the governing verdict when several
#: signals apply — a point can be both urban and inside a CTR, and the pin has
#: to show the one that costs the most paperwork.
_SEVERITY: tuple[Difficulty, ...] = (
    Difficulty.DESCONOCIDO,
    Difficulty.SIN_COBERTURA,
    Difficulty.RESTRINGIDO,
    Difficulty.URBANO,
    Difficulty.SENCILLO,
    Difficulty.LIBRE,
)

#: A cheap pre-filter, and NOT the coverage decision itself.
#:
#: ENAIRE publishes SPANISH airspace and MITECO SPANISH protected areas. Ask
#: either about a point in Portugal and both answer politely with nothing — and
#: "nothing" from a source that was never going to know is not the same fact as
#: "nothing" from one that does. Without that distinction a spot under a French
#: CTR came back `libre`, which is the single most dangerous thing this product
#: could say.
#:
#: A rectangle cannot express "Spain": the Iberian box contains Portugal, and
#: the first version of this failed exactly there — Lisboa tested as covered.
#: So the box only answers "is this even worth asking", and the country itself
#: is resolved by reverse geocoding in `community.classification`. Everything
#: this rejects is unambiguously far from Spain, so it cannot reject a point our
#: sources would have known about.
IBERIA_AND_ISLANDS: tuple[tuple[float, float, float, float], ...] = (
    # (south, north, west, east) — peninsula and Baleares
    (35.0, 44.5, -9.8, 4.6),
    # Canarias
    (27.4, 29.6, -18.4, -13.2),
)

#: The only country our sources describe.
COVERED_COUNTRY = "ES"


def maybe_in_coverage(lat: float, lon: float) -> bool:
    """Whether the point is close enough to Spain to be worth a country lookup.

    `False` is decisive — nowhere near. `True` means "ask", and must never be
    read as coverage on its own: see `COVERED_COUNTRY`.
    """
    return any(
        south <= lat <= north and west <= lon <= east
        for south, north, west, east in IBERIA_AND_ISLANDS
    )


#: Distance under which an aerodrome makes the spot `restringido` on its own.
#: 8 km is the ATZ/CTR ballpark most Spanish aerodromes publish; the zone
#: geometry is authoritative when ENAIRE returns it, and this only catches the
#: aerodromes whose zone is not published as a polygon.
AERODROME_RESTRICTED_KM = 8.0

#: ENAIRE zone `kind`/`reasons` fragments that mean "specific authorisation",
#: matched case-insensitively against the zone's own words. Deliberately narrow:
#: anything unrecognised falls through to `sencillo`, never to `libre`.
_RESTRICTED_MARKERS = (
    "prohib",
    "restring",
    "ctr",
    "atz",
    "rmz",
    "tma",
    "military",
    "militar",
    "aerodrom",
    "aeropuert",
    "helipuerto",
    "reserva",
    "peligro",
)


@dataclass(frozen=True)
class Verdict:
    """The stored classification. `reasons` is what the UI shows under the pin —
    every one of them names the source that produced it."""

    difficulty: Difficulty
    reasons: list[str] = field(default_factory=list)
    #: False when any lookup failed. The row keeps it so the UI can say "no
    #: pudimos comprobarlo" — and **that is all it does today**. This line used to
    #: claim on top of that that the worker treated such a verdict as owed a
    #: second attempt, and there is no worker job that reads it: issue #195, see
    #: the header of `apps/api/.../community/classification.py`, where what has to
    #: be decided before building the refresh is written down.
    complete: bool = True


#: The two FIXED sentences of the classifier — the rest of a verdict's reasons quote the
#: zones' own words and are never ours to translate. They are FROZEN into
#: `spots.classification` in this text, so the Spanish stays the identifier, exactly as
#: every Spanish consumer prints it; the English reader gets them from the catalogue by
#: `aerset_api/fixed_lines.py`, and `test_fixed_lines.py` crosses these two constants with
#: `messages.FIXED_LINES`. Constants here and not catalogue lookups because the verdict is
#: built — and frozen — where no language is known.
REASON_OUT_OF_COVERAGE = (
    "Fuera de España: no comprobamos el espacio aéreo de este punto. "
    "Lo que se muestra lo aporta quien subió el spot — verifica siempre "
    "con la autoridad aeronáutica del país antes de volar."
)
REASON_AIRSPACE_UNAVAILABLE = (
    "No se pudo consultar el espacio aéreo de ENAIRE al clasificar este punto."
)


def classify(
    *,
    airspace_available: bool,
    zones: list[dict],
    protected_available: bool,
    protected_areas: list[dict],
    nearest_aerodrome_km: float | None,
    aerodromes_available: bool,
    environment: list[str] | None = None,
    covered: bool = True,
) -> Verdict:
    """Turn the three lookups into one verdict.

    Every argument mirrors what `routes/geo.py` already returns, so the caller
    passes lookups through rather than reshaping them.

    The order of the checks IS the policy: out of coverage first, then
    unavailable, then restricted, then urban, then simple. A spot is only
    `libre` when it is inside coverage, all three lookups completed, and none of
    them had anything to say.

    **`aerodromes_available` is the third lookup's own availability flag, and it
    exists because `nearest_aerodrome_km=None` was answering two questions at
    once** (wave 84, lane a): "the query ran and there is nothing within 40 km"
    and "the query never ran". Both skipped step 3, so a broken aerodromes lookup
    produced a `libre` with `complete=True` — the one shape this module's header
    says it must never produce. The caller now states availability separately,
    the same way it already does for the zones and the protected areas.

    **It is mandatory and has no default**, exactly like its two
    siblings and for the reason `_terrain_elevation` gives for its own two: a
    default of `True` would be a fail-OPEN hiding in a signature, and the next
    caller of this function would inherit the very bug this argument closes.
    """
    reasons: list[str] = []

    # 0. Outside the map our sources draw, silence means nothing.
    #
    # This runs BEFORE the availability check on purpose: abroad, ENAIRE answers
    # perfectly well — with an empty feature list, because it publishes Spanish
    # airspace. `airspace_available` would be True and the point would sail
    # through to `libre`. The community's own description is all there is here,
    # and the verdict says exactly that instead of inventing authority.
    if not covered:
        return Verdict(
            Difficulty.SIN_COBERTURA,
            [REASON_OUT_OF_COVERAGE],
            complete=True,
        )

    # 1. Fail closed. An unreachable service is not a clear sky.
    if not airspace_available:
        return Verdict(
            Difficulty.DESCONOCIDO,
            [REASON_AIRSPACE_UNAVAILABLE],
            complete=False,
        )

    candidates: list[Difficulty] = []

    # 2. Published UAS zones over the point, in the zone's own words.
    for zone in zones:
        # `applies_at_height is False` means the zone was checked and ruled out
        # for this flight. `None` means undecidable — an AMSL floor with no
        # terrain figure — and undecidable counts, it does not get dismissed.
        if zone.get("applies_at_height") is False:
            continue
        label = " ".join(
            str(zone.get(key) or "") for key in ("kind", "reasons", "name", "identifier")
        ).lower()
        name = zone.get("name") or zone.get("identifier") or "zona sin nombre"
        if any(marker in label for marker in _RESTRICTED_MARKERS):
            candidates.append(Difficulty.RESTRINGIDO)
            reasons.append(f"Zona UAS «{name}» sobre el punto (ENAIRE).")
        else:
            candidates.append(Difficulty.SENCILLO)
            reasons.append(f"Zona UAS «{name}» con condiciones publicadas (ENAIRE).")

    # 3. Aerodrome proximity, for the ones whose zone is not published as a polygon.
    #
    #    It fails closed like the other two, and until wave 84 it did not: a
    #    lookup that never ran arrived here as `nearest_aerodrome_km=None`,
    #    indistinguishable from "nothing within 40 km", and the `if` below simply
    #    did not fire. Measured on the local stack: a point 3,1 km from LEXJ came
    #    out `libre` with `complete=True`, which is a proven verdict under
    #    migration 0086 and therefore shown verbatim, for ever (#195: nothing
    #    re-checks it). The aerodromes table is OURS, so this can only fail on a
    #    query fault — and that is precisely the failure nobody is watching.
    complete = True
    if not aerodromes_available:
        complete = False
        reasons.append("No se pudo comprobar si hay un aeródromo cerca del punto.")
        candidates.append(Difficulty.DESCONOCIDO)
    elif nearest_aerodrome_km is not None and nearest_aerodrome_km <= AERODROME_RESTRICTED_KM:
        candidates.append(Difficulty.RESTRINGIDO)
        reasons.append(
            f"Aeródromo a {nearest_aerodrome_km:.1f} km: entorno que exige coordinación."
        )

    # 4. Protected areas. RD 1180/2018 art. 19.2 does not ban overflight, it
    #    requires asking the managing authority — which is paperwork, not a
    #    closed door, hence `sencillo`.
    if not protected_available:
        complete = False
        reasons.append("No se pudo comprobar si el punto cae en un espacio protegido.")
        candidates.append(Difficulty.DESCONOCIDO)
    else:
        for area in protected_areas:
            name = area.get("name") or "espacio protegido"
            candidates.append(Difficulty.SENCILLO)
            reasons.append(f"Espacio protegido «{name}» (MITECO/IEPNB): consulta al gestor.")

    # 5. What the person who knows the place told us. Only ADDS severity.
    if environment and ENVIRONMENT_URBAN.intersection(environment):
        candidates.append(Difficulty.URBANO)
        reasons.append("Entorno urbano según quien subió el spot: aplica el régimen de A1.")

    if not candidates:
        return Verdict(
            Difficulty.LIBRE,
            [
                "En nuestras fuentes (ENAIRE, MITECO) no consta ninguna zona UAS "
                "ni espacio protegido sobre el punto. Verifica el espacio aéreo "
                "antes de volar."
            ],
            complete=True,
        )

    worst = next(level for level in _SEVERITY if level in candidates)
    return Verdict(worst, reasons, complete=complete)


# ────────────────────────────────────────────────── the stored verdict ──
# `classify()` above decides what a LIVE lookup means. Everything below decides
# what a verdict that was written months ago is still allowed to say, which is a
# different question and the one issue #221 was opened about.


class UnprovenVerdict(Coded, ValueError):
    """A permissive verdict was offered for storage without its proof.

    Raised by writers, never by readers: a reader degrades (see
    `displayable_verdict`) because a row already in the table has to be shown
    somehow, while a write can simply be refused before it exists.
    """


#: The verdicts that tell somebody the sky is clear. These are the only two the
#: product can be WRONG about in the direction that hurts: over-warning costs a
#: drive, under-warning is a flight into a CTR.
PERMISSIVE_VERDICTS: frozenset[Difficulty] = frozenset({Difficulty.LIBRE, Difficulty.SENCILLO})

#: The positive statements a real classification always leaves in
#: `spots.classification`, and which a permissive verdict must carry to be shown.
#:
#: **These are the keys the WRITER writes, not the arguments `classify()` takes**,
#: and the two differ by one name: the parameter is `airspace_available` and the
#: stored key is `zones_available` (`community/classification.py`). The stored
#: name is the one that matters here — reading the other would find nothing on
#: every row and degrade the entire map to `desconocido`, silently and forever.
#: `apps/api/tests/test_veredicto_probado.py` pins writer against reader by
#: running the real classifier and asserting its output survives this function,
#: so renaming a key breaks the suite instead of blanking the product.
VERDICT_PROOF_KEYS: tuple[str, ...] = ("covered", "zones_available", "protected_available")


def verdict_is_proven(detail: object) -> bool:
    """Whether a stored `classification` carries all three positive statements.

    **A missing key is not conformity.** It is exactly the `tax_alarm()` rule
    one floor down: an absent block means nobody said anything, and "nobody said
    anything" is the shape of every way this can go wrong — a hand-seeded row, an
    import, a classification written by an older version of this code, a partial
    network failure. Only a literal `True` counts; `"true"`, `1` and `None` do
    not, because a row that reached us through JSON somebody else wrote is
    precisely the row this exists to distrust.
    """
    if not isinstance(detail, dict):
        return False
    return all(detail.get(key) is True for key in VERDICT_PROOF_KEYS)


def clean_stored_zone_names(detail: dict[str, Any]) -> dict[str, Any]:
    """A stored classification with its zone names read the way `zone_name` reads them.

    `spots.classification` freezes the zones and the sentences built from them
    (`reasons`: «Zona UAS «Hospital General de La Palma <br><b>Datos NO AIP.</b>…»»)
    when the spot is measured, and nothing re-measures it (#195). A spot measured
    before the names were cleaned would keep the markup on every panel for ever, so
    the panel cleans on the way OUT: the zone's `name`, and the same raw string
    inside every `reasons` sentence. Returns the SAME object when there is nothing
    to change, and never mutates its argument.
    """
    if not isinstance(detail.get("zones"), list):
        return detail
    swaps: dict[str, str] = {}
    for zone in detail["zones"]:
        raw = zone.get("name") if isinstance(zone, dict) else None
        if isinstance(raw, str) and raw and zone_name(raw) != raw:
            swaps[raw] = zone_name(raw) or str(zone.get("identifier") or "zona sin nombre")
    if not swaps:
        return detail
    out = dict(detail)
    out["zones"] = [
        {**zone, "name": zone_name(zone["name"])}
        if isinstance(zone, dict) and zone.get("name") in swaps
        else zone
        for zone in detail["zones"]
    ]
    if isinstance(detail.get("reasons"), list):
        reasons = []
        for reason in detail["reasons"]:
            for raw, clean in swaps.items():
                if isinstance(reason, str):
                    reason = reason.replace(raw, clean)
            reasons.append(reason)
        out["reasons"] = reasons
    return out


def displayable_verdict(difficulty: str | None, detail: object) -> str:
    """The verdict a screen is allowed to paint, given what is stored beside it.

    ONE function, called by every reader — the `portfolio.publishable_names`
    pattern. The rule is asymmetric on purpose:

      - a **permissive** verdict (`libre`, `sencillo`) without its three proofs
        degrades to `desconocido`, whose copy already says the right thing:
        «Sin comprobar. No significa que esté libre.»
      - a **restrictive** verdict (`urbano`, `restringido`, `sin_cobertura`) is
        shown verbatim. Over-warning is acceptable here and the repository's own
        sentence covers it: se enseña menos, nunca algo distinto. Degrading a
        `restringido` because its detail was thin would REMOVE a warning, which
        is the failure this whole function exists to prevent.

    An unknown value is not passed through either: it cannot be proven and it
    cannot be read, so it lands on `desconocido` like everything else we cannot
    stand behind.
    """
    if difficulty is None:
        return Difficulty.DESCONOCIDO.value
    try:
        verdict = Difficulty(difficulty)
    except ValueError:
        return Difficulty.DESCONOCIDO.value
    if verdict in PERMISSIVE_VERDICTS and not verdict_is_proven(detail):
        return Difficulty.DESCONOCIDO.value
    return verdict.value


def check_storable(difficulty: str, detail: object) -> None:
    """Refuse to WRITE a permissive verdict that has no proof.

    The database refuses it too (`ck_spots_permissive_verdict_proven`, migration
    0086) and that constraint is the real frontier — it is what catches the hand
    written `INSERT` that produced «Faro del Caballo». This is the courteous
    half: same division of labour as RLS, the application validates and says
    what to do, the database refuses whatever route forgets to ask.

    Without it the only symptom would be an `IntegrityError`, i.e. a 500 on a
    form somebody just filled in.
    """
    if difficulty in {v.value for v in PERMISSIVE_VERDICTS} and not verdict_is_proven(detail):
        missing = [
            key
            for key in VERDICT_PROOF_KEYS
            if not (isinstance(detail, dict) and detail.get(key) is True)
        ]
        raise UnprovenVerdict(
            f"Un veredicto «{difficulty}» necesita la comprobación completa; "
            f"falta: {', '.join(missing)}",
            code="verdict.not_proven",
        )


# ───────────────────────────────────────────────────────────────── points ──
# Deliberately small numbers with a big gap between "showed up" and "did the
# work". The scale is set by what a contribution is worth to the NEXT person,
# not by what feels generous.
#
# ## One single currency, and that currency is not spent (issue #77, migration 0079)
#
# Until 2026-08-12 every contribution handed out TWO things: points, which are
# status, and credits, which were the assistant's fuel and therefore real money
# in model calls. Rating four hundred spots was four hundred credits given away
# without having set foot on any of them, so the economy paid for generating
# volume exactly where the product needs judgement.
#
# Credits are withdrawn WHOLE: they do not go down to zero, they stop existing as
# a concept. A field that is always worth zero is decoration, and decoration
# shaped like a currency is a promise somebody will end up trying to cash. What is
# left is points, which give a level and nothing else — and precisely because they
# are redeemed for nothing, accumulating them stops paying off and faking them
# stops having a prize.
#
# Platform usage is paid for with the plan. That is the whole sentence.


@dataclass(frozen=True)
class Award:
    """What gets credited for a contribution. **Points and nothing else**: if a
    second column that gets spent ever shows up here again, read the block above
    first, because it was already tried."""

    points: int
    #: What a person reads, both in the "how points add up" table and against
    #: every entry of their own ledger. It lives HERE and not in the page for
    #: the same reason the amounts do: the studio used to print its own copy of
    #: these numbers, and a table that disagrees with what actually gets awarded
    #: is worse than no table.
    label: str
    note: str | None = None
    #: Does this milestone always hang off a spot?
    #:
    #: It exists since a spot can be WITHDRAWN (migration 0081). The ledger entry
    #: outlives the spot —`point_events.spot_id` is `ON DELETE SET NULL`, and the
    #: ledger is history— so the history is left with a row carrying points and no
    #: place to link to. Without this datum there are two identical rows meaning
    #: opposite things: `catalog_proposed`'s, which **never** had a spot, and
    #: `spot_created`'s, whose spot is no longer there. Painting them the same
    #: forces the second one to be read as «this was not about anywhere», which is
    #: false, and leaves the history explaining the sum worse than the sum it
    #: explains.
    #:
    #: It is decided HERE and not with a literal in the route for the usual
    #: reason: whoever adds the eighth milestone has to answer this question in
    #: the place where they answer how much it pays.
    sobre_un_spot: bool = True


AWARDS: dict[str, Award] = {
    #: A published spot with its classification. The thing the whole feature exists for.
    "spot_created": Award(points=25, label="Subir un spot"),
    #: Someone else's spot, checked by us. Paid to the AUTHOR, once.
    "spot_verified": Award(points=50, label="Que lo verifiquemos"),
    #: A photo makes a spot usable — you can see the takeoff area before driving there.
    "photo_added": Award(points=5, label="Añadir una foto"),
    #: A review by somebody who WAS THERE, and only that one.
    #:
    #: The `kind` is deliberately the same as always: the ledger of whoever has
    #: already rated has to stay readable, and changing the key would turn their
    #: entries into `award_label`'s fallback text. What changes is the condition,
    #: and that is why the label changes.
    #:
    #: **Leaving a star is not contributing.** It is the cheapest gesture in the
    #: product, it can be repeated spot after spot without leaving home and it is
    #: the only contribution that moves a number others use to decide where to
    #: drive. Paying for it was paying for opinions about places nobody has been
    #: to. With a photo and a comment there is proof that somebody travelled, and
    #: that travelling is exactly the effort we want to reward.
    #:
    #: It is still 5 and no more: the bar goes up, the price does not. The photo
    #: already pays its own 5 on its own side, so a complete review is worth 10.
    "rating_given": Award(
        points=5,
        label="Reseñar un spot al que has ido",
        note="Hacen falta las dos cosas: una foto tuya del sitio y un comentario.",
    ),
    #: How you get there: mode, walking time and difficulty. Separate from
    #: creating the spot because it is separate work, and because it is what
    #: turns a spot from something to look at into something you can decide on.
    "access_documented": Award(
        points=10,
        label="Documentar el acceso",
        note="Coche o a pie, cuánto se anda y qué dificultad tiene.",
    ),
    #: A GPX track for the approach. The scarcest contribution there is — see
    #: the task in the repo: it needs community file storage, not a column.
    "track_added": Award(
        points=20,
        label="Subir la ruta de aproximación",
        note="El GPX de cómo se llega. Hay que haber ido.",
    ),
    #: A model that was missing from the catalogue, already reviewed and in.
    #:
    #: It is paid on APPROVAL and never on submission: paying for submission turns
    #: the form into a machine for manufacturing points out of rubbish and leaves
    #: us the review on top. Here the work is worth something when the model is
    #: useful to somebody else.
    #:
    #: 20 points, like the track: both are research somebody does once and saves
    #: everybody else. And it is the only contribution that is NOT about a spot —
    #: the first sign that this vocabulary is outgrowing a module called `spots`.
    "catalog_proposed": Award(
        points=20,
        label="Proponer un modelo al catálogo",
        note="Se cobra cuando lo revisamos y entra. Hace falta dónde lo has leído.",
        # The only one that is not about a spot, as the comment above says: it is
        # paid with `p_proposal_id`, so its `spot_id` is born null and will stay
        # that way. Its history row is not showing any absence.
        sobre_un_spot=False,
    ),
}


def award_label(kind: str) -> str:
    """The words for a ledger entry, including one written by a version of this
    code that knew a `kind` this one does not. An old entry must still be
    readable — the ledger is the thing that explains a balance, so a row it
    cannot describe is a row that makes the balance unexplainable."""
    award = AWARDS.get(kind)
    return award.label if award else kind.replace("_", " ").capitalize()


#: The award copy in every language that is not the source one: `(label, note)`.
#:
#: Beside `AWARDS` and not inside it, for the reason written above
#: `VOCABULARY_BY_LOCALE`: `scripts/gen_docs_spots.py` renders `AWARDS` field by
#: field into the panel's documentation and `test_docs_spots_generated.py` fails
#: on a moved character, so a `label` that became a mapping would be a locale
#: code printed in a table of points.
#:
#: **The POINTS are not in here and never will be.** A number is the same in
#: every language, and a second place to write it is the failure the `Award`
#: dataclass exists to stop: «a table that disagrees with what actually gets
#: awarded is worse than no table».
AWARD_COPY_BY_LOCALE: dict[Locale, dict[str, tuple[str, str | None]]] = {
    "en": {
        "spot_created": ("Upload a spot", None),
        "spot_verified": ("Having us verify it", None),
        "photo_added": ("Add a photo", None),
        "rating_given": (
            "Review a spot you have been to",
            "Both are needed: a photo of your own of the place, and a comment.",
        ),
        "access_documented": (
            "Document the approach",
            "By car or on foot, how long the walk is and how hard it is.",
        ),
        "track_added": (
            "Upload the approach route",
            "The GPX of how to get there. You have to have been.",
        ),
        "catalog_proposed": (
            "Propose a model for the catalogue",
            "Paid when we review it and it goes in. Where you read it is required.",
        ),
    },
}


def award_copy_in(kind: str, locale: Locale) -> tuple[str, str | None]:
    """`(label, note)` for a contribution, in one language.

    Falls back per FIELD and not per award: a language that has the label and
    not the note prints the label it has, which is the same direction
    `vocabularies_in` falls. And an unknown `kind` goes through `award_label`,
    so a ledger row written by a version of this code that knew a milestone this
    one does not still reads as something — the ledger is what explains a
    balance, so a row it cannot describe makes the balance unexplainable.
    """
    award = AWARDS.get(kind)
    if award is None:
        return award_label(kind), None
    translated = AWARD_COPY_BY_LOCALE.get(locale, {}).get(kind)
    if translated is None:
        return award.label, award.note
    label, note = translated
    return label or award.label, note if note is not None else award.note


#: Level thresholds by accumulated points. **Levels are the only thing points
#: do**: recognition, and nothing redeemable on the other side. A level can never
#: go down, because there is no way to spend what produced it — before #77 that
#: sentence had to be written as a precaution («spending credits must not cost a
#: level») and now it is a property of the model.
LEVELS: tuple[tuple[int, str], ...] = (
    (0, "Novato"),
    (50, "Explorador"),
    (150, "Cartógrafo"),
    (400, "Veterano"),
    (1000, "Leyenda"),
)


def level_for(points: int) -> tuple[int, str]:
    """(index, name) for an accumulated points total."""
    current = 0
    for index, (threshold, _name) in enumerate(LEVELS):
        if points >= threshold:
            current = index
    return current, LEVELS[current][1]


# ──────────────────────────────────────────────────────────── the profile ──
# How somebody signs what they contribute. It is COMMUNITY identity and not
# account identity: migration 0029 made `display_name` a separate column
# precisely so that a real name arriving from Google would not end up on a
# public map because nobody was ever asked.
#
# Everything below runs before the write, and the database keeps its own length
# check as a backstop — same division of labour as RLS: the app validates, the
# database refuses.

#: Long enough for a real name with two surnames, short enough that it cannot be
#: used as a billboard in the byline of a spot.
MAX_DISPLAY_NAME = 40
MIN_DISPLAY_NAME = 2
#: A line about yourself, not a homepage. Two tweets' worth.
MAX_BIO = 280


class InvalidProfile(Coded, ValueError):
    """The text is not acceptable. The message goes straight to the person who
    typed it, so it says what to do rather than what happened."""


#: Anything Cc (control) or Cf (format). The second one is the one that matters:
#: zero-width joiners and bidi overrides are invisible, so `Martin‮gro` can
#: be made to READ as another person's name in the byline while comparing as a
#: different string. Names are an impersonation surface, so invisibles go.
def _strip_invisible(value: str) -> str:
    # Line breaks and tabs are ALSO Cc, so deleting them without more ado glues
    # the words together: a bio pasted from an editor came out as «Vuelopor el
    # norte». They are turned into a space first —the later collapse joins them—
    # and only afterwards is what really cannot be seen removed.
    value = re.sub(r"\s", " ", value)
    return "".join(c for c in value if unicodedata.category(c) not in ("Cc", "Cf"))


#: A link in a signature is an ad, and one that our own byline would lend
#: credibility to. Matching `://` and `www.` catches the honest forms; the TLD
#: pattern catches `algo.com` written without either. Deliberately not a general
#: URL parser: this is a name field, and the cost of a false positive is a
#: person retyping their name, while the cost of a miss is a spot signed
#: "compra-drones-baratos.es".
_LOOKS_LIKE_URL = re.compile(
    r"(://|\bwww\.|\b[\w-]+\.(com|net|org|es|io|me|gg|tv|link|bio|shop|store)\b)",
    re.IGNORECASE,
)


def clean_display_name(raw: str | None, *, locale: Locale = DEFAULT_LOCALE) -> str | None:
    """Normalise a signature, or raise `InvalidProfile` saying why.

    `None` and the empty string both mean "no signature": the byline falls back
    to the account name, which is what happens today for everyone.

    **`locale` carries a default and no route may lean on it** (issue #226). It
    is there for the test doubles that call this with a string and nothing else,
    exactly as `enforce_*` and the four cleaning functions do; what stops a route
    quietly using it is the sweep in `test_refusal_catalogue.py`, with its probe.
    """
    if raw is None:
        return None
    # NFC first: `n` + combining tilde and `ñ` look identical and are different
    # strings, and only one of them survives a length check the way a person
    # expects. Composing before measuring makes the limit mean what it shows.
    value = unicodedata.normalize("NFC", raw)
    value = _strip_invisible(value)
    # Any run of whitespace becomes one space — leading, trailing and the
    # double spaces that come from pasting.
    value = " ".join(value.split())
    if not value:
        return None
    if len(value) < MIN_DISPLAY_NAME:
        raise InvalidProfile(
            refusal("profile.name_too_short", locale, min=MIN_DISPLAY_NAME),
            code="profile.name_too_short",
        )
    if len(value) > MAX_DISPLAY_NAME:
        raise InvalidProfile(
            refusal("profile.name_too_long", locale, limit=MAX_DISPLAY_NAME),
            code="profile.name_too_long",
        )
    if _LOOKS_LIKE_URL.search(value):
        raise InvalidProfile(
            refusal("profile.name_carries_a_link", locale),
            code="profile.name_carries_a_link",
        )
    return value


#: An identifier is said out loud and typed wrong. These are the limits that make
#: it fit in a URL and that stop it being usable to sneak in.
MAX_HANDLE = 30
MIN_HANDLE = 3

_HANDLE_VALIDO = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

#: Identifiers nobody may take, and the reason is NOT `RESERVED_SLUGS`'. There a
#: free slug turned into a subdomain of the platform; here everything hangs off
#: `/u/`, so colliding with a route is impossible. What is prevented is
#: IMPERSONATION: a spot signed from `/u/aerset` or `/u/aesa` reads as if we
#: were saying it or as if the aviation authority were, and in a product whose
#: value is saying what paperwork is needed, that is not a branding nuisance: it
#: is somebody giving regulatory instructions with a credibility that is not
#: theirs.
RESERVED_HANDLES: frozenset[str] = frozenset(
    {
        # Us, by both names (#317): the new one and the one we had until 2026-09.
        "aerset",
        "lowlevel",  # rename_aerset: keep (the old brand, still redirecting to us)
        "low-level",
        "lowlevelstudio",  # rename_aerset: keep (the old brand, still redirecting to us)
        "aersetstudio",
        "equipo",
        "staff",
        "soporte",
        "support",
        "ayuda",
        "help",
        "admin",
        "administrador",
        "moderador",
        "moderacion",
        "oficial",
        "official",
        "verificado",
        "root",
        "sistema",
        "system",
        "info",
        "contacto",
        "legal",
        "seguridad",
        # Authorities and sources: signing as one of them is the costliest of all
        "aesa",
        "enaire",
        "miteco",
        "iepnb",
        "easa",
        "aemet",
        "fomento",
        "mitma",
        "guardiacivil",
        "policia",
        # Generics that read as a section and not as a person
        "spots",
        "mapa",
        "comunidad",
        "anonimo",
        "usuario",
        "null",
        "undefined",
        "me",
        "yo",
    }
)


def clean_handle(raw: str | None, *, locale: Locale = DEFAULT_LOCALE) -> str | None:
    """Normalise a public handle, or raise `InvalidProfile` saying why.

    `None` means "no public address", which is also what turns the public page
    off: the page exists only for somebody who chose one.

    See `clean_display_name` for why `locale` has a default and what stops a
    route using it.
    """
    if raw is None:
        return None
    value = unicodedata.normalize("NFC", raw)
    value = _strip_invisible(value).strip().lower()
    if not value:
        return None
    if len(value) < MIN_HANDLE:
        raise InvalidProfile(
            refusal("profile.handle_too_short", locale, min=MIN_HANDLE),
            code="profile.handle_too_short",
        )
    if len(value) > MAX_HANDLE:
        raise InvalidProfile(
            refusal("profile.handle_too_long", locale, limit=MAX_HANDLE),
            code="profile.handle_too_long",
        )
    if not _HANDLE_VALIDO.match(value):
        raise InvalidProfile(
            refusal("profile.handle_bad_shape", locale),
            code="profile.handle_bad_shape",
        )
    if value in RESERVED_HANDLES:
        raise InvalidProfile(
            refusal("profile.handle_reserved", locale), code="profile.handle_reserved"
        )
    _rechazar_si_suplanta(value, locale)
    return value


#: Words that, wherever they appear, make the address read as ours or as the
#: authority's. The exact list above only covers the bare name, and real
#: impersonation is almost never bare: `aerset` is taken, but `aerset-soporte`
#: was not, and it is precisely the one somebody who wants to be believed would
#: sign with.
_TOKENS_SUPLANTACION: frozenset[str] = frozenset(
    {
        "aesa",
        "enaire",
        "easa",
        "aemet",
        "miteco",
        "iepnb",
        "mitma",
        "fomento",
        "guardiacivil",
        "policia",
        "seprona",
        "dgt",
    }
)

#: Words that name nobody: they say WHAT the signer IS. An address with any of
#: these asserts a role inside the platform —moderating, verifying, attending—
#: and that role cannot be given to oneself.
_TOKENS_ROL: frozenset[str] = frozenset(
    {
        "oficial",
        "official",
        "verificado",
        "verified",
        "admin",
        "administrador",
        "moderador",
        "moderadora",
        "moderacion",
        "staff",
        "equipo",
        "soporte",
        "support",
        "ayuda",
        "atencion",
    }
)


def _rechazar_si_suplanta(value: str, locale: Locale = DEFAULT_LOCALE) -> None:
    """Reject composites that read as us, as the authority, or as a role.

    Split on hyphens on purpose instead of matching substrings: `aesa` as a
    whole word is never part of a real name, but a substring rule would also
    reject somebody legitimately called `travesaesa`. The brand is the one
    exception — it is checked without hyphens, because `low-level` and
    the glued old brand are the same claim written differently.
    """
    glued = value.replace("-", "")
    if "aerset" in glued or "lowlevel" in glued:  # rename_aerset: keep (old brand)
        raise InvalidProfile(
            refusal("profile.handle_impersonates_us", locale),
            code="profile.handle_impersonates_us",
        )
    partes = set(value.split("-"))
    if partes & _TOKENS_SUPLANTACION:
        raise InvalidProfile(
            refusal("profile.handle_impersonates_an_authority", locale),
            code="profile.handle_impersonates_an_authority",
        )
    if partes & _TOKENS_ROL:
        raise InvalidProfile(
            refusal("profile.handle_implies_a_role", locale),
            code="profile.handle_implies_a_role",
        )


def clean_bio(raw: str | None, *, locale: Locale = DEFAULT_LOCALE) -> str | None:
    """Same treatment for the line under the name, minus the URL rule.

    A bio may not carry links either, and for the same reason — but it is
    allowed to be a sentence, so only the newlines are collapsed and the length
    is the real limit.
    """
    if raw is None:
        return None
    value = unicodedata.normalize("NFC", raw)
    value = _strip_invisible(value)
    value = " ".join(value.split())
    if not value:
        return None
    if len(value) > MAX_BIO:
        raise InvalidProfile(
            refusal("profile.bio_too_long", locale, limit=MAX_BIO),
            code="profile.bio_too_long",
        )
    if _LOOKS_LIKE_URL.search(value):
        raise InvalidProfile(
            refusal("profile.bio_carries_a_link", locale),
            code="profile.bio_carries_a_link",
        )
    return value


# ---------------------------------------------------------------------------
# «¿Dónde quieres volar?» — the rule that orders what an amateur sees
# ---------------------------------------------------------------------------
#
# This lives in the domain and not in an SQL query on purpose. It is a number that
# decides which place is put IN FRONT of somebody who is perhaps flying for the
# first time, and a number like that has to be readable, arguable and testable.
# Buried in an ORDER BY, nobody would ever know why one place came out before
# another.

#: How much each verdict weighs. The scale is «minutes of hassle», not an
#: opinion: a free place asks for nothing, one with a simple formality asks for a
#: notice, and a restricted one asks for an authorisation that takes weeks — for
#: somebody who wants to fly on Saturday, that is not a spot, it is a project.
PESO_VEREDICTO: dict[str, float] = {
    Difficulty.LIBRE.value: 0.0,
    Difficulty.SENCILLO.value: 8.0,
    # Urban is not «worse» than simple, it is ANOTHER thing: it can be flown in A1
    # under the regime's conditions, but a beginner should not make their debut
    # over buildings.
    Difficulty.URBANO.value: 18.0,
    # No coverage does not mean bad, it means we do not know. It can be shown, but
    # never ahead of something that has been checked.
    Difficulty.SIN_COBERTURA.value: 22.0,
    Difficulty.DESCONOCIDO.value: 26.0,
    Difficulty.RESTRINGIDO.value: 60.0,
}

#: A kilometre travelled = one point. With the weights above, a free place 40 km
#: away ties with a simple-formality one 32 km away: driving half an hour extra to
#: save a piece of paper is a trade people really make.
PESO_KM = 1.0

#: What gets discounted for things that make the place more reliable. They are
#: small reductions: they move the order among similar ones, they do not rescue a
#: restricted one.
BONUS_VERIFICADO = 6.0
BONUS_ACCESO_DOCUMENTADO = 4.0
BONUS_CON_RUTA = 3.0
#: For each star above 3. Half a dozen good ratings weigh less than being 8 km
#: closer, and that is deliberate: the rating is left by few and the distance is
#: suffered by everybody.
PESO_ESTRELLA = 2.0


def hobby_score(
    *,
    difficulty: str,
    distance_km: float,
    verified: bool = False,
    rating_avg: float | None = None,
    has_access: bool = False,
    has_track: bool = False,
) -> float:
    """The LESS it is, the sooner it gets shown.

    It is not a mark for the place: it is how much it costs to go and fly there
    this weekend. A spectacular cliff inside a CTR scores terribly, and that is
    fine — that is what the whole map is for, where everything is seen unsorted.
    """
    puntos = PESO_VEREDICTO.get(difficulty, PESO_VEREDICTO[Difficulty.DESCONOCIDO.value])
    puntos += distance_km * PESO_KM
    if verified:
        puntos -= BONUS_VERIFICADO
    if has_access:
        puntos -= BONUS_ACCESO_DOCUMENTADO
    if has_track:
        puntos -= BONUS_CON_RUTA
    if rating_avg is not None:
        puntos -= (rating_avg - 3.0) * PESO_ESTRELLA
    return puntos


#: The verdicts that are NOT proposed to an amateur unless they ask for them.
#: They are not hidden from the map —everything is there— but proposing a place
#: that demands a specific authorisation to somebody who is starting out is
#: sending them to a formality, not to fly.
VEREDICTOS_NO_SUGERIDOS = frozenset({Difficulty.RESTRINGIDO.value})

#: Maximum search radius. Beyond it, it stops being «near my city» and the result
#: fills up with places nobody is going to drive to.
MAX_RADIO_KM = 150


class RadiusBox(NamedTuple):
    """A latitude/longitude rectangle that CONTAINS a circle on the ground."""

    south: float
    north: float
    west: float
    east: float


#: Metres in one degree of LATITUDE at its shortest (the equator, WGS84). Using
#: the shortest makes the latitude span the widest it can need to be.
_METRES_PER_DEGREE_LAT_MIN = 110_574.0
#: Metres in one degree of LONGITUDE on the equator (WGS84 semi-major axis times π/180),
#: scaled by `cos(latitude)` below.
_METRES_PER_DEGREE_LON_EQUATOR = 111_319.49
#: Headroom over the spherical arithmetic: the geodesic on the ellipsoid, the
#: great-circle bulge towards the pole and the float rounding all fit inside 2 %,
#: and a box 2 % too wide costs a few index entries, never a result.
_RADIUS_BOX_MARGIN = 1.02


def radius_box(lat: float, lon: float, radius_km: float) -> RadiusBox | None:
    """The plain-comparison rectangle around a `near=` circle (issue #302), or `None`.

    It exists for the planner and not for the answer. `spots` is under RLS, and
    PostgreSQL only lets a predicate run below the policies — i.e. become an index
    condition — when its operator is LEAKPROOF. `ST_DWithin` over `geography` is
    not, so `ix_spots_geog` is unreachable from `aerset_app`; `float8` `<=`/`>=`
    are, so `lat BETWEEN … AND lon BETWEEN …` can walk `ix_spots_lat_lon`
    (migration 0144). The route keeps `ST_DWithin` AFTER it, so the result is the
    exact circle: this box may only ever be too WIDE, never too narrow.

    `None` when a rectangle cannot contain the circle — it reaches a pole or
    crosses the antimeridian. The caller then asks with `ST_DWithin` alone, which
    is exact and merely slower; no spot is in either place today, and a wrong box
    there would drop spots in silence.
    """
    metres = radius_km * 1000.0 * _RADIUS_BOX_MARGIN
    dlat = metres / _METRES_PER_DEGREE_LAT_MIN
    south, north = lat - dlat, lat + dlat
    if south <= -89.0 or north >= 89.0:
        return None
    # The narrowest degree of longitude inside the band is at its pole-most edge.
    widest_lat = max(abs(south), abs(north))
    dlon = metres / (_METRES_PER_DEGREE_LON_EQUATOR * math.cos(math.radians(widest_lat)))
    west, east = lon - dlon, lon + dlon
    if west < -180.0 or east > 180.0:
        return None
    return RadiusBox(south=south, north=north, west=west, east=east)
