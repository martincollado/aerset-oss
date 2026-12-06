# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aerset's brand for whatever is generated outside the browser.

A mail and a PDF have no CSS tokens: in the mail `oklch()` does not exist in
Word's engine and the variables do not resolve in almost any client; in a PDF
there is no stylesheet at all. Both need a concrete number.

## Why this exists, in one sentence

Because writing that number by hand already went wrong. Until 2026-08-11 the mail
carried `#f5f4ef` and `#c7f23d` while its header said they came from
`global.css`: they were mc-theme, dead since 2026-08-03, and the one branded mail
we sent wore the previous identity. A hexadecimal copied by hand does not warn
you when it has stopped being true.

## What is copied here and what is computed here

What is copied is **only the token exactly as it is written in
`apps/web/src/styles/global.css`**: `oklch(0.145 0 0)`, three numbers. The sRGB
is not copied, it is **computed** with Björn Ottosson's conversion, which is pure
arithmetic and needs no dependency at all.

That leaves one single thing that can drift —the three numbers— and
`test_brand.py` **reads `global.css` and compares them one by one**, so changing
a token in the web and not here breaks the suite instead of repainting a PDF in
silence. It is the same discipline as `test_docs_spots_generated.py`: prefer
generating to writing, and fail loudly when generating is not possible.

## Why `global.css` is not read at run time

Because `packages/shared-domain` may not depend on `apps/*` (the repo's hard
rule) and because the API image does not carry the web tree inside it: reading it
at run time would be a file that in production is not there. The verification
lives in the test, which does run with the whole repo in front of it.

## Out of gamut

`--destructive` is `oklch(0.55 0.245 27.325)`, and that chroma **does not fit in
sRGB**: the green comes out negative. It is clipped per channel, which is the
same thing the browser does and what gives the `#dd0000` it is painted with
today. Clipping shifts the hue slightly; the alternative —compressing the chroma
until it fits— would give a red different from the one seen on screen, which is
exactly what is not wanted.

## The measured contrast is written beside each constant

