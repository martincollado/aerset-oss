# SPDX-License-Identifier: AGPL-3.0-or-later
"""Check that a photo is a photo, by reading the bytes.

The `content-type` the browser sends is a declaration of intent from whoever
uploads the file, not a fact: it is changed in three lines. If we trusted it, a
renamed `.exe` would be stored as `image/jpeg` and then served with that header
from our domain. So the type is decided here, by looking at the file's signature,
and whatever the browser says is ignored.

The width and the height of the header come out along the way, which is what
allows the gap in the ficha to be reserved and the layout jump —the one that
makes people click what they did not mean to— to be avoided.

## What this does NOT do

It does not decode the whole image. There is no need: no pixels are processed
here, only bytes stored and served. Whoever decodes is the browser of whoever
looks. That is also why there is no `Pillow` — it would be a dependency to check
something that protects us from nothing that affects us.

**Pending and deliberate: there are no thumbnails.** A phone photo is 3-5 MB, and
a map panel with four photos is 20 MB per spot looked at. As soon as there is
real use this needs a thumbnail generated in the worker; the size cap here is the
only thing containing it in the meantime.
"""

import struct
from dataclasses import dataclass

from aerset_domain.errors import Coded
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import field_label, refusal

#: 10 MB. A phone photo is around 3-5 MB and an uncropped camera one can go over
#: 10; there the honest answer is «recórtala», not swallowing 40 MB that then
#: have to be served on every visit to the map.
MAX_BYTES = 10 * 1024 * 1024

#: How many fit in a spot. The limit is one of attention, not a technical one: a
#: panel with twelve photos is not looked at, it is scrolled past.
MAX_PER_SPOT = 8


class InvalidImage(Coded):
    """The file (or the video link) is no good. Issue **#226**, class (a) of F5,
    keyed on 2026-08-25.

    It carries a STABLE KEY (`errors.Coded`, family `image`) beside its sentence,
    and the sentence is built in the reader's language through `refusal(...)`. The
    photo path and the spot's video field land on `/studio/spots`, English since
    phase 3 of the studio, and the routes re-throw it as `ValidationFailed(str(e))`
    with `str(e)` already worded and translated.

    **One caller still passes the default language**: `portfolio.PieceIn`'s
    Pydantic `model_validator`, which FastAPI runs before the handler, so it has
    no reader locale in scope. `video_id_for` is deliberately kept OUT of
    `test_refusal_catalogue.TAKE_A_LOCALE` for that reason; threading it needs the
    portfolio route to validate with a Pydantic context, which is the same
    refactor the broader route-level `ValidationFailed` sites need — see the
    wave's report.
    """


@dataclass(frozen=True)
class ImageInfo:
    content_type: str
    width: int | None
    height: int | None


def _png(data: bytes) -> ImageInfo:
    # The IHDR is always the first chunk and sits at a fixed offset.
    width, height = struct.unpack(">II", data[16:24])
    return ImageInfo("image/png", width, height)


def _jpeg(data: bytes) -> ImageInfo:
    """Walk the markers up to the one that carries the size.

    A JPEG does not have its dimensions in a fixed place: one has to jump from
    marker to marker until a SOF. If none turns up, it is accepted all the same
    without a size — it is a valid JPEG, only the ficha will not be able to
    reserve the gap.
    """
    i = 2
    while i < len(data) - 9:
        if data[i] != 0xFF:
            break
        marcador = data[i + 1]
        # SOF0..SOF15, minus the ones that are not frame markers (DHT, JPG, DAC).
        if 0xC0 <= marcador <= 0xCF and marcador not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[i + 5 : i + 9])
            return ImageInfo("image/jpeg", width, height)
        (largo,) = struct.unpack(">H", data[i + 2 : i + 4])
        i += 2 + largo
    return ImageInfo("image/jpeg", None, None)


