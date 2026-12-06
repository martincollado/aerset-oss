# SPDX-License-Identifier: AGPL-3.0-or-later
"""A check that FAILS when Tailwind's raw `neutral-*` scale reappears in the
web, and that KEEPS THE REASON MEASURED (issue #215).

The marketing mockups inherited from the Meridian template painted with
`text-neutral-500` over `bg-neutral-900` instead of with the tokens. Measured
with the arithmetic below: **3,79:1**, against the 4,5:1 WCAG AA asks for normal
text — and `text-neutral-600`, which was the chart footer and the activity's
timestamp, **2,30:1**. Since the largest mockup is the hero's, that was ~154 text
nodes below the threshold on the product's FIRST screen.

## Why no guard saw it

- `test_web_tokens.py` watches tokens READ by JavaScript
  (`getPropertyValue('--x')`), not Tailwind classes.
- `test_text_contrast.py`'s ratchet watches **alphas over a token**
  (`text-muted-foreground/70`, `opacity-N`). `text-neutral-500` is a FULL colour,
  with no alpha: it passes underneath that signal without touching it.

## And there is a second failure the contrast does not describe

**A rung of the raw scale does not invert with the theme.** `neutral-500` is
`#737373` in light and in dark; a token is two colours with one name. Which means
the raw scale can meet AA in one theme and fail in the other with nobody writing
it down, and the day somebody puts the mockup into a light section the failure
moves in silence. `test_the_raw_scale_does_not_invert_with_the_theme` pins
exactly that with numbers.

It lives here, one floor above the applications, for the same reason as
`test_web_tokens.py`, `test_brand.py`, `test_text_contrast.py` and
`test_money_authority.py`: it is the only place in the repository with the whole
tree in front of it. `shared-domain` may not IMPORT from `apps/*`, but a test can
READ it.

## The two halves, and why both are needed

1. **The TEXTUAL signal** — that `<utility>-neutral-<rung>` does not reappear in
   `apps/web/src`. It is what catches the regression the day it is written.
2. **The ARITHMETIC** — recomputing the ratios from the web's `global.css` and
   from the scale Tailwind publishes, so that the numbers above are not a
   dateless figure waiting to expire (#193's sibling failure). If somebody moves
   a token, this falls instead of leaving the prose lying.

## What this does NOT see, said because it is real

It sees a Tailwind CLASS. **It does not see** a hexadecimal hand-written into a
`style=` —that is watched by `test_web_tokens.py` with `PALETA_MUERTA`— nor the
OTHER raw scales of the tree. Measured on 2026-08-13 in `apps/web/src`: **7
uses** of `red-*`/`amber-*`/`zinc-*`, all in mockups (`bg-red-500` and
`bg-white/15` of the clock, `bg-amber-950 text-amber-400` and `bg-red-950
text-red-400` of the panel's status chips, `bg-zinc-950` of the blog cover). They
do not go in here because they are not the same fix: `neutral` has a token-by-
token translation and those do not —the status chips are the traffic light, and
their vocabulary (`--destructive`, `--warn`, `--info`) has just been born with
#212 for the MAP, not for a mockup—. It is said instead of letting anyone believe
the sweep reaches Tailwind's whole scale.

`apps/backoffice-web/src` does not go in: measured the same day, **zero uses**.
Adding it would be a signal that watches nothing, and the panel already has its
own alpha ratchet.
"""

import re
from pathlib import Path

import pytest
from test_comment_stripping import strip_comments

from aerset_domain.brand import Oklch, a_hex, a_rgb

# The comments are stripped before looking because the signal is textual:
# explaining the bug beside the fix would leave this red for ever. It is
# literally what happens with `global.css`, which documents #200 by writing
# «= neutral-500, #737373» inside a comment block, and with `dashboard.tsx`'s
# header, which names the classes it stopped using. **The one that strips them
# is `test_comment_stripping.py`**: this was one of the nine copies of that
# function and it went with the others when #214 consolidated them, as its own
# header asked.

