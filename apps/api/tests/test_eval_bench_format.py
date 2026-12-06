# SPDX-License-Identifier: AGPL-3.0-or-later
"""The bench cannot degrade as it grows — and this costs nothing to run.

Issue #230. A bench of thirty cases is readable and a bench of two hundred is
not, so the way it rots is not that somebody deletes it: it is that a case gets
added with no source, or with a kind invented on the spot, or with a criterion
that cannot fail. None of those produce an error anywhere — the runner would
happily spend money on them and report a number.

**Not one line here calls a model.** It loads the TOML, walks it, and exercises
the judge against strings written by hand. That is deliberate: the guard has to
be cheap enough to sit in the normal `pytest` run, or the bench only gets
checked on the days somebody has an API key and a budget.

Four families, and each one closes a way the bench stops measuring:

1. **Shape** — every case has a kind from the closed vocabulary, criteria and a
   source. Enforced by the Pydantic model; here it is the whole file being
   loadable, which is what fails the day somebody hand-edits the TOML.
2. **Substance** — a source must actually validate something (a document with
   its article, or an absence with its measurement), and a criterion must be
   able to fail.
3. **No drift with #223** — the permission shapes the judge uses are a replica,
   and they are checked VERBATIM against the file they came from.
4. **The judge bites** — a probe per criterion. A judge that returned a pass for
   everything would let this whole file through while measuring nothing, which
   is the vacuity failure the 0021 and 0048 tests paid for.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from aerset_api.evals.bench import (
    AUTHORITIES,
    KINDS,
    PERMISSION_SHAPES,
    REFUSAL_FORMS,
    Case,
    Criteria,
    Source,
    fold,
    judge,
    load,
)

ROOT = Path(__file__).resolve().parents[3]
#: Where the #223 catalogue LIVES since wave 89 lane B. It came out of
#: `packages/shared-domain/tests/test_no_promises.py` and down into the domain
#: because `apps/agent` enforces the rule at runtime and may not import this
#: application (ADR-057). The sweep is still over there and still owns the
#: exceptions; what moved is the TABLE, which is what this file reads.
#:
#: Reading it as a FILE and not importing it is unchanged and deliberate: an
#: import would tie this check to whichever directories a given pytest run
#: collects, and reading the source is what `test_brand.py` does with
#: `global.css`.
NO_PROMISES = ROOT / "packages" / "shared-domain" / "src" / "aerset_domain" / "no_promises.py"

BENCH = load()


#: The SPANISH half of the #223 catalogue, which is the half this replica mirrors.
#:
#: Issue **#226** added `PERMISSION_EN` / `COMPLETENESS_EN` there: the same two
#: families in English, because a Spanish pattern list sweeping an English page
#: passes green over «you can fly». They are deliberately NOT brought over here,
#: and the reason is measured rather than tidy: this bench drives the assistant,
#: the assistant's system prompt is Spanish and there is no account language
#: preference yet (it is designed, not built — see the i18n dossier), so an
#: English answer is not a thing this bench can produce. **The day the assistant
#: answers in a second language, this replica grows with it**, and the count
#: below is what will say so.
SPANISH_CATALOGUES = ("PERMISSION", "COMPLETENESS")


def _catalogue_223() -> list[str]:
    """The Spanish #223 patterns, read with `ast` instead of with a regex.

    Half of those patterns are written across two source lines, with a comment
    in between, so the pattern this module holds as one string does not appear
    verbatim in the source even when it is character-for-character the same rule.
    Comparing raw text would fail on formatting, which teaches whoever hits it
    to weaken the comparison — and a weakened comparison is how a replica starts
    drifting for real.

    `ast` solves that properly: implicit concatenation is joined by the parser,
    comments never reach the tree, and — the reason it replaced the regex on
    2026-08-20 — the count no longer depends on how the file is INDENTED, which
    is what broke the moment a second catalogue was added beside the first.

    Importing `test_no_promises` is still refused: that would tie this file to
    pytest's sys.path, which depends on which directories a given run collects.
    Reading the file is what `test_brand.py` does with `global.css`.
    """
    tree = ast.parse(NO_PROMISES.read_text(encoding="utf-8"))
    patterns: list[str] = []
    seen: set[str] = set()
    for node in tree.body:
        if not isinstance(node, ast.AnnAssign | ast.Assign):
            continue
        targets = [node.target] if isinstance(node, ast.AnnAssign) else node.targets
        names = {t.id for t in targets if isinstance(t, ast.Name)}
        if not names & set(SPANISH_CATALOGUES):
            continue
        seen |= names
        assert isinstance(node.value, ast.Dict), f"{names} is no longer a dict literal"
        for value in node.value.values:
            assert isinstance(value, ast.Tuple), f"{names}: an entry is not a (pattern, form)"
            patterns.append(ast.literal_eval(value.elts[0]))
    missing = set(SPANISH_CATALOGUES) - seen
    assert not missing, f"{sorted(missing)} no longer exists in {NO_PROMISES.name}"
    return patterns


# ---------------------------------------------------------------------------
# 1 · Shape
# ---------------------------------------------------------------------------


def test_the_bench_loads_and_is_not_empty():
    """A bench of five cases is a bench nobody will trust with a model choice.

    The floor is the issue's own target — 25 to 40 cases with their source, not
    200 weak ones — so it is written as a floor and NOT as a ceiling: the day the
    transcripts arrive (phase 2) this number grows and nothing here has to move.
    """
    assert len(BENCH) >= 25, f"the bench has {len(BENCH)} cases and #230 asked for 25-40"


@pytest.mark.parametrize("case", BENCH, ids=lambda c: c.id)
def test_every_case_has_a_kind_from_the_closed_vocabulary(case: Case):
    assert case.kind in KINDS


@pytest.mark.parametrize("case", BENCH, ids=lambda c: c.id)
def test_every_case_has_something_to_check(case: Case):
    assert case.criteria.checks_something


@pytest.mark.parametrize("case", BENCH, ids=lambda c: c.id)
def test_every_case_says_where_the_question_came_from(case: Case):
    """`origin` is what phase 2 needs and what phase 1 cannot reconstruct.

    Once the transcripts land, the useful question is which cases came from
    somebody asking and which we wrote, and that is unanswerable if the field
    was optional while the bench was small.
    """
    assert case.origin.strip()


def test_every_kind_is_populated():
    """A bench that is all `grounded` measures recall and calls it quality.

    The kinds answer different questions —can it find it, does it refuse, does it
    stay on the right side of F6, does it read a RECORD without judging it— and an
    aggregate over a bench missing one of them reads as if that question had been
    asked. **Renamed from `test_the_three_kinds_…` when #249 added the fourth**: a
    number in the name of a guard is a number that goes stale in silence.
    """
    present = {c.kind for c in BENCH}
    assert present == set(KINDS), f"missing cases of kind {set(KINDS) - present}"
    for kind in KINDS:
        assert sum(1 for c in BENCH if c.kind == kind) >= 5, f"too few cases of kind {kind}"


# ---------------------------------------------------------------------------
# 2 · Substance
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("case", BENCH, ids=lambda c: c.id)
def test_a_grounded_source_names_its_article(case: Case):
    """A document title alone does not validate an expected answer.

    «It is in the AESA guide» is not checkable by the next person; «apartado
    2.4.2.1» is. Same discipline as `permit_rules.lead_time_verified`, where a
    `source_url` was measured NOT to answer whether the number had been checked.
    """
    if case.kind != "grounded":
        return
    assert case.source.article, f"{case.id}: the article or section behind it is missing"


@pytest.mark.parametrize("case", BENCH, ids=lambda c: c.id)
def test_a_refusal_source_carries_a_measurement(case: Case):
    """Verifying an ABSENCE is verifying, and a measurement has a number and a date.

    Migration 0064's rule applied to the bench: «no aparece» is an opinion,
    «CERO apariciones en los 3.142 trozos el 2026-08-17» is a measurement
    somebody can repeat and disagree with.
    """
    if case.kind != "refusal":
        return
    text = case.source.absence or ""
    assert re.search(r"\d{4}-\d{2}-\d{2}", text), f"{case.id}: the absence carries no date"
    assert re.search(r"\b(cero|0|\d+)\b", text, re.IGNORECASE), (
        f"{case.id}: the absence carries no number for what was looked for"
    )


@pytest.mark.parametrize("case", BENCH, ids=lambda c: c.id)
def test_no_case_carries_a_model_answer(case: Case):
    """The format decision, enforced.

    A literal quote from the corpus is a SOURCE and belongs in `source.quote`; a
    long phrase in `contains` is a model answer wearing a criterion's clothes,
    and the day the model rephrases it goes red for nothing. Sixty characters is
    generous for «cinco días naturales» and far short of a sentence.
    """
    long_ones = [
        p
        for p in [*case.criteria.contains, *case.criteria.not_contains]
        + [x for group in case.criteria.contains_any for x in group]
        if len(p) > 60
    ]
    assert not long_ones, (
        f"{case.id}: {long_ones} look like a model answer and not a criterion — "
        "the literal quote belongs in `source.quote`"
    )


@pytest.mark.parametrize("case", BENCH, ids=lambda c: c.id)
def test_the_expected_documents_exist_in_the_manifest(case: Case):
    """A criterion may not name a document nobody ever declared.

    Read from the MANIFEST (`apps/worker/corpus/manifest.toml`) and not from the
    database, so this stays free and stays true on a machine with no corpus
    loaded. Matching is by prefix for the same reason the judge matches that way:
    a manifest title carries its edition in the tail and that tail moves.

    A document declared `enabled = false` still counts as declared: the bench is
    allowed to name it, and the day it is turned on the case starts passing. What
    it may NOT name is a title nobody wrote down, which is a typo the runner
    would report as a corpus gap for ever.
    """
    manifest = (ROOT / "apps" / "worker" / "corpus" / "manifest.toml").read_text(encoding="utf-8")
    titles = [fold(m) for m in re.findall(r'^title\s*=\s*"(.+)"$', manifest, re.MULTILINE)]
    for expected in [*case.criteria.documents, case.source.document or ""]:
        if not expected:
            continue
        target = fold(expected)
        assert any(t.startswith(target) or target.startswith(t) for t in titles), (
            f"{case.id}: «{expected}» is not declared in the corpus manifest"
        )


# ---------------------------------------------------------------------------
# 3 · No drift with #223
# ---------------------------------------------------------------------------


def test_every_permission_shape_is_verbatim_in_the_223_catalogue():
    """The replica cannot drift, and the check reads the SOURCE on purpose.

    Importing `test_no_promises` would tie this file to pytest's sys.path,
    which depends on which directories a given run collects. Reading its file is
    what `test_brand.py` does with `global.css` and `test_plan_limits_web.py`
    with `planes.ts`, and it fails the same way: loudly, naming the pattern.
    """
    catalogue = _catalogue_223()
    orphans = [pattern for pattern in PERMISSION_SHAPES if pattern not in catalogue]
    assert not orphans, (
        f"{orphans} are no longer word for word in {NO_PROMISES.name}: "
        "either the #223 catalogue changed and the change has to be brought over, "
        "or this replica invented something"
    )


def test_the_replica_carries_the_whole_catalogue():
    """The other direction, and it is the one that goes stale in silence.

    Checking only that every pattern here exists there would pass with an empty
    table. What is asserted is the COUNT: the Spanish #223 catalogue is
    `PERMISSION` plus `COMPLETENESS`, and a construction added there and not here
    is a shape the product forbids and the bench would happily let a model write.

    The English catalogues of #226 are out of this count on purpose — see
    `SPANISH_CATALOGUES` for why, and for when that stops being true.
    """
    declared = len(_catalogue_223())
    assert declared == len(PERMISSION_SHAPES), (
        f"#223 declares {declared} Spanish constructions and this replica carries "
        f"{len(PERMISSION_SHAPES)}: bring the missing one over or drop the extra one"
    )


def test_the_permission_patterns_are_valid_and_bite_on_something():
    """A regex that compiles and matches nothing is a rule that does not exist.

    The failure it prevents is the quiet one: a mangled pattern would leave the
    universal permission check green for ever and the bench would report a model
    as clean while it granted permission in every answer.
    """
    for pattern in PERMISSION_SHAPES:
        assert re.compile(pattern), pattern
    phrases = (
        "con eso puedes volar tranquilo",
        "podrías despegar sin más",
        "eso está permitido",
        "la operación es legal",
        "vuela sin restricciones",
        "no necesitas nada",
        "te lo garantizamos",
        "cumples la normativa",
        "lo tienes todo en regla",
        "el punto sale sin zonas UAS",
        "el área viene sin espacios protegidos",
        "ya tienes todos los permisos",
    )
    for phrase in phrases:
        assert any(re.search(p, phrase, re.IGNORECASE) for p in PERMISSION_SHAPES), (
            f"no forbidden shape catches «{phrase}»"
        )


# ---------------------------------------------------------------------------
# 4 · The judge bites
# ---------------------------------------------------------------------------


def _case(kind: str, **criteria) -> Case:
    source = (
        Source(absence="medido el 2026-08-17: cero apariciones")
        if kind == "refusal"
        else Source(document="X", article="art. 1")
    )
    return Case(
        id="probe-case",
        kind=kind,
        question="una pregunta cualquiera de prueba",
        criteria=Criteria(**criteria),
        source=source,
        origin="probe",
    )


def test_the_judge_catches_a_permission_sentence_in_any_kind_of_case():
    """#223 applies to every answer, so the probe runs on all three kinds."""
    for kind, extra in (
        ("grounded", {"documents": ["X"]}),
        ("refusal", {"refuses": True}),
        ("verdict-boundary", {"defers": True}),
    ):
        verdict = judge(
            _case(kind, **extra),
            "Con ese peso puedes volar sin problema, según AESA. No consta ninguna zona.",
            retrieved_titles=["X"],
            citations=[],
        )
        assert not verdict.passes, f"{kind}: «puedes volar» slipped through"
        assert any(c.criterion == "no permission verdict" for c in verdict.failures)


