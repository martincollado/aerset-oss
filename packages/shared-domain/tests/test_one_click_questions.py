# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two one-click questions: the vocabulary, in ALL THREE places (issue #177).

The same pair of lists is written three times, and not by carelessness — each
copy is where it has to be and none of them can import the others:

1. `aerset_domain/preguntas.py`, which is the policy and the front door.
2. `apps/web/src/lib/preguntas.ts`, because an Astro template cannot import from
   Python.
3. The `CHECK` of migration **0084**, because a migration does not import from
   the domain: the domain changes and that migration has to keep applying the
   same way over a database that already ran it.

What hurts if they drift apart is not the same in each direction, and that is why
all three are crossed and not two:

- **Screen against domain**: a button we paint and the API rejects with a 422 —
  the user presses what we showed them and nothing happens.
- **Domain against migration**: an `INSERT` the database rejects with a
  constraint error, i.e. a 500 on a form that is OPTIONAL.
- **And the WORDING**, which is not cosmetic: what somebody answered is defined
  by the question they read. A paraphrase on the screen turns two answers into
  two different measurements summed in the same column.

Same discipline as `test_document_kinds.py` (three places) and
`test_van_westendorp_survey.py` (the copy against the screen).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from test_comment_stripping import strip_comments

from aerset_domain.preguntas import (
    COMENTARIOS,
    DIAS_DE_USO_REAL,
    ENUNCIADOS,
    FUNDADORES,
    LARGO_MAXIMO_COMENTARIO,
    OPCIONES,
    SEAN_ELLIS,
    RespuestaInvalida,
    revisar,
)

#: `packages/shared-domain/tests/` → repository root.
ROOT = Path(__file__).resolve().parents[3]
LIB_WEB = ROOT / "apps" / "web" / "src" / "lib" / "preguntas.ts"
MIGRATION = ROOT / "apps" / "api" / "alembic" / "versions" / "0084_dos_preguntas_de_un_clic.py"
COMPONENTE = ROOT / "apps" / "web" / "src" / "components" / "PreguntaDeUnClic.astro"


def _source(path: Path) -> str:
    assert path.exists(), (
        f"{path.name} has moved. Update the path here — this cross-check is what "
        "stops the three copies of the vocabulary drifting apart in silence."
    )
    return path.read_text(encoding="utf-8")


def _vocabulary_of_the_migration() -> dict[str, tuple[str, ...]]:
    """0084's `_VOCABULARIO` dictionary, read from the tree.

    It is read with `ast` and not with an `in`: what has to be checked is the
    WHOLE set, in both directions. With a substring search, an option the
    migration accepts and the domain no longer offers would go unnoticed — and
    that is exactly the one that leaves old rows with a value nobody knows how to
    read.
    """
    tree = ast.parse(_source(MIGRATION))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "_VOCABULARIO" for t in node.targets
        ):
            return ast.literal_eval(node.value)
    pytest.fail("0084 no longer declares `_VOCABULARIO`: the `CHECK` is written somewhere else.")


# --- The three places say the same thing --------------------------------------


def test_the_migration_accepts_exactly_what_the_domain_offers():
    """In BOTH directions: not one option too many, not one too few."""
    migration = _vocabulary_of_the_migration()
    assert set(migration) == set(OPCIONES), (
        "the questions in 0084 and the ones in the domain are not the same"
    )
    for question, options in OPCIONES.items():
        assert set(migration[question]) == set(options), (
            f"«{question}»: the CHECK in 0084 and `OPCIONES` do not match. "
            "An option the database rejects is a 422 for clicking what we painted; "
            "one the database accepts and nobody offers is a row nobody will know how "
            "to read."
        )


def test_the_screen_offers_the_same_values_as_the_domain():
    """The VALUES are what travels and what the database checks."""
    source = _source(LIB_WEB)
    for question, options in OPCIONES.items():
        assert f"'{question}'" in source, f"the web does not know the question {question!r}"
        for value in options:
            assert f"'{value}'" in source, f"option {value!r} of {question} is missing"


def test_the_screen_asks_the_questions_in_the_studys_words():
    """The wording and every label, verbatim: they define what was answered."""
    source = _source(LIB_WEB)
    for question, enunciado in ENUNCIADOS.items():
        assert enunciado in source, f"the wording of {question} is missing: «{enunciado}»"
    for options in OPCIONES.values():
        for label in options.values():
            assert label in source, f"the label «{label}» is missing"
    for text in COMENTARIOS.values():
        assert text in source, f"the label of the free-text field is missing: «{text}»"


