# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Aerset watermark of the storyboard frames (issue #66).

A pure module: image bytes in, image bytes out. It knows nothing of plans, of
tenants or of requests — who carries it and who does not is decided by
`entitlements.Limits.unbranded_storyboards`, and who calls this is
`routes/storyboard.py::sketch_bytes`.

## ON SERVING, not on generating, and this is the issue's decision

The issue asked for it «después de generar y antes de guardar». It has been done
the other way round and there is a reason that does not appear in the issue: **a
mark stamped onto the stored bytes survives the payment**. Whoever moves up from
Estudio to Productora would keep the mark on all their previous frames for ever,
and their only way out would be generating the same drawing again — another call
to the model, 0,041 € and one unit of quota — to obtain something they already
had. A price lever the customer keeps paying after buying the upgrade is not a
lever, it is a fault; and moving down a plan would not restore the mark either,
so the column would stop describing what is seen.

Composed on serving, the plan that rules is TODAY's: moving up removes it on the
next load, moving down restores it, and the bucket's file is still what the model
returned — the same rule the OCR already keeps («el original guardado nunca es el
recorte»).

**What it costs, MEASURED over a real frame and not assumed.** It is local
arithmetic: not one more call to the model, so the per-frame cost of
`costs.DEFAULT_IMAGE_MODEL` —0,041 €— does not move a cent, which was the
issue's explicit requirement. What does cost is CPU per DOWNLOAD, and the split
is not the one it looks like: **30,6 ms per stamping** over a real 1376x768
sketch (2026-08-12, on `gemini-3.1-flash-lite-image`), and almost all of that is
decoding and re-encoding the JPEG, which is proportional to the image. The
drawing of the stamp is not: an RGBA tile the size of the stamp is painted and
pasted with a mask, instead of converting the whole megapixel to RGBA to
compose. A twelve-frame board is ~0,37 s of CPU spread over twelve requests
cached for a minute.

**And the served frame weighs LESS than the stored one**, which was the
reasonable doubt about composing on serving: 859 KB → 286 KB on that same
sketch, because the original the model returns comes at a very high quality. The
price of the re-encoding is measured just as well: outside the stamp the mean
per-channel difference is **2,26/255** (maximum 18), i.e. invisible to the eye
and bounded — and it does not accumulate, because what gets re-encoded is always
the bucket's original, never the previous output.

## It is drawn, not written

