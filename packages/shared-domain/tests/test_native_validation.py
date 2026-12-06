# SPDX-License-Identifier: AGPL-3.0-or-later
"""A sweep that FAILS when a form field goes back to blocking the whole form.

The rule is written in `CLAUDE.md` and three times in `DESIGN.md`, and it always
says the same thing: **native constraint validation refuses to submit ANYTHING
when one field fails**. It does not mark the field and let the rest through — the
browser silently cancels the submit, so a mistyped address in one box stops the
other twenty-three from being saved. This product's decision on identity data is
that nothing blocks: the API answers 200 with a warning inside, because a check
digit says something is inconsistent, never WHAT is inconsistent, and the person
holding the document knows better than the algorithm.

## Why this file exists (review #168)

The rule had a guard and the guard only covered ONE of the attributes. The sweep
in `test_spanish_decimals.py` looks for `type="number"`, because that is where the
comma is eaten before anybody can parse it — a correct check, argued for numbers,
and its docstring makes exactly this argument about `min`/`max` blocking the
form. Nothing looked at `type="email"`, and one was alive in
`/studio/ajustes` (the public portfolio's contact address): it blocked the four
fields it shares a form with. **Every other occurrence in the tree is prose
explaining why it is not used** — five files that say so and one that did it.

## What it sweeps, and what it deliberately does not

`type="email"` and `type="url"`: the two FORMAT constraints on an input whose
answer this repository has already decided (`type="text"` plus `inputmode`), and
whose failure mode is exactly the one above. `type="number"` stays in the other
file, where its own argument lives.

**`required` and `pattern` are NOT swept here, and that is written down rather
than forgotten.** `required` is used in 29 files today — mostly `<select>`s with
no empty option, which is a different question and a different decision — and
`pattern` in one. Sweeping them now would produce a list of exceptions longer
than the rule, and a check that accuses in false is a check somebody silences.
They are debt with a name, not an oversight.

And the sweep earned its keep the first time it ran: besides the field the review
named, it found **two more in the panel**, which nobody had looked at. It already
read both trees then — the panel was never outside its reach, only outside
anybody's attention — so what those two needed was not a wider sweep but the fix
and a decision. Both were closed in wave 35 and `PENDING` is **empty**: the whole
product now answers a mistyped address with a message from the SERVER instead of
a submit the browser cancels without saying so.

Same shape as its neighbours: it reads the tree from a floor above the
applications (`shared-domain` cannot IMPORT from `apps/*`, but a test can READ
it) and it strips comments first, or a file explaining the trap next to its fix
would accuse itself — the `CamposVolar` case of #211.
"""

import re
from pathlib import Path

from test_comment_stripping import strip_comments

ROOT = Path(__file__).resolve().parents[3]

#: The tree with forms. `packages/` has no markup, so it is not read here.
TREES = ("apps/web/src",)

#: The attribute values that make the browser validate the FORMAT of a field.
#: `number` lives in `test_spanish_decimals.py` with its own argument, which is about
#: the comma being eaten before anything can read it.
TYPES = ("email", "url")

SIGNAL = re.compile(r"""type\s*[=:]\s*\{?\s*["'](email|url)["']""")

#: **Fields that still block their whole form. EMPTY since 2026-08-14, and the
#: emptiness is the statement.**
#:
#: It held two, both in the PANEL, found by this sweep the first time it ran —
#: which is the point of writing a sweep instead of fixing the one field a review
#: named. Both were closed in wave 35 and each left a reason worth keeping:
#:
#: - `invitados.astro`: the address of somebody being invited to the closed beta.
#:   Same shape as the studio's own invite form, already `type="text"`.
#: - `cupones.astro`: worse, because the attribute contradicted the field. That
#:   box is a SEARCHER whose own placeholder says «nombre o correo…», so with a
#:   name typed in it the browser refused to submit — a field that could not hold
#:   what it advertised, and only with JavaScript off, which is the half nobody
#:   tries.
#:
#: This list may only SHRINK, and `test_the_list_does_not_lie` enforces that. An
#: empty list asserts «none»; it is not the same as «nobody has looked».
PENDING: frozenset[str] = frozenset()


