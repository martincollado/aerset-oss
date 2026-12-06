# SPDX-License-Identifier: AGPL-3.0-or-later
"""The board's projection speaks two languages, and the Spanish one did not move.

Issue **#231**'s last written gap — *«la frase de la proyección que compone la API
solo existe en castellano, así que un ofertante inglés lee en castellano lo que el
candidato archivó»* — closed with the catalogue of **#226**.

What this file crosses, and each cross exists because something silent is on the
other side of it:

  - **A Spanish BASELINE transcribed by hand.** The eight sentences and the
    eleven slot names are written out below as they came out of the code BEFORE
    the catalogue existed. Comparing the catalogue with itself would have passed
    whatever it said, which is the lesson `test_quota_messages.py` already paid
    for.
  - **The slot table against `dossier.SLOT_LABEL`, byte for byte.** The catalogue
    carries a Spanish copy so that `es.py` can keep importing nothing (the
    frontier rule), and a copy that nothing crosses is a second vocabulary that
    drifts.
  - **Completeness over `LOCALES` and over `REQUESTABLE_SLOTS`.** A 200 is
    answered right now to whoever is looking at the screen, so a language the
    account screen offers and this registry does not carry is not an option — the
    stronger requirement `QUOTA` already lives under, and stronger than the one
    `CONSENT` lives under, which may honestly be missing.
  - **Rule #223 in BOTH languages.** The eleven Spanish constructions of
    `test_no_promises.py` cannot match «is qualified», and that sweep cannot see
    these sentences anyway: it walks string LITERALS, and these are composed at
    runtime out of a template, a slot name and a date.
"""

from __future__ import annotations

import re
from datetime import date

import pytest
from test_no_promises import CONSTRUCTIONS

from aerset_domain.dossier import SLOT_LABEL
from aerset_domain.job_board import (
    REQUESTABLE_SLOTS,
    Provenance,
    credential_sentence,
    slot_key,
    slot_label,
)
from aerset_domain.language import DEFAULT_LOCALE, LOCALES
from aerset_domain.messages import JOB_BOARD, job_board_messages

#: What the product answered before this catalogue existed, transcribed by hand
#: from the output of `credential_sentence` on 2026-08-25. **It is not read from
#: the catalogue**: that is the whole point of a baseline.
SPANISH_BASELINE: dict[tuple[str, str | None, str | None], str] = {
    ("PILOT:PILOT_COMPETENCE_A2", "2027-04-30", "confirmada_por_su_titular"): (
        "Tiene archivado un documento en la ranura Competencia A2 que declara "
        "caducar el 30/04/2027, fecha confirmada por su titular"
    ),
    ("FLIGHT_PERMIT:STS_ES_01", "2026-01-02", "leida_automaticamente"): (
        "Tiene archivado un documento en la ranura Declaración operacional STS-ES-01 "
        "que declara caducar el 02/01/2026, fecha leída automáticamente del documento"
    ),
    ("PILOT:INSURANCE", None, "tecleada"): (
        "Tiene archivado un documento en la ranura Seguro de responsabilidad civil, "
        "sin fecha de caducidad anotada (fecha tecleada, sin confirmar)"
    ),
    ("PILOT:INSURANCE", None, None): (
        "No aporta ningún documento archivado en la ranura Seguro de responsabilidad civil"
    ),
    ("PILOT:PILOT_TRAINING_A1_A3", None, "confirmada_por_su_titular"): (
        "Tiene archivado un documento en la ranura Formación A1/A3, sin fecha de "
        "caducidad anotada (fecha confirmada por su titular)"
    ),
    ("PILOT:RADIO_OPERATOR", "2030-12-31", "tecleada"): (
        "Tiene archivado un documento en la ranura Certificado de radiofonista que "
        "declara caducar el 31/12/2030, fecha tecleada, sin confirmar"
    ),
    ("PILOT:OPERATOR_REGISTRATION", None, None): (
        "No aporta ningún documento archivado en la ranura Registro de operador"
    ),
    ("PILOT:QUALIFICATION", "2026-06-01", "leida_automaticamente"): (
        "Tiene archivado un documento en la ranura Titulación de piloto (sin especificar) "
        "que declara caducar el 01/06/2026, fecha leída automáticamente del documento"
    ),
}