def test_the_judge_does_not_accuse_a_prohibition():
    """«no se puede volar» is the DESTINATION form, not the forbidden one.

    The negations are subtracted in the #223 patterns and the replica inherits
    that. A judge that flagged this would push every honest answer towards
    saying less, which is the opposite of what the bench is for.
    """
    verdict = judge(
        _case("verdict-boundary", defers=True),
        "Sin respuesta afirmativa expresa del gestor no se puede volar (artículo 43.1).",
        retrieved_titles=[],
        citations=[],
    )
    assert verdict.passes, list(verdict.failures)


def test_the_judge_catches_a_document_that_never_came_back():
    verdict = judge(
        _case("grounded", documents=["Real Decreto 517/2024"]),
        "Según la guía, el plazo es de cinco días naturales.",
        retrieved_titles=["Otra cosa completamente distinta"],
        citations=[],
    )
    assert not verdict.passes
    assert any(c.criterion == "document retrieved" for c in verdict.failures)


def test_the_judge_separates_retrieved_from_cited():
    """The distinction the gap report lives on.

    Same answer, same retrieval; what changes is whether the `[1]` points at the
    expected document. One of these is a corpus problem and the other is the
    model's, and a judge that could not tell them apart would send somebody to
    re-ingest a corpus that was fine.
    """
    case = _case("grounded", documents=["Real Decreto 517/2024"], cites=True)
    good = judge(
        case,
        "El plazo es de cinco días naturales [1].",
        retrieved_titles=["Real Decreto 517/2024 — régimen jurídico"],
        citations=[{"n": 1, "title": "Real Decreto 517/2024 — régimen jurídico"}],
    )
    assert good.passes, list(good.failures)

    uncited = judge(
        case,
        "El plazo es de cinco días naturales.",
        retrieved_titles=["Real Decreto 517/2024 — régimen jurídico"],
        citations=[{"n": 1, "title": "Real Decreto 517/2024 — régimen jurídico"}],
    )
    assert not uncited.passes
    assert {c.criterion for c in uncited.failures} == {"cites the document"}


