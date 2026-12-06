# SPDX-License-Identifier: AGPL-3.0-or-later
"""A check that FAILS when a studio screen opens its column again with a numeral
that is not `// 01` (issue #204).

`// NN · Nombre` is the most recognisable habit of the system (`DESIGN.md`), and
in the studio it is written BY HAND screen by screen: the numeral is a string, so
the compiler does not look at it, `astro check` does not look at it and `biome`
does not look at it. It is seen by opening the screen, which is how the duplicated
`// 07` of #114 and the two `// 06` of #101 were found.

## What was going on

TWO conventions coexisted. `PageHeader.astro` documented that a section's cover
opens at `00`, and **7 screens** did that; the other **27 opened at `01`**. That
is: the convention was written down and most of the application did the opposite.
(The issue counted 5 against 16 looking only at `PageHeader`; counting the
hand-written kickers too it comes to 7 and 27, over 34 screens with a numeral and
4 without any.)

## Why `01` won, and it is not «because there are more of them»

Three reasons, and the first is the one that decides:

1. **Where the numeral is GENERATED instead of written, it already starts at
   `01`.** The dossier numbers them on its own (`Sheet.new_section`, a counter
   starting at 1) and a tenant's public page counts them too
   (`pages/p/[slug].astro`). They are the only two places in the product where
   nobody can get it wrong, and both say `01`. Choosing `00` on the web would
   have left the same product numbering two different ways depending on the
   surface.
2. **None of the seven `00` screens had a written reason.** It was looked for
   before touching them: not in `DESIGN.md`, not in `README.md`, not in a comment
   beside it. The only thing holding it up was one line of the documentation of a
   `PageHeader` prop.
3. **The `00` group did not even follow its own rule.** «A section's cover» does
   not describe `/studio/spots/nuevo` (a creation form) nor `/studio/storyboards`
   (a listing). And `00` forced an answer to which numeral the first content
   section carries on a screen with NO cover — `01` on some and `02` on others—,
   i.e. swapping one inconsistency for another, which is exactly what the issue
   warned about.

## What is asserted here

**The FIRST numeral of a studio screen is `01`.** Nothing more. In particular,
this does **NOT** demand that the count be contiguous, and that absence is
deliberate: since #100 `DESIGN.md` decides that a conditional section that is not
painted **leaves its gap** —a shoot with no coordinates shows 02, 03, 06…—
because a numeral that is recomputed at paint time stops identifying a section and
starts identifying a position, different on every shoot. A test demanding
contiguity would forbid that decision.

What does apply, and cannot be checked by reading a file, is the rule of #114:
**when a column is touched, the whole column is renumbered.**

## The signal is TEXTUAL, with its two blind spots written down

- **Only the TEMPLATE is looked at**, never the frontmatter. That is where lists
  like the `GROUPS` of `spots/nuevo.astro` live, whose numerals are painted in a
  loop: if they were counted, that screen's first would be the list's and not the
  one at the very top, which is the one read first. The price is that a screen
  whose FIRST numeral came out of a frontmatter constant would pass unlooked at.
  Today there is none.
- **Comments are stripped before looking**, same discipline as
  `test_money_authority.py` and `test_spanish_decimals.py`: explaining a numeral
  beside the fix cannot leave the test red for ever. They are stripped by
  `test_comment_stripping.py`, the only one in the repository since #214, and this
  sweep is the one that asks it for `lines="none"`.

And what stops this being green vacuously —the failure the 0021 and 0048 tests
swallowed for months— are the probes below: every way of writing a numeral is
tested against a fabricated example, so the day somebody invents a sixth form or
breaks a pattern, what falls is the probe and not the silence.
"""

import re
from pathlib import Path

import pytest
from test_comment_stripping import strip_comments

#: The one reader of «this file is a fragment, not a screen» (#257). Imported
#: and never copied: `test_studio_sections.py` is where that question is decided,
#: and two readers of one keyword is how the two stop agreeing.
from test_studio_sections import is_a_partial

ROOT = Path(__file__).resolve().parents[3]

STUDIO = ROOT / "apps/web/src/pages/studio"

DESIGN = ROOT / "DESIGN.md"