def _webp(data: bytes) -> ImageInfo:
    """WebP has three internal formats and each stores the size differently."""
    kind = data[12:16]
    if kind == b"VP8X":
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
        return ImageInfo("image/webp", width, height)
    if kind == b"VP8L":
        bits = int.from_bytes(data[21:25], "little")
        return ImageInfo("image/webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
    if kind == b"VP8 ":
        width, height = struct.unpack("<HH", data[26:30])
        return ImageInfo("image/webp", width & 0x3FFF, height & 0x3FFF)
    return ImageInfo("image/webp", None, None)


def sniff_image(data: bytes, *, locale: Locale = DEFAULT_LOCALE) -> ImageInfo:
    if len(data) > MAX_BYTES:
        raise InvalidImage(
            refusal("image.too_big", locale, limit=MAX_BYTES // (1024 * 1024)),
            code="image.too_big",
        )
    if len(data) < 32:
        raise InvalidImage(
            refusal("image.empty_or_not_an_image", locale), code="image.empty_or_not_an_image"
        )

    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return _png(data)
    if data[:3] == b"\xff\xd8\xff":
        return _jpeg(data)
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _webp(data)

    # HEIC deserves its own message: it is what an iPhone records BY DEFAULT, so
    # it is going to happen a lot, and a generic «formato no admitido» leaves the
    # person not knowing what to do. It is not accepted because only Safari
    # paints it: storing it would be showing a broken gap to everybody else.
    if data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftypmsf1"):
        raise InvalidImage(refusal("image.heic", locale), code="image.heic")
    raise InvalidImage(
        refusal("image.not_a_supported_image", locale), code="image.not_a_supported_image"
    )


#: What a YouTube or Vimeo id may carry, and nothing else. It is an allow list
#: and not a «strip the odd characters»: what comes out of here ends up inside an
#: `<iframe src>`, and there one quote or one slash too many stops being an id
#: and becomes another URL.
_VALID_ID = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")

#: Where the id is taken from in every shape of link people really paste.
_PATTERNS = (
    ("youtube", ("youtube.com/watch?v=", "youtu.be/", "youtube.com/embed/", "youtube.com/shorts/")),
    ("vimeo", ("vimeo.com/video/", "vimeo.com/", "player.vimeo.com/video/")),
)


def parse_video(
    raw: str | None, *, locale: Locale = DEFAULT_LOCALE
) -> tuple[str | None, str | None]:
    """From whatever a person pastes, to (provider, id).

    The whole link is accepted because it is what gets copied from the browser's
    address bar, but it is NOT stored: the id is. A stranger's URL stored as it
    is, is an `<iframe src>` pointing wherever they like, and the difference
    between that and an embedded video is the whole difference.

    Returns (None, None) for an empty entry — removing the video is legitimate.
    """
    if raw is None or not raw.strip():
        return None, None
    text = raw.strip()

    for provider, prefixes in _PATTERNS:
        for prefix in prefixes:
            if prefix in text:
                rest = text.split(prefix, 1)[1]
                # Cut at whatever separates the id from what comes behind it
                # (`?t=30`, `&list=…`, `/something`, an anchor…).
                for cut in ("?", "&", "#", "/"):
                    rest = rest.split(cut, 1)[0]
                if rest and all(c in _VALID_ID for c in rest):
                    return provider, rest
                raise InvalidImage(
                    refusal("image.video_link_unreadable", locale),
                    code="image.video_link_unreadable",
                )

    # A bare Vimeo id is only digits; a YouTube one is 11 characters.
    if text.isdigit():
        return "vimeo", text
    if len(text) == 11 and all(c in _VALID_ID for c in text):
        return "youtube", text

    raise InvalidImage(
        refusal("image.only_youtube_or_vimeo", locale), code="image.only_youtube_or_vimeo"
    )


#: What an id looks like for each provider, and how to say it in each language
#: when it does not. It is the SAME knowledge `parse_video` uses to derive the
#: provider, read in the other direction — written once, because two copies of
#: this rule come apart the day somebody touches one. The words live here rather
#: than in the catalogue because they are one half of the id-shape RULE, not free
#: interface copy — the `fits` lambda is the other half.
_ID_SHAPES = {
    "youtube": (
        {"es": "once caracteres", "en": "eleven characters"},
        lambda s: len(s) == 11 and all(c in _VALID_ID for c in s),
    ),
    "vimeo": ({"es": "solo dígitos", "en": "only digits"}, str.isdigit),
}


def video_id_for(entry: str, provider: str, *, field: str, locale: Locale = DEFAULT_LOCALE) -> str:
    """A video's id when the PROVIDER is already declared.

    `parse_video` derives the provider from the SHAPE of the id, and that is the
    right thing where a person only pastes a link (a spot's ficha). A portfolio
    piece declares its provider in its own column, so here the question is the
    opposite one: **is this an id of THAT provider?**

    Without this frontier, `POST /v1/studio/pieces` stored the whole YouTube URL
    with a clean 201 and the public page built
    `…/embed/https://www.youtube.com/watch?v=…`, that is, an empty frame for ever
    on the page the tenant shows its client, and with no signal at all in the
    studio (issue #165). The trimming only existed on the screen, and a parse
    that lives on a screen does not protect the route.

    A whole link is accepted just like on spots —it is what gets copied from the
    address bar, and it is what the field promises: «ID o URL del vídeo»— but
    what comes back is always the id. What cannot be understood leaves through a
    422 that names the field, never as a stored row.

    **`field` is a catalogue KEY and not a label** since 2026-08-25 (issue #226):
    it used to arrive as the Spanish noun «Vídeo», and a Spanish noun interpolated
    into a translated template is exactly the half-Spanish entry appendix F5
    called worse than no catalogue at all. The words are looked up here, per
    reader, through `field_label`.
    """
    key = provider.lower()
    shape_words, fits = _ID_SHAPES[key]
    shape = shape_words.get(locale, shape_words[DEFAULT_LOCALE])
    text = (entry or "").strip()

    # A link is trimmed before its shape is looked at; a bare id goes through
    # untouched, because `parse_video` only matches the prefixes it knows.
    for _, prefixes in _PATTERNS:
        if any(prefix in text for prefix in prefixes):
            derived, identifier = parse_video(text, locale=locale)
            if derived != key:
                raise InvalidImage(
                    refusal(
                        "image.wrong_provider",
                        locale,
                        field=field_label(field, locale),
                        provider=provider.upper(),
                        derived=(derived or "").upper(),
                    ),
                    code="image.wrong_provider",
                )
            return identifier or ""

    if fits(text):
        return text
    raise InvalidImage(
        refusal(
            "image.not_an_id",
            locale,
            field=field_label(field, locale),
            provider=provider.upper(),
            shape=shape,
            text=text[:60],
        ),
        code="image.not_an_id",
    )


#: The long side of the version that gets served. The map panel measures between
#: 380 and 520 px of CSS, so 1600 is more than enough even on a screen at triple
#: density, and it also works for looking at it full screen.
DISPLAY_MAX_SIDE = 1600

#: WebP quality. At 82 the difference from the original cannot be seen in a
#: landscape photo and the file drops from megabytes to a few tens of kilobytes.
DISPLAY_QUALITY = 82


def make_display(data: bytes, *, locale: Locale = DEFAULT_LOCALE) -> tuple[bytes, int, int]:
    """The version that gets served: re-encoded, rotated and without metadata.

    It solves three things at once, and none of them is optional:

    1. **The bandwidth.** A phone photo is 3-5 MB. A panel with four was 20 MB
       every time somebody clicked a pin, and the platform pays for it. This
       leaves them at a few tens of kilobytes.

    2. **The orientation.** A phone does not rotate the pixels: it writes in the
       EXIF how they have to be rotated. Re-encoding without applying it produces
       photos lying on their side, which is the classic of every gallery made in
       a hurry. `exif_transpose` applies it and leaves the pixels already in
       place.

    3. **The metadata.** A phone photo carries inside it the GPS coordinates of
       where it was taken, and these photos are PUBLIC. Re-encoding throws them
       away, because nothing that is not pixels gets copied. The original is kept
       in the bucket intact, but it is not served.

    ## And that is why the decompression bomb comes back

    `sniff_image` says that nothing was decoded here and that the size cap was
    therefore enough. That stops being true in this function: decoding is exactly
    what turns a 40 KB PNG into 60.000 megapixels in memory. Pillow brings its own
    cap (`MAX_IMAGE_PIXELS`) and raises on exceeding it; here it is lowered to a
    value that makes sense for a photo and the failure is translated into a
    message somebody can read.
    """
    import io

    from PIL import Image, ImageOps, UnidentifiedImageError

    # ~100 megapixels: more than any camera anybody is going to use for this and
    # well below what does damage.
    Image.MAX_IMAGE_PIXELS = 100_000_000

    try:
        with Image.open(io.BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image)
            # WebP does not store a palette or an alpha channel the same way in
            # every mode; going through RGB avoids surprises with indexed PNGs.
            if image.mode not in ("RGB", "RGBA"):
                image = image.convert("RGB")
            image.thumbnail((DISPLAY_MAX_SIDE, DISPLAY_MAX_SIDE), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            image.save(out, format="WEBP", quality=DISPLAY_QUALITY, method=4)
            return out.getvalue(), image.width, image.height
    except Image.DecompressionBombError:
        raise InvalidImage(
            refusal("image.decompression_bomb", locale), code="image.decompression_bomb"
        ) from None
    except UnidentifiedImageError, OSError:
        # `sniff_image` already validated the signature, so getting here means the
        # file is truncated or corrupt on the inside.
        raise InvalidImage(refusal("image.corrupt", locale), code="image.corrupt") from None
