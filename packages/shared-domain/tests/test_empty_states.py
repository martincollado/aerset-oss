# SPDX-License-Identifier: AGPL-3.0-or-later
"""A list-shaped box with no list and no sentence is a bug, and it is silent.

Wave 54, from the studio-wide empty-state sweep of 2026-09-08. Forty-three
screens live under `apps/web/src/pages/studio/`, and most of them already
answer «aquí no hay nada, y esto es lo que puedes hacer» — that is what
`components/EmptyState.astro` was written for and it is used across sixteen of
them. What the sweep measured is the OTHER half: three containers that painted
the SHAPE of a list —a hairline, a `0/0`, a `<select required>`— over nothing at
all, with no sentence and no next step.

## Why the register is written by hand, and why that is not the weak half

The obvious sweep — «find every `.map(` in the studio tree and demand a guard» —
was written first and measured: **sixty-odd hits, and almost all of them are
constants** (`SPAIN_REGIONS`, `DOCUMENT_CATEGORIES`, `LOCALES`, the option lists
of `lib/forms.ts`). A vocabulary of nineteen autonomous communities cannot be
empty, so demanding an empty state for it is an accusation in false, and a list
of accusations in false is a list somebody ends up silencing — the failure this
repository has written down for `test_no_promises.py` and for
`test_definer_under_force.py`. So what is held here is what was MEASURED, one
entry at a time, and the guard is the expression that keeps each fix alive.

**The register may only GROW**, which is the opposite direction from
`STILL_UNKEYED_WITH_REASON` and the rest, and the reason is that it holds fixes
and not debt: every screen somebody guards from now on adds a line, and removing
one goes red naming the container. The half that rots is checked too — an entry
whose file or whose guard is gone fails here rather than sitting as decoration.

## What this file can and cannot see

It sees the GUARD, textually, with the comments taken out by the house lexer
(#214) so that a comment explaining the empty state cannot stand in for it. It
cannot see whether the words are any good, and it cannot find the container
nobody has measured yet — that is a person opening the screen with no data. The
blind spot is written here rather than papered over with a sweep that would
accuse the option list of a `<select>`.
"""

from __future__ import annotations

import re
from pathlib import Path

from test_comment_stripping import ROOT, strip_comments

#: The studio's screens. Everything under here is served behind a session and
#: carries the tenant's own data, which is what makes a container here able to
#: be empty at all — a marketing page has no rows.
STUDIO = ROOT / "apps/web/src/pages/studio"

#: `file → {container: guard}`. The container is what a person sees; the guard is
#: the expression that has to survive in the file for that container not to be
#: painted over nothing. **It may only grow.**
#:
#: The three of 2026-09-08 were measured by reading each screen with no data:
#:
#:   - the shoot's own checklist painted `0/0`, a zero-width progress bar and an
#:     empty box, and that checklist is DERIVED (it comes out of evaluating the
#:     shoot), so an empty one is a fact about our catalogue and not about the
#:     flight — the copy says exactly that, which is rule #223;
#:   - the filings' checklist did the same one screen along, right under the
#:     section that already says out loud that nothing applies;
#:   - and the repair form painted a `<select required>` fed from an empty
#:     inventory: no options, nothing to pick, no sentence. A form that cannot be
#:     completed reads as broken rather than as «todavía no toca», and the first
#:     action is not on that screen at all — it is the inventory.
GUARDED: dict[str, dict[str, str]] = {
    # Wave 65, issue #260. The zone of operation is a screen that OPENS empty for
    # every location that existed before areas did, which is all of them: without
    # a sentence there, a page whose whole subject is a map would be a title, a
    # lead and a gap — and the reader could not tell «nobody has drawn this yet»
    # from «the crossing came back with nothing». The empty state says the first
    # and carries the way out, which is the only action the screen has.
    "apps/web/src/pages/studio/localizaciones/[id].astro": {
        "the areas of a location nobody has drawn yet": "areas.length === 0 ?",
    },
    # #338: the shoot's production checklist moved from its record to its
    # «Checklists» screen, and its guard with it.
    "apps/web/src/pages/studio/rodajes/[id]/checklists.astro": {
        "the shoot's own checklist, when the engine produced no item": "production.length === 0 &&",
    },
    "apps/web/src/pages/studio/rodajes/[id]/operaciones.astro": {
        "the filings' checklist, when no filing applies": "totalP === 0 ?",
    },
    "apps/web/src/pages/studio/equipo/reparaciones.astro": {
        "the «anotar una avería» form, with an empty inventory": "equipos.length === 0 ?",
    },
    # The two of 2026-09-09, wave 58 (issue #245, phase 4 «Flota»). Both are
    # sections that paint eleven panels of figures, so both had to answer the
    # question before painting one — and both guards live in the SCREEN and not in
    # the component that draws the section, precisely so this sweep can see them:
    # it reads `pages/studio/**` and nothing else.
    #
    # The panel's has THREE states and only one of them is this register's: `null`
    # («hoy no puedo sumarlos», our summary failed or the route is not there yet) is
    # a notice and not an empty state, because it is a fact about us and not about
    # the studio. The empty state is the other branch — nothing flown — and that is
    # the one guarded here.
    "apps/web/src/pages/studio/index.astro": {
        "the panel's «Vuelos» section, with nothing flown": "!hasFlights(flightStats) ?",
    },
    "apps/web/src/pages/studio/equipo/index.astro": {
        "the batteries' «Salud» section, with no battery in the inventory": (
            "batteries.length === 0 ?"
        ),
    },
    # The one of 2026-09-09, wave 64 (issue #249, the community box). The strip is
    # painted for EVERY studio and not only for the ones that have a suggestion,
    # which is what makes an empty state necessary rather than optional: with no
    # repeated field the section is a title, a lead and nothing, and «no hay
    # sugerencias» would leave somebody wondering whether the sweep is broken.
    # What the gap says instead is the condition — «cuando vueles tres veces en un
    # mismo sitio, en días distintos» — plus the fact that decides most cases,
    # which is that a hand-typed flight has no position and therefore never
    # produces one.
    "apps/web/src/pages/studio/spots/index.astro": {
        "the «Sitios donde ya vuelas» strip, with no repeated field": (
            "suggestions.length === 0 ?"
        ),
    },
}

