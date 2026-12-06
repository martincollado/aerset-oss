# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every screen of the studio has to say WHERE it is, and say it in a word the
navigation knows.

Wave 60, issue #254, the «Navegación» point. The owner opened a flight's replay
and reported that nothing said he was inside Vuelos. Most of that is a question
of marking —a shade of grey between two 11 px labels was the whole answer, and
`layouts/Studio.astro` now writes the measurement down— but underneath it there
is a fact the marking cannot fix on its own:

**the row is painted from the `section` prop of the page, and nothing checked
that prop.** A screen that passes none, or that passes a word no group contains,
is served with the group row unmarked, no sub-row at all and no breadcrumb —
that is, the header of a studio nobody is inside. Astro does not complain (the
prop is optional, and it has to be: `cuenta` and `ajustes` are real screens with
no group), TypeScript does not complain (it is a `string`), and the screen looks
finished. (Since #301 the row is the sidebar's, and without a `section` its mark
falls back to the path — which still breaks on the screens whose path lies under
another section's, `/studio/spots/<slug>` being the map's and not «Tus
aportaciones».) It is exactly the failure shape this repository has paid for before:
silent, and visible only to whoever opens that one screen.

## What is checked, and what the two lists are for

Every `.astro` under `pages/studio/`:

  1. mounts `layouts/Studio.astro` — or is in `NOT_A_SCREEN`, with its reason;
  2. hands it a `section=`;
  3. and that section is either one of `lib/studio-nav.ts`'s —which is what puts
     it in a group, gives it a sub-row and builds the first two crumbs— or one of
     `ACCOUNT_SECTIONS`, the four that belong to the PERSON and not to the work.

The second list is short and closed on purpose. `AccountMenu.tsx` marks three of
them behind the face and the sidebar's footer marks Avisos itself (#301), so they are not
unmarked screens: they are screens the row deliberately keeps quiet about,
because a row marked for them would say the operator is somewhere they are not.
Anything else that is not in the navigation is a screen with no address.

## Why it reads the TS and does not hold a copy of the list

`lib/studio-nav.ts` is the one table the header, the breadcrumb and this file all
read. A list of section names copied in here would be a fourth author of the same
fact, and the day somebody renames a section this test would go green over a
studio whose row marks nothing.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_comment_stripping import ROOT, strip_comments

STUDIO_PAGES = ROOT / "apps/web/src/pages/studio"
NAV = ROOT / "apps/web/src/lib/studio-nav.ts"
LAYOUT = ROOT / "apps/web/src/layouts/Studio.astro"
ISLAND = ROOT / "apps/web/src/components/layout/StudioSidebar.tsx"

#: Files under `pages/studio/` that are NOT screens, each with the reason it
#: paints nothing. Both are pure redirects to an address that DID move, kept
#: because somebody out there still holds the old one — one is published inside
#: the Chrome extension, the other is what people type. They have no layout, no
#: markup and no `section` to give, and demanding one of them would be demanding
#: a header for a `302`.
NOT_A_SCREEN: dict[str, str] = {
    "extension/index.astro": (
        "302 to /studio/mir: the address the published extension opens "
        "(`chrome.tabs.create` in its background.js)"
    ),
    "perfil.astro": "302 to /studio/spots#perfil: the address people type",
}

#: Sections that belong to the PERSON and not to the work, so they are in no
#: group and paint no sub-row. Each one is marked somewhere else, which is why
#: this is a list of four and not an escape hatch:
#:
#:   - `notificaciones` — marked by the header's own «Avisos» link, which stays
#:     out of the account menu because it is the only thing up there carrying a
#:     number;
#:   - `cuenta`, `ajustes`, `soporte` — marked by `AccountMenu.tsx`, whose
#:     `active` prop is exactly these three.
ACCOUNT_SECTIONS: dict[str, str] = {
    "notificaciones": "marked by the sidebar footer's own Avisos row (#301)",
    "cuenta": "marked by the face — see AccountMenu's `current`",
    "ajustes": "marked by the face — see AccountMenu's `current`",
    "soporte": "marked by the face — see AccountMenu's `current`",
}

