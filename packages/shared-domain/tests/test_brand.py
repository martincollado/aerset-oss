# SPDX-License-Identifier: AGPL-3.0-or-later
"""Python's palette against `global.css`, token by token.

`brand.py` cannot read the stylesheet at runtime —the API image does not carry
the web tree inside it, and `shared-domain` may not depend on `apps/*`— so the
three numbers of each `oklch()` are copied. This test is what turns that copy
into something that cannot be forgotten: changing a token in the web and not here
leaves the suite red.

Without it, the worst thing that can happen with a hand-written colour already
happened: the mail carried the dead identity for a year while saying in its own
header that it came from `global.css`.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from aerset_domain.brand import CLARO, OSCURO, RADIO_REM, Oklch, a_hex

#: `packages/shared-domain/tests/` → repo root.
GLOBAL_CSS = Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "styles" / "global.css"

_BLOCK = r"^{selector} \{{(.*?)^\}}"
_DECL = re.compile(r"--([a-z0-9-]+):\s*oklch\(([^)]*)\)\s*;")


def _tokens(selector: str) -> dict[str, Oklch]:
    """The `--token: oklch(...)` of a block of `global.css`.

    It is parsed with regular expressions and not with a CSS parser on purpose:
    the dependency would cost more than the problem and we write the file
    ourselves. If it ever stops being flat, this test finds out because it finds
    fewer tokens than it compares, not because it guesses.
    """
    text = GLOBAL_CSS.read_text(encoding="utf-8")
    block = re.search(_BLOCK.format(selector=re.escape(selector)), text, re.S | re.M)
    assert block, f"the {selector} block is not in global.css"
    outside = {}
    for name, values in _DECL.findall(block.group(1)):
        parts = values.replace("/", " ").split()
        luz, croma, tono = (float(p) for p in parts[:3])
        alpha = float(parts[3].rstrip("%")) / 100 if len(parts) > 3 else None
        outside[name] = Oklch(luz, croma, tono, alpha)
    return outside


@pytest.fixture(scope="module")
def css() -> dict[str, dict[str, Oklch]]:
    # It never «passes» in silence: if the file is not there (package built on
    # its own, without the repo around it), it is skipped saying why.
    if not GLOBAL_CSS.exists():
        pytest.skip(f"{GLOBAL_CSS} is not there: this test needs the whole repo")
    return {":root": _tokens(":root"), ".dark": _tokens(".dark")}


@pytest.mark.parametrize(
    ("theme", "selector"),
    [("CLARO", ":root"), ("OSCURO", ".dark")],
)
def test_every_python_token_is_the_one_in_global_css(theme, selector, css):
    """The only hand-copied datum —the three numbers of the oklch— compared
    against its source. The sRGB is not compared because it is not copied: it is
    computed."""
    declarado = {"CLARO": CLARO, "OSCURO": OSCURO}[theme]
    from_css = css[selector]
    for name, token in declarado.items():
        assert name in from_css, f"{selector} no longer declares --{name}"
        assert token == from_css[name], f"--{name} has changed in global.css"


def test_the_radius_comes_from_the_same_place():
    if not GLOBAL_CSS.exists():
        pytest.skip("global.css is not there")
    text = GLOBAL_CSS.read_text(encoding="utf-8")
    written = re.search(r"--radius:\s*([\d.]+)rem", text)
    assert written and float(written.group(1)) == RADIO_REM


def test_the_conversion_yields_tailwinds_neutral_scale():
    """The external check on the arithmetic.

    The shadcn palette IS Tailwind's `neutral` scale, whose hexadecimals are
    public and do not depend on this repo. That the conversion reproduces them
    exactly is what says the computed sRGB is not an invention of ours.

    **Only the tokens that are still a rung of that scale go in here.**
    `--muted-foreground` in light left the list on 2026-08-13 (issue #200): it
    was `neutral-500` and went down to `oklch(0.54)` to cross AA's 4,5:1 over
    `--muted`/`--accent`. The rung is NOT lost as an anchor: `--chart-2` is still
    `oklch(0.556)`, so `neutral-500` is checked all the same from another token.
    Its value is still compared against `global.css` in the test above, and its
    contrast in `test_text_contrast.py`.
    """
    assert a_hex(CLARO["foreground"]) == "#0a0a0a"  # neutral-950
    assert a_hex(CLARO["primary"]) == "#171717"  # neutral-900
    assert a_hex(CLARO["chart-2"]) == "#737373"  # neutral-500
    assert a_hex(CLARO["border"]) == "#e5e5e5"  # neutral-200
    assert a_hex(CLARO["primary-foreground"]) == "#fafafa"  # neutral-50
    assert a_hex(OSCURO["muted-foreground"]) == "#a1a1a1"  # neutral-400
    assert a_hex(OSCURO["secondary"]) == "#262626"  # neutral-800


def test_the_out_of_gamut_red_is_clipped_the_way_the_browser_does():
    """`oklch(0.55 0.245 27.325)` asks for a NEGATIVE green: it does not fit in sRGB.

    Clipping per channel yields `#dd0000`, which is the red painted on screen:
    the browser clips the same way, so the one in the PDF and the one in the mail
    are the same.

    It was `oklch(0.577 …)` = `#e7000b` —the value Tailwind publishes for
    `red-600`— until 2026-08-13. Issue #200 lowered it: at that lightness the
    system's only warm colour was born at 4,76:1 on white, so a 5% tint of the
    colour itself behind it —the product's error notice— left it at 4,36:1. Only
    the LIGHTNESS moved; hue 27.325 and chroma 0.245 are the ones of always,
    which is what makes it still the same red and not another one.
    """
    assert a_hex(CLARO["destructive"]) == "#dd0000"
    assert a_hex(OSCURO["destructive"]) == "#ff6467"


def test_the_dead_palette_cannot_come_out_of_here():
    """mc-theme (radius 0, lime) died on 2026-08-03. No token may yield it."""
    muertos = {"#f5f4ef", "#c7f23d", "#4a6a14"}
    for theme in (CLARO, OSCURO):
        assert {a_hex(t) for t in theme.values()}.isdisjoint(muertos)
