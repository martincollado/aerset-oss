# SPDX-License-Identifier: AGPL-3.0-or-later
"""THE comment stripper of the textual sweeps, and the two probes that bite it.

Nine guards in this directory read the tree of the two webs looking for a signal
—an alpha over a text colour, a `Number(fd.get(...))`, an island that opens a
`<form>`— and **strip the comments before looking**, so as not to accuse the
prose that explains the bug beside its fix. That discipline is correct and
without it the files documenting what they chase would accuse themselves (the
`CamposVolar` case of #211: its header says it «no rellena un `<form>`» and the
first version of that test denounced it for saying exactly the right thing).

What was wrong is HOW. Until 2026-08-13 there were **nine copies** of the same
function spread over nine files —ten functions, because
`test_security_headers.py` carried two—, all of them `re.sub(r"/\\*.*?\\*/", ...)`, and that regex treats any `/*`
as the opening of a block comment — inside a string too, inside an
already-commented line too, glued to a path written in prose too.

**Measured over the tree, which is what turns this into a hole and not a typo**
(issue #214): `apps/web/src/layouts/Studio.astro` explains in a `//` comment that
that screen «solo consulta `/v1/spots/me/*`», and the `/*` at the end of that
glob opens a comment that swallows **7.006 characters of real markup** up to the
next `*/`, 149 lines further down. Everything that falls in there is invisible to
the sweep, **without ever going red** — the same failure shape as the vacuity of
`test_release_paths.py` (#196). And it was not hypothetical: hidden in there
was a `text-muted-foreground/50` that `test_text_contrast` could not see.

## What counts as an opening, and what does not

A `/*` opens a block comment **only** if both hold:

1. **It is in code state.** Not inside a string (`'…'`, `"…"`, `` `…` ``, with
   their escapes), not behind a `//` on a line that is already a comment, not
   inside another block comment nor inside an HTML one.
2. **It is not glued to a path character** (letter, digit, `_`, `-`, `.`, `/`,
   `~`, `:`). Nobody writes `x/* comentario */` in real code; what does get
   written all the time is the tail of a path or of a glob —`/v1/spots/me/*`,
   `../pages/**/*`—, and a `/*` welded to a word or to a slash is always that. A
   genuine opening is preceded by a space, by the start of the file or by `{`,
   `(`, `,`, `;`, `>`.

And it **closes at the first `*/`**, because JavaScript block comments do not
nest. A block that does not close **is not a comment**: the text is left as it
is. It is the safe direction — a sweep that sees too much goes red and somebody
looks at it; one that sees too little stays green for ever, which is exactly
what this issue came to fix.

## The `//` are not decided here, they are decided by whoever sweeps

Because they do not mean the same thing in the two languages that live together
in an `.astro`: in the frontmatter a `//` is a comment, and in the markup it is
CONTENT — the studio's kickers are written literally as `// 01`, and they are
what `test_screen_numeral` counts. So the mode travels as a parameter, with
three values and the reason for each written down in `Lines`. What this does
solve for everybody is the trap that forced the copies to look only at the start
of the line: with the strings understood, the `//` of an `https://…` is no longer
a comment because it goes inside a string (and, outside one, because it is glued
to a `:`).

## The two limits that were REAL, and what they cost (issue #259)

The two bullets that used to live here said this lexer did not know regular
expressions and did not look inside a template's `${…}`, and both closed with «it
can only strip too little, which is a false POSITIVE, and that is loud». **The
second half was wrong, and `apps/web/src/components/agent/AgentPanel.tsx` is where
it was measured.** Neither gap loses a comment where it sits: each one loses the
QUOTE PARITY of everything after it, and from there real comments stay in and real
code goes out — silently, in the file the guards were reading.

Measured on 2026-09-09 against that file, whose JSDoc «A `window.location.reload()`
here would lose the open conversation» came out of the three modes untouched:

- **`const RE_FENCE = /^\\s*```/;` (line 211) carries THREE backticks inside a
  regex.** Read as text, the first two paired up and the third opened a template
  that ran to line 317. Everything between them was a «string».
- **The `new RegExp(...)` of line 351** is a template whose `${…}` holds an array
  of single-quoted strings, and one of them is a pattern made of backticks. Reading
  the template to its next backtick closed it on the FIRST one of those, and from
  there the parity of the whole rest of the file was inverted.

Both are closed: a `/` in code state that cannot be a division opens a literal
that is copied out whole (`_opens_a_regex` / `_end_of_regex`), and a template's
interpolation is walked as CODE (`_end_of_template` / `_end_of_interpolation`).
Measured over both webs the same day: **474 files, exactly ONE changes**, that one,
and only in the direction of stripping MORE comment.

## The limit that is still real

This is a minimal lexer, not a TypeScript or an Astro parser:

- **Telling a regex from a division is decided by what comes BEFORE**, which is
  how every tokeniser answers it and is not perfect: an unusual position could
  read a division as a literal. Bounded twice — a literal must close **on its
  line**, and it is copied out whole, so a wrong guess strips less over at most one
  line, which is the loud direction.
- **A `${…}` that does not balance yields «the template does not close»**, and the
  backtick is then left as one more character. Also the loud direction.
- **The contents of the strings are preserved AS THEY ARE**, they are not
  deleted. That is why understanding strings cannot make a sweep see less than
  before: the only thing that changes is that a `/*` inside one stops swallowing
  the file.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

#: `packages/shared-domain/tests/` → repo root.
ROOT = Path(__file__).resolve().parents[3]

#: What to do with line comments. There is no single right value for the nine
#: sweeps, so each one picks:
#:
#: - `"none"` — they are not touched. What `test_screen_numeral` needs:
#:   its numerals are a `// 01` INSIDE the markup, that is, page content.
#: - `"line_openers"` — the line whose first text is `//` gets stripped. The
#:   default, and what six of the ten copies did.
#: - `"all"` — every `//` up to the end of the line gets stripped. It is only
#:   safe because the strings are understood: without that, a `'https://…'` lost
#:   its host.
Lines = Literal["none", "line_openers", "all"]

#: A character that can be part of a path, of a glob or of a URL. A `/*` glued to
#: one of these does NOT open a comment — see the header.
_PATH = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-./~:")

#: The only thing that needs looking at character by character. Everything else
#: is copied in one go, which is what keeps this cheap over the two whole webs.
#:
#: **The bare `/` is LAST on purpose.** `re` takes the first alternative that
#: matches at a position, so `/*` and `//` still win over it and the two comment
#: branches below keep reading exactly what they read before; what the new
#: alternative catches is the `/` that opens a REGULAR EXPRESSION — see
#: `_end_of_regex`.
_INTERESANTE = re.compile(r"""['"`]|/\*|//|<!--|/""")

#: After one of these, a `/` cannot be a division: there is no left operand to
#: divide. It is the classic way of telling JavaScript's two slashes apart and
#: it is deliberately SHORT — `<`, `>` and `}` are NOT in it, because in an
#: `.astro` or a `.tsx` those precede `</div>` and `{...props} />`, which are
#: markup and not arithmetic.
_BEFORE_A_REGEX = frozenset("(,=:[!&|?;+-*%^~{")

#: The other half of the same rule: a `/` right after one of these words opens a
#: regex too (`return /^a/.test(x)`), and after any other identifier it is a
#: division (`total / count`).
_WORDS_BEFORE_A_REGEX = frozenset(
    {
        "return",
        "typeof",
        "case",
        "in",
        "of",
        "do",
        "else",
        "yield",
        "await",
        "new",
        "delete",
        "void",
        "throw",
    }
)


def _fin_de_cadena(text: str, i: int) -> int:
    """Index just after the closing quote, or -1 if it does not close.

    A single or double quote that reaches the end of the line without closing was
    not a string: almost always it is an apostrophe in the markup's prose. A
    TEMPLATE is another matter and it has its own function, because its `${…}` is
    code and can hold quotes of its own.
    """
    comilla = text[i]
    if comilla == "`":
        return _end_of_template(text, i)
    j = i + 1
    n = len(text)
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == comilla:
            return j + 1
        if c == "\n":
            return -1
        j += 1
    return -1


def _end_of_template(text: str, i: int) -> int:
    """Index just after a template's closing backtick, or -1 if it does not close.

    **The `${…}` is walked as CODE and not as text**, which is the difference
    between this and reading to the next backtick. What it costs to get wrong is
    measured in this module's header: one template holding a quoted backtick
    inside its interpolation flips the parity of every quote in the rest of the
    file, and from there real comments stay in and real code goes out.
    """
    j = i + 1
    n = len(text)
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == "`":
            return j + 1
        if c == "$" and text.startswith("${", j):
            j = _end_of_interpolation(text, j + 2)
            if j == -1:
                return -1
            continue
        j += 1
    return -1


def _end_of_interpolation(text: str, j: int) -> int:
    """Index just after the `}` that closes a `${`, or -1 if it never closes.

    Braces are counted, and the strings, templates and regexes inside are
    consumed whole so that a `}` written inside one of them does not close
    anything. An interpolation that does not balance yields -1, which puts the
    whole template back to «it does not close»: the backtick is then left as one
    more character, and stripping less is the loud direction.
    """
    depth = 1
    n = len(text)
    while j < n:
        c = text[j]
        if c in "'\"`":
            end = _fin_de_cadena(text, j)
            j = j + 1 if end == -1 else end
            continue
        if c == "/" and not text.startswith(("//", "/*"), j) and _opens_a_regex(text, j):
            end = _end_of_regex(text, j)
            j = j + 1 if end == -1 else end
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return -1


def _opens_the_line(text: str, i: int) -> bool:
    """Is `//` the first thing there is on its line?"""
    return not text[text.rfind("\n", 0, i) + 1 : i].strip()


def _opens_a_regex(text: str, i: int) -> bool:
    """Does the `/` at `i` open a regular expression, or is it a division?

    The question is answered by what comes BEFORE, which is how every JavaScript
    tokeniser answers it: after a value —an identifier, a number, a `)`, a `]`, a
    string— a `/` divides; after an operator, a comma, an opening bracket or one
    of the words in `_WORDS_BEFORE_A_REGEX`, it opens a literal.

    Nothing here needs to be perfect and the reason is in `strip_comments`: a
    literal is copied out WHOLE, so mistaking a division for one strips less, and
    stripping less is the loud direction.
    """
    before = text[:i].rstrip(" \t")
    if not before or before.endswith("\n"):
        # The start of a line is not enough: `/` there is nearly always the `/`
        # of a `</div>` or of a path written in prose, never a literal.
        return False
    last = before[-1]
    if last in _BEFORE_A_REGEX:
        return True
    if last.isalnum() or last == "_":
        word = re.search(r"[A-Za-z_$][A-Za-z0-9_$]*$", before)
        return word is not None and word.group(0) in _WORDS_BEFORE_A_REGEX
    return False


def _end_of_regex(text: str, i: int) -> int:
    """Index just after a regular expression literal's closing `/`, or -1.

    **It is bounded by the line, and that bound is the language's**: a regex
    literal cannot carry a raw newline, so one that does not close on its line is
    not a literal and the `/` is left as one more character. That is what keeps
    the damage of a wrong guess to a single line — the same shape as
    `_fin_de_cadena`'s rule for a quote in the prose.

    A `/` inside a character class does not close anything (`/[/]/`), and an
    escaped one does not either.
    """
    j = i + 1
    n = len(text)
    in_class = False
    while j < n:
        c = text[j]
        if c == "\n":
            return -1
        if c == "\\":
            j += 2
            continue
        if c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        elif c == "/" and not in_class:
            # The flags travel with it: they are letters and copying them out
            # changes nothing, but leaving them behind would put the scanner back
            # on an `i` that is no longer code.
            j += 1
            while j < n and text[j].isalpha():
                j += 1
            return j
        j += 1
    return -1


def strip_comments(text: str, *, lines: Lines = "line_openers") -> str:
    """The source without its comments, with the strings understood.

    Strips `/* … */`, its JSX variant `{/* … */}` (braces included, so as not to
    leave a stray `{}` where a comment used to be), `<!-- … -->` and —depending on
    `lines`— the `//`. Every comment is replaced by the line breaks it
    contained, or by a space if it fitted on one line: that way two identifiers
    that were separated by a comment do not get glued together and the file's line
    numbers do not move.
    """
    parts: list[str] = []
    i = 0
    n = len(text)

    while i < n:
        m = _INTERESANTE.search(text, i)
        if m is None:
            parts.append(text[i:])
            break

        opening = m.start()
        mark = m.group(0)
        previous = text[opening - 1] if opening else ""
        closing: int

        if mark in ("'", '"', "`"):
            closing = _fin_de_cadena(text, opening)
            if closing == -1:  # an apostrophe in the prose, not a string
                parts.append(text[i : opening + 1])
                i = opening + 1
                continue
            parts.append(text[i:closing])  # the string is preserved WHOLE
            i = closing
            continue

        if mark == "/*":
            if previous in _PATH:  # the tail of a path or of a glob
                parts.append(text[i : opening + 2])
                i = opening + 2
                continue
            cierre = text.find("*/", opening + 2)
            if cierre == -1:  # with no closing it is not a comment: leave it visible
                parts.append(text[i:])
                break
            closing = cierre + 2
            with_braces = previous == "{" and closing < n and text[closing] == "}"
            start = opening - 1 if with_braces else opening
            end = closing + 1 if with_braces else closing
            parts.append(text[i:start])
            parts.append(_gap(text, start, end))
            i = end
            continue

        if mark == "/":
            # A regular expression literal, copied out WHOLE and never looked
            # inside. What it protects against is measured and it is in this
            # module's header: `const RE_FENCE = /^\s*```/;` carries THREE
            # backticks, and reading them as text opened a template string that
            # ran on for a hundred lines and took the file's quote parity with it.
            end_of_regex = _end_of_regex(text, opening) if _opens_a_regex(text, opening) else -1
            if end_of_regex == -1:
                parts.append(text[i : opening + 1])
                i = opening + 1
                continue
            parts.append(text[i:end_of_regex])
            i = end_of_regex
            continue

        if mark == "//":
            strip_it = lines == "all" or (
                lines == "line_openers" and _opens_the_line(text, opening)
            )
            if not strip_it or previous in _PATH or lines == "none":
                parts.append(text[i : opening + 2])
                i = opening + 2
                continue
            salto = text.find("\n", opening)
            closing = n if salto == -1 else salto
            parts.append(text[i:opening])
            parts.append(" ")
            i = closing
            continue

        # `<!--`
        cierre = text.find("-->", opening + 4)
        if cierre == -1:
            parts.append(text[i:])
            break
        closing = cierre + 3
        parts.append(text[i:opening])
        parts.append(_gap(text, opening, closing))
        i = closing

    return "".join(parts)


def _gap(text: str, start: int, end: int) -> str:
    newlines = text.count("\n", start, end)
    return "\n" * newlines if newlines else " "


# --------------------------------------------------------------------------
# 1 · The probe that goes red on purpose
# --------------------------------------------------------------------------

#: Prose with a path inside it and, BELOW, three real violations. The first half
#: is the exact shape of `layouts/Studio.astro`, and the other two are the other
#: two ways of writing the same `/*` without meaning a comment.
#: **The block at the end is not decoration**: it is what gives the broken sweep
#: a `*/` to reach, just as in the real file. Without it, the naive regex finds
#: no closing, swallows nothing and the probe would pass with everything wrong.
CASE_PATH_IN_PROSE = """\
---
// Esta pantalla no lista nada ajeno — solo consulta `/v1/spots/me/*`: tu
// firma, tu ficha y tu libro mayor.
const paginas = import.meta.glob('../pages/**/*.astro');
---
<p>Las rutas bajo /studio/spots/* son tuyas.</p>
<span class="text-muted-foreground/70">Un alfa de verdad</span>
<input type="number" value={Number(fd.get('peso'))} />
<style>
  /* Un comentario de verdad, el que cierra los tres falsos de arriba. */
</style>
"""

#: A REAL comment with a «violation» inside it. It is the `CamposVolar` case of
#: #211 taken to all three signals at once: if this is seen, the sweep accuses
#: whoever explains the bug, and then the file documenting the rule cannot name
#: it.
CASE_A_REAL_COMMENT = """\
---
/**
 * Este componente NO rellena un `<form>`, y no usa `text-muted-foreground/70`
 * ni `Number(fd.get('peso'))` ni `type="number"`: ver la cabecera.
 */
---
<p>Nada que ver aquí</p>
"""

#: THE REAL-FILE PROBE IS GONE, and why (2026-09-23, issue #301).
#:
#: Until then two more tests measured the bug against `layouts/Studio.astro`: the
#: naive sweep swallowed 7.006 characters of its markup on 2026-08-13 and 2.734 on
#: 2026-09-09, up to and including the `aria-hidden` separator of the studio's
#: header. The header's two rows went away with the sidebar of #301, and with them
#: the comment that quoted `/v1/spots/me/*`: measured the same day over every
#: `.astro`, `.tsx` and `.ts` of `apps/web/src`, the naive sweep and this lexer now
#: see the SAME alphas in every file — no file of the tree reproduces the bug.
#:
#: That is not the bug gone: it is the tree no longer holding an instance of it.
#: The shape is kept alive by `CASE_PATH_IN_PROSE`, which is written after the real
#: file and is demanded to BREAK the naive sweep first (the probe below), so the
#: lesson of vacuity (#196) still holds. If a new file ever reproduces it, point a
#: real-file probe at that file again.


def test_the_synthetic_case_BREAKS_the_naive_sweep() -> None:
    """First: demonstrate that the laboratory case reproduces the bug.

    A probe that does not go red with the bad code proves nothing — it is the
    lesson of vacuity (#196). Here the BROKEN comment stripper, the one of the
    nine copies, is run, and it is required to swallow the three violations.
    """
    naive = re.sub(r"/\*.*?\*/", "", CASE_PATH_IN_PROSE, flags=re.S)
    assert "text-muted-foreground/70" not in naive
    assert "Number(fd.get(" not in naive
    assert 'type="number"' not in naive


def test_a_path_in_prose_does_not_hide_what_comes_after_it() -> None:
    """And the probe: with the lexer, the three violations HAVE to be visible.

    The three ways of writing `/*` without meaning a comment, and each one is
    covered by a different mechanism: the `//` one is covered by reading from
    left to right (the line comment eats its own line BEFORE the `/*` can open
    anything), the string one is covered by the quotes, and the markup one is
    covered by the path-character rule.
    """
    clean = strip_comments(CASE_PATH_IN_PROSE)
    assert "text-muted-foreground/70" in clean
    assert "Number(fd.get(" in clean
    assert 'type="number"' in clean
    assert "'../pages/**/*.astro'" in clean
    assert "/studio/spots/*" in clean
    assert "libro mayor" not in clean, "and the comments are still stripped whole"
    assert "el que cierra los tres falsos" not in clean


def test_a_real_comment_is_still_invisible() -> None:
    """The opposite probe, which is the one that stops it being «fixed» by no
    longer stripping.

    Without this, a comment stripper that stripped nothing would pass the probe
    above with honours.
    """
    clean = strip_comments(CASE_A_REAL_COMMENT)
    assert "text-muted-foreground/70" not in clean
    assert "Number(fd.get(" not in clean
    assert 'type="number"' not in clean
    assert "<form" not in clean
    assert "Nada que ver aquí" in clean


# --------------------------------------------------------------------------
# 2 · The lexer, piece by piece
# --------------------------------------------------------------------------


def test_a_string_neither_opens_nor_closes_comments() -> None:
    source = "const glob = '../pages/**/*.astro';\nconst señal = 'text-foreground/70';"
    clean = strip_comments(source)
    assert "'../pages/**/*.astro'" in clean
    assert "text-foreground/70" in clean


def test_an_escaped_quote_does_not_close_the_string() -> None:
    source = "const s = 'lo que \\'dijo\\' /* no es comentario */ ella';\nconst t = 'sigo';"
    clean = strip_comments(source)
    assert "no es comentario" in clean
    assert "const t = 'sigo';" in clean


def test_a_backtick_template_does_not_open_a_comment_either() -> None:
    source = "const url = `${base}/v1/spots/me/*`;\nconst clase = 'text-muted-foreground/70';"
    assert "text-muted-foreground/70" in strip_comments(source)


def test_an_apostrophe_in_the_prose_does_not_eat_the_line() -> None:
    """A quote that does not close on its line is prose, not a string."""
    source = '<p>l\'altre dia</p>\n<span class="text-muted-foreground/70">x</span>'
    assert "text-muted-foreground/70" in strip_comments(source)


def test_the_jsx_comment_goes_away_with_its_braces() -> None:
    clean = strip_comments("<div>{/* text-foreground/70 */}</div>")
    assert clean == "<div> </div>"


def test_the_html_comment_goes_away_too() -> None:
    assert "oculto" not in strip_comments("<p>visible</p><!-- oculto --><p>otro</p>")


def test_an_unclosed_block_is_NOT_a_comment() -> None:
    """It fails toward seeing too much, which is loud; never toward going blind."""
    assert "text-foreground/70" in strip_comments("/* me olvidé de cerrar\ntext-foreground/70")


def test_the_line_breaks_are_preserved() -> None:
    """A three-line comment leaves three lines: the numbers do not move."""
    source = "a\n/* uno\n dos\n tres */\nb"
    assert strip_comments(source).count("\n") == source.count("\n")


def test_the_line_comment_modes() -> None:
    source = "const a = 1; // un comentario\n// otro comentario\nconst b = 2;"
    untouched = strip_comments(source, lines="none")
    openers = strip_comments(source, lines="line_openers")
    all_stripped = strip_comments(source, lines="all")
    assert "un comentario" in untouched and "otro comentario" in untouched
    assert "otro comentario" not in openers and "un comentario" in openers
    assert "un comentario" not in all_stripped and "otro comentario" not in all_stripped


def test_a_url_survives_the_most_aggressive_mode() -> None:
    """The reason the nine copies did not dare touch the `//`."""
    source = "const a = 'https://lowlevel.studio/p/x';\nconst b = https://sin.comillas;"
    clean = strip_comments(source, lines="all")
    assert "https://lowlevel.studio/p/x" in clean
    assert "https://sin.comillas" in clean


# --------------------------------------------------------------------------
# 3 · The parity the two gaps of #259 took with them
# --------------------------------------------------------------------------

#: The file where it was measured, and the sentence it cost. That JSDoc explains
#: why `AgentPanel.tsx` does NOT reload the page, so `test_no_reload.py` reading it
#: as code is the guard accusing the note that states its own rule — and 62d had to
#: work around it with a second, coarser reader.
DESYNCED_FILE = ROOT / "apps/web/src/components/agent/AgentPanel.tsx"
THE_JSDOC = "A `window.location.reload()` here would lose the open conversation."


def test_the_JSDOC_of_the_agent_panel_is_a_comment_in_the_three_modes() -> None:
    """The case of #259, against the tree and not against a laboratory string.

    It was RED in the three modes on 2026-09-09 — the whole file came out of the
    lexer with its comments intact from line 351 on — and both causes are the
    module header's: a regex holding three backticks, and a template whose `${…}`
    holds backticks inside quotes. Neither of them is anywhere near this JSDoc,
    which is exactly what makes the failure worth a test: what those two lose is
    not their own comment, it is the QUOTE PARITY of everything after them.
    """
    source = DESYNCED_FILE.read_text(encoding="utf-8")
    assert THE_JSDOC in source, (
        f"{DESYNCED_FILE.name} no longer carries the sentence this was measured on. "
        "Measure again on whatever states the rule there now — do not delete the test"
    )
    for mode in ("none", "line_openers", "all"):
        assert THE_JSDOC not in strip_comments(source, lines=mode), (
            f"in mode {mode!r} the JSDoc of {DESYNCED_FILE.name} comes out as code. Any "
            "guard reading that file measures it wrong, and the failure is silent"
        )


def test_the_naive_lexer_STILL_loses_the_parity_of_that_file() -> None:
    """The probe, so the one above cannot pass for the wrong reason.

    The failure is reproduced with the lexer as it was before #259 — regexes and
    interpolations read as plain text — over the same bytes. If this stops going
    wrong, it is the file that changed and the case has to be measured again, not
    the bug that went away.
    """
    source = DESYNCED_FILE.read_text(encoding="utf-8")
    i, n, out = 0, len(source), []
    while i < n:
        m = re.compile(r"""['"`]|/\*|//|<!--""").search(source, i)
        if m is None:
            out.append(source[i:])
            break
        opening, mark = m.start(), m.group(0)
        if mark in ("'", '"', "`"):
            j, closing = opening + 1, -1
            while j < n:
                if source[j] == "\\":
                    j += 2
                    continue
                if source[j] == mark:
                    closing = j + 1
                    break
                if source[j] == "\n" and mark != "`":
                    break
                j += 1
            if closing == -1:
                out.append(source[i : opening + 1])
                i = opening + 1
                continue
            out.append(source[i:closing])
            i = closing
            continue
        if mark == "/*":
            cierre = source.find("*/", opening + 2)
            if cierre == -1:
                out.append(source[i:])
                break
            out.append(source[i:opening])
            i = cierre + 2
            continue
        if mark == "//":
            salto = source.find("\n", opening)
            out.append(source[i:opening])
            i = n if salto == -1 else salto
            continue
        cierre = source.find("-->", opening + 4)
        if cierre == -1:
            out.append(source[i:])
            break
        out.append(source[i:opening])
        i = cierre + 3
    assert THE_JSDOC in "".join(out), (
        "the lexer of before #259 no longer leaves that JSDoc visible, so this file "
        "has stopped reproducing the bug: measure it again before trusting the test above"
    )


def test_a_regex_with_backticks_does_not_open_a_string() -> None:
    """The first cause, boiled down: three backticks inside a regex literal."""
    source = "const RE = /^\\s*```/;\nconst a = 'x'; // text-foreground/70\nconst b = 1;"
    clean = strip_comments(source, lines="all")
    assert "text-foreground/70" not in clean, "the comment after the regex was not stripped"
    assert "const b = 1;" in clean


def test_an_interpolation_holding_backticks_does_not_swallow_the_file() -> None:
    """The second: a template whose `${…}` carries a quoted backtick."""
    source = "const RE = `(${['`code`', 'x'].join('|')})`;\n// text-foreground/70\nconst b = 1;"
    clean = strip_comments(source, lines="all")
    assert "text-foreground/70" not in clean, "the comment after the template was not stripped"
    assert "const b = 1;" in clean


def test_a_division_is_not_read_as_a_regular_expression() -> None:
    """The other direction, which is what keeps the guess conservative.

    A `/` after a value divides; only after an operator, a bracket or one of the
    words does it open a literal. Getting this wrong strips LESS, never more, and
    only over one line — but a division read as a regex over a whole file would be
    the parity bug back again with a new cause.
    """
    source = "const media = total / count; // text-foreground/70\nconst b = 2;"
    clean = strip_comments(source, lines="all")
    assert "total / count" in clean
    assert "text-foreground/70" not in clean


def test_the_closing_slash_of_a_JSX_tag_is_not_a_literal() -> None:
    """`<Foo {...props} />` and `</div>`: the two shapes `_BEFORE_A_REGEX` leaves
    out on purpose, because in an `.astro` or a `.tsx` they are markup."""
    source = "<div><Foo {...props} /></div>\n// text-foreground/70\n<p>visible</p>"
    clean = strip_comments(source, lines="all")
    assert "<Foo {...props} />" in clean and "</div>" in clean
    assert "text-foreground/70" not in clean
    assert "<p>visible</p>" in clean