#: `export const partial = true`, which is what makes an Astro route answer a
#: FRAGMENT — no `<!DOCTYPE>`, no `<head>` — instead of a page. Astro requires the
#: value to be statically identifiable, so a regular expression is the same
#: reader the framework itself uses.
_PARTIAL = re.compile(r"^\s*export\s+const\s+partial\s*=\s*true", re.M)


def is_a_partial(source: str) -> bool:
    """Whether this file is a page partial, i.e. a FRAGMENT and not a screen.

    Wave 62, issue #257. `/studio/vuelos/libro` exists so the logbook can be
    re-read and swapped into the page without a reload, and it is under
    `pages/studio/` for a reason that is not cosmetic: the session gate in
    `middleware.ts` is `path.startsWith('/studio')`, so a fragment carrying a
    tenant's flights has nowhere else to live.

    It has no chrome and it must not have any: it is `innerHTML` for a
    `<section>` of a screen that is already painted, header and all. Mounting
    `Studio.astro` in it would serve a second header INSIDE the first. So the
    two demands this file makes of a screen —mount the layout, name a section—
    are not made of a partial, and the demand made instead is the opposite one:
    that it does NOT paint the chrome.

    This is a RULE and not an exception list on purpose. `NOT_A_SCREEN` is two
    redirects written down one by one because each is a decision somebody has to
    defend; a partial is a category the framework has a keyword for, and a
    category that has to be enumerated is a category that rots.
    """
    return bool(_PARTIAL.search(source))


#: A SECTION of `studio-nav.ts`: the `key` of an entry that also carries a
#: `copyKey`, which is what tells it apart from the `key` of the group around it.
#: Both spellings the file uses are covered — the one-line entries and the
#: multi-line one that carries a `capacidad` — and so is the `as const` of the
#: job board's conditional entry.
_SECTION_KEY = re.compile(r"copyKey:.*?key:\s*'([a-zA-Z][a-zA-Z0-9]*)'", re.S)

#: A GROUP of the same file: its `key` is followed by its `href`, and it has no
#: `copyKey`. Collected so that a page naming a GROUP where a section goes is
#: refused too — the layout looks that word up among the sections, finds nothing,
#: and paints an unmarked row.
_GROUP_KEY = re.compile(r"key:\s*'([a-zA-Z][a-zA-Z0-9]*)',\s*\n\s*href:")

#: `section="vuelos"` or `section={...}`. Only the literal form is accepted, and
#: that is the point: a section computed at runtime cannot be crossed against the
#: table, so this refuses it out loud instead of passing over it.
_SECTION_PROP = re.compile(r'\bsection="([^"]+)"')


def _screens() -> list[Path]:
    return sorted(STUDIO_PAGES.rglob("*.astro"))


def _relative(path: Path) -> str:
    return str(path.relative_to(STUDIO_PAGES))


def _navigation() -> str:
    return strip_comments(NAV.read_text(encoding="utf-8"))


def section_keys() -> set[str]:
    """Every section name the navigation knows, read from the one table."""
    return set(_SECTION_KEY.findall(_navigation()))


def group_keys() -> set[str]:
    """The four groups. A section is never one of these."""
    return set(_GROUP_KEY.findall(_navigation()))


def section_of(path: Path) -> str | None:
    """The section a screen declares, with its comments taken out first (#214)."""
    source = strip_comments(path.read_text(encoding="utf-8"), lines="none")
    if "<Studio" not in source:
        return None
    found = _SECTION_PROP.search(source)
    return found.group(1) if found else None


# ---------------------------------------------------------------------------
# 1 · The sweep
# ---------------------------------------------------------------------------


