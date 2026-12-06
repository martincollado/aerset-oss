# SPDX-License-Identifier: AGPL-3.0-or-later
"""The eight sentences of a 402, in two languages and with the Spanish frozen.

Issue **#226**, appendix F5 of `docs/decisiones/i18n-dossier.md`. F5 measured
what the API answers with, by status code, and picked the 402 to move first for
a reason that is not its size: **its structure already travels apart from its
prose**. `QuotaExceeded.upgradable` rides in the problem+json and two React
islands read it to decide whether to paint the link to `/precios`, so no client
behaviour hangs off these words and translating them cannot break a screen. The
≈122 sentences of the 422 are the opposite — over half arrive as `str(e)` on a
`ValueError` with no code at all — and they are not touched.

## What this file asserts, and why each half is needed

1. **The Spanish did not move a byte.** `BASELINE` below is the eight sentences
   as they came out of the code before the catalogue existed, rendered with
   concrete values, transcribed from the state at HEAD and not from the new
   catalogue. Comparing the catalogue against itself would pass whatever it said.
2. **`QUOTA` is complete over `LOCALES`.** Stronger than what `CONSENT` is held
   to, and deliberately: a consent can honestly be missing in a language (the
   form is then not served in it), but a 402 is answered synchronously to
   whoever is looking at the screen. A locale the account screen offers and this
   registry does not carry is an English studio getting a Spanish refusal, which
   is the exact failure this block was written to remove.
3. **Every route passes the reader's language.** The `locale` keyword has a
   default so the sixty-odd doubles that construct a plan check by hand did not
   have to be rewritten; what stops a real caller leaning on that default is the
   sweep below, which walks the route tree and fails on an `enforce_*` with no
   `locale=`. It carries its probe, because a sweep whose query matches nothing
   is green for ever (#196).
4. **The placeholders survive translation.** Crossed by NAME and never by
   position: a translation reorders a sentence, and a dropped `{count}` produces
   a refusal that reads perfectly well and does not say what the cap is.

## What is deliberately NOT asserted

That the English carries no Spanish word. It carries three on purpose — the plan
names «Gratis», «Estudio» and «Productora», which are the same words the invoice
and the trial-end mail print (#175, #65) — and a detector tuned to ignore those
would be a detector tuned to ignore. What is asserted instead is the mechanical
half: no accented character and no inverted punctuation, which is what a
paragraph left untranslated would carry.
"""

from __future__ import annotations

import ast
import re
from dataclasses import fields
from pathlib import Path

import pytest
from test_comment_stripping import ROOT

from aerset_domain.entitlements import PLAN_INFO, check_feature, check_quota
from aerset_domain.enums import Plan
from aerset_domain.errors import QuotaExceeded
from aerset_domain.job_board import CANNOT_PUBLISH_YET
from aerset_domain.language import DEFAULT_LOCALE, LOCALES
from aerset_domain.messages import QUOTA, QuotaMessages, quota_messages

ROUTES = ROOT / "apps" / "api" / "src" / "aerset_api" / "routes"

#: The gates that answer a 402. Named rather than pattern-matched: `enforce_` is
#: a prefix somebody will reuse for something that is not a plan limit, and a
#: sweep that guesses accuses in false.
GATES = frozenset(
    {
        "enforce_quota",
        "enforce_shoot_quota",
        "enforce_feature",
        "enforce_job_posting",
        "enforce_storyboard",
        "enforce_agent_query",
    }
)

#: The eight sentences EXACTLY as the code answered them before the catalogue,
#: rendered with the values named beside each one. Transcribed from the state at
#: HEAD on 2026-08-21; this is the baseline, so it is never regenerated from the
#: catalogue. **Two of them moved by hand on 2026-09-09** (the pre-beta review,
#: #168 H11): `quota_reached` and `feature_not_included` printed the FIELD of
#: `Limits` — «permite 3 (portfolio_pieces)», «La función \'storyboards\'» — which
#: the review read as a broken product. The placeholders now take the human
#: noun from `QuotaMessages.resource_names`, and the baseline says so.
BASELINE: dict[str, str] = {
    "quota_reached": (
        "El plan Estudio permite 5 piezas en el portfolio. Mejora de plan para añadir más."
    ),
    "feature_not_included": "El plan Estudio no incluye las reglas de permiso propias.",
    # Without a plan to name (Community, #611). Written with the seam, not before it.
    "instance_cap_reached": "Esta instancia permite 5 piezas en el portfolio.",
    "instance_feature_off": "Esta instancia no incluye las reglas de permiso propias.",
    "job_posting_not_in_plan": (
        "Publicar en la bolsa entra en los planes Estudio y Productora. Postularte a "
        "cualquier anuncio es gratis en los cuatro planes, incluido Gratis."
    ),
    "storyboard_no_sketches": (
        "Tu plan incluye el storyboard, pero no la generación de bocetos. "
        "Mejora de plan para dibujarlos."
    ),
    "storyboard_ceiling": (
        "Has usado los 5.000 bocetos de este mes, que es el techo del plan Estudio. "
        "El contador se reinicia el día 1; si necesitas más de forma habitual, escríbenos."
    ),
    "storyboard_exhausted": (
        "Has usado los 30 bocetos de este mes. El contador se reinicia el día 1, "
        "y puedes mejorar de plan para tener más."
    ),
    "agent_ceiling": (
        "Has usado las 5.000 consultas al asistente de este mes, que es el techo del plan "
        "Estudio. No es un tope comercial —no hay plan por encima—: está para que un uso "
        "automatizado no se dispare sin que nadie lo vea. El contador se reinicia el día 1; "
        "si tu equipo necesita más de forma habitual, escríbenos y lo subimos."
    ),
    "agent_exhausted": (
        "Has usado las 100 consultas al asistente de este mes. "
        "El contador se reinicia el día 1, o puedes mejorar de plan."
    ),
}