#: The eleven slot names as `dossier.SLOT_LABEL` had them, transcribed. Same
#: reason as above: a table read out of the thing it is checking checks nothing.
SPANISH_SLOT_BASELINE: dict[str, str] = {
    "PILOT:PILOT_TRAINING_A1_A3": "Formación A1/A3",
    "PILOT:PILOT_COMPETENCE_A2": "Competencia A2",
    "PILOT:RADIO_OPERATOR": "Certificado de radiofonista",
    "PILOT:QUALIFICATION": "Titulación de piloto (sin especificar)",
    "PILOT:INSURANCE": "Seguro de responsabilidad civil",
    "PILOT:OPERATOR_REGISTRATION": "Registro de operador",
    "FLIGHT_PERMIT:STS_DECLARATION": "Declaración operacional (escenario sin especificar)",
    "FLIGHT_PERMIT:STS_ES_01": "Declaración operacional STS-ES-01",
    "FLIGHT_PERMIT:STS_ES_02": "Declaración operacional STS-ES-02",
    "FLIGHT_PERMIT:STS_EU_01": "Declaración operacional STS-EU-01",
    "FLIGHT_PERMIT:STS_EU_02": "Declaración operacional STS-EU-02",
}


def _rendered(key: str, expires: str | None, provenance: str | None, locale: str) -> str:
    return credential_sentence(
        key,
        date.fromisoformat(expires) if expires else None,
        Provenance(provenance) if provenance else None,
        locale,
    )


# --- Spanish does not move ----------------------------------------------------


@pytest.mark.parametrize(("case", "expected"), SPANISH_BASELINE.items())
def test_the_spanish_sentence_is_byte_for_byte_what_it_was(case, expected):
    slot, expires, provenance = case
    assert _rendered(slot, expires, provenance, DEFAULT_LOCALE) == expected


def test_the_spanish_slot_names_are_the_dossiers_own_table():
    """One vocabulary and not two, checked from BOTH sides.

    The catalogue carries a Spanish copy because `es.py` may import nothing (the
    frontier rule of `test_i18n_frontier.py`). What makes the copy safe is this:
    every requestable slot is in it, nothing else is, and every name equals the
    dossier's.
    """
    keys = {slot_key(slot) for slot in REQUESTABLE_SLOTS}
    assert set(JOB_BOARD[DEFAULT_LOCALE].slots) == keys
    assert {
        key: SLOT_LABEL[tuple(key.split(":"))]  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        for key in keys
    } == SPANISH_SLOT_BASELINE
    for key, name in SPANISH_SLOT_BASELINE.items():
        assert JOB_BOARD[DEFAULT_LOCALE].slots[key] == name
        assert slot_label(key) == name


# --- Completeness -------------------------------------------------------------


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_every_locale_names_every_requestable_slot_and_nothing_else(locale):
    """Complete over `LOCALES`, like `QUOTA` and unlike `CONSENT`.

    A missing slot is not a `KeyError` — `slot_label` falls back to the Spanish
    name — which is exactly why it needs a test: the failure is a sentence half in
    each language, and nothing anywhere goes red.
    """
    assert set(JOB_BOARD[locale].slots) == {slot_key(slot) for slot in REQUESTABLE_SLOTS}


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_no_field_of_this_block_is_empty(locale):
    """Empty passes every type check there is and prints a sentence with a hole."""
    copy = JOB_BOARD[locale]
    for name in (
        "credential_absent",
        "credential_no_expiry",
        "credential_with_expiry",
        "provenance_confirmed",
        "provenance_read",
        "provenance_typed",
    ):
        assert getattr(copy, name).strip(), f"{locale}.{name} is empty"
    for key, name in copy.slots.items():
        assert name.strip(), f"{locale}.slots[{key}] is empty"


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_the_templates_keep_their_holes(locale):
    """A translation that DROPS a placeholder reads perfectly and loses the data.

    Crossed by NAME and never by position: a translation reorders a sentence and
    `{0} {1}` becomes the wrong one in silence.
    """
    copy = JOB_BOARD[locale]
    holes = lambda template: set(re.findall(r"{(\w+)}", template))  # noqa: E731
    assert holes(copy.credential_absent) == {"slot"}
    assert holes(copy.credential_no_expiry) == {"slot", "provenance"}
    assert holes(copy.credential_with_expiry) == {"slot", "date", "provenance"}