#: Every container above answers with the shared component and not with a box of
#: its own, which is the whole argument of `components/EmptyState.astro`: a solid
#: `border` says «aquí hay una cosa», and the gap has to say the opposite.
COMPONENT = "<EmptyState"

_TITLE = re.compile(r"<EmptyState\b[^>]*?\btitle=", re.S)


def _screens() -> list[Path]:
    return sorted(STUDIO.rglob("*.astro"))


def _source(path: Path) -> str:
    """The file with its comments gone.

    `lines="none"`: in an `.astro` a `//` is a comment in the frontmatter and the
    section NUMERAL in the markup (`// 04`), which `DESIGN.md` calls identity.
    Taking those away would delete half of what these screens print.
    """
    return strip_comments(path.read_text(encoding="utf-8"), lines="none")


# ---------------------------------------------------------------------------
# 1 · The sweep is looking at something
# ---------------------------------------------------------------------------


def test_the_sweep_is_not_looking_at_nothing() -> None:
    """A query that matches nothing is green for ever (#196)."""
    screens = _screens()
    assert len(screens) >= 40, f"only {len(screens)} studio screens found"
    users = [p for p in screens if COMPONENT in _source(p)]
    assert len(users) >= 15, (
        f"only {len(users)} screens answer with the shared empty state: "
        "either the component moved or this sweep stopped seeing it"
    )


# ---------------------------------------------------------------------------
# 2 · The guards that were put in stay in
# ---------------------------------------------------------------------------


def test_every_measured_container_keeps_its_guard() -> None:
    missing = []
    for relative, containers in GUARDED.items():
        path = ROOT / relative
        assert path.is_file(), f"the register names a screen that is gone: {relative}"
        source = _source(path)
        for container, guard in containers.items():
            if guard not in source:
                missing.append(f"{relative}: {container} (looking for {guard!r})")
    assert not missing, (
        f"these containers lost the guard that stops them being painted over "
        f"nothing: {missing}. A list-shaped box with no list and no sentence is "
        "the bug this register exists to keep fixed"
    )


def test_every_guarded_container_answers_with_the_shared_component() -> None:
    """Not with a box of its own: the gap is DASHED, and that is the component."""
    handmade = [relative for relative in GUARDED if COMPONENT not in _source(ROOT / relative)]
    assert not handmade, (
        f"these screens guard their container and then paint the gap by hand: "
        f"{handmade}. Use `components/EmptyState.astro` — a solid box says «aquí "
        "hay una cosa»"
    )


# ---------------------------------------------------------------------------
# 3 · An empty state with no words is the same hole one step along
# ---------------------------------------------------------------------------


def test_no_empty_state_is_mounted_without_a_title() -> None:
    """Discovered by WALKING, never from a list: the component's whole point is
    the sentence, and one mounted with no `title` is the blank box again."""
    naked = []
    for path in _screens():
        source = _source(path)
        for match in re.finditer(r"<EmptyState\b", source):
            fragment = source[match.start() : match.start() + 600]
            if not _TITLE.match(fragment):
                line = source[: match.start()].count("\n") + 1
                naked.append(f"{path.relative_to(ROOT)}:{line}")
    assert not naked, f"these empty states carry no sentence: {naked}"


# ---------------------------------------------------------------------------
# 4 · The probe, built by hand so it can always run
# ---------------------------------------------------------------------------


def test_the_probe_bites() -> None:
    """Both directions, on synthetic sources rather than by editing the tree."""
    guarded = "{total === 0 && (<EmptyState title={copy.x} />)}\n<ul>{items.map(…)}</ul>"
    naked = "<ul>{items.map(…)}</ul>"
    assert "total === 0 &&" in guarded, "the detector no longer recognises a guard"
    assert "total === 0 &&" not in naked, (
        "the detector no longer recognises a container with no guard"
    )


def test_a_guard_written_only_in_a_COMMENT_does_not_count() -> None:
    """The trap of every textual sweep in this repository: the file that explains
    the fix beside the fix must not be able to satisfy the check with its prose."""
    prose = "{/* guarded with total === 0 && above */}\n<ul>{items.map(…)}</ul>"
    assert "total === 0 &&" not in strip_comments(prose, lines="none"), (
        "a guard named only in a comment is passing for the guard itself"
    )
