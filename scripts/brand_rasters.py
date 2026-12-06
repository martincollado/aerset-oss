# SPDX-License-Identifier: AGPL-3.0-or-later
"""Write the Aerset raster brand files (#317): app icons, extension icons, og card.

Run from the repo root:

    uv run --with "fonttools[woff]" --with pillow python scripts/brand_rasters.py

The vector files (`public/brand/*.svg`, favicons) come from `brand_assets.py`;
this is its raster half, for the places that only take pixels: the iOS/Android
app (icon, adaptive icon, splash, notification), the Chrome extension, and the
1200x630 card a shared link shows.

The mark is DRAWN here with rectangles, not rasterised from the SVG, because no
SVG renderer is part of this repo's toolchain. The geometry is read from
`apps/web/src/components/icons/aerset-mark.tsx` — the one source — and a path
that stops being the simple horizontal/vertical run this reads makes it stop
rather than guess. Everything is drawn at 4x and downsampled, which is what
gives clean edges at 16 px.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
MARK_SOURCE = ROOT / "apps/web/src/components/icons/aerset-mark.tsx"
FONT = ROOT / "packages/brand-fonts/jetbrains-mono-variable.woff2"
OG_SOURCE = ROOT / "apps/web/src/assets/og-source.jpg"

INK = (13, 13, 13)
PAPER = (250, 250, 250)
MUTED = (161, 161, 161)
SS = 4  # supersampling


def _runs() -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Every straight run of the mark's two paths, in its 64-unit box."""
    source = MARK_SOURCE.read_text()
    runs = []
    for name in ("AERSET_MARK_CORNERS", "AERSET_MARK_CROSS"):
        found = re.search(rf"{name} = '([^']+)'", source)
        if not found:
            raise SystemExit(f"{MARK_SOURCE} no longer exports {name}")
        x = y = 0.0
        for cmd, args in re.findall(r"([MHV])([^MHV]*)", found.group(1)):
            nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", args)]
            if cmd == "M":
                x, y = nums[0], nums[1]
            elif cmd == "H":
                runs.append(((x, y), (nums[0], y)))
                x = nums[0]
            elif cmd == "V":
                runs.append(((x, y), (x, nums[0])))
                y = nums[0]
        if re.search(r"[^MHV\d\s.-]", found.group(1)):
            raise SystemExit(f"{name} uses a command this drawer does not read")
    return runs


def draw_mark(
    draw: ImageDraw.ImageDraw, left: float, top: float, size: float, stroke: float, fill
) -> None:
    """The mark at `size` px wide, stroke in the mark's own 64-unit scale.

    Each run becomes a rectangle half a stroke wide on either side; runs that
    meet at a corner are extended by half a stroke so the joint is square
    (a miter join), and the free ends stop flat (a butt cap), as the SVG draws.
    """
    k = size / 64
    half = stroke / 2
    runs = _runs()
    ends = [p for run in runs for p in run]
    for (x1, y1), (x2, y2) in runs:
        a = (min(x1, x2), min(y1, y2))
        b = (max(x1, x2), max(y1, y2))
        joined_a = ends.count(a) > 1
        joined_b = ends.count(b) > 1
        if y1 == y2:  # horizontal
            box = (
                a[0] - (half if joined_a else 0),
                y1 - half,
                b[0] + (half if joined_b else 0),
                y1 + half,
            )
        else:
            box = (
                x1 - half,
                a[1] - (half if joined_a else 0),
                x1 + half,
                b[1] + (half if joined_b else 0),
            )
        draw.rectangle(
            [left + box[0] * k, top + box[1] * k, left + box[2] * k - 1, top + box[3] * k - 1],
            fill=fill,
        )


def _canvas(w: int, h: int, bg) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    mode = "RGBA" if len(bg) == 4 else "RGB"
    img = Image.new(mode, (w * SS, h * SS), bg)
    return img, ImageDraw.Draw(img)


def _down(img: Image.Image, w: int, h: int) -> Image.Image:
    return img.resize((w, h), Image.LANCZOS)


def square_icon(size: int, radius_ratio: float, stroke: float, *, rounded: bool) -> Image.Image:
    img, d = _canvas(size, size, (0, 0, 0, 0))
    s = size * SS
    if rounded:
        d.rounded_rectangle([0, 0, s - 1, s - 1], radius=s * radius_ratio, fill=(*INK, 255))
    else:
        d.rectangle([0, 0, s - 1, s - 1], fill=(*INK, 255))
    draw_mark(d, 0, 0, s, stroke, (*PAPER, 255))
    return _down(img, size, size)


def floating_mark(size: int, span: float, stroke: float, colour) -> Image.Image:
    """The mark alone on transparency, its frame spanning `span` of the canvas."""
    img, d = _canvas(size, size, (0, 0, 0, 0))
    s = size * SS
    mark = s * span / (38 / 64)  # the frame runs from 13 to 51 of 64
    draw_mark(d, (s - mark) / 2, (s - mark) / 2, mark, stroke, (*colour, 255))
    return _down(img, size, size)