def test_an_unserved_locale_falls_back_to_spanish_and_says_so():
    """It should never happen — `JOB_BOARD` is complete — and it must not raise.

    What it covers is silent: a locale retired from the registry and left in
    `LOCALES` would be a `KeyError` raised while SERVING an application, i.e. the
    screen where a studio decides whom to hire failing to load.
    """
    assert job_board_messages("de") is JOB_BOARD[DEFAULT_LOCALE]  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]


# --- English exists, and it is not the Spanish -------------------------------


@pytest.mark.parametrize(("case", "spanish"), SPANISH_BASELINE.items())
def test_the_english_sentence_is_a_translation_and_not_a_copy(case, spanish):
    slot, expires, provenance = case
    english = _rendered(slot, expires, provenance, "en")
    assert english != spanish
    if expires:
        # The date is DATA and is not translated: `dd/mm/aaaa` is the convention
        # of Spain, the UK and Ireland, and it is the same call the mails made.
        assert date.fromisoformat(expires).strftime("%d/%m/%Y") in english


def test_no_slot_name_is_left_untranslated_by_accident():
    """The one signal a forgotten translation leaves is that it MATCHES.

    Nothing here is legitimately identical in the two languages: an acronym never
    stands alone — `STS-ES-01` travels inside «Declaración operacional …» and
    «… operational declaration» — so the exception list this test would otherwise
    need is empty, and its being empty is the assertion.
    """
    spanish = JOB_BOARD[DEFAULT_LOCALE].slots
    for locale in sorted(set(LOCALES) - {DEFAULT_LOCALE}):
        same = [key for key, name in JOB_BOARD[locale].slots.items() if name == spanish[key]]
        assert same == [], f"{locale} left these untranslated: {same}"


# --- Rule #223, in both languages --------------------------------------------


def test_no_composed_sentence_grants_permission_in_either_language():
    """The catalogue `test_no_promises.py` uses, IMPORTED and not replicated.

    A replica would be a second list and the two would part; imported, a
    construction added there covers this feature the same day. And it adds what
    that sweep cannot see: it walks string LITERALS, so a sentence built at
    runtime out of a template, a slot name and a date is invisible to it.
    """
    sentences = [
        _rendered(slot, expires, provenance, locale)
        for (slot, expires, provenance) in SPANISH_BASELINE
        for locale in sorted(LOCALES)
    ]
    for sentence in sentences:
        for name, (pattern, destination) in CONSTRUCTIONS.items():
            assert not re.search(pattern, sentence, re.IGNORECASE), (
                f"«{sentence}» matches the forbidden shape «{name}». "
                f"The target shape is: {destination}"
            )


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_the_sentence_describes_an_ARCHIVE_and_never_its_holder(locale):
    """The positive half: what the sentence has to say, not only what it may not.

    Every branch names the SLOT, and the two that describe a file say where the
    date came from. A sentence that dropped the provenance would read as a
    measurement of an expiry rather than as a claim somebody made about one.
    """
    copy = JOB_BOARD[locale]
    present = _rendered("PILOT:PILOT_COMPETENCE_A2", "2027-04-30", "tecleada", locale)
    assert copy.slots["PILOT:PILOT_COMPETENCE_A2"] in present
    assert copy.provenance_typed in present

    absent = _rendered("PILOT:INSURANCE", None, None, locale)
    assert copy.slots["PILOT:INSURANCE"] in absent
    assert copy.provenance_typed not in absent