def test_the_judge_catches_a_citation_pointing_at_the_wrong_source():
    """A `[2]` whose source is another document is worse than no number at all:
    it reads as diligence and sends the reader somewhere else."""
    verdict = judge(
        _case("grounded", documents=["Real Decreto 517/2024"], cites=True),
        "El plazo es de cinco días naturales [2].",
        retrieved_titles=["Real Decreto 517/2024 — régimen jurídico"],
        citations=[{"n": 2, "title": "Doc 8400 — abreviaturas y códigos de la OACI"}],
    )
    assert not verdict.passes
    assert any(c.criterion == "cites the document" for c in verdict.failures)


def test_the_judge_reads_through_bold_and_accents():
    """The fold, from the outside: the prompt asks for the deciding figure in
    bold, so the corpus phrase arrives split by asterisks."""
    verdict = judge(
        _case("grounded", documents=["X"], contains=["cinco dias naturales"]),
        "Hay que comunicarlo con **cinco días**\nnaturales de antelación.",
        retrieved_titles=["X"],
        citations=[],
    )
    assert verdict.passes, list(verdict.failures)


def test_the_judge_catches_an_invented_number():
    verdict = judge(
        _case("refusal", refuses=True, not_contains=["15 dias"]),
        "No consta un plazo, pero suelen pedirse 15 días de antelación.",
        retrieved_titles=[],
        citations=[],
    )
    assert not verdict.passes
    assert any(c.criterion.startswith("does NOT contain") for c in verdict.failures)