PAGE_HEADER = ROOT / "apps/web/src/components/PageHeader.astro"

#: The numeral every studio screen opens with. See the header.
FIRST = "01"

#: The screens that carry NO numeral at all, with their reason. It is a list of
#: decisions, not of debt: a single-piece screen has no column to number, and
#: giving it a lone `// 01` would be an index of a single line.
#:
#: **It may only shrink.** A new screen with no numeral falls here, which is the
#: conversation one wants to have; one that earns its numeral leaves the list.
WITHOUT_NUMERAL_WITH_REASON = {
    "extension/index.astro": (
        "Una sola instrucción: instalar la extensión y acuñar un token. No hay "
        "columna, hay un procedimiento."
    ),
    "perfil.astro": "Un formulario único, el del perfil de la comunidad.",
    "soporte/[id].astro": (
        "Un hilo de conversación. Lo que ordena la pantalla son los mensajes por "
        "fecha, no unas secciones."
    ),
    "spots/mapa.astro": (
        "El mapa a pantalla completa. La pantalla ES el mapa: numerarlo sería "
        "rotular la única sección que hay."
    ),
    "vuelos/[id]/reproducir.astro": (
        "La caja negra (#243). No es una columna, es un cuadro de mando: el mapa, "
        "las cinco gráficas y la línea de eventos son la MISMA cosa mirada a la "
        "vez y las tres se mueven con el mismo cursor. Numerarlas diría que se "
        "leen en orden, que es justo lo contrario de lo que hace esta pantalla. "
        "Mismo caso que el mapa a pantalla completa de aquí arriba."
    ),
    "vuelos/[id]/analisis.astro": (
        "La vista de análisis de la caja negra (#254), y por el MISMO motivo que "
        "la reproducción de aquí arriba: lo que hay debajo de la barra es una "
        "pila de gráficas que comparten cursor y tramo, o sea una sola cosa "
        "mirada a la vez. Numerarlas diría que se leen en orden, y lo que decide "
        "cuántas hay y en qué orden salen es el lector, no la pantalla."
    ),
}

#: The sweep's floor. It is not decorative: if a change in Astro, in the studio
#: kit or in this reader stopped recognising the numerals, what would come out is
#: a zero findings dressed up as green. It is set below what there is today (34
#: screens with a numeral out of 38) so that adding or removing a screen does not
#: force touching this number, and high enough that breaking a pattern does.
MINIMUM_SCREENS_WITH_A_NUMERAL = 25


# --- reading a screen ---------------------------------------------------------


def _plantilla(text: str) -> str:
    """What comes AFTER the frontmatter, which is the only thing painted.

    A `.astro` file's frontmatter goes between two `---` at the start of the file.
    A screen with no frontmatter is all template.
    """
    if not text.startswith("---"):
        return text
    cierre = text.find("\n---", 3)
    return text if cierre == -1 else text[cierre + 4 :]


#: The ways of writing a numeral that exist in the studio today. Each has its
#: probe further down — a form that stops being recognised is a screen that stops
#: being looked at, and that cannot happen in silence.
SHAPES = (
    # The studio kit: <PageHeader n="01" …>, <Kicker n="02" …>,
    # <SectionHeader n="03" …>, <FormPanel n="04" …>.
    re.compile(r"<[A-Z][A-Za-z]*\b[^>]*?\bn=\"([0-9]{2})\""),
    # A reusable block that receives its numeral as a prop, which is the rule of
    # #114: <ShootWeatherPanel numeral="09" />.
    re.compile(r"<[A-Z][A-Za-z]*\b[^>]*?\bnumeral=\"([0-9]{2})\""),
    # The hand-written kicker, older than the kit: <span …>// 01&nbsp;&nbsp;</span>
    re.compile(r"<span[^>]*>//\s*([0-9]{2})&nbsp;"),
    # The kicker of a marketing section: <p class="text-meta">// 03 · …
    re.compile(r">//\s*([0-9]{2})\s*·"),
)