def _font(size: int) -> ImageFont.FreeTypeFont:
    tmp = Path(tempfile.gettempdir()) / "aerset-jbmono-500.ttf"
    if not tmp.exists():
        font = instantiateVariableFont(TTFont(FONT), {"wght": 500})
        font.flavor = None
        font.save(tmp)
    return ImageFont.truetype(str(tmp), size)


def _spaced(draw, xy, text, font, fill, tracking_em: float) -> float:
    x, y = xy
    for i, ch in enumerate(text):
        draw.text((x, y), ch, font=font, fill=fill)
        x += draw.textlength(ch, font=font)
        if i < len(text) - 1:
            x += font.size * tracking_em
    return x


#: Where the old card's words sit in `og-source.jpg` (it was never clean: the
#: LOWLEVEL wordmark and its tagline are baked into it). Measured on the file.
OLD_TEXT_BOX = (100, 225, 640, 395)


def _erase_old_text(img: Image.Image) -> Image.Image:
    """Fill the old words with the sea around them, with no seam.

    Each column of the box is interpolated between the water just above and
    just below it (a band average, not one pixel, so no column carries its own
    streak), the patch is softened, a whisper of noise gives the grain back, and
    it is laid in through a feathered mask so the edge of the box never shows.
    """
    import random

    from PIL import ImageFilter

    x0, y0, x1, y1 = OLD_TEXT_BOX
    band = 12
    w, h = x1 - x0, y1 - y0
    src = img.load()
    patch = Image.new("RGB", (w, h))
    out = patch.load()
    for x in range(w):
        cols = range(max(x0 + x - 3, 0), min(x0 + x + 4, img.width))
        top = [
            sum(src[c, y][k] for c in cols for y in range(y0 - band, y0)) / (len(cols) * band)
            for k in range(3)
        ]
        bot = [
            sum(src[c, y][k] for c in cols for y in range(y1, y1 + band)) / (len(cols) * band)
            for k in range(3)
        ]
        for y in range(h):
            t = y / h
            out[x, y] = tuple(int(top[k] * (1 - t) + bot[k] * t) for k in range(3))
    patch = patch.filter(ImageFilter.GaussianBlur(6))
    rnd = random.Random(317)
    noisy = patch.load()
    for x in range(w):
        for y in range(h):
            n = rnd.randint(-3, 3)
            noisy[x, y] = tuple(max(0, min(255, v + n)) for v in noisy[x, y])
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rectangle([14, 14, w - 15, h - 15], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(10))
    img.paste(patch, (x0, y0), mask)
    return img


def og_card() -> Image.Image:
    source = _erase_old_text(Image.open(OG_SOURCE).convert("RGB"))
    base = source.resize((1200 * SS, 630 * SS), Image.LANCZOS)
    d = ImageDraw.Draw(base)
    left = 132 * SS
    mark = 96 * SS
    top = 238 * SS
    draw_mark(d, left - 14 * SS, top, mark, 4, PAPER)
    word = _font(78 * SS)
    _spaced(d, (left + mark + 10 * SS, top + 6 * SS), "AERSET", word, PAPER, 0.22)
    tag = _font(19 * SS)
    _spaced(
        d, (left, top + mark + 26 * SS), "// RODAJE AÉREO · GESTIÓN Y NORMATIVA", tag, MUTED, 0.08
    )
    return base.resize((1200, 630), Image.LANCZOS)


def main() -> None:
    out: dict[Path, Image.Image] = {}
    mobile = ROOT / "apps/mobile/assets"
    # iOS takes the icon square and rounds it itself; no alpha allowed there.
    out[mobile / "icon.png"] = square_icon(1024, 0, 3.5, rounded=False).convert("RGB")
    # Android crops the foreground to a circle or squircle inside the inner 66%.
    out[mobile / "adaptive-icon.png"] = floating_mark(1024, 0.52, 3.5, PAPER)
    out[mobile / "splash-icon.png"] = floating_mark(1024, 0.62, 3.5, PAPER)
    # Android paints the notification icon as a white silhouette.
    out[mobile / "notification-icon.png"] = floating_mark(96, 0.72, 7, (255, 255, 255))
    ext = ROOT / "apps/extension/icons"
    for px, stroke in ((16, 7), (32, 5.5), (48, 4.5), (128, 3.5)):
        out[ext / f"icon-{px}.png"] = square_icon(px, 0.19, stroke, rounded=True)
    for path, image in out.items():
        image.save(path, optimize=True)
        print(f"wrote {path.relative_to(ROOT)} {image.size[0]}x{image.size[1]}")
    og = ROOT / "apps/web/public/og.jpg"
    og_card().save(og, quality=86, optimize=True, progressive=True)
    print(f"wrote {og.relative_to(ROOT)} 1200x630")


if __name__ == "__main__":
    main()
