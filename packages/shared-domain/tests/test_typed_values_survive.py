# SPDX-License-Identifier: AGPL-3.0-or-later
"""A POST that fails comes back with WHAT WAS TYPED still in it (issue #255).

Wave 63, the last box of #255. Wave 61 gave the studio its `ActionPanel` and
made a failed POST reopen the right panel — and QA measured, on 2026-09-09, that
what it reopens is EMPTY. Every field of every panel was painted
`value={editing?.x ?? ''}`, i.e. from the row being EDITED and from nowhere
else, so:

  - a creation form comes back blank, and somebody who had just typed fourteen
    fields of an aircraft is told to type them again;
  - an edit form comes back with the STORED values, which is worse, because it
    silently undoes what was just written and the screen looks correct;
  - a value the API refused —a latitude of 999— is the one thing that has to
    come back so it can be corrected, and it was the first thing lost.

Reopening a panel over a wiped form is worse than not reopening it: the screen
says the work is still there and it is not.

`apps/web/src/lib/submitted.ts` is the one helper —re-exported by
`lib/forms.ts`, which is the door every screen already goes through— and this is
what stops the old shape being written again, on the eighteenth screen and on
the field somebody adds to the seventeenth.

## The two things it reads

1. **A screen with a panel and a POST that can fail READS the submission.** The
   marker is a call to `submittedValues(`, which is the only way into the
   helper. This is the cheap half and it catches a screen migrated by nobody.
2. **Every field of every panel is PAINTED through the helper.** `value=`,
   `checked=`, `selected=` and a `<textarea>`'s body, inside an
   `<ActionPanel>`, have to name `fieldValue` / `fieldChecked` /
   `fieldCheckedIn`. This is the half that matters: a screen can call
   `submittedValues` once and leave twelve of its thirteen fields painted from
   the row, and the twelfth is the one somebody loses.

## What is NOT read, and each absence is a decision

- **A quoted attribute** (`value="create"`, `value=""`) is a constant and not a
  value anybody typed. Only `{…}` expressions are looked at.
- **`<input type="hidden">`**: the row's `id`, the `intent`, the `path` a
  support ticket came from. Those are the form's own plumbing, they are already
  correct, and demanding the helper on them would be an accusation in false —
  the failure `test_empty_states.py` writes down at length.
- **The `value` of a checkbox or a radio**, which is its IDENTITY and not its
  content: `value={item.id}` on one box of a group is what says which aircraft
  that box is. What can be lost there is `checked`, and `checked` is read.
- **`<option value=…>`**, for the same reason: an option's value is the
  vocabulary, and what a failed POST loses is which one was `selected`.
- **Forms outside a panel.** Several screens carry one with every right (the
  register of `test_no_side_forms.py` enumerates them), and the shape #255
  measured is the panel's. Where a loose form was the screen's own record —the
  client's, the project's, an occurrence's— it was migrated in this wave anyway,
  and this guard does not demand it: a demand nobody can express without a
  second register is a demand that ends up silenced.

## Anti-vacuity

Three probes, and the third is over the REAL tree:

- `test_the_reader_finds_the_shapes_it_is_looking_for` fabricates the painted
  field in its old shape and requires it to be caught, plus the four shapes
  above that must NOT be;
- `test_the_sweep_looks_at_the_whole_studio` refuses to run over a tree where
  the panels have stopped being found — a zero findings is not a zero problems;
- `test_the_helper_is_what_holds_each_screen_green` takes each screen as it is
  served today, renames the three helper calls, and requires the file to go red.
  A guard that stayed green over a screen with its helper taken out would be
  measuring nothing, which is the shape of vacuity this repository has already
  paid for twice (#196 and #214).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_comment_stripping import ROOT, strip_comments

#: The studio's screens. The shape lives here: a marketing page has no panel and
#: no row of its own to lose.
STUDIO = ROOT / "apps/web/src/pages/studio"

#: The helper, whose implementation is `apps/web/src/lib/submitted.ts` and whose
#: door is `lib/forms.ts`.
HELPER = ROOT / "apps/web/src/lib/submitted.ts"

#: The one way into it. A screen that does not call this reads no submission.
_READS = "submittedValues("

#: The three readers. A painted field has to name one of them.
_PAINTS = ("fieldValue(", "fieldChecked(", "fieldCheckedIn(")

#: The panel and everything inside it.
_PANEL = re.compile(r"<ActionPanel\b.*?</ActionPanel>", re.S)

#: Somewhere in the handler an error is caught and kept, i.e. the screen has a
#: POST that can come back with the panel still on screen. A screen whose every
#: POST redirects has nothing to repopulate.
_CAN_FAIL = re.compile(r"\berror = ")

#: The elements a person types into. `option` is here for its `selected` alone.
_FIELD = re.compile(r"<(input|textarea|Combobox|option)\b", re.I)


# ---------------------------------------------------------------------------
# The register. It may only SHRINK.
# ---------------------------------------------------------------------------

#: Fields inside a panel that are painted WITHOUT naming the helper, and why:
#: `screen → {marker of the expression: reason}`.
#:
#: The key is a screen and the inner key is the expression itself, not the
#: screen wholesale: excusing a screen would excuse the next field somebody adds
#: to it, which on `equipo` or `documentos` is thirty fields' worth of trust. A
#: marker that stops matching anything has to be taken out, and a test says so —
#: a register that keeps decisions about things that are gone is a register
#: nobody reads.
PAINTED_WITHOUT_THE_HELPER: dict[str, dict[str, str]] = {
    "ajustes/index.astro": {
        "{r.value === askedRole}": (
            "`askedRole` IS the helper, read once at the top: "
            "`fieldValue(submitted, null, 'role')` normalised to the default when "
            "the value is not one of the two the dropdown offers. It is derived "
            "instead of inlined because the NOTE under the select reads the same "
            "constant, and a role the vocabulary does not know has no note to "
            "print — two copies of that normalisation would drift"
        ),
    },
    "incidencias/index.astro": {
        expression: (
            "a GET form: los cuatro filtros del listado de partes (#239, F3). **La "
            "DIRECCIÓN es el estado**, así que lo que se repinta sale de "
            "`Astro.url.searchParams` y no puede salir de `submitted` — este "
            "formulario no hace POST, así que no hay envío fallido que devolver y "
            "no existe la fila que se está editando. Pasarlo por el ayudante sería "
            "pintarlo desde un objeto que en esta pantalla siempre vale `null`, o "
            "sea borrar el filtro puesto justo al recargar con él"
        )
        for expression in (
            "{filters.since ?? ''}",
            "{filters.until ?? ''}",
            "{!filters.status}",
            "{filters.status === term.value}",
            "{!filters.section}",
            "{filters.section === term.value}",
        )
    },
    "vuelos/index.astro": {
        expression: (
            "`value.*` IS the helper, read once at the top of the page: each of the "
            "four is `fieldValue(submitted, null, <name>, <fallback>)`, and the "
            "fallback is where the flight just IMPORTED (`imported`) and the row "
            "being edited meet — `formatNumber(…, locale)` for the duration stays "
            "in the page, where `test_spanish_decimals.py` reads it. Inlining the "
            "four would copy that three-way fallback into the markup"
        )
        for expression in (
            "{value.flown_on}",
            "{value.start_time}",
            "{value.end_time}",
            "{value.duration_min}",
        )
    },
}

#: Screens whose panels hold NO field somebody types into, so the second half of
#: this guard cannot measure them and says so instead of pretending. What holds
#: them green is the first half: they read the submission for their record form,
#: which lives outside the panel (`test_no_side_forms.py` excuses it as «the
#: screen IS the form»).
#:
#: It may only shrink in the sense that matters: an entry here is a claim that a
#: panel has no fields, and `test_the_helper_is_what_holds_each_screen_green`
#: fails if one of them grows some.
PANEL_WITHOUT_A_FIELD: dict[str, str] = {
    "clientes/[id].astro": (
        "su único panel es la confirmación de BORRADO: prosa, dos campos ocultos y "
        "un botón. Lo que sí se puede perder es la ficha del cliente, que es un "
        "formulario del cuerpo de la página y se repuebla igual (63a)"
    ),
    "proyectos/[id].astro": (
        "igual: el panel es la confirmación de borrado. La ficha del proyecto —con "
        "su storyline de dieciséis líneas— vive en el cuerpo y se repuebla"
    ),
}

#: Screens with a panel whose POST can fail and which do NOT read the submission
#: yet, with WHO is to do it. **It may only shrink.**
#:
#: One entry, and it is a lane and not a debt: `vuelos/index.astro` belongs to
#: 63c in this same wave (the flight logbook's PDF and its screens), and two
#: agents editing one file in a shared tree is how a wave loses work. The exact
#: block it needs is in 63a's report; when 63c applies it, this entry goes.
NOT_YET_WITH_REASON: dict[str, str] = {}


# ---------------------------------------------------------------------------
# Reading a screen
# ---------------------------------------------------------------------------


def _screens() -> list[Path]:
    return sorted(STUDIO.rglob("*.astro"))


def _relative(path: Path) -> str:
    return str(path.relative_to(STUDIO))


def source(path: Path) -> str:
    """The screen with its comments taken out.

    Not cosmetic: the comment beside each fix on those screens names
    `editing?.x ?? ''`, which is the shape this file chases, and this very
    guard's name appears in some of them. A sweep that could not tell prose from
    markup would accuse the sentence explaining the fix — the discipline of
    #214, through the stripper the other guards share.

    `lines="none"`, like `test_no_side_forms.py`: in an `.astro` template a `//`
    is CONTENT (the studio's kickers are written literally `// 02`), and neither
    `value={`, nor `checked={`, nor `submittedValues(` is a thing anybody writes
    in a kicker.
    """
    return strip_comments(path.read_text(encoding="utf-8"), lines="none")


def _expression(text: str, opening: int) -> str:
    """The `{…}` starting at `text[opening]`, brace-counted.

    A regex cannot do this and the difference is not academic: every one of
    these expressions has an object literal, a ternary or a nested call inside
    it, so `\\{[^}]*\\}` stops at the first inner `}` and reads
    `fieldValue(submitted, null, 'x', formatNumber(editing?.x, locale))` as
    something that does not name the helper. That was measured on this tree.
    """
    depth = 0
    for i in range(opening, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[opening : i + 1]
    return text[opening:]


def _open_tag(text: str, start: int) -> tuple[str, int]:
    """The element's opening tag and the index of its closing `>`.

    Brace-aware for the same reason: `value={a > b}` is not the end of the tag.
    """
    depth = 0
    i = start
    while i < len(text):
        char = text[i]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        elif char == ">" and depth == 0:
            return text[start : i + 1], i
        i += 1
    return text[start:], len(text) - 1


def _attributes_that_carry_what_was_typed(tag: str, head: str) -> list[str]:
    """Which attributes of this element hold a value somebody could lose."""
    if tag == "option":
        # An option's `value` is the vocabulary; what a failed POST loses is
        # which one was selected.
        return ["selected"]
    if tag == "Combobox":
        return ["value"]
    if tag == "textarea":
        # Its content is the body, read separately; `set:text` is the other way
        # of writing the same thing and both are in the tree.
        return ["set:text"]
    if re.search(r'type="(checkbox|radio)"', head):
        # The `value` of a box is its identity —which aircraft, which score—,
        # not what anybody typed. What can be lost is whether it is ticked.
        return ["checked"]
    return ["value", "checked"]


def painted_fields(text: str) -> list[str]:
    """Every `{…}` inside a panel that decides what a field carries.

    Returns the expressions themselves, so a finding names what is wrong rather
    than the line it is on.
    """
    found: list[str] = []
    for panel_match in _PANEL.finditer(text):
        panel = panel_match.group(0)
        for match in _FIELD.finditer(panel):
            tag = match.group(1)
            head, end = _open_tag(panel, match.start())
            if tag == "input" and 'type="hidden"' in head:
                continue
            for attribute in _attributes_that_carry_what_was_typed(tag, head):
                attribute_match = re.search(re.escape(attribute) + r"=\{", head)
                if attribute_match:
                    found.append(_expression(head, attribute_match.end() - 1))
            if tag == "textarea":
                body_match = re.match(r"\s*\{", panel[end + 1 :])
                if body_match:
                    found.append(_expression(panel[end + 1 :], body_match.end() - 1))
    return found


def unhelped(text: str) -> list[str]:
    """The painted fields that do not name the helper."""
    return [e for e in painted_fields(text) if not any(p in e for p in _PAINTS)]


def in_scope(text: str) -> bool:
    """A screen with a panel and a POST that can come back with an error."""
    return "<ActionPanel" in text and bool(_CAN_FAIL.search(text))


# ---------------------------------------------------------------------------
# The probes, first
# ---------------------------------------------------------------------------


def test_the_reader_finds_the_shapes_it_is_looking_for():
    """The old shape, and the four that are NOT it. A reader that stopped
    recognising the first would leave the sweep green over the thing it chases;
    one that started accusing any of the other four would be silenced."""

    def screen(body: str) -> str:
        return strip_comments(
            f'---\n---\n<ActionPanel id="nueva" title="X" closeHref="/x">{body}</ActionPanel>\n',
            lines="none",
        )

    # THE shape: the field painted from the row being edited and nowhere else.
    assert unhelped(screen("<input name=\"a\" value={editing?.a ?? ''} />")) == [
        "{editing?.a ?? ''}"
    ]
    assert unhelped(screen("<textarea name=\"a\">{editing?.a ?? ''}</textarea>")) == [
        "{editing?.a ?? ''}"
    ]
    assert unhelped(screen('<option value="A" selected={editing?.a === "A"}>A</option>')) == [
        '{editing?.a === "A"}'
    ]
    assert unhelped(screen('<input type="checkbox" name="a" checked={editing?.a} />')) == [
        "{editing?.a}"
    ]
    assert unhelped(screen("<Combobox name=\"a\" value={editing?.a ?? ''} />")) == [
        "{editing?.a ?? ''}"
    ]

    # And the four that are not, all of them real and all of them in the tree.
    assert unhelped(screen('<input type="hidden" name="id" value={editing.id} />')) == []
    assert unhelped(screen('<input name="a" value="create" />')) == []
    assert (
        unhelped(
            screen(
                '<input type="checkbox" name="ids" value={item.id} '
                "checked={fieldCheckedIn(s, 'ids', item.id, on)} />"
            )
        )
        == []
    )
    assert unhelped(screen("<option value={v}>{l}</option>")) == []

    # The nested call that a `[^}]*` regex reads as unhelped. Measured on this
    # tree: every number in the studio is painted like this.
    nested = (
        "<input name=\"w\" value={fieldValue(s, null, 'w', formatNumber(editing?.w, locale))} />"
    )
    assert unhelped(screen(nested)) == []


def test_the_reader_only_looks_inside_a_panel():
    """A form outside a panel is another guard's business (`test_no_side_forms`)
    and several of them are legitimate. Accusing them here would produce a
    register nobody could finish."""
    text = strip_comments(
        "---\n---\n"
        '<ActionPanel id="nueva" title="X" closeHref="/x">'
        "<input name=\"a\" value={fieldValue(s, e, 'a')} />"
        "</ActionPanel>\n"
        '<form method="POST"><input name="b" value={row.b} /></form>\n',
        lines="none",
    )
    assert unhelped(text) == []


def test_the_reader_does_not_accuse_the_prose_that_explains_the_fix():
    """The comment beside a fix names the old shape. That cannot be a finding."""
    text = strip_comments(
        "---\n---\n"
        '<ActionPanel id="nueva" title="X" closeHref="/x">\n'
        '  {/* It used to be `value={editing?.a ?? ""}`, i.e. from the row and\n'
        "      nowhere else, so a failed POST came back blank. */}\n"
        "  <input name=\"a\" value={fieldValue(submitted, editing, 'a')} />\n"
        "</ActionPanel>\n",
        lines="none",
    )
    assert unhelped(text) == []


def test_the_sweep_looks_at_the_whole_studio():
    """Anti-vacuity: a zero findings is not a zero problems."""
    screens = _screens()
    assert len(screens) >= 35, (
        f"only {len(screens)} studio screens found under {STUDIO}. Either half the "
        "studio was deleted or this file is reading the wrong tree."
    )
    scoped = [f for f in screens if in_scope(source(f))]
    assert len(scoped) >= 20, (
        f"only {len(scoped)} screens mount a panel over a POST that can fail. Wave "
        "61 left twenty-two; a number this low means `ActionPanel` was renamed, or "
        "the handlers stopped keeping their error, and this sweep is measuring air."
    )
    fields = sum(len(painted_fields(source(f))) for f in scoped)
    assert fields >= 100, (
        f"only {fields} painted fields found inside the studio's panels. The tree "
        "had over a hundred when this was written; a number this low means the "
        "reader has stopped recognising how a field is painted."
    )


def test_the_helper_imports_nothing():
    """What lets `node --test` run it, and therefore what lets it be tested at
    all. `lib/forms.ts` —the door— cannot be imported by plain node: `@numbers`
    is a `tsconfig` alias and `lib/api` reads `astro:env/server`. The day this
    file grows an import, its own test suite stops running and nobody notices,
    because a suite that does not run is green."""
    text = HELPER.read_text(encoding="utf-8")
    stripped = strip_comments(text, lines="all")
    offenders = re.findall(r"^\s*(?:import|export)\s.*\bfrom\s+['\"]", stripped, re.M)
    assert not offenders, (
        f"`{HELPER.relative_to(ROOT)}` has grown an import: {offenders}. It has to "
        "import NOTHING — that is what lets `node --test` run "
        "`submitted.test.ts`, and the reason the implementation does not live in "
        "`lib/forms.ts` in the first place. See that file's header."
    )
    assert (HELPER.parent / "submitted.test.ts").exists(), (
        "the helper has no test file beside it. `pnpm test` in `apps/web` runs "
        "`src/**/*.test.ts`; without one, the contract is a docstring."
    )


# ---------------------------------------------------------------------------
# The two things it reads
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("screen", _screens(), ids=_relative)
def test_a_panel_over_a_failing_post_reads_the_submission(screen: Path):
    name = _relative(screen)
    text = source(screen)
    if not in_scope(text):
        assert name not in NOT_YET_WITH_REASON, (
            f"`{name}` is in NOT_YET_WITH_REASON and no longer has a panel over a "
            "POST that can fail. Take the entry out."
        )
        return
    if name in NOT_YET_WITH_REASON:
        assert _READS not in text, (
            f"`{name}` is in NOT_YET_WITH_REASON and already reads the submission. "
            f"Take the entry out ({NOT_YET_WITH_REASON[name]}): the register may "
            "only shrink, and one that names a screen already done is decoration."
        )
        return
    assert _READS in text, (
        f"`{name}` opens an `ActionPanel` over a POST that can come back with an "
        "error and never reads what was submitted, so the panel reopens EMPTY — or, "
        "worse, showing what is stored, which quietly undoes what was just typed. "
        "Read it once at the top of the handler (`const fd = await "
        "Astro.request.formData()` … `submitted = submittedValues(fd)`, scoped to "
        "the intent that failed) and paint every field through `fieldValue` / "
        "`fieldChecked`. `localizaciones/index.astro` is the shortest example."
    )


@pytest.mark.parametrize("screen", _screens(), ids=_relative)
def test_every_field_of_a_panel_is_painted_through_the_helper(screen: Path):
    name = _relative(screen)
    text = source(screen)
    if name in NOT_YET_WITH_REASON:
        return

    excused = PAINTED_WITHOUT_THE_HELPER.get(name, {})
    found = unhelped(text)
    unexplained = [e for e in found if not any(marker in e for marker in excused)]
    assert not unexplained, (
        f"`{name}` paints {len(unexplained)} field(s) of its panel without the "
        f"helper: {unexplained}. A field painted from the row being edited is a "
        "field that comes back blank on a creation and comes back with the STORED "
        "value on an edit — undoing what was typed, in front of whoever typed it. "
        "Paint it `fieldValue(submitted, editing, 'name')`, or add the expression "
        "to PAINTED_WITHOUT_THE_HELPER with its reason."
    )

    dead = [marker for marker in excused if not any(marker in e for e in found)]
    assert not dead, (
        f"`{name}` has entries in PAINTED_WITHOUT_THE_HELPER that match no field "
        f"any more: {dead}. Take them out — the register may only shrink, and a "
        "marker that matches nothing is a hole the next painted field slips through."
    )


# ---------------------------------------------------------------------------
# Anti-vacuity over the real tree
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "screen",
    [f for f in _screens() if in_scope(source(f)) and _relative(f) not in NOT_YET_WITH_REASON],
    ids=_relative,
)
def test_the_helper_is_what_holds_each_screen_green(screen: Path):
    """Rename the helper in the real file and the real file has to go red.

    Not a fabricated example: the screen as it is served today, with
    `fieldValue`/`fieldChecked`/`fieldCheckedIn` renamed so that no painted
    field names the helper any more. Both halves have to catch it — the screen
    stops reading the submission AND its fields stop being painted through it.
    """
    name = _relative(screen)
    text = source(screen)

    if name in PANEL_WITHOUT_A_FIELD:
        assert not painted_fields(text), (
            f"`{name}` is in PANEL_WITHOUT_A_FIELD and its panel now paints "
            f"{len(painted_fields(text))} field(s). Take the entry out: from here "
            "on the mutation below is what measures this screen, and it can."
        )
        assert _READS in text, (
            f"`{name}` is in PANEL_WITHOUT_A_FIELD, so the only thing this guard "
            "can hold it by is that it reads the submission for the record form in "
            "the body of the page — and it does not."
        )
        return

    mutated = text.replace(_READS, "RAW(")
    for painter in _PAINTS:
        mutated = mutated.replace(painter, "RAW(")

    assert _READS not in mutated
    assert unhelped(mutated), (
        f"`{name}` passes with the helper RENAMED, so the helper is not what is "
        "holding it green — this guard is not measuring that screen. Most likely "
        "its panel's fields stopped matching `painted_fields` (they lost their "
        f"`value=`/`checked=`), which means the sweep can no longer see them.\n"
        f"Painted fields found: {len(painted_fields(text))}."
    )


def test_the_registers_name_screens_that_exist():
    """A register entry pointing at a file that is gone is decoration, and
    decoration is what a register turns into just before somebody deletes it."""
    for register, label in (
        (PAINTED_WITHOUT_THE_HELPER, "PAINTED_WITHOUT_THE_HELPER"),
        (PANEL_WITHOUT_A_FIELD, "PANEL_WITHOUT_A_FIELD"),
        (NOT_YET_WITH_REASON, "NOT_YET_WITH_REASON"),
    ):
        for name in register:
            assert (STUDIO / name).exists(), f"{label} names `{name}`, which is not there."