def numerales(source: str) -> list[str]:
    """A screen's numerals, in order of appearance in the template."""
    # `lines="none"` is NOT a preference: this product's kickers are written
    # literally `// 01` INSIDE the markup, so here a `//` is page content and not
    # a comment. It is why the shared comment stripper does not decide that on its
    # own.
    text = strip_comments(_plantilla(source), lines="none")
    hallazgos: list[tuple[int, str]] = []
    for shape in SHAPES:
        hallazgos += [(m.start(), m.group(1)) for m in shape.finditer(text)]
    return [n for _, n in sorted(hallazgos)]


def _screens() -> dict[str, list[str]]:
    """Every studio SCREEN and its numerals — page partials excluded.

    Wave 62, issue #257. A partial (`export const partial = true`) is a FRAGMENT
    of a screen and not one: `/studio/vuelos/libro` answers the logbook's table
    so the page can swap it in without a reload, and what it paints goes INSIDE a
    screen that already carries the numeral column. Giving it a `// 01` of its
    own would print a second index in the middle of somebody else's — and it
    would appear and disappear depending on whether the table had been re-read,
    which is the opposite of what a column is for.

    The recogniser is `test_studio_sections.is_a_partial`, imported and never
    copied: that file is where «this is not a screen» is decided, and two readers
    of one keyword is how the two stop agreeing.
    """
    screens: dict[str, list[str]] = {}
    for f in sorted(STUDIO.rglob("*.astro")):
        source = f.read_text(encoding="utf-8")
        if is_a_partial(strip_comments(source, lines="none")):
            continue
        screens[str(f.relative_to(STUDIO))] = numerales(source)
    return screens


# --- the probes, first --------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('<PageHeader n="00" kicker="Qué tienes" title="Panel" />', ["00"]),
        ('<Kicker n="00" label="Avisos" />', ["00"]),
        ('<SectionHeader n="00" label="Trámites" />', ["00"]),
        ('<FormPanel n="00" label="Nuevo operador">', ["00"]),
        ('<ShootWeatherPanel numeral="00" />', ["00"]),
        ('<span class="text-muted-foreground/70">// 00&nbsp;&nbsp;</span>Lo tuyo', ["00"]),
        ('<p class="text-meta">// 00 · La comunidad</p>', ["00"]),
    ],
)
def test_the_reader_sees_the_five_ways_of_writing_a_numeral(source, expected):
    """The probe that goes RED on purpose.

    A textual sweep whose expression finds nothing is green for ever and measures
    nothing. Every form that exists in the tree is tested here against a
    fabricated example carrying the forbidden numeral: if one of them stops being
    recognised, what falls is this test and not the whole sweep in silence.
    """
    assert numerales(source) == expected


def test_the_reader_counts_neither_the_comments_nor_the_frontmatter():
    """The two exclusions, each with the real case that motivated it.

    The comment is the one in `/studio/index.astro` (`<!-- // 02  Deadlines -->`)
    and the frontmatter one is the `GROUPS` of `/studio/spots/nuevo.astro`.
    """
    source = (
        "---\n"
        "const GROUPS = [{ field: 'drone_types', n: '04', title: 'Ideal para' }];\n"
        "---\n"
        "<!-- // 09  Un comentario de HTML -->\n"
        "{/* // 09 · Un comentario de Astro */}\n"
        '<PageHeader n="01" kicker="Papeleo" title="Documentos" />\n'
    )
    assert numerales(source) == ["01"]


def test_the_sweep_finds_real_screens():
    """Anti-vacuity: a zero findings is not a zero problems."""
    with_a_numeral = [f for f, ns in _screens().items() if ns]
    assert len(with_a_numeral) >= MINIMUM_SCREENS_WITH_A_NUMERAL, (
        f"Only {len(with_a_numeral)} studio screens have a recognisable numeral. "
        "Either half a dozen screens were deleted, or this reader has stopped "
        "recognising one of the SHAPES forms and the sweep is measuring thin air."
    )


# --- the convention -----------------------------------------------------------