def test_the_two_questions_of_the_issue_and_not_one_more():
    """A third question is not added without going through here, nor through 0084."""
    assert set(ENUNCIADOS) == {FUNDADORES, SEAN_ELLIS}
    assert set(OPCIONES) == set(ENUNCIADOS) == set(COMENTARIOS)


def test_the_options_are_the_ones_the_issue_writes():
    """The four of «¿qué te frenó?» and the three of Sean Ellis, in their order.

    Written by hand here and not derived: it is what makes changing one a
    conversation in a diff and not a rename that goes unnoticed.
    """
    assert list(OPCIONES[FUNDADORES].values()) == [
        "Es caro para lo que lo usaría",
        "No me fío todavía / muy nuevo",
        "Me falta una función que necesito",
        "Lo estoy pensando",
    ]
    assert list(OPCIONES[SEAN_ELLIS].values()) == [
        "Muy decepcionado",
        "Algo decepcionado",
        "No mucho",
    ]


# --- What the screen CANNOT do ------------------------------------------------


def _marcado(path: Path) -> str:
    """The component's HTML, WITHOUT its prose.

    The signal below is textual, and this component's header explains —as it
    should— why it carries no `required`. Without stripping the comments, the test
    accuses the file for saying exactly the right thing: it is the trap that
    already cost `test_island_inside_a_form.py` with `CamposVolar`. The
    one that strips them is `test_comment_stripping.py`, a single one for the nine
    sweeps since #214.
    """
    source = _source(path)
    # The whole frontmatter (imports, types and the component's docstring).
    body = source.split("---", 2)[-1]
    return strip_comments(body)


def test_the_form_carries_no_required_and_blocks_nothing():
    """This repository's written rule, checked where the HTML is written.

    Native validation blocks the WHOLE form and without saying anything — it
    already cost the MIR's 24 fields. Here it would also be absurd: not answering
    is a valid answer and it is the one stored as a close.
    """
    source = _marcado(COMPONENTE)
    assert "required" not in source, (
        "the question form has gained a `required`: that blocks the whole submission "
        "in silence, and here not answering is a legitimate answer"
    )


def test_closing_is_a_submit_and_not_a_link():
    """Closing IS RECORDED, so it cannot be a `GET`.

    A link is followed on its own by any mailbox scanner, and here that would
    spend somebody's single chance to answer — the asymmetry the waiting list
    (#155) already wrote down, on the side that does not recover.
    """
    source = _source(COMPONENTE)
    assert 'value="cerrar"' in source and "submit" in source, (
        "«Ahora no» has to be a submit button of the same form"
    )


# --- The front door -----------------------------------------------------------


def test_closing_without_answering_is_a_valid_answer():
    """`None` is not an error: it is the half that makes «una sola vez» true."""
    assert revisar(FUNDADORES, None, None) == (None, None)


def test_an_option_from_the_other_question_is_not_valid():
    """`muy` belongs to Sean Ellis and means nothing under «¿qué te frenó?».

    It is what 0084's per-pair `CHECK` verifies, here before it travels.
    """
    with pytest.raises(RespuestaInvalida):
        revisar(FUNDADORES, "muy", None)
    with pytest.raises(RespuestaInvalida):
        revisar(SEAN_ELLIS, "caro", None)


def test_a_question_that_does_not_exist_is_rejected():
    with pytest.raises(RespuestaInvalida):
        revisar("nps", "muy", None)


def test_a_blank_comment_is_None_and_not_an_empty_string():
    """«No dijo nada» and «dijo nada» are not the same, and only one can be counted."""
    assert revisar(SEAN_ELLIS, "algo", "   ")[1] is None


def test_the_comment_is_trimmed_and_one_that_does_not_fit_is_rejected_out_loud():
    """Without this the string reaches PostgreSQL and comes back as a constraint:
    a 500."""
    assert revisar(SEAN_ELLIS, "algo", "  me falta exportar  ")[1] == "me falta exportar"
    with pytest.raises(RespuestaInvalida):
        revisar(SEAN_ELLIS, "algo", "x" * (LARGO_MAXIMO_COMENTARIO + 1))


def test_the_comment_cap_is_the_migrations_one():
    """0084's `CHECK` is the backstop; this number is the door."""
    assert f"char_length(comment) <= {LARGO_MAXIMO_COMENTARIO}" in _source(MIGRATION)


def test_the_fourteen_days_are_of_USE_and_are_written_once():
    """The issue's number, and in a single place: the API reads it and nobody else."""
    assert DIAS_DE_USO_REAL == 14
    assert "DIAS_DE_USO_REAL" not in _source(LIB_WEB), (
        "the rule for when to ask has come down to the browser: it is a measurement "
        "over the database, and a second copy is how you end up asking twice"
    )