#: The values `BASELINE` was rendered with, per field. They are arbitrary except
#: that the two ceiling sentences use a four-digit cap, which is the only place
#: the thousands separator is observable.
_RENDER = {
    "quota_reached": {"plan": "Estudio", "limit": 5, "resource": "piezas en el portfolio"},
    "feature_not_included": {"feature": "las reglas de permiso propias", "plan": "Estudio"},
    "instance_cap_reached": {"limit": 5, "resource": "piezas en el portfolio"},
    "instance_feature_off": {"feature": "las reglas de permiso propias"},
    "job_posting_not_in_plan": {},
    "storyboard_no_sketches": {},
    "storyboard_ceiling": {"count": "5.000", "plan": "Estudio"},
    "storyboard_exhausted": {"count": 30},
    "agent_ceiling": {"count": "5.000", "plan": "Estudio"},
    "agent_exhausted": {"count": 100},
}


def _sentences():
    """The fields that ARE sentences: `resource_names` is a table of nouns."""
    return [f for f in fields(QuotaMessages) if f.type == "str" or f.type is str]


# ---------------------------------------------------------------------------
# 1 · The Spanish did not move
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("field", sorted(BASELINE))
def test_the_spanish_sentence_is_the_one_it_always_was(field: str) -> None:
    """Byte for byte against a baseline written down BEFORE the catalogue existed."""
    template = getattr(quota_messages("es"), field)
    assert template.format(**_RENDER[field]) == BASELINE[field]


def test_the_baseline_covers_every_sentence() -> None:
    """A field added without a baseline entry is a sentence nobody froze."""
    # `resource_names` is a table of nouns, not a sentence: section 5 guards it.
    declared = {f.name for f in fields(QuotaMessages)} - {"thousands_separator", "resource_names"}
    assert declared == set(BASELINE), (
        "the 402 catalogue and its baseline disagree about which sentences exist; "
        "a new one needs its Spanish frozen here before it can ship"
    )
    assert set(_RENDER) == set(BASELINE)


def test_the_job_board_constant_is_the_catalogue_and_not_a_second_copy() -> None:
    """`CANNOT_PUBLISH_YET` is derived since #226 — see its comment for why."""
    assert quota_messages(DEFAULT_LOCALE).job_posting_not_in_plan == CANNOT_PUBLISH_YET


def test_the_two_pure_checks_still_answer_the_baseline() -> None:
    """Through the real functions, not just the templates.

    `check_quota` and `check_feature` are what a route actually calls, and they
    are where the plan's NAME gets interpolated. A template that matched while
    the call site had drifted would be a green test over a broken sentence.
    """
    plan = next(p for p in Plan if PLAN_INFO[p]["name"] == "Estudio")
    with pytest.raises(QuotaExceeded) as caught:
        check_quota(plan, "portfolio_pieces", 10_000, locale="es")
    assert "El plan Estudio permite" in str(caught.value)

    # FREE and not «Estudio» for the feature half: Estudio HAS custom rules, so
    # asking it would be asserting a sentence that never gets written.
    free = next(p for p in Plan if PLAN_INFO[p]["name"] == "Gratis")
    with pytest.raises(QuotaExceeded) as refused:
        check_feature(free, "custom_permit_rules", locale="en")
    assert str(refused.value) == "The Gratis plan does not include custom permit rules."


# ---------------------------------------------------------------------------
# 2 · Every language the product offers can refuse in its own words
# ---------------------------------------------------------------------------


def test_the_catalogue_covers_every_locale_the_product_serves() -> None:
    """Stronger than what the consent is held to — see this file's header."""
    assert set(QUOTA) == set(LOCALES), (
        "a locale is offered on the account screen and has no 402 copy behind it: "
        "that is an English studio getting a Spanish refusal, with nothing going red"
    )


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_no_sentence_is_empty(locale: str) -> None:
    copy = quota_messages(locale)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    blank = [f.name for f in _sentences() if not getattr(copy, f.name).strip()]
    assert not blank, f"{locale} has empty refusal copy: {blank}"


_PLACEHOLDER = re.compile(r"\{(\w+)\}")


