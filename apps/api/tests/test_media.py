# SPDX-License-Identifier: AGPL-3.0-or-later
"""Photos and videos: what is accepted from a stranger and what is not."""

import struct
import zlib

import pytest

from aerset_api.community.media import InvalidImage, parse_video, sniff_image


def _png(w: int, h: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    rows = b"".join(b"\x00" + b"\x7f\x7f\x7f" * w for _ in range(h))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def test_png_with_its_dimensions() -> None:
    info = sniff_image(_png(40, 25))
    assert info.content_type == "image/png"
    assert (info.width, info.height) == (40, 25)


def test_the_browsers_content_type_counts_for_nothing() -> None:
    """What matters about this whole module, in one sentence.

    An executable renamed to `.jpg` arrives with `content-type: image/jpeg`
    because that is set by whoever uploads the file. If we trusted it, we would
    store it and then serve it with that header from our own domain.
    """
    with pytest.raises(InvalidImage):
        sniff_image(b"MZ\x90\x00" + b"\x00" * 200)


def test_heic_is_rejected_saying_what_to_do() -> None:
    """It is what an iPhone records by default, so it is going to happen a lot
    and a bare «unsupported format» leaves the person stuck."""
    heic = b"\x00\x00\x00\x20" + b"ftypheic" + b"\x00" * 200
    with pytest.raises(InvalidImage, match="iPhone"):
        sniff_image(heic)


@pytest.mark.parametrize("payload", [b"", b"\x00" * 10, b"GIF89a" + b"\x00" * 100])
def test_what_is_not_jpeg_png_or_webp(payload: bytes) -> None:
    with pytest.raises(InvalidImage):
        sniff_image(payload)


def test_a_huge_image_is_rejected_on_its_bytes() -> None:
    with pytest.raises(InvalidImage, match="supera"):
        sniff_image(b"\x89PNG\r\n\x1a\n" + b"\x00" * (10 * 1024 * 1024))


@pytest.mark.parametrize(
    ("pegado", "expected"),
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLx", ("youtube", "dQw4w9WgXcQ")),
        ("https://youtu.be/dQw4w9WgXcQ?t=42", ("youtube", "dQw4w9WgXcQ")),
        ("https://www.youtube.com/shorts/dQw4w9WgXcQ", ("youtube", "dQw4w9WgXcQ")),
        ("https://vimeo.com/76979871", ("vimeo", "76979871")),
        ("https://player.vimeo.com/video/76979871", ("vimeo", "76979871")),
        # Bare ids: somebody copies only that and it works too.
        ("dQw4w9WgXcQ", ("youtube", "dQw4w9WgXcQ")),
        ("76979871", ("vimeo", "76979871")),
        # Removing the video is legitimate.
        ("", (None, None)),
        (None, (None, None)),
    ],
)
def test_a_pasted_link_yields_an_id(pegado: str | None, expected: tuple) -> None:
    assert parse_video(pegado) == expected


@pytest.mark.parametrize(
    "hostil",
    [
        "https://evil.example.com/video",
        # What is being looked for here: that nothing can slip through and end
        # up being another URL inside an `<iframe src>`.
        'https://youtu.be/abc"onload=alert(1)',
        "https://youtu.be/../../otra-cosa",
        "javascript:alert(1)",
    ],
)
def test_what_is_not_an_id_is_rejected(hostil: str) -> None:
    with pytest.raises(InvalidImage):
        parse_video(hostil)


def _jpeg_with_exif(w: int, h: int, *, orientacion: int | None = None, gps: bool = False) -> bytes:
    import io

    from PIL import Image

    im = Image.new("RGB", (w, h), (30, 120, 90))
    exif = im.getexif()
    exif[271], exif[272] = "Apple", "iPhone 15 Pro"
    if orientacion:
        exif[274] = orientacion
    if gps:
        ifd = exif.get_ifd(34853)
        ifd[1], ifd[2] = "N", (43.0, 28.0, 0.0)
        ifd[3], ifd[4] = "W", (3.0, 58.0, 0.0)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


def test_the_servable_version_weighs_a_fraction() -> None:
    from aerset_api.community.media import DISPLAY_MAX_SIDE, make_display

    grande = _png(3000, 2000)
    ligera, w, h = make_display(grande)
    assert max(w, h) == DISPLAY_MAX_SIDE
    assert len(ligera) < len(grande)


def test_a_small_photo_is_not_enlarged() -> None:
    """Upscaling only adds weight and blurs."""
    from aerset_api.community.media import make_display

    _, w, h = make_display(_png(400, 300))
    assert (w, h) == (400, 300)


@pytest.mark.parametrize(("orientacion", "expected"), [(6, (100, 200)), (1, (200, 100))])
def test_the_exif_orientation_is_applied(orientacion: int, expected: tuple[int, int]) -> None:
    """A phone does not rotate the pixels: it writes in the EXIF how to rotate them.

    Re-encoding without applying it produces sideways photos, which is the
    classic of every gallery built in a hurry.
    """
    from aerset_api.community.media import make_display

    _, w, h = make_display(_jpeg_with_exif(200, 100, orientacion=orientacion))
    assert (w, h) == expected


def test_the_servable_version_does_not_carry_where_the_photo_was_taken() -> None:
    """A phone photo carries the GPS coordinates inside, and these are PUBLIC.

    It is the test that stops an «innocent» format change —saving while copying
    the EXIF, for instance— from ending up publishing where whoever took the
    photo was standing.
    """
    import io

    from PIL import Image

    from aerset_api.community.media import make_display

    raw = _jpeg_with_exif(900, 600, gps=True)
    assert Image.open(io.BytesIO(raw)).getexif().get_ifd(34853), "the original DOES carry GPS"

    ligera, _, _ = make_display(raw)
    output = Image.open(io.BytesIO(ligera)).getexif()
    assert not output.get_ifd(34853), "the servable version cannot carry GPS"
    assert dict(output) == {}, "nor any other metadata"


def test_a_corrupt_image_says_so_in_spanish() -> None:
    from aerset_api.community.media import InvalidImage, make_display

    truncada = _png(200, 200)[:40]
    with pytest.raises(InvalidImage, match=r"incompleta|dañada"):
        make_display(truncada)