def _sources() -> dict[str, str]:
    excluded = ("/node_modules/", "/dist/", "/.astro/")
    found: dict[str, str] = {}
    for base in TREES:
        for path in (ROOT / base).rglob("*"):
            if path.suffix not in {".astro", ".ts", ".tsx"} or not path.is_file():
                continue
            if any(part in str(path) for part in excluded):
                continue
            found[str(path.relative_to(ROOT))] = strip_comments(path.read_text(encoding="utf-8"))
    return found


def _belongs_to_an_input(body: str, position: int) -> bool:
    """Does that `type="email"` accuse a FIELD, or is it another tag's attribute?

    Same distinction `test_spanish_decimals.py` had to make twice (TypeScript's bare
    `number`, then recharts' `<XAxis type="number">`): what the rule is about is
    the native validation of an `input` element and of no other. Outside any tag
    —`{ type: 'email' }` in a config object— it still accuses, because there is
    no way to know which element will end up carrying it.
    """
    opening = body.rfind("<", 0, position)
    if opening == -1 or ">" in body[opening:position]:
        return True
    tag = re.match(r"<([A-Za-z][\w.-]*)", body[opening:position])
    return tag is None or tag.group(1).lower() == "input"


def _with_native_validation() -> set[str]:
    return {
        name
        for name, body in _sources().items()
        if any(_belongs_to_an_input(body, m.start()) for m in SIGNAL.finditer(body))
    }


def test_no_field_blocks_its_whole_form_with_a_native_type():
    """`type="email"` does not mark the box: it cancels the submit, in silence.

    That is the finding of review #168 on `/studio/ajustes`, and the reason the
    same attribute is absent —with its reason written— from the MIR's pilot
    email, the crew record, the invite form and the two public forms.
    """
    fresh = _with_native_validation() - PENDING
    assert not fresh, (
        f"these fields use a native validating type ({', '.join(TYPES)}): {sorted(fresh)}. "
        'It does not flag the field, it refuses to submit the WHOLE form: use `type="text"` '
        'with `inputmode="email"` (or `"url"`) and let the API answer 200 with its warning '
        "inside — see `aerset_domain/identity.py`."
    )


def test_the_list_does_not_lie():
    """A file that was fixed has to LEAVE the list.

    Otherwise the debt becomes the permanent exception nobody revisits, and then
    it protects backwards. Same rule as in `test_money_authority.py`.
    """
    fixed = PENDING - _with_native_validation()
    assert not fixed, f"these no longer block: drop them from PENDING {sorted(fixed)}"


def test_the_sweep_is_not_green_by_vacuity():
    """The probe, and it is half the value of the file.

    A textual sweep whose expression finds nothing is green for ever and measures
    nothing — which is exactly what happened for months to the tests of 0021 and
    0048, and what #196 paid for again. So the shapes it has to catch are
    exercised here, with the two it has to LET THROUGH beside them.
    """
    caught = '<input type="email" name="x" />\n<input type=\'url\' />'
    assert len([m for m in SIGNAL.finditer(caught) if _belongs_to_an_input(caught, m.start())]) == 2

    # An attribute of something that is not a field, and a bare TypeScript type.
    safe = '<XAxis type="email" />\nlet x: url;\nconst t: "email" = "email";'
    assert not [m for m in SIGNAL.finditer(safe) if _belongs_to_an_input(safe, m.start())]


def test_prose_explaining_the_rule_is_not_an_accusation():
    """The five files that NAME the attribute to say they do not use it.

    They are the reason comments are stripped before looking: `/contacto`,
    `/lista-de-espera`, `/studio/mir`, `/studio/tripulacion/[id]` and the invite
    form in `/studio/ajustes` all write `type="email"` inside a comment to
    explain why the field is not one. Without the lexer this sweep would be red
    on the five files that got it RIGHT.
    """
    explaining = [
        "apps/web/src/pages/contacto/index.astro",
        "apps/web/src/pages/lista-de-espera/index.astro",
        "apps/web/src/pages/studio/mir/index.astro",
        "apps/web/src/pages/studio/tripulacion/[id].astro",
    ]
    sources = _sources()
    for path in explaining:
        raw = (ROOT / path).read_text(encoding="utf-8")
        assert 'type="email"' in raw, f"{path} no longer explains the rule; review this list"
        assert path not in _with_native_validation(), f"{path} has a real field"
        assert path in sources