ROOT = Path(__file__).resolve().parents[3]

#: The watched tree. Only the public web and the studio: see the header.
ARBOL = "apps/web/src"

#: Any Tailwind utility resting on the `neutral` scale. The `[a-z][a-z-]*-`
#: prefix is what separates it from the bare word: a `hover:` or an `md:` cut at
#: the colon and the piece left over (`bg-neutral-800`) is the one that gets
#: counted, which is exactly what has to be counted.
RAW_SCALE = re.compile(r"\b[a-z][a-z-]*-neutral-\d{2,3}(?:/\d{1,3})?\b")

#: Files the raw scale is tolerated in. Each entry carries its **measured
#: ratio**, never a promise, and the list **may only shrink** — there is a test
#: that enforces it.
#:
#: **EMPTY since 2026-08-13, and that is what closes #215.** The 153 uses there
#: were lived in three places: 151 in `components/mockups/dashboard.tsx`, 2 in
#: `components/sections/producto/Superficies.tsx` and 1 in `styles/global.css`
#: —this last one inside a comment explaining #200, that is, not even a class—.
RAW_SCALE_WITH_REASON: dict[str, str] = {}

#: What lives inside `components/ui/**`, which is VENDORED code: it is written by
#: `pnpm dlx shadcn add` and overwritten on the next install, so the fix there is
#: not editing the file.
#:
#: It is counted apart instead of simply excluded so that a new block from the
#: registry bringing the raw scale is SEEN — it is the same decision the panel
#: took with biome's `chart.tsx` exception: scoped to the finding, not to the
#: folder, so nobody gets in under cover of a directory.
#:
#: Measured on 2026-08-13: **zero**.
VENDORED_UI_CEILING = 0

#: Tailwind v4's `neutral` scale, in oklch, exactly as `tailwindcss/theme.css`
#: publishes it. It is copied —just as `brand.py` copies the tokens— and
#: `test_the_copied_scale_is_tailwinds` compares it against the installed package
#: when it is available.
NEUTRAL: dict[int, float] = {
    50: 0.985,
    100: 0.97,
    200: 0.922,
    300: 0.87,
    400: 0.708,
    500: 0.556,
    600: 0.439,
    700: 0.371,
    800: 0.269,
    900: 0.205,
    950: 0.145,
}

GLOBAL_CSS = ROOT / "apps/web/src/styles/global.css"
THEME_CSS = ROOT / "apps/web/node_modules/tailwindcss/theme.css"


def _hallazgos(*, vendorizado: bool) -> dict[str, int]:
    """Counts the uses of the raw scale, inside or outside `components/ui/**`."""
    found_ones: dict[str, int] = {}
    for path in sorted((ROOT / ARBOL).rglob("*")):
        if path.suffix not in {".astro", ".tsx", ".ts", ".css"}:
            continue
        relative = str(path.relative_to(ROOT))
        if (f"{ARBOL}/components/ui/" in relative) is not vendorizado:
            continue
        golpes = RAW_SCALE.findall(strip_comments(path.read_text(encoding="utf-8")))
        if golpes:
            found_ones[relative] = len(golpes)
    return found_ones


# --------------------------------------------------------------------------
# 1 · The textual signal
# --------------------------------------------------------------------------


def test_the_web_does_not_paint_with_the_raw_neutral_scale() -> None:
    dirty = _hallazgos(vendorizado=False)
    new_ones = {f: n for f, n in dirty.items() if f not in RAW_SCALE_WITH_REASON}
    assert not new_ones, (
        f"these files paint with Tailwind's raw `neutral-*` scale: {new_ones}. "
        "`text-neutral-500` over `bg-neutral-900` is 3.79:1 against WCAG AA's 4.5:1, "
        "and a raw step does NOT flip with the theme: it is the same grey in light and "
        "in dark, so it can pass in one theme and fail in the other without anybody "
        "writing it down. Use the tokens (`--muted-foreground`, `--foreground`, `--card`, "
        "`--muted`, `--border`) and, if the piece has to look dark over a light page, "
        "wrap it in a `.dark` container the way the footer, `CtaFinal` and the "
        "`/producto` window do. See DESIGN.md."
    )