def test_every_studio_screen_opens_at_01():
    """The rule, and the only thing asserted about the count.

    See the header: contiguity is NOT demanded, because a conditional section
    that is not painted leaves its gap on purpose since #100.
    """
    culprits = {file: ns[0] for file, ns in _screens().items() if ns and ns[0] != FIRST}
    assert not culprits, (
        "These studio screens open with a numeral that is not "
        f"`// {FIRST}`: {culprits}. The convention is in `DESIGN.md` "
        "(«El numeral de una pantalla del estudio empieza en 01», 2026-08-13). "
        "And if it has to change, THE WHOLE COLUMN of the screen gets renumbered, "
        "not just the first one — that is the rule from #114, already paid for twice."
    )


def test_the_screens_with_no_numeral_are_the_declared_ones():
    """The exception list **may only shrink**.

    A new screen with no numeral is not a bug, it is a decision: here one is
    forced to write it rather than to inherit it.
    """
    screens = _screens()
    without_a_numeral = {f for f, ns in screens.items() if not ns}

    nuevas = without_a_numeral - set(WITHOUT_NUMERAL_WITH_REASON)
    assert not nuevas, (
        f"Studio screens with no numeral at all and no written reason: {sorted(nuevas)}. "
        "Either they get their column starting at `// 01`, or they go into "
        "`WITHOUT_NUMERAL_WITH_REASON` with the sentence that explains it."
    )

    rancias = set(WITHOUT_NUMERAL_WITH_REASON) - without_a_numeral
    assert not rancias, (
        f"These `WITHOUT_NUMERAL_WITH_REASON` entries describe nothing any more: "
        f"{sorted(rancias)}. Either the screen gained its numeral —and then it leaves the "
        "list— or it was renamed. An exception that does not hold stops protecting and "
        "starts lying."
    )


def test_page_header_documents_the_convention_that_is_upheld():
    """The other «done when» of #204.

    `PageHeader.astro` documented on the prop itself that «a section's cover is
    `00`», which is what most of the application was breaking. A note asserting a
    non-existent convention is worse than having no note: it invites somebody to
    lean on it when writing the next screen.
    """
    source = PAGE_HEADER.read_text(encoding="utf-8")
    assert "`00`" not in source, (
        "`PageHeader.astro` documents the `00` numeral again. The studio convention "
        f"has been `// {FIRST}` since 2026-08-13 (#204)."
    )
    assert f"`{FIRST}`" in source, (
        "`PageHeader.astro` has stopped saying which numeral a screen opens with. "
        "It is the place where whoever writes the next one will read it."
    )


def test_the_convention_is_written_in_design():
    """The rule lives in `DESIGN.md`, with its date, or it is not a rule.

    This repository already swallowed a convention that only existed in the
    documentation of a prop; if that sentence disappears from `DESIGN.md`, what is
    left is a test imposing something nobody has written down.
    """
    source = DESIGN.read_text(encoding="utf-8")
    assert "numeral de una pantalla del estudio empieza en 01" in source, (
        "`DESIGN.md` no longer carries the numeral rule. Without it, this "
        "file enforces a convention that is written down nowhere."
    )


#: Screens where the SAME numeral is written twice ON PURPOSE: two branches of one
#: `cond ? a : b` (or `x && …` / `!x && …`) of which only one is ever painted. A
#: reader of the template cannot tell branches apart, so each one is written down
#: with the numeral and why — and the list may only shrink.
EITHER_OR: dict[str, tuple[str, str]] = {
    "incidencias/[id].astro": ("01", "the not-found header and the report's header"),
    "spots/[slug].astro": ("11", "the rating of your OWN spot (a notice) or of someone else's"),
}


def test_no_screen_paints_one_numeral_twice() -> None:
    """Two sections called `// 04` on one screen — the collision of #114, found
    again on the spot card on 2026-09-23 (#301): the block panel (wave 76) took
    `04` while the airspace section below already had it. The numeral is the
    section's identity («mira el 04» by phone), so two of them name nothing."""
    from collections import Counter

    for screen, found in _screens().items():
        repeated = sorted(n for n, c in Counter(found).items() if c > 1)
        allowed = [EITHER_OR[screen][0]] if screen in EITHER_OR else []
        assert repeated == allowed, (
            f"{screen} paints {repeated} more than once (numerals: {found}). Renumber the "
            "column from there down (#114), or —if the two are branches of which only one "
            "is painted— write it into EITHER_OR with why."
        )
