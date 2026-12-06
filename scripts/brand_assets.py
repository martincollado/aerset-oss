# SPDX-License-Identifier: AGPL-3.0-or-later
"""Write the Aerset brand files (#317) under `apps/web/public/brand/` and the favicons.

Run from the repo root:

    uv run --with "fonttools[woff]" python scripts/brand_assets.py

Why a script and not hand-drawn files: the wordmark has to be PATHS, because an
SVG loaded in an `<img>` or served as a favicon does not inherit the page's
fonts (see `public/brand/README.md`). The outlines come from the product's own
JetBrains Mono (`packages/brand-fonts/jetbrains-mono-variable.woff2`),
instanced at weight 500 and tracked 0.22 em, which is what the studio's rail
and the marketing lockup draw with CSS. The mark's geometry is the one in
`apps/web/src/components/icons/aerset-mark.tsx`; this script reads it from
there so the two cannot drift.
"""

from __future__ import annotations

import re
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parents[1]
FONT = ROOT / "packages/brand-fonts/jetbrains-mono-variable.woff2"
MARK_SOURCE = ROOT / "apps/web/src/components/icons/aerset-mark.tsx"
BRAND = ROOT / "apps/web/public/brand"
WEB_FAVICON = ROOT / "apps/web/public/favicon.svg"

INK = "#0d0d0d"
PAPER = "#fafafa"
WORD = "AERSET"
TRACKING_EM = 0.22
WEIGHT = 500


def _mark_paths() -> tuple[str, str]:
    source = MARK_SOURCE.read_text()
    corners = re.search(r"AERSET_MARK_CORNERS = '([^']+)'", source)
    cross = re.search(r"AERSET_MARK_CROSS = '([^']+)'", source)
    if not corners or not cross:
        raise SystemExit(f"{MARK_SOURCE} no longer exports the mark's paths")
    return corners.group(1), cross.group(1)


def _mark(fg: str, x: float, y: float, size: float, stroke: float) -> str:
    corners, cross = _mark_paths()
    scale = size / 64
    return (
        f'<g transform="translate({x:.2f} {y:.2f}) scale({scale:.5f})" fill="none" '
        f'stroke="{fg}" stroke-width="{stroke}">'
        f'<path d="{corners}"/><path d="{cross}"/></g>'
    )


def _word(fg: str, x: float, baseline: float, cap_px: float) -> tuple[str, float]:
    """The word as paths; returns (svg, advance width in px)."""
    font = instantiateVariableFont(TTFont(FONT), {"wght": WEIGHT})
    glyphs = font.getGlyphSet()
    cmap = font.getBestCmap()
    upm = font["head"].unitsPerEm
    cap = font["OS/2"].sCapHeight or 730
    scale = cap_px / cap
    parts: list[str] = []
    pen_x = 0.0
    for i, char in enumerate(WORD):
        name = cmap[ord(char)]
        pen = SVGPathPen(glyphs)
        glyphs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, x + pen_x, baseline)))
        parts.append(f'<path d="{pen.getCommands()}"/>')
        pen_x += glyphs[name].width * scale
        if i < len(WORD) - 1:
            pen_x += TRACKING_EM * upm * scale
    return f'<g fill="{fg}">{"".join(parts)}</g>', pen_x


def _square(fg: str, bg: str, size: int, radius: int, stroke: float) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" role="img" aria-label="Aerset">'
        f'<rect width="{size}" height="{size}" rx="{radius}" fill="{bg}"/>'
        f"{_mark(fg, 0, 0, size, stroke)}</svg>\n"
    )


def _circle(fg: str, bg: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" role="img" aria-label="Aerset">'
        f'<circle cx="256" cy="256" r="256" fill="{bg}"/>'
        f"{_mark(fg, 40, 40, 432, 3.5)}</svg>\n"
    )


def _horizontal(fg: str, bg: str) -> str:
    height = 240
    mark = 128
    pad = 72
    gap = 44
    word, width = _word(fg, pad + mark + gap, 162, 76)
    total = round(pad + mark + gap + width + pad)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {height}" role="img" aria-label="Aerset">'
        f'<rect width="{total}" height="{height}" fill="{bg}"/>'
        f"{_mark(fg, pad, (height - mark) / 2, mark, 5.5)}{word}</svg>\n"
    )


def main() -> None:
    favicon = _square(PAPER, INK, 64, 12, 6)
    outputs = {
        WEB_FAVICON: favicon,
        BRAND / "favicon.svg": favicon,
        BRAND / "logo-mark-square.svg": _square(PAPER, INK, 512, 96, 4),
        BRAND / "logo-mark-circle.svg": _circle(PAPER, INK),
        BRAND / "logo-horizontal-light.svg": _horizontal(INK, PAPER),
        BRAND / "logo-horizontal-dark.svg": _horizontal(PAPER, INK),
    }
    for path, text in outputs.items():
        path.write_text(text)
        print(f"wrote {path.relative_to(ROOT)} ({len(text)} B)")


if __name__ == "__main__":
    main()