def test_the_raw_scale_exceptions_may_only_shrink() -> None:
    dirty = _hallazgos(vendorizado=False)
    ya_limpios = set(RAW_SCALE_WITH_REASON) - set(dirty)
    assert not ya_limpios, (
        f"these files no longer use the raw scale: {sorted(ya_limpios)}. Drop them from "
        "RAW_SCALE_WITH_REASON — a list of exceptions with dead entries stops describing "
        "anything."
    )


def test_vendored_code_does_not_slip_in_the_raw_scale_unseen() -> None:
    """`components/ui/**` is not edited, but neither does it get in with nobody
    looking.

    The fix here is NEVER touching the file —the next install overwrites it—: it
    is measuring what that block paints, and if it does not meet AA, wrapping it
    or not using it. Raising this number is that decision, written down.
    """
    total = sum(_hallazgos(vendorizado=True).values())
    assert total <= VENDORED_UI_CEILING, (
        f"`{ARBOL}/components/ui/**` has gone from {VENDORED_UI_CEILING} to {total} uses of "
        "the raw `neutral-*` scale. It is vendored code: do not edit it, it gets "
        "overwritten on reinstall. Measure what contrast it gives over the background you "
        "mount it on and raise this ceiling with the measurement written down, or pick "
        "another block."
    )
    if total < VENDORED_UI_CEILING:
        pytest.fail(
            f"good news, and it has to be written down: the vendored code has gone from "
            f"{VENDORED_UI_CEILING} to {total}. Lower VENDORED_UI_CEILING to {total}."
        )


# --------------------------------------------------------------------------
# 2 · The arithmetic, so that the numbers above do not expire
# --------------------------------------------------------------------------


def _tokens(block: str) -> dict[str, Oklch]:
    """Reads the `oklch(...)` of a block of `global.css`."""
    outside: dict[str, Oklch] = {}
    for name, body in re.findall(r"--([a-z-]+):\s*oklch\(([^)]+)\)", block):
        parts = body.replace("/", " ").split()
        numbers = [float(p) for p in parts[:3] if re.fullmatch(r"[\d.]+", p)]
        if len(numbers) == 3:
            outside[name] = Oklch(*numbers)
    return outside


def _temas() -> dict[str, dict[str, Oklch]]:
    css = GLOBAL_CSS.read_text(encoding="utf-8")
    light = re.search(r":root\s*\{(.*?)\n\}", css, flags=re.S)
    oscuro = re.search(r"\.dark\s*\{(.*?)\n\}", css, flags=re.S)
    assert light and oscuro, "the :root / .dark blocks of global.css cannot be found"
    return {"claro": _tokens(light.group(1)), "oscuro": _tokens(oscuro.group(1))}


