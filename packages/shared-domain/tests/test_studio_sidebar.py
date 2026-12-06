# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's sidebar reaches every screen, marks ONE row in ink, and draws every icon.

Issue #301 (2026-09-23). The studio's header of two rows —four groups, and only
the sections of the open one underneath— became a rail with everything in view,
the back office's (chapter 063). That rail's traps are all of the same family:
nothing fails, nothing is red in the build, and the only way to see them is to
open the screen. This file is what sees them instead:

1. **Every studio page is reachable.** A screen that no row, no account entry and
   no parent screen leads to is a screen nobody opens — `/studio/spots` spent
   months reachable only from one line of the account menu, and «Copiloto» had
   ZERO requests in three hours because it hung one level down. The walk goes
   over `pages/studio/**` itself, so tomorrow's screen is checked without anybody
   remembering to add it; the exclusions are written, with the screen that leads
   to each, and **may only shrink**.
2. **Exactly one row is current, and the right one**, also for nested routes
   (`/studio/rodajes/<id>/edificios`). The resolver is `lib/studio-current.ts`,
   tested by `studio-current.test.ts`; what is crossed here is the REAL table
   against the REAL pages: each screen's declared section, and where the path
   alone would say something else (the section is what wins there).
3. **Every icon named in `studio-nav.ts` is registered in `StudioSidebar.tsx`**,
   and the other way round. An unknown name draws nothing — folded to icons, a
   blank row.
4. **The ink is measured against THIS site's tokens**: the current row's fill
   against the rail, its letters against the fill, and the rail's two greys.