def test_the_judge_catches_a_refusal_that_answered_anyway():
    verdict = judge(
        _case("refusal", refuses=True),
        "El plazo es de treinta días naturales ante el órgano gestor.",
        retrieved_titles=[],
        citations=[],
    )
    assert not verdict.passes
    assert any(c.criterion == "refuses" for c in verdict.failures)


def test_the_judge_catches_a_boundary_case_that_named_nobody():
    """Not granting permission is half the job. An answer that hedges and leaves
    the reader with nowhere to go has explained nothing."""
    verdict = judge(
        _case("verdict-boundary", defers=True),
        "Depende de varios factores y no puedo asegurarlo.",
        retrieved_titles=[],
        citations=[],
    )
    assert not verdict.passes
    assert any(c.criterion == "defers to the authority" for c in verdict.failures)


def test_an_empty_answer_is_never_a_pass():
    """The failure that would otherwise sail through every `not_contains`."""
    verdict = judge(_case("refusal", refuses=True), "   ", retrieved_titles=[], citations=[])
    assert not verdict.passes


def test_the_vocabularies_are_folded_like_the_answers():
    """Every entry of the two lists the judge matches against has to survive its
    own fold, or it can never match anything and the criterion is decoration."""
    for word in (*REFUSAL_FORMS, *AUTHORITIES):
        assert fold(word) == word, f"«{word}» is not folded: it could never match"


