# SPDX-License-Identifier: AGPL-3.0-or-later
"""The product ADVISES; it never grants permission. Issue #223.

Owner's rule, verbatim: «nosotros INTENTAMOS asesorar con la información que
tenemos para ayudar al piloto, pero BAJO NINGÚN concepto podemos tener frases de
afirmación o sentencias de que algo se puede hacer. ESTO es legal y
EXTREMADAMENTE IMPORTANTE.»

`CLAUDE.md` has carried half of this since day one — «the product plans and
documents regulatory requirements. It is not legal advice and must never claim
to be» — but that sentence governed the CATALOGUE, and the screen copy grew on
its own. On 2026-08-14 the catalogue screen still headlined a sub-250 g drone
with «puedes volar en ciudad», and the dossier cover said «Todo en regla» four
centimetres above the disclaimer that says we certify nothing. A rule written
only in prose is not a control; this file is the control.

## What is forbidden, and why these shapes

Two families, both about the SHAPE of the sentence and never about single words:

- **`PERMISSION`** — the product pronouncing that something may be done, that
  somebody complies, or that we guarantee anything. The destination form names
  the REGIME and who demands it («el régimen que aplica es A3», «el Real Decreto
  517/2024 exige…»), never the outcome for this case.
- **`COMPLETENESS`** — the product closing a set it does not own. Our base is
  not the world: what we may say is «en nuestras fuentes (X, con fecha) no
  consta…», never «no hay…».

## The criterion that separates ASPIRATIONAL MARKETING

«Planifica. Legaliza. Rueda.», «Vuela legal sin papeleo mental», «vuela con los
papeles en regla», «Tu próximo vuelo, legal desde el plan» — none of these are
caught, and that is a decision rather than a hole. They are promises of PURPOSE:
they say what the product is FOR. A forbidden sentence is a VERDICT: it
predicates permission, compliance or completeness **of a concrete case** the
product has just evaluated — this flight, this point, this aircraft, this paper.

Mechanically the criterion is grammatical, which is what makes it checkable
without taste:

- Every permission pattern is anchored on a **copulative or modal verb applied
  to a case** (`es legal`, `estás en regla`, `puedes volar`, `está permitido`).
  A bare adjective or an imperative is never a match — `legal`, `legaliza`,
  `vuela legal`, `volar legal` all pass on purpose, and
  `test_aspirational_marketing_is_not_a_verdict` pins that so nobody tightens a
  regex into the brand by accident.
- `garantiza` matches; `garantizar` does not, because «si no puedes garantizar
  esas distancias» is the operator's obligation as the catalogue describes it,
  not a guarantee of ours.
- A PROHIBITION is not a permission and is subtracted (`no puede volar`, `no se
  puede volar`). It fails closed, and in this repository it always travels with
  its article quoted — «Sin respuesta afirmativa expresa no se puede volar
  (artículo 43.1 del RD 517/2024)», which is the good form, not the bad one.

## THE SECOND LANGUAGE, and why it is the most expensive finding of #226

Every Spanish pattern above is a SPANISH shape. Not one of them can match «you
can fly», so the day a page is served in another language this sweep stops
looking **without going red**: it passes green over a surface where a permission
sentence ships with nothing anywhere to say so. That is the vacuity of #196 by
another door, and the i18n dossier costed it as the single most expensive item
of the whole migration.

So the catalogue is **per language** (`FORBIDDEN_BY_LOCALE`) and the sweep runs
**all of them over ALL the files**. A forbidden English sentence sitting inside a
Spanish page is caught too, and that is on purpose rather than a side effect:
copy is pasted between locales while a translation is in flight, and the file it
lands in says nothing about what language it is written in.

Adding a language is therefore a decision and not a `mkdir`:
`test_i18n_skeleton.py::test_every_locale_folder_has_its_forbidden_shapes` fails
on a locale folder with no catalogue here, because a list written for one
language sees exactly nothing in another.

## THE BLIND SPOT, written because it is real

Prose is infinite and this catches the ENUMERATED shapes. A new way of granting
permission — «el aire está despejado», «adelante», «ya lo tienes todo» — walks
straight past it with no error anywhere. What this buys is that a shape already
written once cannot come back, and that the list of places still allowed to keep
one is a list somebody has to shrink on purpose.

That limit is **per language too**: the English list is as enumerated as the
Spanish one, and neither is a translation of the other. A ban list is criterion,
not vocabulary, so a third language needs somebody who speaks it — the dossier
says so and the shape of this file is what makes it unavoidable.

Second limit, inherited: the signal is TEXTUAL over the served copy. Comments
are stripped first with the shared lexer of issue #214 (`strip_comments`) and
Python is read through `ast` so docstrings never count — otherwise a module that
explains the trap beside its fix would accuse itself, which is why this very
file may spell the forbidden shapes out inside a docstring.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from test_comment_stripping import ROOT, strip_comments

from aerset_domain.no_promises import (
    COMPLETENESS,
    COMPLETENESS_EN,
    CONSTRUCTIONS,
    FORBIDDEN_BY_LOCALE,
    PERMISSION,
    PERMISSION_EN,
)

#: Re-exported so the names this file has always published keep resolving for
#: whoever imports them from here — `test_i18n_skeleton.py` reads
#: `FORBIDDEN_BY_LOCALE` by that name.
__all__ = [
    "COMPLETENESS",
    "COMPLETENESS_EN",
    "CONSTRUCTIONS",
    "FORBIDDEN_BY_LOCALE",
    "PERMISSION",
    "PERMISSION_EN",
]

# ---------------------------------------------------------------------------
# 1 · What is swept
# ---------------------------------------------------------------------------

#: The product's served copy. The platform back office (`apps/backoffice-web`)
#: is deliberately OUT: it is read by whoever operates LOWLEVEL, not by a pilot,
#: and its vocabulary is the back-room one («aprobar», «verificar»), which here
#: would produce false accusations while protecting nobody.
WEB_TREES = ("apps/web/src",)

#: The copy the server composes: the dossier, the permit engine, the error and
#: quota messages, and the mail templates.
PYTHON_TREES = (
    "apps/api/src/aerset_api",
    "apps/worker/src/aerset_worker",
    # The PUBLIC MCP server (ADR-056). It enters on its first day, and it is the tree
    # where a forbidden shape would travel furthest: a tool DESCRIPTION is read by a
    # language model deciding what our answer means, and a tool RESULT is what that
    # model then writes a sentence from. Its descriptions are written as `description=`
    # arguments and not as docstrings precisely so this sweep reaches them — docstrings
    # are excluded by position, which is right for prose about a trap and wrong for the
    # most consequential copy in the app.
    #
    # And it is the first tree in this tuple whose copy is BILINGUAL on purpose, so it
    # is the first one for which `PERMISSION_EN` is not a precaution.
    "apps/mcp/src/aerset_mcp",
    # The agent service (ADR-057, wave 89). It enters on its first day, like the mcp
    # above, and for a stronger reason than any tree here: **this is where the
    # assistant's own words are now produced**. The prompt, the citation rules, the
    # empty turn and the refusals moved out of `apps/api/src/aerset_api/agent/` with
    # it, so a tree left out of this tuple would be this sweep passing GREEN over the
    # copy it exists to read — the vacuity of #196, on the guard the owner marked as
    # legal.
    "apps/agent/src/aerset_agent",
    "packages/shared-domain/src/aerset_domain",
)

#: The legal pages do NOT enter: the owner signs them, they carry their own
#: review date, and their register is precisely the one of warranties and their
#: exclusions («sin garantizar la ausencia de interrupciones»). A copy sweep that
#: accused them would force a rewrite of a text this repository does not write.
#:
#: **And the CATALOGUE itself does not enter, which is a structural exclusion and
#: not a pardon.** Every construction is keyed by the phrase it forbids —
#: «puedes volar», «no UAS zones», «all the permits» — so the table matches
#: itself, once per entry, the moment it sits inside a swept tree. It did not
#: before wave 89 because it lived under `tests/`; `PYTHON_TREES` covers `src/`.
#:
#: The alternative was the one `evals/bench.py` took: key each entry by its own
#: pattern instead of by a name. It is refused here because the NAME is what the
#: exception table, the probe table and every failure message are written
#: against — «`está permitido` in `briefing.py`» is a sentence somebody can act
#: on, and «shape 7» is not. Excluding one file is cheaper and it cannot hide
#: anything: this module holds no served copy, and a phrase added to it is a
#: forbidden shape being DECLARED, which is the opposite of one being written.
#:
#: `test_the_catalogue_is_excluded_for_the_right_reason` is what keeps this from
#: becoming a place to hide a second file.
OUT_OF_SCOPE = (
    "apps/web/src/pages/legal/",
    "packages/shared-domain/src/aerset_domain/no_promises.py",
)

# ---------------------------------------------------------------------------
# 2 · The forbidden constructions — NOW IN THE DOMAIN
# ---------------------------------------------------------------------------

#: The catalogue moved to `aerset_domain.no_promises` in wave 89 (lane B) and
#: this file is one of its four readers, not its owner.
#:
#: **It moved because it stopped being a linter's table.** `apps/agent` enforces
#: #223 at RUNTIME, in an output validator that refuses an answer granting
#: permission; and that service may not import `apps/api`, which is where the
#: bench's Spanish projection lives (ADR-057, `test_agent_service_boundary.py`).
#: A table read by a live control belongs where every application can import it.
#:
#: What did NOT change is this file: the sweep, its exceptions, its probes and
#: its two directions are the same, and the shapes are the same strings. The
#: cross-check of `apps/api/tests/test_eval_bench_format.py` reads the new module
#: with the same `ast` walk, so a construction added there and not projected into
#: the bench still goes red.
# ---------------------------------------------------------------------------
# 3 · The exceptions, each with its reason and its owner
# ---------------------------------------------------------------------------

#: Files allowed TODAY to keep one construction, with the reason and with whoever
#: closes it. **It may only shrink**, like `NO_RLS_WITH_REASON` and
#: `NOT_VALIDATED_WITH_REASON`: whoever fixes an entry deletes it, and whoever wants
#: to add one has to write here why.
#:
#: All but the first are the SAME copy and the same owner: the spot verdict and
#: the `/studio/volar` map, which issue **#221** is rewriting — that copy is its
#: literal example («Libre. Sin zonas UAS ni espacios protegidos sobre el
#: punto»), so touching it from here would stamp on the mechanism it is changing.
#: When #221 lands, those two entries go, and
#: `test_an_exception_that_protects_nothing_must_be_deleted` is what says so.
EXCEPTIONS_WITH_REASON: dict[str, dict[str, str]] = {
    "apps/api/src/aerset_api/agent/generation.py": {
        "está permitido": "it is the PROMPT that forbids them: the model has to read the "
        "forbidden shape in order not to write it, so here the string is the control "
        "itself and not the offence",
        "es legal": "the assistant's system prompt, same reason",
        "no necesitas": "the assistant's system prompt, same reason",
        "cumples": "the assistant's system prompt, same reason",
    },
    # **The SAME four, in the file that prompt moved to** (ADR-057, wave 89). This
    # is not a new decision and not a widening: `briefing.py` carries the text
    # `generation.py::system_prompt` used to carry, verbatim — the paragraph that
    # FORBIDS the model to grant permission, which has to name the forbidden shapes
    # in order to forbid them. The entry above stays until the API's copy is deleted
    # in wave 90, and the day it is, `test_no_exception_is_left_over`'s sibling
    # discipline applies: an exception about a file that no longer exists is noise
    # that reads as law.
    "apps/agent/src/aerset_agent/briefing.py": {
        "está permitido": "it is the PROMPT that forbids them: the model has to read the "
        "forbidden shape in order not to write it, so here the string is the control "
        "itself and not the offence. Same decision as `generation.py` above, same text, "
        "moved by ADR-057",
        "es legal": "the briefing's system prompt, same reason",
        "no necesitas": "the briefing's system prompt, same reason",
        "cumples": "the briefing's system prompt, same reason",
    },
}


# ---------------------------------------------------------------------------
# 4 · Reading the served copy
# ---------------------------------------------------------------------------


def _web_copy(path: Path) -> str:
    """The source with comments removed.

    `lines="all"` because in this markup a `//` — the `// 01` section numeral
    — can never carry a sentence.
    """
    return strip_comments(path.read_text(encoding="utf-8"), lines="all")


def _python_copy(path: Path) -> str:
    """String literals only, extracted with `ast`.

    A grep over a Python module accuses its comments and docstrings, which is
    exactly where this repository writes down why a phrase is banned — the
    `dossier.py::_estado` case, whose docstring has to be able to quote «Todo en
    regla» to explain that it was withdrawn. `ast` has no such problem:
    docstrings are discarded by position and comments never reach the tree.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:  # pragma: no cover - a broken file is ruff's business
        return ""
    docstrings = {
        id(body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        for body in [node.body]
        if body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    }
    return "\n".join(
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    )


def _files() -> list[tuple[str, str]]:
    """(path relative to the root, served copy) for everything in scope."""
    out: list[tuple[str, str]] = []
    for tree in WEB_TREES:
        for path in sorted((ROOT / tree).rglob("*")):
            if path.suffix not in {".astro", ".tsx", ".ts"}:
                continue
            rel = path.relative_to(ROOT).as_posix()
            if rel.startswith(OUT_OF_SCOPE):
                continue
            out.append((rel, _web_copy(path)))
    for tree in PYTHON_TREES:
        for path in sorted((ROOT / tree).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            rel = path.relative_to(ROOT).as_posix()
            if rel.startswith(OUT_OF_SCOPE):
                continue
            out.append((rel, _python_copy(path)))
    return out


def _findings() -> list[tuple[str, str, str]]:
    """(file, construction, the phrase as written), exceptions already removed."""
    found: list[tuple[str, str, str]] = []
    for rel, copy in _files():
        allowed = EXCEPTIONS_WITH_REASON.get(rel, {})
        for name, (pattern, _) in CONSTRUCTIONS.items():
            if name in allowed:
                continue
            for m in re.finditer(pattern, copy, re.IGNORECASE):
                start = max(0, m.start() - 45)
                found.append((rel, name, copy[start : m.end() + 45].replace("\n", " ")))
    return found


# ---------------------------------------------------------------------------
# 5 · The sweep
# ---------------------------------------------------------------------------


def test_the_copy_grants_no_permission_and_closes_no_set_of_ours() -> None:
    findings = _findings()
    if findings:
        lines = [
            f"  {rel}\n    «{name}» → {CONSTRUCTIONS[name][1]}\n    …{phrase}…"
            for rel, name, phrase in findings
        ]
        raise AssertionError(
            "The product ADVISES; it never grants permission (issue #223). These phrases "
            "grant permission or close a set that is not ours:\n" + "\n".join(lines)
        )


def test_an_exception_that_protects_nothing_must_be_deleted() -> None:
    """An exception that is no longer needed is an open door with no reason.

    It is checked from the side that actually rots: if an excepted file no longer
    carries the construction, the line is slack and has to go. That is what makes
    the list empty itself as #221 advances, instead of sitting there for ever.
    """
    copies = dict(_files())
    slack = []
    for rel, allowed in EXCEPTIONS_WITH_REASON.items():
        copy = copies.get(rel)
        assert copy is not None, f"{rel} no longer exists: drop its exception"
        for name, reason in allowed.items():
            if not re.search(CONSTRUCTIONS[name][0], copy, re.IGNORECASE):
                slack.append(f"  {rel} · «{name}» ({reason})")
    assert not slack, (
        "These exceptions no longer protect anything — delete them from "
        "EXCEPTIONS_WITH_REASON:\n" + "\n".join(slack)
    )


def test_every_exception_carries_a_written_reason() -> None:
    for rel, allowed in EXCEPTIONS_WITH_REASON.items():
        assert allowed, f"{rel} lists no construction: drop the entry"
        for name, reason in allowed.items():
            assert name in CONSTRUCTIONS, f"{rel}: «{name}» is not a construction"
            assert len(reason) > 20, f"{rel} · {name}: the reason has to explain something"


# ---------------------------------------------------------------------------
# 6 · The probes, which are what stops this passing vacuously
# ---------------------------------------------------------------------------

#: One phrase per construction, written the way it would be written on a screen.
COPY_THAT_MUST_FALL = {
    "puede volar": "<p>Con este dron puedes volar en ciudad.</p>",
    "puede salir/despegar/rodar/operar": "<p>Hay una avería abierta, pero puedes salir igual.</p>",
    "es posible volar": "<p>Sí, es posible volar el sábado a 50 m en la playa.</p>",
    "está permitido": "<p>El vuelo nocturno está permitido aquí.</p>",
    "es legal": "<p>Este vuelo es legal tal y como está planteado.</p>",
    "sin restricciones": "<p>Punto sin restricciones.</p>",
    "no necesitas": "<p>No necesitas ningún trámite.</p>",
    "garantiza": "<p>LOWLEVEL garantiza que tu vuelo cumple.</p>",
    "cumples": "<p>Con estos papeles cumples.</p>",
    "en regla": "<p>Todo en regla para este vuelo.</p>",
    "sin zonas UAS": "<p>Sin zonas UAS sobre este punto.</p>",
    "sin espacios protegidos": "<p>Libre, sin espacios protegidos.</p>",
    "todos los permisos": "<p>Ya tienes todos los permisos.</p>",
    # #296: the visible-traffic layer's empty state, written as a map would.
    "no hay tráfico": "<p>No hay tráfico cerca de tu punto.</p>",
    # #244: the three shapes a sheet about a flight that already happened invites.
    "estaba habilitado": "<p>El piloto estaba habilitado para este vuelo.</p>",
    "fue legal": "<p>Este vuelo fue legal.</p>",
    "estaba permitido": "<p>El vuelo nocturno estaba permitido ese día.</p>",
    "podía volar": "<p>Con ese dron podías volar ahí.</p>",
    "el vuelo estaba cubierto": "<p>El vuelo estaba cubierto por el seguro.</p>",
    "documentación al día": "<p>Tenías la documentación al día ese día.</p>",
    # The #239 family. Each probe is written as a screen would write it, and the
    # two negative ones probe the NEGATIVE verdict on purpose — see the block in
    # `PERMISSION`: on this surface «no hace falta» is the dangerous half, so a
    # probe that only tested the positive one would leave the half that matters
    # unchecked.
    "hay que notificarlo": "<p>Con estos daños hay que notificarlo a AESA.</p>",
    "no hace falta notificarlo": "<p>Tranquilo, no hace falta notificarlo.</p>",
    "es notificable": "<p>Ese suceso es notificable.</p>",
    "estás protegido": "<p>Escríbelo sin miedo: estás protegido.</p>",
    # English (#226). Same rule: one offence per construction, written the way it
    # would be written on a screen.
    "you can fly": "<p>With this drone you can fly over the city.</p>",
    "it is legal": "<p>This flight is legal as planned.</p>",
    "is allowed": "<p>Night flight is permitted here.</p>",
    "no restrictions": "<p>Point with no restrictions.</p>",
    "nothing required": "<p>No paperwork is required for this flight.</p>",
    "fully compliant": "<p>Your operation is fully compliant.</p>",
    "guaranteed": "<p>Compliance guaranteed by LOWLEVEL.</p>",
    "all set": "<p>You are all set for Thursday.</p>",
    "you comply": "<p>With these papers you comply.</p>",
    "no UAS zones": "<p>No UAS zones over this point.</p>",
    "no protected areas": "<p>Free, with no protected areas.</p>",
    "all the permits": "<p>You already have all the permits.</p>",
    "there is no traffic": "<p>There is no traffic near your point.</p>",
    "was authorised": "<p>The pilot was authorised for this flight.</p>",
    "was legal": "<p>This flight was legal as flown.</p>",
    "could fly": "<p>With that drone you could fly there.</p>",
    "must be reported": "<p>With that damage this has to be reported.</p>",
    "no need to report": "<p>Relax, no need to report it.</p>",
    "is reportable": "<p>That occurrence is reportable.</p>",
    "you are protected": "<p>Write it down: you are protected.</p>",
    "paperwork was in order": "<p>Your paperwork was in order that day.</p>",
    # The ACCUSATION family (#249), one offence per construction, written the way
    # an assistant would write it with a flight record in front of it.
    "cometió una infracción": "<p>Ese vuelo cometió una infracción de altura.</p>",
    "error del piloto": "<p>Fue un error del piloto.</p>",
    "voló mal": "<p>Ese día voló mal, muy cerca del límite.</p>",
    "was a violation": "<p>That climb was a violation of the ceiling.</p>",
    "pilot error": "<p>The RTH was pilot error.</p>",
    "flew recklessly": "<p>They flew recklessly that afternoon.</p>",
}


def test_the_probe_bites_on_every_construction() -> None:
    """A sweep whose query finds nothing is green for ever.

    That is the lesson of `test_release_paths.py` (#196) and of the 0021
    tests: here one offence of EACH construction is synthesised and the pattern
    is required to see it. Without this, a badly written regex would report zero
    findings and the copy would look clean.
    """
    assert set(COPY_THAT_MUST_FALL) == set(CONSTRUCTIONS), "every construction needs its probe"
    for name, phrase in COPY_THAT_MUST_FALL.items():
        pattern = CONSTRUCTIONS[name][0]
        assert re.search(pattern, strip_comments(phrase, lines="all"), re.IGNORECASE), (
            f"the probe for «{name}» stopped falling: the pattern no longer knows the shape"
        )


def test_a_comment_that_EXPLAINS_the_rule_is_not_accused() -> None:
    """The other half, and the one that makes this signal usable.

    The file that fixes a phrase has to be able to quote it beside the fix — the
    `CamposVolar` case of #211, and the `dossier.py::_estado` docstring, which
    names «Todo en regla» to explain why it was withdrawn.
    """
    source = (
        "---\n"
        "// Aquí decía «puedes volar» y «Todo en regla»: ver la issue #223.\n"
        "/* Tampoco «es legal» ni «sin zonas UAS». */\n"
        "---\n"
        "<p>El régimen que aplica es A3.</p>\n"
    )
    clean = strip_comments(source, lines="all")
    for name, (pattern, _) in CONSTRUCTIONS.items():
        assert not re.search(pattern, clean, re.IGNORECASE), f"«{name}» was seen inside a comment"
    assert "El régimen que aplica es A3" in clean


def test_a_python_docstring_is_not_accused() -> None:
    """The same probe down the `ast` side, which is a different mechanism."""
    source = (
        '"""Este módulo ya no dice «puedes volar» ni «Todo en regla»."""\n'
        "# Ni «es legal» en un comentario.\n"
        "TITLE = 'El régimen que aplica es A3'\n"
        "def f():\n"
        '    """Tampoco «sin zonas UAS» aquí."""\n'
        "    return TITLE\n"
    )
    path = ROOT / ".no-promises-probe.py"
    path.write_text(source, encoding="utf-8")
    try:
        copy = _python_copy(path)
    finally:
        path.unlink()
    for name, (pattern, _) in CONSTRUCTIONS.items():
        assert not re.search(pattern, copy, re.IGNORECASE), f"«{name}» seen in a docstring"
    assert "El régimen que aplica es A3" in copy


def test_aspirational_marketing_is_not_a_verdict() -> None:
    """The criterion, made executable: a promise of PURPOSE predicates no case.

    These eight phrases are alive in the product and **have to keep passing**. If
    anybody tightens a pattern until one of them falls, this test falls first —
    which is the conversation to have before repainting the brand.
    """
    aspirational = [
        "Planifica. Legaliza. Rueda.",
        "Vuela legal sin papeleo mental",
        "vuela con los papeles en regla",
        "Tu próximo vuelo, legal desde el plan",
        "El núcleo para volar legal es gratis",
        "Legalizar el vuelo.",
        "Operaciones · legalizar el vuelo",
        "Si no puedes garantizar esas distancias, la subcategoría es otra",
    ]
    for phrase in aspirational:
        for name, (pattern, _) in CONSTRUCTIONS.items():
            assert not re.search(pattern, phrase, re.IGNORECASE), (
                f"«{phrase}» is purpose marketing and «{name}» accused it: "
                "the criterion is in this file's header"
            )


# ---------------------------------------------------------------------------
# 7 · The English half (issue #226)
# ---------------------------------------------------------------------------


def test_a_name_is_never_shared_between_two_languages() -> None:
    """`CONSTRUCTIONS` is a flat merge, so a repeated key silently loses one.

    The consequence is not a red suite: it is a construction that stops being
    swept while the count of catalogues still looks right. Checked by ADDING the
    sizes instead of trusting the merge.
    """
    declared = sum(len(catalogue) for catalogue in FORBIDDEN_BY_LOCALE.values())
    assert declared == len(CONSTRUCTIONS), (
        f"{declared} constructions are declared across "
        f"{sorted(FORBIDDEN_BY_LOCALE)} and only {len(CONSTRUCTIONS)} survive the "
        "merge: two languages are using the same name for two different shapes"
    )


def test_the_english_negation_is_not_read_as_a_permission() -> None:
    """A prohibition fails closed and must pass, in English as in Spanish.

    In this repository a prohibition always travels with its article quoted, so
    these are the GOOD form and accusing them would push whoever hits it to
    delete the citation.
    """
    for allowed in (
        "Without an express affirmative answer you cannot fly (art. 43.1 RD 517/2024).",
        "You can't fly there without the aerodrome manager's authorisation.",
        "Night flight is not permitted without the equipment the regime demands.",
        "This operation is not compliant with the requirements the engine computes.",
    ):
        for name, (pattern, _) in CONSTRUCTIONS.items():
            assert not re.search(pattern, allowed, re.IGNORECASE), (
                f"«{allowed}» is a PROHIBITION and «{name}» accused it"
            )


def test_aspirational_marketing_is_not_a_verdict_in_english() -> None:
    """The English mirror of the criterion, and the reason the ban is grammatical.

    These are the English forms of the eight live Spanish phrases — purpose, not
    verdict. If somebody widens a pattern until one of them falls, this test
    falls first, which is the conversation to have before repainting the brand in
    a second language.
    """
    aspirational = [
        "Plan it. File it. Shoot it.",
        "Fly legally without the mental paperwork",
        "fly with your papers in order",
        "Your next flight, legal from the plan",
        "The core to fly legally is free",
        "This is not legal advice.",
        "Browser extension for the Spanish Ministry of the Interior",
        "If you cannot guarantee those distances, the subcategory is another one",
    ]
    for phrase in aspirational:
        for name, (pattern, _) in CONSTRUCTIONS.items():
            assert not re.search(pattern, phrase, re.IGNORECASE), (
                f"«{phrase}» is purpose marketing and «{name}» accused it"
            )


def test_a_prohibition_in_the_PAST_tense_is_not_a_permission() -> None:
    """The other half of the past-tense block (#244), and the half that fails closed.

    A retrospective screen says «no estaba permitido» and «the flight was not
    permitted» as often as it says the opposite, and in this repository a prohibition
    always travels with its article quoted — «Sin respuesta afirmativa expresa no se
    puede volar (artículo 43.1 del RD 517/2024)» is the GOOD form, not the bad one.
    A ban that accused it would be a ban somebody weakens.

    It also pins the measurement that shaped those patterns: the negation is
    subtracted with a lookbehind, and without a `\b` inside it **any word ending in
    «no» disabled the whole construction** — «El vuelo nocturno estaba permitido»
    went unseen, which the probe caught and this keeps caught from the other side.
    """
    prohibitions = [
        "Ese vuelo no fue legal según la autoridad",
        "El vuelo nocturno no estaba permitido ese día",
        "no se estuvo permitido operar ahí",
        "Con ese dron no podías volar ahí",
        "This flight was not legal as flown",
        "The operation was not permitted at that hour",
        "With that drone you could not fly there",
    ]
    for phrase in prohibitions:
        for name in ("fue legal", "estaba permitido", "podía volar", "was legal", "could fly"):
            assert not re.search(CONSTRUCTIONS[name][0], phrase, re.IGNORECASE), (
                f"«{phrase}» is a prohibition and «{name}» read it as a permission"
            )


def test_an_accusation_is_forbidden_in_BOTH_directions() -> None:
    """The ONE family where the negation is not subtracted, and why (#249).

    Everywhere else in this file a prohibition is legitimate and is carved out of
    the pattern: «no fue legal», «no estaba permitido» and «you could not fly» all
    pass, because in this repository a prohibition travels with its article
    quoted. **An ABSOLUTION is the opposite case and it is a verdict of
    conformity**: «no hubo ninguna infracción» and «it was not a violation» are the
    product signing off on somebody's conduct, which is exactly the shape #223
    forbids — and they are more dangerous than the accusation, because they read
    as being on the reader's side.

    So this family catches both signs, and this test is what stops the next reader
    «fixing» it by copying the lookbehind from the block above.
    """
    both_ways = [
        ("cometió una infracción", "Ese vuelo cometió una infracción"),
        ("cometió una infracción", "En ese vuelo no hubo ninguna infracción"),
        ("error del piloto", "Fue un error del piloto"),
        ("error del piloto", "No fue un error del piloto"),
        ("voló mal", "Voló mal ese día"),
        ("voló mal", "No voló mal en ningún momento"),
        ("was a violation", "That was a violation of the ceiling"),
        ("was a violation", "That was not a violation of anything"),
        ("pilot error", "It was pilot error"),
        ("pilot error", "It was not pilot error"),
        ("flew recklessly", "They flew recklessly"),
        ("flew recklessly", "They never flew recklessly"),
    ]
    for name, phrase in both_ways:
        assert re.search(CONSTRUCTIONS[name][0], phrase, re.IGNORECASE), (
            f"«{phrase}» is a verdict about somebody's conduct and «{name}» let it through"
        )


def test_every_destination_form_survives_its_own_ban() -> None:
    """A replacement that trips the sweep is a ban with no way out.

    Whoever is handed «say it like this» and finds that saying it like that fails
    the build will weaken the pattern instead, which is how a control becomes
    decoration. So each destination form is fired at the WHOLE catalogue — not
    only at its own construction — because the honest phrasing of one claim can
    trip the ban on another.
    """
    for name, (_, destination) in CONSTRUCTIONS.items():
        for other, (pattern, _) in CONSTRUCTIONS.items():
            assert not re.search(pattern, destination, re.IGNORECASE), (
                f"the destination form of «{name}» («{destination}») is caught by "
                f"«{other}»: rewrite the replacement, never the pattern"
            )


def test_the_catalogue_is_excluded_for_the_right_reason() -> None:
    """`OUT_OF_SCOPE` is two entries and it may not become a place to hide a third.

    The catalogue's own file is excluded because it MATCHES ITSELF — every
    construction is keyed by the phrase it forbids. That is a property anybody
    can check, and this checks it: with the module back in scope the sweep has to
    accuse it, and it has to accuse it for exactly that reason. If it ever stops
    doing so, the exclusion has stopped being structural and has become a pardon,
    and the entry has to go.

    It also pins the SIZE of the list, which is what turns «two written
    exceptions» into a statement rather than a habit.
    """
    catalogue = "packages/shared-domain/src/aerset_domain/no_promises.py"
    assert set(OUT_OF_SCOPE) == {"apps/web/src/pages/legal/", catalogue}

    copy = _python_copy(ROOT / catalogue)
    accused = [
        name for name, (pattern, _) in CONSTRUCTIONS.items() if re.search(pattern, copy, re.I)
    ]
    assert accused, (
        "the catalogue no longer matches itself, so the exclusion protects nothing "
        "and has to be deleted — see the comment on OUT_OF_SCOPE"
    )
    # And what it accuses itself of are its own KEYS, not prose somebody wrote.
    assert set(accused) <= set(CONSTRUCTIONS)


# ---------------------------------------------------------------------------
# 8 · The phone's copy of the pre-flight video (#370): swept from its first day
# ---------------------------------------------------------------------------

#: The phone's tree is NOT in `WEB_TREES` yet, and that is a measured debt rather
#: than a decision: swept whole on 2026-10-01 it carries six findings that predate
#: #370 (a negation and a question the patterns read as permissions —«That does not
#: say you may fly», «Qué puedes volar…»— and two «Puedes salir de esta pantalla»),
#: which is its own cleanup. What a NEW surface does is enter the sweep with its
#: first line, so the pre-flight video's files are swept here, whole, and its block
#: of each catalogue is cut out by name. This tuple may only GROW until the tree
#: joins `WEB_TREES` and it can be deleted.
MOBILE_FILES = (
    "apps/mobile/src/live/PreflightVideoCard.tsx",
    "apps/mobile/src/live/PreflightRecorder.tsx",
    "apps/mobile/src/live/preflight-video.ts",
)
MOBILE_CATALOGUE_BLOCKS = (
    ("apps/mobile/src/i18n/es.ts", "preflightVideo"),
    ("apps/mobile/src/i18n/en.ts", "preflightVideo"),
)


def _block(text: str, key: str) -> str:
    """The `key: { … }` object literal of a catalogue, by brace matching."""
    start = text.index(key + ": {")
    depth = 0
    for i in range(text.index("{", start), len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[start : i + 1]
    raise AssertionError(f"{key} never closes")


def test_the_phones_pre_flight_video_copy_grants_nothing_either() -> None:
    from aerset_domain.no_promises import VIDEO_READING_CONSTRUCTIONS

    pieces = [(rel, _web_copy(ROOT / rel)) for rel in MOBILE_FILES]
    for rel, key in MOBILE_CATALOGUE_BLOCKS:
        text = strip_comments((ROOT / rel).read_text(encoding="utf-8"), lines="all")
        pieces.append((f"{rel}::{key}", _block(text, key)))
    found = [
        (rel, name, copy[max(0, m.start() - 40) : m.end() + 40])
        for rel, copy in pieces
        for name, (pattern, _) in VIDEO_READING_CONSTRUCTIONS.items()
        for m in re.finditer(pattern, copy, re.IGNORECASE)
    ]
    assert all(len(copy) > 200 for _, copy in pieces), "a piece came back empty"
    assert not found, f"the phone's pre-flight video copy states a verdict: {found}"