def test_there_are_screens_to_sweep() -> None:
    """A sweep whose glob finds nothing is green for ever (#196)."""
    assert len(_screens()) >= 40, "the studio's screens are not where this file looks"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("---\nexport const partial = true;\n---\n<li>a row</li>", True),
        ("---\n  export const partial = true\n---\n", True),
        ("---\nconst partial = true;\n---\n", False),
        ("---\n/* export const partial = true */\n---\n", False),
        (
            "---\nimport Studio from '@/layouts/Studio.astro';\n---\n<Studio section=\"vuelos\">",
            False,
        ),
    ],
)
def test_the_reader_tells_a_partial_from_a_screen(source: str, expected: bool) -> None:
    """The probe of the rule above. A reader that stopped recognising the keyword
    would start demanding a header of every fragment — or, worse, would stop
    demanding that a fragment has none."""
    assert is_a_partial(strip_comments(source, lines="none")) is expected, source


def test_there_is_at_least_one_partial_and_it_paints_no_chrome() -> None:
    """Anti-vacuity for the rule: a category with no members is a rule nobody is
    keeping. The day the last partial goes, this goes red and the rule can be
    deleted with it rather than left behind as decoration."""
    partials = [
        p
        for p in _screens()
        if is_a_partial(strip_comments(p.read_text(encoding="utf-8"), lines="none"))
    ]
    assert partials, (
        "no `.astro` under `pages/studio/` declares `export const partial = true` "
        "any more. If the logbook's fragment (#257) went away, take the rule out "
        "of this file too."
    )


@pytest.mark.parametrize("screen", _screens(), ids=_relative)
def test_every_screen_declares_a_section_the_navigation_knows(screen: Path) -> None:
    relative = _relative(screen)
    if relative in NOT_A_SCREEN:
        source = screen.read_text(encoding="utf-8")
        assert "<Studio" not in source, (
            f"{relative} is written down in NOT_A_SCREEN as a redirect "
            f"({NOT_A_SCREEN[relative]}) and it now paints a screen. Take it off the "
            "list and give it a section."
        )
        return

    source = strip_comments(screen.read_text(encoding="utf-8"), lines="none")
    if is_a_partial(source):
        # A fragment, not a screen. What is demanded of it is the opposite: a
        # partial that mounted the layout would serve a second studio header
        # inside the first one, in the middle of the page it was swapped into.
        assert "<Studio" not in source, (
            f"{relative} declares `export const partial = true` and mounts the "
            "studio's layout. It answers a FRAGMENT that gets put inside a page "
            "that already has a header — this would paint a second one in the "
            "middle of it. Either drop the layout, or make it a real screen."
        )
        return

    declared = section_of(screen)
    assert declared is not None, (
        f"{relative} paints the studio's chrome without saying where it is. Without a "
        "`section=`, the sidebar can only guess its row from the path and `PageHeader` "
        "can build no breadcrumb. Pass the key of its section — the list is in "
        "`apps/web/src/lib/studio-nav.ts`."
    )

    assert declared not in group_keys() - section_keys(), (
        f'{relative} says `section="{declared}"`, which is the name of a GROUP and not '
        "of a section. The layout looks that word up among the sections, finds nothing, "
        "and paints the row with nothing marked. Name the section."
    )

    known = section_keys()
    assert declared in known or declared in ACCOUNT_SECTIONS, (
        f'{relative} says `section="{declared}"` and no group contains that word, so '
        "the row marks nothing and the screen looks like a studio nobody is inside. "
        "Either add the section to `apps/web/src/lib/studio-nav.ts`, or —if it belongs "
        "to the person and not to the work— write it into ACCOUNT_SECTIONS here with "
        f"what does mark it. Known: {sorted(known)}"
    )


def test_the_account_sections_are_really_outside_the_navigation() -> None:
    """The other half of the exception list: an entry that stopped being an
    exception is decoration, and decoration is what rots.

    If somebody puts Ajustes back into the row, this goes red naming it instead
    of leaving a list that quietly excuses a screen the navigation now covers.
    """
    overlap = sorted(set(ACCOUNT_SECTIONS) & section_keys())
    assert not overlap, (
        f"{overlap} are in the navigation now, so they need no exception here. Take "
        "them out of ACCOUNT_SECTIONS."
    )