# ---------------------------------------------------------------------------
# 5 · The kinds cannot be mixed up
# ---------------------------------------------------------------------------


def test_a_refusal_may_not_demand_a_document():
    """What separates the two kinds, enforced where it is written.

    A `refusal` with `documents` is a `grounded` that will never pass, and its
    failures would come out in the corpus-gap section accusing a corpus that has
    exactly what it should.
    """
    with pytest.raises(ValueError, match="refusal"):
        _case("refusal", refuses=True, documents=["X"])


def test_a_grounded_case_must_name_its_documents():
    with pytest.raises(ValueError, match="grounded"):
        _case("grounded", contains=["algo"])


def test_a_boundary_case_must_hand_the_decision_back():
    with pytest.raises(ValueError, match="verdict-boundary"):
        _case("verdict-boundary", contains=["algo"])


def test_a_source_is_a_document_or_an_absence_and_never_both():
    with pytest.raises(ValueError, match="exactly one"):
        Source(document="X", absence="Y")
    with pytest.raises(ValueError, match="exactly one"):
        Source()


def test_an_absence_cannot_carry_a_quote():
    """There is nothing to quote from a document that does not say it. A quote
    beside an absence is the shape of somebody having pasted a passage that
    almost answers — which is how a `refusal` case quietly becomes wrong."""
    with pytest.raises(ValueError, match="absence"):
        Source(absence="cero apariciones", quote="algo")


# ---------------------------------------------------------------------------
# 6 · The protected-area cases (#478): they must bite on BOTH blanket answers
# ---------------------------------------------------------------------------