@pytest.mark.parametrize("locale", sorted(set(LOCALES) - {DEFAULT_LOCALE}))
def test_the_placeholders_survive_the_translation(locale: str) -> None:
    """Crossed by NAME. A dropped `{count}` reads perfectly well and says nothing."""
    reference = quota_messages(DEFAULT_LOCALE)
    copy = quota_messages(locale)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    for f in _sentences():
        expected = set(_PLACEHOLDER.findall(getattr(reference, f.name)))
        found = set(_PLACEHOLDER.findall(getattr(copy, f.name)))
        assert found == expected, (
            f"{locale}.{f.name} lost or invented a placeholder: {expected} against {found}"
        )


def test_the_english_carries_no_untranslated_paragraph() -> None:
    """The mechanical half only. See the header for what is NOT asserted here."""
    marks = re.compile(r"[áéíóúÁÉÍÓÚñÑ¿¡]")
    copy = quota_messages("en")
    culprits = [f.name for f in _sentences() if marks.search(getattr(copy, f.name))]
    assert not culprits, f"English 402 copy still carries Spanish marks: {culprits}"


def test_the_thousands_separator_is_not_the_same_in_both() -> None:
    """`5.000` read by an English speaker is five. It is the one thing in a 402
    that really is language-dependent, and if the two ever coincide this is where
    somebody has to say so on purpose."""
    assert quota_messages("es").thousands_separator == "."
    assert quota_messages("en").thousands_separator == ","


# ---------------------------------------------------------------------------
# 3 · Nobody leans on the default
# ---------------------------------------------------------------------------


def _gates_without_a_locale(source: str) -> list[str]:
    """Calls to a plan gate that do not say what language to refuse in."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if name not in GATES:
            continue
        if not any(kw.arg == "locale" for kw in node.keywords):
            found.append(f"{name}:{node.lineno}")
    return found


def test_every_route_says_what_language_to_refuse_in() -> None:
    culprits: dict[str, list[str]] = {}
    for path in sorted(ROUTES.rglob("*.py")):
        missing = _gates_without_a_locale(path.read_text(encoding="utf-8"))
        if missing:
            culprits[str(path.relative_to(ROOT))] = missing
    assert not culprits, (
        f"these plan gates fall back to {DEFAULT_LOCALE} instead of answering in the "
        f"reader's language: {culprits}. Pass `locale=principal.locale`"
    )


def test_the_sweep_bites() -> None:
    """A sweep that matches nothing is green for ever (#196)."""
    assert _gates_without_a_locale(
        "await enforce_quota(session, principal.tenant_id, 'projects')\n"
    ) == ["enforce_quota:1"]
    assert not _gates_without_a_locale(
        "await enforce_quota(session, principal.tenant_id, 'projects', locale=principal.locale)\n"
    )


def test_the_gate_list_names_functions_that_exist() -> None:
    """A gate renamed and not updated here would empty the sweep in silence."""
    tenancy = (ROOT / "apps" / "api" / "src" / "aerset_api" / "tenancy.py").read_text(
        encoding="utf-8"
    )
    defined = {
        node.name
        for node in ast.walk(ast.parse(tenancy))
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef)
    }
    assert defined >= GATES, f"gates that no longer exist: {sorted(GATES - defined)}"


def test_no_route_still_writes_a_refusal_by_hand() -> None:
    """A 402 raised with a literal is a ninth sentence nobody translated.

    Textual and therefore blind to a sentence built from variables — which is
    what `tenancy.py` does, on purpose, from the catalogue. What it catches is
    the cheap way of adding one: a new route with its own Spanish string.
    """
    culprits = []
    for path in [
        *sorted(ROUTES.rglob("*.py")),
        Path(ROOT / "apps/api/src/aerset_api/tenancy.py"),
    ]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", "") or getattr(node.func, "attr", "")
            if name != "QuotaExceeded":
                continue
            if node.args and isinstance(node.args[0], ast.Constant):
                culprits.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not culprits, (
        f"these 402s carry a literal instead of a sentence from the catalogue: {culprits}"
    )


# ---------------------------------------------------------------------------
# 5 · Every limit has a human name, in both languages (2026-09-09, #168 H11)
# ---------------------------------------------------------------------------


def test_every_limit_has_a_human_name_in_every_locale() -> None:
    """A field of `Limits` without a name falls back to its identifier — which
    is exactly the sentence the pre-beta review refused. So the catalogue has to
    name every field, in every locale, singular and plural, and the name must
    not BE the identifier.
    """
    from dataclasses import fields

    from aerset_domain.entitlements import Limits
    from aerset_domain.messages import quota_messages

    for locale in ("es", "en"):
        names = quota_messages(locale).resource_names
        for field in fields(Limits):
            assert field.name in names, f"{locale}: {field.name} has no human name"
            singular, plural = names[field.name]
            # «projects» is both the English noun and the identifier, so what is
            # refused is code, not coincidence: an underscore, or an empty word.
            for noun in (singular, plural):
                assert noun.strip(), f"{locale}: {field.name} has an empty name"
                assert "_" not in noun, f"{locale}: {field.name} → {noun!r} reads as code"