def test_every_section_of_the_navigation_has_at_least_one_screen() -> None:
    """And the sweep the other way round: a row that names a section nobody
    paints is «un CTA a una puerta cerrada» (`DESIGN.md`) — the failure the job
    board's flag already has its own guard for.
    """
    declared = {section_of(s) for s in _screens()} - {None}
    orphans = sorted(section_keys() - declared)
    assert not orphans, (
        f"the row offers {orphans} and no screen under /studio declares it. Either the "
        "screen is gone and the entry has to go with it, or it stopped saying where it is."
    )


# ---------------------------------------------------------------------------
# 2 · The probes, so this file cannot go green by measuring nothing
# ---------------------------------------------------------------------------


def test_the_reader_of_the_navigation_actually_reads_it() -> None:
    keys = section_keys()
    assert {"vuelos", "rodajes", "documentos", "equipo"} <= keys, (
        f"the sections are no longer read out of {NAV.name}: seeing {sorted(keys)}"
    )
    groups = group_keys()
    assert groups == {"panel", "production", "operations", "compliance", "community"}, (
        f"the groups are no longer read out of {NAV.name}: seeing {sorted(groups)}"
    )
    # And the two readings do not bleed into each other, which is the mistake
    # this pair of regexes was written to fix: a single `key:` sweep collected
    # `production` as if a screen could live in it.
    assert not (groups & keys) - {"panel"}, (
        "a group is being read as a section. The only word that is legitimately "
        "both is `panel`: the group and its own first screen."
    )


def test_the_detector_bites_a_screen_with_no_section(tmp_path: Path) -> None:
    """The anti-vacuity half: take the `section` off a real screen and this must
    go red. Without it, a regex that stopped matching would report «all fine».
    """
    real = STUDIO_PAGES / "vuelos/index.astro"
    stripped = real.read_text(encoding="utf-8").replace(' section="vuelos"', "", 1)
    victim = tmp_path / "index.astro"
    victim.write_text(stripped, encoding="utf-8")
    assert section_of(victim) is None, "the sweep no longer notices a missing section"


def test_the_detector_bites_a_section_nobody_knows(tmp_path: Path) -> None:
    """And the other way it fails: a word that is there and is not in the table."""
    real = STUDIO_PAGES / "vuelos/index.astro"
    invented = real.read_text(encoding="utf-8").replace(' section="vuelos"', ' section="hangar"', 1)
    victim = tmp_path / "index.astro"
    victim.write_text(invented, encoding="utf-8")
    assert section_of(victim) == "hangar"
    assert "hangar" not in section_keys() and "hangar" not in ACCOUNT_SECTIONS


def test_the_layout_still_marks_the_row_from_that_prop() -> None:
    """The link between the prop and what is painted, which is the whole reason
    this file exists. If the layout stops deciding by `section`, every assertion
    above becomes a spelling test.

    Since #301 the mark is the sidebar's: the layout resolves THE current entry
    from the section (`lib/studio-current.ts`) and hands it to the island, which
    marks that one row with the ink and `aria-current="page"`.
    """
    layout = strip_comments(LAYOUT.read_text(encoding="utf-8"), lines="none")
    assert "currentEntry(groups, PERSON_SECTIONS, section, path)" in layout, (
        "the sidebar's current row no longer resolves by section"
    )
    assert "current={current}" in layout, "the layout no longer hands the island its row"
    island = strip_comments(ISLAND.read_text(encoding="utf-8"))
    assert "const isCurrent = s.key === current;" in island, (
        "the sidebar no longer marks the row of the declared section"
    )
    assert "aria-current={isCurrent ? 'page' : undefined}" in island, (
        "the current section no longer says so to a reader"
    )


def test_the_account_sections_are_the_ones_the_sidebar_marks() -> None:
    """ACCOUNT_SECTIONS and `studio-nav.ts::PERSON_SECTIONS` are the same four
    screens: the second is what the layout marks them from, and two lists that
    drift are a screen the guard excuses and the sidebar never marks."""
    person = set(
        re.findall(
            r"^\s*(\w+):\s*'/studio/",
            _navigation().split("PERSON_SECTIONS", 1)[1].split("} as const", 1)[0],
            re.M,
        )
    )
    assert person == set(ACCOUNT_SECTIONS), (person, sorted(ACCOUNT_SECTIONS))