def _luminance(rgb: tuple[float, ...]) -> float:
    def channel(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ratio(against: tuple[float, ...], background: tuple[float, ...]) -> float:
    a, b = _luminance(against), _luminance(background)
    if a < b:
        a, b = b, a
    return (a + 0.05) / (b + 0.05)


def _peldaño(n: int) -> tuple[float, float, float]:
    return a_rgb(Oklch(NEUTRAL[n]))


def test_the_copied_scale_is_tailwinds() -> None:
    """The only thing copied here are eleven numbers: they are checked.

    Same discipline as `test_brand.py`, which anchors the conversion against the
    hexadecimals Tailwind publishes. It is skipped when there is no
    `node_modules` —the Python job does not install the web— instead of
    pretending it checked.
    """
    if not THEME_CSS.exists():
        pytest.skip(f"sin {THEME_CSS.relative_to(ROOT)}: hace falta `pnpm install` en apps/web")
    css = THEME_CSS.read_text(encoding="utf-8")
    published = {
        int(n): float(luz) / 100
        for n, luz in re.findall(r"--color-neutral-(\d{2,3}):\s*oklch\(([\d.]+)%", css)
    }
    assert published, "the `neutral` scale is not found in tailwindcss/theme.css"
    assert published == pytest.approx(NEUTRAL, abs=1e-9), (
        f"Tailwind's `neutral` scale has changed: {published}. Update NEUTRAL and "
        "look again at the ratios in this file, which are computed from it."
    )


@pytest.mark.parametrize(
    ("against", "background", "expected"),
    [
        # What the front page hero painted before #215.
        (500, 900, 3.79),
        # The same grey over the chip, which was the worse of the two backgrounds.
        (500, 800, 3.19),
        # The chart footer and the activity's timestamp: WORSE still, and issue
        # #215 did not even name it.
        (600, 900, 2.30),
    ],
)
def test_the_raw_scale_failed_AA_and_that_is_the_reason(
    against: int, background: int, expected: float
) -> None:
    """It pins the REASON, not only the rule.

    If some day this stopped failing, the raw scale would have stopped being a
    contrast problem and the ban could be revisited — with the number in front
    and not from memory.
    """
    ratio = _ratio(_peldaño(against), _peldaño(background))
    assert ratio == pytest.approx(expected, abs=0.02), (
        f"measured {ratio:.2f}:1 for neutral-{against} over neutral-{background}, and this "
        f"file says {expected}:1"
    )
    assert ratio < 4.5, (
        f"neutral-{against} over neutral-{background} now clears AA: read #215 again before "
        "touching anything"
    )


@pytest.mark.parametrize("surface", ["card", "muted"])
def test_the_translation_to_tokens_clears_AA_in_both_themes(surface: str) -> None:
    """What replaced `text-neutral-500`, measured where it really is painted.

    The mockup lives inside a `.dark` container, so the theme in charge is the
    dark one; both are checked because a token is two colours and that is exactly
    what leaving the raw scale buys.
    """
    for theme, tokens in _temas().items():
        ratio = _ratio(a_rgb(tokens["muted-foreground"]), a_rgb(tokens[surface]))
        assert ratio >= 4.5, (
            f"--muted-foreground over --{surface} in {theme} gives {ratio:.2f}:1, below "
            "WCAG AA's 4.5:1. It is the grey the home page mock-up was painted with when "
            "#215 was closed: if the token moves, this moves."
        )


def test_the_raw_scale_does_not_invert_with_the_theme() -> None:
    """The second failure, the one that is not of contrast but of system.

    A raw rung is ONE colour; a token is TWO. And here the damage does not have
    to be imagined, it is measured: the SAME `text-neutral-500` over
    `bg-background` **meets AA in the light theme (4,73:1) and fails it in the
    dark one (4,18:1)**, with no class changing and with nothing raising an
    error. That is the failure contrast alone does not describe, and the reason
    why the correct replacement is a token and not another rung of the scale.
    """
    temas = _temas()
    gris = _peldaño(500)
    on_light = _ratio(gris, a_rgb(temas["claro"]["background"]))
    on_dark = _ratio(gris, a_rgb(temas["oscuro"]["background"]))
    assert on_light == pytest.approx(4.73, abs=0.02), f"measured {on_light:.2f}:1 in light"
    assert on_dark == pytest.approx(4.18, abs=0.02), f"measured {on_dark:.2f}:1 in dark"
    assert on_light >= 4.5 > on_dark, (
        "the same raw grey no longer gives different verdicts depending on the theme: "
        "somebody has moved --background, and with it the second reason behind #215"
    )
    # And what does invert: the token is two colours with one name.
    assert a_hex(temas["claro"]["muted-foreground"]) != a_hex(temas["oscuro"]["muted-foreground"])