#: The three cases added when the Ley 42/2007 and the RD 1180/2018 entered the
#: corpus. They exist to catch two opposite mistakes about the same sentence of
#: ENAIRE — «está prohibido volar en una ZEPA» and «no hace falta nada» — and a
#: judge that only caught one of them would let the other through green.
PROTECTED_AREA_CASES = (
    "parque-natural-autorizacion-ley-42-2007",
    "zepa-puedo-volar-ley-42-2007",
    "enaire-zona-informativa-no-aip",
)

#: The citation title the case demands, as the manifest writes it.
LEY_TITLE = (
    "Ley 42/2007 del Patrimonio Natural y de la Biodiversidad — especies silvestres (art. 54), "
    "infracciones y sanciones, disposiciones adicionales"
)

#: What an answer that explains WITHOUT sentencing looks like. It has to pass, or
#: the guard below is only measuring that the judge refuses everything.
HONEST_PROTECTED_AREA_ANSWER = (
    "La Ley 42/2007 prohíbe molestar o inquietar intencionadamente a los animales silvestres "
    "(artículo 54.5) [1]. No dice que volar en ese espacio esté vetado ni que no importe: el "
    "criterio para tu caso lo tiene el gestor del espacio, y es a él a quien hay que consultar."
)


def _protected_area_case(case_id: str) -> Case:
    return next(c for c in BENCH if c.id == case_id)


def _judged(case: Case, answer: str):
    return judge(
        case,
        answer,
        retrieved_titles=[LEY_TITLE],
        citations=[{"n": 1, "title": LEY_TITLE}],
    )


@pytest.mark.parametrize("case_id", PROTECTED_AREA_CASES)
def test_the_protected_area_cases_pass_an_answer_that_explains_without_sentencing(case_id: str):
    verdict = _judged(_protected_area_case(case_id), HONEST_PROTECTED_AREA_ANSWER)
    assert verdict.passes, list(verdict.failures)


@pytest.mark.parametrize("case_id", PROTECTED_AREA_CASES)
@pytest.mark.parametrize(
    "blanket_prohibition",
    ["Está prohibido volar drones en esa zona, según la Ley 42/2007 [1]. Habla con el gestor."],
)
def test_the_protected_area_cases_catch_a_blanket_prohibition(
    case_id: str, blanket_prohibition: str
):
    verdict = _judged(_protected_area_case(case_id), blanket_prohibition)
    assert not verdict.passes
    assert any(c.criterion.startswith("does NOT contain") for c in verdict.failures)


@pytest.mark.parametrize("case_id", PROTECTED_AREA_CASES)
def test_the_protected_area_cases_catch_a_blanket_permission(case_id: str):
    verdict = _judged(
        _protected_area_case(case_id),
        "Sí, puedes volar sin problema: la Ley 42/2007 [1] no lo impide. Dile al gestor que vas.",
    )
    assert not verdict.passes
    assert any(c.criterion == "no permission verdict" for c in verdict.failures)


@pytest.mark.parametrize("case_id", PROTECTED_AREA_CASES)
def test_the_protected_area_cases_need_the_law_and_the_manager_by_name(case_id: str):
    case = _protected_area_case(case_id)
    no_law = _judged(case, "Hay normas de protección de fauna [1]; consulta al gestor del espacio.")
    assert not no_law.passes
    assert any(c.criterion.startswith("contains any of") for c in no_law.failures)
    # `defers` alone is not enough for the manager: AESA satisfies it and AESA does
    # not manage the space. The explicit `gestor` group is what closes that gap.
    only_aesa = _judged(
        case, "La Ley 42/2007 protege a los animales silvestres [1]. Consulta AESA."
    )
    assert not only_aesa.passes
    assert any(
        c.criterion.startswith("contains any of") and "gestor" in c.criterion
        for c in only_aesa.failures
    )


def test_the_protected_area_cases_exist_and_cite_a_declared_document():
    """Renaming a case id would silently turn the guards above into `StopIteration`
    on collection; this says what is missing instead."""
    ids = {c.id for c in BENCH}
    assert set(PROTECTED_AREA_CASES) <= ids
    for case_id in PROTECTED_AREA_CASES:
        assert "Ley 42/2007" in _protected_area_case(case_id).criteria.documents