It is the only check no conversion performs on its own: the number comes out of
the WCAG arithmetic over the sRGB here, but **deciding which background it is
measured against is a human act**. The two light-theme tokens that moved on
2026-08-13 (issue #200) carry their measurement and their reason stuck to them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

__all__ = [
    "CLARO",
    "OSCURO",
    "RADIO_REM",
    "Oklch",
    "a_hex",
    "a_rgb",
    "componer",
    "luminancia",
    "ratio_contraste",
]


@dataclass(frozen=True)
class Oklch:
    """A colour token exactly as it is written in `global.css`.

    `alfa` only exists because `--border` in dark is `oklch(1 0 0 / 10%)`. It
    plays no part in the conversion: neither a mail nor a PDF of this repo paints
    transparencies, and flattening against a background is a decision of whoever
    uses it, not of the palette.
    """

    luz: float
    croma: float = 0.0
    tono: float = 0.0
    alfa: float | None = None


#: LIGHT theme — the `:root` block of `apps/web/src/styles/global.css`.
#:
#: It is the base on purpose: the product has light as its default (`:root` is
#: light, `.dark` is a choice) and a printed page has no dark mode.
CLARO: dict[str, Oklch] = {
    "background": Oklch(1),
    "foreground": Oklch(0.145),
    "card": Oklch(1),
    "card-foreground": Oklch(0.145),
    "primary": Oklch(0.205),
    "primary-foreground": Oklch(0.985),
    "secondary": Oklch(0.97),
    "muted": Oklch(0.97),
    # #6f6f6f since 2026-08-13 (issue #200; it was `Oklch(0.556)` = #737373).
    # Measured: 5,04:1 over `background`/`card` and **4,62:1 over `muted`/`accent`**,
    # which is the pair that failed (4,34:1) — any row with `hover:bg-accent`.
    # The third decimal is deliberate: `Oklch(0.54)` comes out #6f6f6f here and
    # #6e6f6f in Chrome, i.e. the same token with two hexadecimals, which is
    # exactly what this module exists to prevent. 0.541 matches in both.
    "muted-foreground": Oklch(0.541),
    "accent": Oklch(0.97),
    # #dd0000 since 2026-08-13 (issue #200; it was `Oklch(0.577, …)` = #e7000b).
    # Measured: 5,15:1 over `background`/`card`, **4,71:1 with a 5% tint of the
    # colour itself behind** —the product's error notice, which gave 4,36:1— and
    # 5,15:1 of white over the fill. Only the LIGHTNESS moved.
    "destructive": Oklch(0.55, 0.245, 27.325),
    "ok": Oklch(0.527, 0.154, 150),
    "border": Oklch(0.922),
    "input": Oklch(0.922),
    "ring": Oklch(0.708),
    "chart-1": Oklch(0.87),
    "chart-2": Oklch(0.556),
    "chart-3": Oklch(0.439),
    "chart-4": Oklch(0.371),
    "chart-5": Oklch(0.269),
}

#: DARK theme — the `.dark` block of the same file. The mail uses it inside its
#: `@media (prefers-color-scheme: dark)`; the PDF does not touch it.
OSCURO: dict[str, Oklch] = {
    "background": Oklch(0.145),
    "foreground": Oklch(0.985),
    "card": Oklch(0.205),
    "card-foreground": Oklch(0.985),
    "primary": Oklch(0.922),
    "primary-foreground": Oklch(0.205),
    "secondary": Oklch(0.269),
    "muted": Oklch(0.269),
    # The two that moved in light do NOT move here, and that is the measurement
    # and not an omission: in dark `muted-foreground` over `muted` gives 5,83:1
    # and `destructive` with its 5% tint behind gives 5,84:1 over `card`
    # (issue #200).
    "muted-foreground": Oklch(0.708),
    "accent": Oklch(0.269),
    "destructive": Oklch(0.704, 0.191, 22.216),
    "ok": Oklch(0.792, 0.171, 151),
    "border": Oklch(1, alfa=0.10),
    "input": Oklch(1, alfa=0.15),
    "ring": Oklch(0.556),
    "chart-4": Oklch(0.371),
}

#: `--radius` in `global.css`, in rem. 0.625rem = 10 px with the default root.
RADIO_REM = 0.625


def a_rgb(token: Oklch) -> tuple[float, float, float]:
    """oklch → sRGB in 0..1, clipped to the gamut.

    Ottosson's conversion as it stands: oklch → oklab → cubic LMS → linear sRGB →
    sRGB transfer. No tables and no dependencies, which is the requirement: this
    is imported by the API, whose container is `python:3.15-slim` and installs
    not one system library.
    """
    rad = math.radians(token.tono)
    a = token.croma * math.cos(rad)
    b = token.croma * math.sin(rad)

    l_ = token.luz + 0.3963377774 * a + 0.2158037573 * b
    m_ = token.luz - 0.1055613458 * a - 0.0638541728 * b
    s_ = token.luz - 0.0894841775 * a - 1.2914855480 * b
    lms = (l_**3, m_**3, s_**3)

    lineal = (
        4.0767416621 * lms[0] - 3.3077115913 * lms[1] + 0.2309699292 * lms[2],
        -1.2684380046 * lms[0] + 2.6097574011 * lms[1] - 0.3413193965 * lms[2],
        -0.0041960863 * lms[0] - 0.7034186147 * lms[1] + 1.7076147010 * lms[2],
    )
    return tuple(_transferencia(min(max(canal, 0.0), 1.0)) for canal in lineal)  # pyright: ignore[reportReturnType]  # ty: ignore[invalid-return-type]


def a_hex(token: Oklch) -> str:
    """The same colour in `#rrggbb`, which is the only thing a mail understands."""
    return "#" + "".join(f"{round(canal * 255):02x}" for canal in a_rgb(token))


def _transferencia(lineal: float) -> float:
    """Linear sRGB → sRGB with gamma. The straight segment at the bottom is not a
    detail: without it the near-pure blacks come out lighter than they should."""
    if lineal <= 0.0031308:
        return 12.92 * lineal
    return 1.055 * lineal ** (1 / 2.4) - 0.055


# ---------------------------------------------------------------------------
# WCAG contrast
#
# This module's header says that «the measured contrast is written beside each
# constant» and that the number «comes out of the WCAG arithmetic over the sRGB
# here». That arithmetic now lives HERE, next to the sRGB it depends on, because
# since the brand manual (issue #122) it is not only a test that uses it: the
# documentation generator uses it, and it prints those ratios on a page.
#
# Deciding which background it is measured against is still a human act, and that
# is why these functions choose nothing: they receive the two colours.
# ---------------------------------------------------------------------------

_Rgb = tuple[float, float, float]


def luminancia(rgb: _Rgb) -> float:
    """WCAG 2.x relative luminance, over sRGB in 0..1."""

    def canal(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (canal(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio_contraste(frente: _Rgb, background: _Rgb) -> float:
    """`(L1 + 0,05) / (L2 + 0,05)`. Symmetric: which one goes first is irrelevant."""
    a, b = luminancia(frente), luminancia(background)
    if a < b:
        a, b = b, a
    return (a + 0.05) / (b + 0.05)


def componer(frente: _Rgb, background: _Rgb, alfa: float) -> _Rgb:
    """Alpha compositing in sRGB WITH GAMMA, which is what the browser does.

    It is not the same as compositing in linear light, and the difference is not
    academic: it is where the 2,81:1 of `text-muted-foreground/70` comes from,
    the number `DESIGN.md` uses to forbid alpha over a text colour.
    """
    return tuple(alfa * f + (1 - alfa) * b for f, b in zip(frente, background, strict=True))  # pyright: ignore[reportReturnType]  # ty: ignore[invalid-return-type]