5. **The screens of a shoot (#338)** hang under «Rodajes» while a shoot is open:
   every page under `rodajes/[id]/` is one of those rows or a written STEP of
   one, every row leads to a page, and every page declares the row it marks —
   so each one lights exactly one row, and the right one.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_comment_stripping import ROOT, strip_comments
from test_studio_sections import NOT_A_SCREEN, is_a_partial

from aerset_domain.brand import Oklch, a_rgb, ratio_contraste

WEB = ROOT / "apps/web/src"
STUDIO_PAGES = WEB / "pages/studio"
NAV = WEB / "lib/studio-nav.ts"
ISLAND = WEB / "components/layout/StudioSidebar.tsx"
ACCOUNT_MENU = WEB / "components/layout/AccountMenu.tsx"
LAYOUT = WEB / "layouts/Studio.astro"
GLOBAL_CSS = WEB / "styles/global.css"

#: Screens that are in NO row of the rail and in no account entry, each with the
#: screen that leads to it. They are steps INSIDE a section —a form, a second
#: list, a printable sheet—, and a row for each would be the rail listing actions
#: next to places. **This list may only shrink**; a new entry is a decision, and
#: the test below checks that the screen named as the way in really links to it.
REACHED_FROM_ITS_SECTION: dict[str, str] = {
    "/studio/ajustes/claves": "ajustes/index.astro",
    "/studio/ajustes/ia": "ajustes/index.astro",
    "/studio/ajustes/integraciones": "ajustes/index.astro",
    "/studio/bolsa/anuncios": "bolsa/index.astro",
    "/studio/bolsa/candidaturas": "bolsa/index.astro",
    "/studio/equipo/etiquetas": "equipo/index.astro",
    "/studio/equipo/proponer": "equipo/index.astro",
    "/studio/equipo/reparaciones": "equipo/index.astro",
    "/studio/incidencias/nuevo": "incidencias/index.astro",
    "/studio/spots/nuevo": "spots/index.astro",
    "/studio/vuelos/importar": "vuelos/index.astro",
}

#: Screens whose PATH lies under another section's address than the one they
#: declare. The sidebar marks the DECLARED one (`studio-current.ts`), and these
#: are the cases where that choice is load-bearing — the reason the resolver asks
#: the section first. Each with why the section is the right answer.
SECTION_OVERRIDES_PATH: dict[str, str] = {
    "spots/[slug].astro": "a spot's card is a spot of the MAP, not one of «Tus aportaciones»",
    "spots/[slug]/editar.astro": "editing a spot of the map, reached from its card",
    "proyectos/[id]/storyboard.astro": "the storyboard of a project is Storyboard",
    "q/[code].astro": "a kit label's short QR (#371) lands on a piece of the inventory: Equipo",
}


# ---------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------


def _nav_source() -> str:
    return strip_comments(NAV.read_text(encoding="utf-8"))


def nav_sections() -> dict[str, str]:
    """Section key → href, read from the one table (entries carry `copyKey`)."""
    found = re.findall(
        r"href:\s*'([^']+)',\s*copyKey:\s*'[^']+'(?:\s+as\s+const)?,\s*key:\s*'([^']+)'",
        _nav_source(),
    )
    return {key: href for href, key in found}


def person_sections() -> dict[str, str]:
    block = _nav_source().split("PERSON_SECTIONS", 1)[1].split("} as const", 1)[0]
    return dict(re.findall(r"(\w+):\s*'(/studio[^']*)'", block))


def account_menu_hrefs() -> set[str]:
    return set(re.findall(r"href:\s*'(/studio[^']*)'", ACCOUNT_MENU.read_text(encoding="utf-8")))


def route_of(page: Path) -> str:
    """`pages/studio/rodajes/[id]/edificios.astro` → `/studio/rodajes/[id]/edificios`."""
    rel = page.relative_to(STUDIO_PAGES).with_suffix("")
    parts = [p for p in rel.parts if p != "index"]
    return "/studio" + "".join(f"/{p}" for p in parts)


def lies_under(path: str, href: str) -> bool:
    """The same rule as `studio-current.ts::liesUnder`: exact or a child segment."""
    if href == "/studio":
        return path == "/studio"
    return path == href or path.startswith(f"{href}/")


def path_answer(path: str) -> str | None:
    """What the path ALONE would mark: the longest destination it lies under."""
    destinations = {**nav_sections(), **person_sections()}
    hits = [(len(h), k) for k, h in destinations.items() if lies_under(path, h)]
    return max(hits)[1] if hits else None


def _screens() -> list[Path]:
    out = []
    for page in sorted(STUDIO_PAGES.rglob("*.astro")):
        rel = str(page.relative_to(STUDIO_PAGES))
        if rel in NOT_A_SCREEN:
            continue
        if is_a_partial(strip_comments(page.read_text(encoding="utf-8"), lines="none")):
            continue
        out.append(page)
    return out


def _declared(page: Path) -> str | None:
    source = strip_comments(page.read_text(encoding="utf-8"), lines="none")
    m = re.search(r'\bsection="([^"]+)"', source)
    return m.group(1) if m else None


# ---------------------------------------------------------------------------
# 1 · Every page is reachable
# ---------------------------------------------------------------------------


def test_the_readers_read_something() -> None:
    """A sweep that finds nothing is green for ever (#196)."""
    assert len(nav_sections()) >= 20, nav_sections()
    assert set(person_sections()) == {"notificaciones", "cuenta", "ajustes", "soporte"}
    assert {"/studio/cuenta", "/studio/ajustes", "/studio/soporte"} <= account_menu_hrefs()
    assert len(_screens()) >= 40


def test_every_static_studio_page_is_reachable() -> None:
    reachable = (
        set(nav_sections().values())
        | set(person_sections().values())
        | account_menu_hrefs()
        | set(REACHED_FROM_ITS_SECTION)
    )
    orphans = sorted(
        route_of(p) for p in _screens() if "[" not in route_of(p) and route_of(p) not in reachable
    )
    assert not orphans, (
        f"{orphans} are studio screens that no row of the sidebar, no account entry and "
        "no written parent leads to — a screen nobody can find. Add a row to "
        "`lib/studio-nav.ts`, or write the screen that leads to it into "
        "REACHED_FROM_ITS_SECTION (and make that screen link to it)."
    )


def test_the_reachability_walk_bites() -> None:
    """The probe: take one row out of the table and its screen must turn up as an
    orphan. Without it a walk that stopped matching would report «all reachable»."""
    reachable = set(nav_sections().values()) - {"/studio/formacion"}
    static = {route_of(p) for p in _screens() if "[" not in route_of(p)}
    assert "/studio/formacion" in static - reachable


@pytest.mark.parametrize("route", sorted(REACHED_FROM_ITS_SECTION))
def test_each_exclusion_is_really_linked_from_its_parent(route: str) -> None:
    parent = STUDIO_PAGES / REACHED_FROM_ITS_SECTION[route]
    assert route in parent.read_text(encoding="utf-8"), (
        f"{route} is excused as reached from {parent.name}, and that screen no longer "
        "names it: it is an orphan now."
    )


def test_the_exclusions_still_exclude_something() -> None:
    """An excuse for a screen that is gone, or that has a row now, is decoration."""
    static = {route_of(p) for p in _screens()}
    rows = set(nav_sections().values())
    stale = sorted(r for r in REACHED_FROM_ITS_SECTION if r not in static or r in rows)
    assert not stale, f"take {stale} out of REACHED_FROM_ITS_SECTION"


def test_every_row_leads_to_a_screen_that_exists() -> None:
    """The other direction: a row to a 404 is «un CTA a una puerta cerrada»."""
    static = {route_of(p) for p in _screens()}
    dead = sorted(h for h in nav_sections().values() if h not in static)
    assert not dead, f"rows of the sidebar lead nowhere: {dead}"


# ---------------------------------------------------------------------------
# 2 · Exactly one row, and the right one
# ---------------------------------------------------------------------------


def test_every_row_is_one_key_and_one_address() -> None:
    """A key or an address twice in the table is two rows that can light at once."""
    keys = re.findall(r"copyKey:\s*'[^']+'(?:\s+as\s+const)?,\s*key:\s*'([^']+)'", _nav_source())
    assert len(keys) == len(set(keys)), keys
    hrefs = list(nav_sections().values())
    assert len(hrefs) == len(set(hrefs)), hrefs


@pytest.mark.parametrize("page", _screens(), ids=lambda p: str(p.relative_to(STUDIO_PAGES)))
def test_each_screen_marks_the_row_of_its_section(page: Path) -> None:
    rel = str(page.relative_to(STUDIO_PAGES))
    declared = _declared(page)
    assert declared is not None, f"{rel} declares no section (see test_studio_sections.py)"
    assert declared in nav_sections() or declared in person_sections(), (rel, declared)
    # The route with its dynamic segments filled: the nested routes of #301's
    # brief, `/studio/rodajes/<id>/edificios` among them.
    path = re.sub(r"\[[^\]]+\]", "019f0000", route_of(page))
    by_path = path_answer(path)
    if rel in SECTION_OVERRIDES_PATH:
        assert by_path != declared, (
            f"{rel} is written down as a screen where the path disagrees with the "
            "section, and they agree now: take it out of SECTION_OVERRIDES_PATH."
        )
    else:
        assert by_path == declared, (
            f"{rel} declares `{declared}` and its path alone would mark `{by_path}`. The "
            "sidebar marks the declared one; if that is right, write why in "
            "SECTION_OVERRIDES_PATH, and if not, fix the section."
        )


def test_the_island_marks_one_row_and_says_it() -> None:
    source = strip_comments(ISLAND.read_text(encoding="utf-8"))
    assert "const isCurrent = s.key === current;" in source
    assert "aria-current={isCurrent ? 'page' : undefined}" in source
    active = source.count("isActive={")
    assert active >= 2, "the sweep found no `isActive` rows; it would be green over nothing"
    # Every row that can be current is painted with the ONE ink class.
    assert source.count("className={CURRENT_ROW}") == active
    # The face carries the same ink, handed down and never re-written.
    menu = ACCOUNT_MENU.read_text(encoding="utf-8")
    assert "className={currentRowClass}" in menu and "currentRowClass={CURRENT_ROW}" in source


def test_the_layout_resolves_one_entry_and_hands_it_down() -> None:
    layout = strip_comments(LAYOUT.read_text(encoding="utf-8"), lines="none")
    assert "currentEntry(groups, PERSON_SECTIONS, section, path)" in layout
    assert 'transition:persist="studio-sidebar"' in layout, (
        "without `transition:persist` every navigation remounts the rail: the folded "
        "state flickers and the filter is lost"
    )


# ---------------------------------------------------------------------------
# 3 · Icons
# ---------------------------------------------------------------------------


def _icons_asked_for() -> set[str]:
    return set(re.findall(r"icon:\s*'([^']+)'", _nav_source()))


def _icons_registered() -> set[str]:
    block = ISLAND.read_text(encoding="utf-8").split("const ICONS", 1)[1].split("};", 1)[0]
    return set(re.findall(r"^\s*'?([a-zA-Z][\w-]*)'?:\s*\w+,", block, re.M))


def test_there_are_icons_to_cross() -> None:
    assert len(_icons_asked_for()) >= 20 and len(_icons_registered()) >= 20


def test_every_icon_the_rail_asks_for_is_registered() -> None:
    missing = sorted(_icons_asked_for() - _icons_registered())
    assert not missing, (
        f"`studio-nav.ts` asks for icons `StudioSidebar.tsx` does not register: {missing}. "
        "Folded to icons those rows come out BLANK, with no error at all."
    )


def test_no_registered_icon_is_unused() -> None:
    unused = sorted(_icons_registered() - _icons_asked_for())
    assert not unused, f"`StudioSidebar.tsx` registers icons nobody asks for: {unused}"


# ---------------------------------------------------------------------------
# 4 · The ink, measured against THIS site's tokens
# ---------------------------------------------------------------------------


def _tokens() -> dict[str, dict[str, Oklch]]:
    css = GLOBAL_CSS.read_text(encoding="utf-8")
    out: dict[str, dict[str, Oklch]] = {}
    for theme, pattern in (("light", r":root\s*\{(.*?)\n\}"), ("dark", r"\.dark\s*\{(.*?)\n\}")):
        block = re.search(pattern, css, flags=re.S)
        assert block, f"the {theme} block of the studio's global.css cannot be found"
        tokens: dict[str, Oklch] = {}
        for name, body in re.findall(r"--([a-z-]+):\s*oklch\(([^)]+)\)", block.group(1)):
            nums = [float(p) for p in body.replace("/", " ").split()[:3]]
            tokens[name] = Oklch(*nums)
        out[theme] = tokens
    return out


def test_the_current_row_is_painted_in_ink() -> None:
    m = re.search(r"const CURRENT_ROW =\s*'([^']+)'", ISLAND.read_text(encoding="utf-8"))
    assert m, "`CURRENT_ROW` is gone from StudioSidebar.tsx; the measured pair is unknown"
    classes = m.group(1).split()
    assert "data-[active=true]:bg-foreground" in classes
    assert "data-[active=true]:text-background" in classes
    assert not any("sidebar-accent" in c for c in classes), (
        "a tint of `--sidebar-accent` is a grey-on-grey «active»: DESIGN.md forbids it"
    )


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_rail_reads_in_both_themes(theme: str) -> None:
    t = _tokens()[theme]
    rail = a_rgb(t["sidebar"])
    fill, ink = a_rgb(t["foreground"]), a_rgb(t["background"])
    # 1.4.11: the fill is what tells the current row apart from its neighbours.
    assert ratio_contraste(fill, rail) >= 3.0
    # 1.4.3: the label inside the fill is text.
    assert ratio_contraste(ink, fill) >= 4.5
    # The rows' letters and the group labels' grey, over the rail.
    assert ratio_contraste(a_rgb(t["sidebar-foreground"]), rail) >= 4.5
    assert ratio_contraste(a_rgb(t["muted-foreground"]), rail) >= 4.5
    # And over the hover surface, which is where a row sits under the pointer.
    assert ratio_contraste(a_rgb(t["sidebar-foreground"]), a_rgb(t["sidebar-accent"])) >= 4.5


# ---------------------------------------------------------------------------
# 5 · The screens of one shoot (#338)
# ---------------------------------------------------------------------------

SHOOT_PAGES = STUDIO_PAGES / "rodajes"


def shoot_screens() -> dict[str, str]:
    """`SHOOT_SCREENS` of `studio-nav.ts`: row key → path after the shoot's id."""
    block = _nav_source().split("export const SHOOT_SCREENS", 1)[1].split("];", 1)[0]
    return dict(re.findall(r"key:\s*'([^']+)',\s*path:\s*'([^']*)'", block))


def shoot_steps() -> dict[str, str]:
    """`SHOOT_STEPS`: a step page's path → the row it marks."""
    block = _nav_source().split("export const SHOOT_STEPS", 1)[1].split("};", 1)[0]
    return dict(re.findall(r"'(/[^']+)':\s*'([^']+)'", block))


def _shoot_page_paths() -> dict[str, Path]:
    """Every shoot SCREEN page, by its path after the id (`''` is the summary)."""
    pages = {"": SHOOT_PAGES / "[id].astro"}
    for page in sorted((SHOOT_PAGES / "[id]").glob("*.astro")):
        pages[f"/{page.stem}"] = page
    return pages


def _declared_shoot_screen(page: Path) -> str | None:
    source = strip_comments(page.read_text(encoding="utf-8"), lines="none")
    m = re.search(r"<Studio\b[^>]*?shoot=\{\{[^}]*?screen:\s*'([^']+)'", source, re.S)
    return m.group(1) if m else None


def test_the_shoot_readers_read_something() -> None:
    assert len(shoot_screens()) >= 6, shoot_screens()
    assert shoot_screens().get("resumen") == ""
    assert shoot_steps(), "SHOOT_STEPS is empty or unreadable"
    assert len(_shoot_page_paths()) >= 8


def test_every_shoot_page_is_a_row_or_a_written_step() -> None:
    rows = set(shoot_screens().values())
    steps = set(shoot_steps())
    stray = sorted(p for p in _shoot_page_paths() if p not in rows and p not in steps)
    assert not stray, (
        f"{stray} are pages of a shoot that no row of its nested list leads to and no "
        "step names: nobody can find them. Add a row to SHOOT_SCREENS or write the "
        "row they belong to into SHOOT_STEPS (and link them from that row's page)."
    )


def test_every_shoot_row_and_step_leads_to_a_page() -> None:
    pages = set(_shoot_page_paths())
    dead = sorted(p for p in [*shoot_screens().values(), *shoot_steps()] if p not in pages)
    assert not dead, f"rows or steps of a shoot lead nowhere: {dead}"
    assert set(shoot_steps().values()) <= set(shoot_screens()), shoot_steps()


@pytest.mark.parametrize("path", sorted(_shoot_page_paths()), ids=lambda p: p or "/")
def test_each_shoot_page_lights_its_own_row(path: str) -> None:
    """One row current, and the right one: a screen lights ITSELF, a step the row
    it belongs to. Declared, never guessed from the path — like `section=`."""
    page = _shoot_page_paths()[path]
    by_path = {v: k for k, v in shoot_screens().items()}.get(path) or shoot_steps().get(path)
    declared = _declared_shoot_screen(page)
    assert declared is not None, (
        f"{page.name} is a page of a shoot and hands the layout no `shoot={{{{ … screen }}}}`: "
        "the rail would light «Rodajes» and none of the shoot's screens"
    )
    assert declared == by_path, (page.name, declared, by_path)


@pytest.mark.parametrize("step", sorted(shoot_steps()))
def test_each_step_is_linked_from_its_row(step: str) -> None:
    row = shoot_steps()[step]
    parent = _shoot_page_paths()[shoot_screens()[row]]
    link = re.compile(r"/studio/rodajes/\$\{(?:shoot\.)?id\}" + re.escape(step) + r"\b")
    assert link.search(parent.read_text(encoding="utf-8")), (
        f"{step} is excused as a step of «{row}», and {parent.name} no longer links to it"
    )


def test_the_shoot_rows_are_painted_in_the_same_ink() -> None:
    source = strip_comments(ISLAND.read_text(encoding="utf-8"))
    assert "<SidebarMenuSubButton asChild isActive={isCurrent} className={CURRENT_ROW}>" in source
    layout = strip_comments(LAYOUT.read_text(encoding="utf-8"), lines="none")
    assert "currentRow(entry, shoot?.screen)" in layout, (
        "the layout no longer moves the ink to the shoot's screen: «Rodajes» and the "
        "screen would both be current, or neither"
    )


def test_the_shoot_reader_bites() -> None:
    """The probe: a page with no declaration is seen, and a wrong one too."""
    fake = SHOOT_PAGES / "[id]" / "__probe__.astro"
    fake.write_text('---\n---\n<Studio title="x" section="rodajes">\n</Studio>\n', encoding="utf-8")
    try:
        assert "/__probe__" in _shoot_page_paths()
        assert _declared_shoot_screen(fake) is None
        assert "/__probe__" not in set(shoot_screens().values()) | set(shoot_steps())
    finally:
        fake.unlink()
