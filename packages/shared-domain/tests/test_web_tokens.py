# SPDX-License-Identifier: AGPL-3.0-or-later
"""The CSS tokens the web's JavaScript reads, against `global.css`.

This test exists for the same reason as `test_brand.py`, one floor down: there
what can go out of sync is an `oklch()` copied into Python; here it is the NAME
of a variable written inside an `.astro`.

And going out of sync there raises no error. `getPropertyValue('--lo-que-sea')`
on a variable that does not exist returns an **empty string**, so the `|| '#hex'`
that usually accompanies it stops being a fallback and becomes the only value.
It is exactly what happened in `LocationMap.astro` (#127): three of the four
variables it read had been dead since 2026-08-03, the shoot marker was painted
with the mc-theme's paper over a map of the same colour, and it was eight days in
production without any check noticing. `astro check` does not see it —the names
are strings—, `biome` does not either, and the browser does not complain.

The component already defends itself at runtime (it explodes in development,
logs and paints magenta in production). This is the layer before: that a dead
name does not even get to run.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

#: `packages/shared-domain/tests/` → repo root.
ROOT = Path(__file__).resolve().parents[3]
WEB = ROOT / "apps" / "web" / "src"
GLOBAL_CSS = WEB / "styles" / "global.css"

#: The mc-theme (radius 0, lime, cream paper), dead on 2026-08-03. If any of
#: these hexadecimals reappears, something is dressed in the previous identity.
#:
#: The ones that are UNMISTAKABLY mc-theme are here: the lime and its two
#: derivatives, the cream paper and its warm greys, the rust. That theme's
#: near-blacks (`#141414`, `#0d0d0d`, `#1a1a1a`, `#2a2a2a`) are deliberately NOT
#: here: a near-black proves nothing, anybody writes one without ever having seen
#: the dead theme, and a list that accuses falsely is a list that ends up
#: silenced.
#:
#: `test_mail_template.py` imports it too, and it was the one that started this
#: list. It lives here because this file is the one that checks it over the WHOLE
#: web tree, which is where it came back.
PALETA_MUERTA = (
    "#f5f4ef",  # --mc-bg          the paper
    "#c7f23d",  # --mc-accent      the lime
    "#4a6a14",  # --mc-accent-deep
    "#ebe9e0",  # --mc-bg-elevated
    "#cfcabd",  # --mc-line
    "#dddbd2",  # --mc-surface
    "#5a5a54",  # --mc-fg-dim
    "#8a8a82",  # --mc-fg-dim in dark
    "#c4331a",  # --mc-warn        the rust
)

#: Known debt, NOT permission. The community map (`spots/`) still paints the
#: mc-theme's rust by hand where `--destructive` now belongs; it is the same
#: failure as #127 but without the silent part —there the hexadecimal is
#: written, it does not sneak in through an absent token—, so it is fixed
#: separately and with its own on-screen verification. This list may only
#: SHRINK: a new file with a dead colour does not get in.
#:
#: **From five to four on 2026-08-13 (issue #212): `VolarMap.tsx` leaves.** What
#: had it trapped was not laziness, it was that vocabulary was missing — the red
#: of its zones is `--destructive`, but the amber and the blue of the other two
#: classes had no token in the brand, so translating only the red would have left
#: half the scale in the new identity and half in the dead one. With `--warn` and
#: `--info` in `global.css` the whole scale comes out of the brand and that file
#: does not write a single colour.
#:
#: **From four to ONE on 2026-08-14 (issue #221): the three templates leave.**
#: What was left were four copies of the SAME table of six verdicts, and the
#: issue unified them for another reason —the text of the four had already
#: diverged, so the product said different things about the same point—, with the
#: side effect that the hexadecimals now live in a single file. The three
#: templates import `toneFor()` and do not write a single colour.
#:
#: The one that remains is the same job as always and is still pending for the
#: same reason: there the colour does not travel to a map, it goes to a
#: `style="background-color:…"` of HTML, where a token can be used directly and
#: what has to be decided is which token goes to «sin señales en contra», to
#: «fuera de nuestras fuentes» and to «sin comprobar» — three meanings the brand
#: does not name yet.
PENDING = frozenset({"components/spots/difficulty.ts"})

#: How a token is read from JavaScript. The two forms: the browser's raw call and
#: the `token()` helper of `LocationMap.astro`. If tomorrow somebody writes the
#: first one in another file, this test covers that too.
_LECTURA = re.compile(r"""(?:getPropertyValue|token)\(\s*['"](--[a-z0-9-]+)['"]""")
_DECLARACION = re.compile(r"^\s*--([a-z0-9-]+)\s*:", re.M)

_EXTENSIONES = (".astro", ".ts", ".tsx", ".js", ".jsx", ".css")


def _files() -> list[Path]:
    return sorted(p for p in WEB.rglob("*") if p.suffix in _EXTENSIONES and p.is_file())


@pytest.fixture(scope="module")
def web() -> list[tuple[Path, str]]:
    # It never «passes» in silence: with no repo around it it skips saying why.
    if not GLOBAL_CSS.exists():
        pytest.skip(f"no está {GLOBAL_CSS}: este test necesita el repo entero")
    return [(p, p.read_text(encoding="utf-8")) for p in _files()]


def test_no_token_read_from_javascript_is_dead(web):
    """The heart of the matter: what is read has to exist.

    It is checked against the whole file and not against the `:root` block,
    because a token declared only in `@theme` or only in `.dark` also resolves.
    """
    declarados = set(_DECLARACION.findall(GLOBAL_CSS.read_text(encoding="utf-8")))
    assert declarados, "not one token could be read from global.css"

    leidos: dict[str, list[str]] = {}
    for path, text in web:
        for name in _LECTURA.findall(text):
            leidos.setdefault(name, []).append(str(path.relative_to(WEB)))

    assert leidos, "the pattern no longer finds a single token read: review it"

    muertos = {name: where for name, where in leidos.items() if name[2:] not in declarados}
    assert not muertos, (
        "these tokens are read from JavaScript and are not in global.css; "
        f"they will be painted with the fallback and there will be NO error: {muertos}"
    )


def test_the_shoot_map_takes_its_palette_from_the_brand(web):
    """The map's greys cannot go back to being copied by hand.

    Until 2026-08-11 the two styles of `LocationMap.astro` were ten hexadecimals
    written by hand, and they were the whole mc-theme: the map was dressed in the
    previous identity underneath an interface that was already the new one. That
    they are tokens is what keeps them from diverging again, and this is what
    prevents undoing it by accident.
    """
    mapping = next((t for r, t in web if r.name == "LocationMap.astro"), None)
    assert mapping, "components/LocationMap.astro is gone: if it moved, move this test"
    leidos = set(_LECTURA.findall(mapping))
    missing = {
        "--background",  # the paper: the marker's ring
        "--foreground",  # the ink: the marker's fill
        "--muted",  # the land
        "--muted-foreground",  # the labels and the out-of-reach zones
        "--border",  # the roads and the administrative boundaries
        "--ring",  # the water
        "--destructive",  # the zones that may affect the flight
    } - leidos
    assert not missing, f"the map has stopped reading these brand tokens: {missing}"


def test_the_flying_map_takes_its_three_classes_from_the_brand(web):
    """The zones of `/studio/volar` cannot go back to a hexadecimal either.

    It is the same control as the shoot map's, over the file that left
    `PENDING` on 2026-08-13. Here the colour is the ONLY signal —those zones
    cannot be touched to find out what they are— so a token that stopped existing
    would be painted magenta in the place where it hurts most.
    """
    volar = next((t for r, t in web if r.name == "VolarMap.tsx"), None)
    assert volar, "components/spots/VolarMap.tsx is gone: if it moved, move this test"
    leidos = set(_LECTURA.findall(volar))
    missing = {
        "--destructive",  # forbidden / requires authorisation
        "--warn",  # warning: restricted, prior notice, conditional
        "--info",  # informative
        "--muted-foreground",  # a class servAIS does not publish today
        "--foreground",  # the circle of the searched radius
        "--background",  # the paper the five are flattened onto
    } - leidos
    assert not missing, f"the flying map has stopped reading these tokens: {missing}"


def test_the_two_traffic_light_tokens_are_in_both_themes():
    """`--warn` and `--info` have to exist in `:root` AND in `.dark`.

    A token declared only in light raises no error in dark: `getPropertyValue`
    returns the value inherited from `:root`, so the map would come out painted
    with the light theme's amber over a dark page — which is exactly the class of
    silent failure this file chases, with the variant that here there is not even
    a fallback that activates.
    """
    if not GLOBAL_CSS.exists():
        pytest.skip(f"no está {GLOBAL_CSS}")
    css = GLOBAL_CSS.read_text(encoding="utf-8")
    root = css[css.index(":root {") : css.index(".dark {")]
    oscuro = css[css.index(".dark {") :]
    for name in ("--warn", "--info"):
        assert re.search(rf"^\s*{name}\s*:\s*oklch\(", root, re.M), (
            f"{name} is not declared in :root"
        )
        assert re.search(rf"^\s*{name}\s*:\s*oklch\(", oscuro, re.M), (
            f"{name} is not declared in .dark"
        )


def test_the_dead_palette_is_not_left_in_the_web_tree(web):
    """Search for the HEXADECIMAL, not for the name.

    What a deleted token system leaves behind is not the variable —that one
    disappears and it shows—, it is the number somebody copied beside it «just in
    case». `CLAUDE.md` says exactly that since 2026-08-11.

    It does NOT tell a comment from a line of code, and that is on purpose:
    telling them apart asks for a parser per language in the tree and would be
    precisely the hole the next one slipped through. Telling the story without
    writing the number costs one word.
    """
    repeat_offenders: dict[str, list[str]] = {}
    for path, text in web:
        relative = str(path.relative_to(WEB))
        if relative in PENDING:
            continue
        under = text.lower()
        for dead_one in PALETA_MUERTA:
            if dead_one in under:
                repeat_offenders.setdefault(relative, []).append(dead_one)
    assert not repeat_offenders, f"dead palette (mc-theme) in the web tree: {repeat_offenders}"


def test_the_pending_list_does_not_lie(web):
    """A file that is already clean has to LEAVE `PENDING`.

    Without this the list becomes the permanent exception nobody reviews, and
    then it protects the other way round: it covers the file the day it gets
    dirty again.
    """
    dirty = {
        str(path.relative_to(WEB))
        for path, text in web
        if any(dead_one in text.lower() for dead_one in PALETA_MUERTA)
    }
    assert dirty >= PENDING, (
        f"these files no longer carry the dead palette: drop them from PENDING {PENDING - dirty}"
    )
