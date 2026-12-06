# SPDX-License-Identifier: AGPL-3.0-or-later
"""Why each layer of a shoot's viability is in its state, said in the reader's language.

Issue **#278**. This is the EDGE of `aerset_domain.viability`, the way
`notam_notes.py` is the edge of `notam.py`: that module decides the states and
answers with keys and facts, and it is listed in
`test_i18n_frontier.py::NORMATIVE_SURFACES`, so it cannot import a catalogue. This
one can, and its whole job is to.

**What is interpolated is data and is not translated**: zone names as ENAIRE
published them, protected spaces as MITECO names them, rule titles as the
catalogue carries them. The three things that ARE words of ours — the unverified
aircraft facts, the weather factors and (#286) the Catastro's area uses — are
looked up in the catalogue by key,
and an unknown key is printed as itself rather than raising: a row of the shoot's
page failing to load over one word would be the worse failure, and
`test_viability.py` crosses both vocabularies so the fallback is never reached.
"""

from __future__ import annotations

from aerset_domain.gnss import PDOP_CONDITIONS_ABOVE
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import viability_messages
from aerset_domain.messages.shapes import ViabilityMessages
from aerset_domain.viability import LayerVerdict, ViabilityReason

#: `unverified_facts` keys → catalogue field.
_FACTS = {"weight": "fact_weight", "class_marking": "fact_class_marking"}

#: `flight_conditions.Factor` values → catalogue field.
_FACTORS = {
    "WIND": "factor_wind",
    "GUSTS": "factor_gusts",
    "RAIN": "factor_rain",
    "VISIBILITY": "factor_visibility",
    "COLD": "factor_cold",
    "HEAT": "factor_heat",
    "WIND_ALOFT": "factor_wind_aloft",
    "SHEAR": "factor_shear",
}

#: `buildings.AreaUse` values → catalogue field (#286).
_USES = {
    "residential": "use_residential",
    "commercial": "use_commercial",
    "industrial": "use_industrial",
    "public_services": "use_public_services",
    "agriculture": "use_agriculture",
    "unpublished": "use_unpublished",
}


def field_of(reason: ViabilityReason) -> str:
    """The catalogue field that holds a reason's sentence: the key without its prefix."""
    return reason.value.removeprefix("viability.").replace(".", "_")


def _words(names: tuple[str, ...], lookup: dict[str, str], t: ViabilityMessages) -> list[str]:
    return [getattr(t, lookup[name]) if name in lookup else name for name in names]


def _kp(value: float | None, t: ViabilityMessages) -> str:
    """NOAA's reading as published (`2.33`, `5`), with the reader's decimal mark.

    `:g` keeps NOAA's own digits and adds none: this product does not round or
    smooth a government figure into one of ours (`geomagnetic.py`, condition 2).
    """
    if value is None:
        return "—"
    return f"{value:g}".replace(".", t.decimal_mark)


def _pdop(value: float | None, t: ViabilityMessages) -> str:
    """A PDOP to one decimal, with the reader's decimal mark. A DOP is OUR
    computation, not a published figure, so rounding it is ours to do."""
    if value is None:
        return "—"
    return f"{value:.1f}".replace(".", t.decimal_mark)


def reason_sentence(verdict: LayerVerdict, locale: Locale = DEFAULT_LOCALE) -> str:
    """The one sentence a layer's row prints.

    The default locale exists for tests; every serving path has a `Principal` and
    passes `principal.locale`.
    """
    t = viability_messages(locale)
    template: str = getattr(t, field_of(verdict.reason))
    names = verdict.names
    if verdict.reason is ViabilityReason.PAPERWORK_UNVERIFIED:
        names = tuple(_words(names, _FACTS, t))
    elif verdict.reason in (ViabilityReason.WEATHER_CONCERNS, ViabilityReason.WEATHER_PARTIAL):
        names = tuple(_words(names, _FACTORS, t))
    elif verdict.reason is ViabilityReason.A3_AREAS:
        names = tuple(_words(names, _USES, t))
    return template.format(
        names=t.joiner.join(names),
        count=verdict.count if verdict.count is not None else "—",
        total=verdict.total if verdict.total is not None else "—",
        date=verdict.on.strftime("%d/%m/%Y") if verdict.on else "—",
        scale=verdict.figure or "—",
        sunset=verdict.figure or "—",
        metres=verdict.figure or "—",
        kp=_kp(verdict.value, t),
        time=verdict.figure or "—",
        pdop=_pdop(verdict.value, t),
        threshold=_pdop(PDOP_CONDITIONS_ABOVE, t),
    )