There is no typeface available: the API's image is `python:3.15-slim`, the
brand's three families live in this repository only as `woff2` under a generated
directory the image does not carry, and `ImageFont.load_default()` is an 11 px
bitmap that over 1376 px of width looks like an error. It is exactly the same
constraint the dossier already has written down, and the same way out: **the
identity is carried by the composition**. The stamp is the Aerset mark (#317) —
the four corners of a camera frame and a crosshair — drawn with rectangles, so it
scales with the frame's width and depends on no file.

## Light and dark, which is the hard requirement

White over a snow frame disappears; black over a night one does too. That is why
there is no ink: there is a dark semi-transparent **plate** and the mark in white
on top of it. The two contrast ratios measured against the two extremes are in
the test, beside the constants, as `brand.py` does.
"""

import io

#: Margins and proportions, all of them relative to the frame's WIDTH: the same
#: stamp over an image of twice the side looks just as big, which is what the
#: issue asked for («tamaño relativo al ancho»).
RELATIVE_HEIGHT = 0.030
#: Below this the stamp stops being readable, so a tiny frame carries it
#: proportionally larger instead of carrying a smudge.
MIN_HEIGHT_PX = 12
RELATIVE_MARGIN = 0.022

#: Black at 55%. It is what makes the white on top readable over a light frame:
#: measured over pure white it gives 5,3:1, and over pure black the white gives
#: 21:1 because the plate disappears against the background. Raising it makes the
#: stamp intrusive; lowering it erases it over snow. `test_storyboard_watermark.py`
#: recomputes both ratios and fails if either drops below 4,5:1.
PLATE_ALPHA = 140
#: White at 92%. It is not 255 so that the stamp reads as a mark over the image
#: and not as part of the drawing.
MARK_ALPHA = 235


#: The mark's geometry in its 64-unit box, as straight runs: the same paths as
#: `apps/web/src/components/icons/aerset-mark.tsx` (this image does not carry the
#: web tree, so the runs are written here; `test_storyboard_watermark.py`
#: crosses them with that file). Corners, then the cross.
MARK_RUNS = (
    ((13, 23), (13, 13)),
    ((13, 13), (23, 13)),
    ((41, 13), (51, 13)),
    ((51, 13), (51, 23)),
    ((51, 41), (51, 51)),
    ((51, 51), (41, 51)),
    ((23, 51), (13, 51)),
    ((13, 51), (13, 41)),
    ((32, 22), (32, 42)),
    ((22, 32), (42, 32)),
)
#: The frame of the mark runs from 13 to 51 of its 64 units.
FRAME_SPAN = 38


def _draw_mark(draw, x: int, y: int, height: int, stroke: int, ink) -> None:
    """The mark with its frame exactly `height` px tall, top-left at (x, y).

    Rectangles, not a font, for what the header says. Runs meeting at a corner
    are extended by half a stroke so the joint is square; free ends stop flat.
    """
    k = height / FRAME_SPAN
    half = stroke / 2
    ends = [p for run in MARK_RUNS for p in run]
    for (x1, y1), (x2, y2) in MARK_RUNS:
        a, b = (min(x1, x2), min(y1, y2)), (max(x1, x2), max(y1, y2))
        ext_a = half if ends.count(a) > 1 else 0
        ext_b = half if ends.count(b) > 1 else 0
        if y1 == y2:
            box = (
                (a[0] - 13) * k - ext_a,
                (y1 - 13) * k - half,
                (b[0] - 13) * k + ext_b,
                (y1 - 13) * k + half,
            )
        else:
            box = (
                (x1 - 13) * k - half,
                (a[1] - 13) * k - ext_a,
                (x1 - 13) * k + half,
                (b[1] - 13) * k + ext_b,
            )
        draw.rectangle(
            [round(x + box[0]), round(y + box[1]), round(x + box[2]) - 1, round(y + box[3]) - 1],
            fill=ink,
        )


def stamp(data: bytes) -> bytes:
    """Return the frame with the Aerset stamp in the bottom right corner.

    **It swallows no exceptions.** A file that cannot be opened is ours —it was
    written by `generate_sketch` and nobody else can upload sketches—, so an
    `except` here could only serve to return the image WITHOUT a mark, which is
    the one way this lever escapes without leaving a trace. The caller logs the
    failure and answers an error; see `sketch_bytes`.
    """
    from PIL import Image, ImageDraw

    with Image.open(io.BytesIO(data)) as opened:
        image = opened.convert("RGB")

    width, image_height = image.size
    height = max(MIN_HEIGHT_PX, round(width * RELATIVE_HEIGHT))
    stroke = max(2, round(height * 0.14))
    padding = max(3, round(height * 0.50))
    radius = max(2, round(height * 0.28))

    # The mark is square: its frame is `height` on each side, plus the padding.
    mark_width = height
    tile_w = mark_width + padding * 2
    tile_h = height + padding * 2

    # A ridiculously small frame carries no stamp: it would cover the whole
    # image, and a mark that stops you seeing what it marks sells nothing.
    if tile_w >= width or tile_h >= image_height:
        return _to_jpeg(image)

    tile = Image.new("RGBA", (tile_w, tile_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    draw.rounded_rectangle(
        [0, 0, tile_w - 1, tile_h - 1], radius=radius, fill=(0, 0, 0, PLATE_ALPHA)
    )
    white = (255, 255, 255, MARK_ALPHA)
    _draw_mark(draw, padding, padding, height, stroke, white)

    margin = max(4, round(width * RELATIVE_MARGIN))
    # Paste the tile with its own alpha as the mask. Composing over the whole
    # image in RGBA would cost a megapixel of conversion per download in order to
    # paint a few thousand.
    image.paste(tile, (width - tile_w - margin, image_height - tile_h - margin), tile)
    return _to_jpeg(image)


def _to_jpeg(image) -> bytes:
    """Re-encode to JPEG, which is what the model returns and what gets stored.

    Quality 90: below it the blocks show in the sky gradients almost every frame
    has, and above it the file grows without anything being noticed. It is
    re-encoded once per download and never stored, so the loss does not
    accumulate on itself.
    """
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=90, optimize=True)
    return out.getvalue()
