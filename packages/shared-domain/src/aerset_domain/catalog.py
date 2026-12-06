# SPDX-License-Identifier: AGPL-3.0-or-later
"""The catalog seen from outside: validating what is proposed and saying what comes from it.

Two things, and both are the same question —«where does this number come from?»—
looked at from the two sides:

1. `clean_proposal`: a model the community proposes, before it reaches the review
   queue.
2. `resolve_specs_source`: whether the weight and the class of a piece of
   inventory are still those of a row we have verified, or whether its owner put
   them there.

And since issue #232 there is a third question that is neither of the two and
that was not being asked before: **does THIS unit carry the class label?** The
catalog cannot answer it —it describes models, not units— so its owner answers it
and it is stored apart, with its date. `claims_a_class_label` is the frontier
between what asserts a physical label and what does not.

## Why this is domain and not a `Field(max_length=...)` in the API

`weight_g` and `eas_class` decide what can be done with an aircraft: the permit
engine reads them and answers whether somebody can fly over people. The rules
that say what a credible weight is or which classes exist are therefore rules of
the product — not serialisation details. Here they can be read together, argued
about and tested, which is what has to be possible with any number that ends up
in a verdict.

Pure and with no clock, like the engine: text from a form goes in and a
normalised model comes out, or an error in words that can be shown to somebody.

## What it does NOT validate, on purpose

That the weight is the real one. No function can know that: that is what human
review is for and why the source is asked for. Only the impossible is discarded
here, which is a different thing from the false.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from aerset_domain.enums import DRONE_CATEGORIES, EquipmentCategory, SpecSource
from aerset_domain.errors import Coded
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import field_label, refusal

#: The classes the European marking regulation publishes. `None` is a legitimate
#: and frequent answer —aircraft predating the marking do not carry one— and it is
#: NOT the same as C0: a drone with no class has its own regime.
#:
#: **In a catalog row this describes the model's CURRENT production, and never a
#: concrete unit** (issue #232). See `EquipmentModel.eas_class`.
EAS_CLASSES = {"C0", "C1", "C2", "C3", "C4", "C5", "C6"}

#: 25 kg is the ceiling of the open category and no multirotor in this catalog
#: gets anywhere near 200 kg. The high limit is there to catch the finger that
#: types grams where kilos were meant, not to judge the aircraft.
MIN_WEIGHT_G = 1
MAX_WEIGHT_G = 200_000

MAX_TEXT = 80
MAX_NOTES = 500

_INVISIBLE = re.compile(r"[​-‏‪-‮⁠-⁯﻿]")


class InvalidProposal(Coded, ValueError):
    """What is shown to whoever filled the form in, in their own language.

    Carries a stable `code` since issue #226 — see `errors.Coded`. The sentence
    is unchanged; what is new is that a refusal can be named without quoting it.
    """


@dataclass(frozen=True)
class Proposal:
    brand: str
    model: str
    category: str
    weight_g: int
    eas_class: str | None
    has_camera: bool
    max_speed_ms: int | None
    flight_time_min: int | None
    year_released: int | None
    source_url: str
    notes: str | None


def _clean(raw: str | None, *, field: str, limite: int = MAX_TEXT, locale: Locale) -> str | None:
    """Normalises, collapses whitespace and trims.

    The order matters and it already cost a bug in the community profile: line
    breaks are category Cc and the invisibles filter took them away, so
    «a\\n\\nb» came out «ab». Here ANY whitespace is collapsed to a single space
    with `split()` before anything else is looked at.

    **`field` is a KEY and no longer a Spanish noun** (issue #226). It used to be
    `campo="El peso"`, and that is exactly what appendix F5 measured as the thing
    blocking the 422 catalogue: a translated template with a Spanish label
    interpolated into it is a sentence half in each language, which the dossier
    called worse than no catalogue at all. The words now live in
    `messages.REFUSALS.fields`. It is spelled `field` and not `campo` for a
    second reason: `campo`/`mensaje` are the WIRE keys of `WarningOut`, read by
    name in `api.ts`, and `routes/tenant.py` keeps the payload's spelling and the
    domain's apart on purpose.
    """
    if raw is None:
        return None
    value = unicodedata.normalize("NFC", raw)
    value = _INVISIBLE.sub("", value)
    value = " ".join(value.split())
    if not value:
        return None
    if len(value) > limite:
        raise InvalidProposal(
            refusal("proposal.too_long", locale, field=field_label(field, locale), limit=limite),
            code="proposal.too_long",
        )
    return value


def _entero(raw: object, *, field: str, minimo: int, maximo: int, locale: Locale) -> int | None:
    """Empty is None and NEVER zero.

    The same distinction that holds up the whole catalog: «the manufacturer does
    not publish the endurance» and «it flies zero minutes» are different things,
    and whoever reviews needs to know which of the two they are being told.

    `field` is a key — see `_clean`.
    """
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    try:
        n = int(str(raw).strip())
    except ValueError:
        raise InvalidProposal(
            refusal("proposal.not_an_integer", locale, field=field_label(field, locale)),
            code="proposal.not_an_integer",
        ) from None
    if not (minimo <= n <= maximo):
        raise InvalidProposal(
            refusal(
                "proposal.out_of_range",
                locale,
                field=field_label(field, locale),
                min=minimo,
                max=maximo,
            ),
            code="proposal.out_of_range",
        )
    return n


def clean_proposal(datos: dict[str, object], *, locale: Locale = DEFAULT_LOCALE) -> Proposal:
    """From the form to something storable, or an explained error.

    **`locale` carries a default and the route does not use it** (issue #226).
    The default is there for the test doubles that call this with a dict and
    nothing else, exactly as `enforce_*` carries one; what stops a route leaning
    on it is a sweep in `test_refusal_catalogue.py`, with its probe.
    """
    brand = _clean(str(datos.get("brand") or ""), field="brand", locale=locale)
    model = _clean(str(datos.get("model") or ""), field="model", locale=locale)
    if not brand:
        raise InvalidProposal(
            refusal("proposal.brand_required", locale), code="proposal.brand_required"
        )
    if not model:
        raise InvalidProposal(
            refusal("proposal.model_required", locale), code="proposal.model_required"
        )

    categoria = str(datos.get("category") or "").strip().upper()
    if categoria not in {c.value for c in EquipmentCategory}:
        raise InvalidProposal(
            refusal("proposal.unknown_category", locale), code="proposal.unknown_category"
        )

    peso = _entero(
        datos.get("weight_g"),
        field="weight",
        minimo=MIN_WEIGHT_G,
        maximo=MAX_WEIGHT_G,
        locale=locale,
    )
    if peso is None:
        raise InvalidProposal(
            refusal("proposal.weight_required", locale), code="proposal.weight_required"
        )

    clase = _clean(str(datos.get("eas_class") or ""), field="eas_class", limite=4, locale=locale)
    if clase:
        clase = clase.upper()
        if clase not in EAS_CLASSES:
            raise InvalidProposal(
                refusal("proposal.unknown_class", locale), code="proposal.unknown_class"
            )
    # A camera carries no class marking: accepting one would be storing a datum
    # that means nothing and that somebody will read as if it meant something.
    if clase and categoria not in {c.value for c in DRONE_CATEGORIES}:
        raise InvalidProposal(
            refusal("proposal.class_on_a_non_drone", locale),
            code="proposal.class_on_a_non_drone",
        )

    fuente = _clean(
        str(datos.get("source_url") or ""), field="source_url", limite=500, locale=locale
    )
    if not fuente:
        raise InvalidProposal(
            refusal("proposal.source_required", locale), code="proposal.source_required"
        )
    if not fuente.startswith(("http://", "https://")):
        raise InvalidProposal(
            refusal("proposal.source_not_a_link", locale),
            code="proposal.source_not_a_link",
        )

    return Proposal(
        brand=brand,
        model=model,
        category=categoria,
        weight_g=peso,
        eas_class=clase,
        has_camera=bool(datos.get("has_camera")),
        max_speed_ms=_entero(
            datos.get("max_speed_ms"), field="max_speed", minimo=1, maximo=200, locale=locale
        ),
        flight_time_min=_entero(
            datos.get("flight_time_min"), field="flight_time", minimo=1, maximo=600, locale=locale
        ),
        # The ceiling moves on its own with the calendar, and setting it by hand
        # guarantees that in three years it refuses a model that exists. `9999`
        # lets any real year through; the minimum catches the nonsense.
        year_released=_entero(
            datos.get("year_released"),
            field="year_released",
            minimo=1990,
            maximo=9999,
            locale=locale,
        ),
        source_url=fuente,
        notes=_clean(str(datos.get("notes") or ""), field="notes", limite=MAX_NOTES, locale=locale),
    )


# ────────────────────────────────── where the weight and the class come from ──


def normalize_eas_class(valor: str | None) -> str:
    """One and the same fact written two ways.

    The catalog stores `NULL` for an aircraft with no class marking; the
    inventory stores the string `LEGACY` for exactly the same thing, because
    there `NULL` means «not recorded», which is something else (see
    `Equipment.eas_class`). Comparing the two fields raw would say they differ
    whenever the model is legacy, and a `Mini 2` just picked from the catalog
    would come out marked as the user's datum. It is normalised to the
    inventory's form, which is the one that tells the three possible answers
    apart.
    """
    limpio = (valor or "").strip().upper()
    return limpio or "LEGACY"


def claims_a_class_label(eas_class: str | None) -> bool:
    """Whether this value ASSERTS that the unit carries a physical class label.

    `C0`..`C6` assert it; `LEGACY` and `NULL` assert nothing of that kind — the
    first says explicitly that it does not carry one and the second that it is
    not recorded. It is the only distinction that decides who has to answer the
    marking question, and that is why it lives here and not as an `if` in the
    route: the same sentence is needed by the provenance derivation, by the
    server's gate and by migration 0090's `CHECK`, which writes it in SQL.
    """
    return normalize_eas_class(eas_class) not in {"LEGACY", ""}


def resolve_specs_source(
    *,
    catalog_weight_g: int | None,
    catalog_eas_class: str | None,
    weight_g: int | None,
    eas_class: str | None,
    class_label_confirmed: bool,
) -> SpecSource:
    """`CATALOG` only if the two numbers the engine reads are STILL its own.

    Having picked a model from the catalog is not enough. The form invites the
    weight to be corrected —«verifica el peso real de tu unidad»— and it is right
    to: the permit engine looks at the aircraft that is going to fly, not at the
    brochure. But the moment that number is corrected it stops being a datum we
    have verified ourselves, even if the catalog row is still linked.

    That is why the provenance is DERIVED here and never accepted from the
    client: it is an assertion about our own verification work, and it cannot
    depend on what a form sends.

    With no catalog row the answer is `USER`, not `UNKNOWN`: it is perfectly well
    known who put the datum there. `UNKNOWN` is left for the rows predating
    migration 0055, where it really is not known — and since 0090 also for the
    class inherited from the catalog that nobody has confirmed, for the same
    reason: there is no record of who asserted that this unit carries the label.

    ## The edge: the class marking belongs to the UNIT (issue #232)

    `catalog_eas_class` describes the model's CURRENT production. A Mini 3 Pro of
    today leaves the factory with the C0 label on it; the SAME model bought before
    the certification does not carry one, and with no physical label it is not a
    C0 but an aircraft under the transitional regime. So a catalog row can NEVER
    back the assertion «this unit carries the label»: only somebody with the
    aircraft in front of them can look at that.

    Hence the parameter. And it is MANDATORY and without a default on purpose:
    `False` would silently make everybody's provenance disappear and `True` would
    leave the bug intact; with no default, every caller has to answer, which is
    exactly what the issue asked to happen.

    ### What was discarded, with what each option cost

    `specs_source` is ONE column per row, not per field, so a choice had to be
    made. The three real options:

    1. **The confirmed class degrades the whole row to `USER`.** It is what the
       issue suggested. It loses a true assertion —the weight IS still the one we
       verified— and replaces it with a warning that names «el peso de la
       aeronave» as unverified when it is verified. And since 14 of the catalog's
       69 rows carry a class —there were 18 when this was written; migration 0091
       nulled four on 2026-08-17 because their own source publishes none—, and
       they are precisely the drones people fly,
       `CATALOG` would be reserved for legacy models: the warning would end up
       everywhere, which is the warning nobody reads (`engine.py`).
    2. **Splitting `specs_source` into one column per field.** It answers a
       different question —where each number came from— and not the missing one,
       which is whether ANYBODY has looked at this unit. It also drags along the
       migration of `unverified_inputs` frozen in every `permit_requests` row, the
       engine, the dossier and six screens, in exchange for nothing new.
    3. **The confirmation is an assertion of OUR OWN with its date**
       (`equipment.class_label_confirmed_at`, the shape of `lead_time_verified`)
       and `specs_source` goes on meaning what it means. Chosen.

    The reason for the choice is the written rule: **`specs_source` asserts OUR
    verification**. Confirming a label is not our verification and it is not the
    catalog's either — it is a third fact, with another author and another date,
    and a new fact is stored as new data instead of by reinterpreting one that
    already meant something else. What was being asked of `specs_source` was not
    that it lie less: it was that it answer a question it was never asked.

    And the forbidden coexistence falls out of here on its own, with no extra
    `if`: with the answer demanded on the server, a «no» leaves
    `eas_class = LEGACY`, which no longer matches the catalog's class and
    therefore drops to `USER` down the usual line. The only way `CATALOG` can
    survive with a real class is for its owner to have said yes. 0090's `CHECK`
    imposes it against a direct write too, which is where the 0086 rows came from.
    """
    if catalog_weight_g is None:
        return SpecSource.USER
    if weight_g != catalog_weight_g:
        return SpecSource.USER
    if normalize_eas_class(eas_class) != normalize_eas_class(catalog_eas_class):
        return SpecSource.USER
    if claims_a_class_label(eas_class) and not class_label_confirmed:
        return SpecSource.UNKNOWN
    return SpecSource.CATALOG
