# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's MEDIA LIBRARY: photo and video originals (ADR-060, issue #383).

Pure: no I/O, no clock reads. The routes, the worker and the tests read the
vocabulary from here so a key, a type or a window is written once.

## What is stored, and where

A studio's photo and video ORIGINALS, in a bucket of their own per environment
(`YOUR_PROJECT-media`, `YOUR_PROJECT_STG-media`) — never in the documents bucket,
whose versioning and lifecycle are a paper's. The key is
`{tenant}/media/{uuid}.{ext}` and its poster `{tenant}/media-poster/{uuid}.{ext}`:
the tenant in front like every other key of this product, so the nightly
reconciliation can add up a studio's bytes from the bucket listing alone.

## No byte of media crosses a pod

The upload goes DIRECTLY to GCS through a resumable session the API opens after
the quota check; the download goes through a V4 signed URL that lives
`DOWNLOAD_URL_TTL_S`. What the API reads itself is metadata and, for a video,
the CONTAINER HEADER (`moov`), a few hundred KB at most — never the picture.

## The reservation

Opening an upload session RESERVES the declared bytes for
`RESERVATION_TTL` so ten uploads in parallel cannot step over the quota between
them; finishing turns the reservation into a row with the REAL size read from
GCS, and an expired reservation frees itself — its half-uploaded object is the
worker's to delete.
"""

from __future__ import annotations

import struct
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum


class MediaKind(StrEnum):
    PHOTO = "photo"
    VIDEO = "video"


#: The content types the library takes, and the extension the key carries.
#: Video: MP4 and MOV (H.264 or H.265), the containers a drone and a phone write;
#: ProRes or RAW of cinema are not in the first phase (study §3.2).
PHOTO_TYPES: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/heic": "heic",
    "image/heif": "heif",
    "image/x-adobe-dng": "dng",
    "image/dng": "dng",
}
VIDEO_TYPES: dict[str, str] = {
    "video/mp4": "mp4",
    "video/quicktime": "mov",
}
#: What a poster may be: the client draws it on a canvas, and Safari's canvas
#: does not encode WebP, so JPEG is the fallback.
POSTER_TYPES: dict[str, str] = {"image/webp": "webp", "image/jpeg": "jpg"}
#: A poster is a thumbnail, not a photo: 256 KiB at most, measured against a
#: 640 px WebP of a busy frame (~60-120 KiB).
POSTER_MAX_BYTES = 256 * 1024
POSTER_MAX_SIDE_PX = 960

#: How long a reservation holds its bytes. A 4 GB upload over a 20 Mbit/s uplink
#: is ~27 minutes; a day leaves room for a resumed upload the next morning
#: without letting an abandoned one squat the quota for ever.
RESERVATION_TTL = timedelta(hours=24)
#: How long a signed download URL lives (study §4.7): a link pasted in a forum
#: stops working in minutes, so there is no hotlinking to pay for.
DOWNLOAD_URL_TTL_S = 600
#: A poster's signed URL lives longer: it is painted on every grid render and
#: costs nothing that counts.
POSTER_URL_TTL_S = 3600

#: The key segments, the second element of `{tenant}/{segment}/{file}`.
MEDIA_SEGMENT = "media"
POSTER_SEGMENT = "media-poster"

#: A media library page.
PAGE_SIZE = 24


def kind_of(content_type: str) -> MediaKind | None:
    """`photo`, `video` or `None` for a type the library does not take."""
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct in PHOTO_TYPES:
        return MediaKind.PHOTO
    if ct in VIDEO_TYPES:
        return MediaKind.VIDEO
    return None


def extension_of(content_type: str) -> str:
    ct = content_type.split(";")[0].strip().lower()
    return {**PHOTO_TYPES, **VIDEO_TYPES}[ct]


def media_key(tenant_id: str, item_id: str, content_type: str) -> str:
    return f"{tenant_id}/{MEDIA_SEGMENT}/{item_id}.{extension_of(content_type)}"


def poster_key(tenant_id: str, item_id: str, content_type: str) -> str:
    return f"{tenant_id}/{POSTER_SEGMENT}/{item_id}.{POSTER_TYPES[content_type]}"


def is_media_key(key: str) -> bool:
    """Whether a key lives in the MEDIA bucket (and not in the documents one).

    The account deletion hands back every key it takes in one list
    (`app_delete_account`'s signature does not move), and this is what routes
    each one to the bucket it lives in.
    """
    parts = key.split("/")
    return len(parts) >= 3 and parts[1] in (MEDIA_SEGMENT, POSTER_SEGMENT)


def tenant_of_key(key: str) -> str | None:
    return key.split("/", 1)[0] if is_media_key(key) else None


def human_bytes(n: int, locale: str = "es") -> str:
    """`1,5 GB` / `1.5 GB`, `500 MB`, `12 KB`: decimal units, one decimal at most.

    By hand and not with `locale`: the API container installs no ICU (the rule
    `tenancy._thousands` writes down), and a byte count deserves no system
    dependency. GB of 10⁹ like every screen of the product.
    """
    sep = "," if locale == "es" else "."
    for unit, size in (("TB", 10**12), ("GB", 10**9), ("MB", 10**6), ("KB", 10**3)):
        if n >= size:
            # Tenths rounded HALF UP in integers, the same arithmetic as the web's
            # `formatBytes`, so the counter and the 402 never disagree by a tenth.
            tenths = (n * 10 + size // 2) // size
            whole, frac = divmod(tenths, 10)
            return f"{whole}{sep}{frac} {unit}" if frac else f"{whole} {unit}"
    return f"{n} B"


def safe_filename(name: str | None) -> str:
    """The original name, trimmed to what a header and a column can carry."""
    cleaned = "".join(c for c in (name or "") if c.isprintable() and c not in '"\\/\r\n')
    return cleaned.strip()[:200] or "archivo"


# ---------------------------------------------------------------------------
# What the bytes say they are
# ---------------------------------------------------------------------------


def sniff(head: bytes) -> str | None:
    """The content type the first bytes PROVE, or `None`.

    The declared type is the client's word; this is the file's. A finished
    upload whose bytes do not prove a type of its declared KIND is refused and
    deleted — a `.exe` renamed to `.mp4` does not become a video by being said
    to be one.
    """
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    # TIFF byte order marks: a DNG is a TIFF.
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/x-adobe-dng"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1"):
            return "image/heic"
        if brand == b"qt  ":
            return "video/quicktime"
        return "video/mp4"
    # Old QuickTime files can open with a `moov`, `mdat`, `wide` or `free` box.
    if len(head) >= 8 and head[4:8] in (b"moov", b"mdat", b"wide", b"free"):
        return "video/quicktime"
    return None


def sniff_matches(declared: str, proven: str | None) -> bool:
    """The proven type is of the same KIND as the declared one."""
    if proven is None:
        return False
    return kind_of(declared) == kind_of(proven)


@dataclass(frozen=True)
class VideoFacts:
    """What the container header says about a video, read without the picture."""

    duration_ms: int | None
    codec: str | None
    width: int | None
    height: int | None


#: The largest `moov` the API agrees to read to learn a video's duration. A
#: 4 GB file's sample tables run to a few MB; above this, the facts are left
#: unknown rather than reading what starts to look like the picture.
MAX_MOOV_BYTES = 32 * 1024 * 1024
#: How many top-level boxes are walked looking for the `moov`.
MAX_TOP_LEVEL_BOXES = 64

RangeReader = Callable[[int, int], Awaitable[bytes]]


def _boxes(data: bytes, start: int = 0, end: int | None = None):
    """`(type, content_start, content_end)` for each box in `data[start:end]`."""
    end = len(data) if end is None else end
    pos = start
    while pos + 8 <= end:
        size, kind = struct.unpack(">I4s", data[pos : pos + 8])
        header = 8
        if size == 1:
            if pos + 16 > end:
                return
            size = struct.unpack(">Q", data[pos + 8 : pos + 16])[0]
            header = 16
        elif size == 0:
            size = end - pos
        if size < header or pos + size > end:
            return
        yield kind.decode("latin-1"), pos + header, pos + size
        pos += size


def _child(data: bytes, start: int, end: int, kind: str) -> tuple[int, int] | None:
    for k, s, e in _boxes(data, start, end):
        if k == kind:
            return s, e
    return None


def parse_moov(moov: bytes) -> VideoFacts:
    """Duration from `mvhd`, codec and size from the first VIDEO track."""
    duration_ms = codec = width = height = None
    mvhd = _child(moov, 0, len(moov), "mvhd")
    if mvhd:
        s, e = mvhd
        version = moov[s]
        if version == 1 and e - s >= 32:
            timescale = struct.unpack(">I", moov[s + 20 : s + 24])[0]
            duration = struct.unpack(">Q", moov[s + 24 : s + 32])[0]
        elif e - s >= 20:
            timescale = struct.unpack(">I", moov[s + 12 : s + 16])[0]
            duration = struct.unpack(">I", moov[s + 16 : s + 20])[0]
        else:
            timescale = duration = 0
        if timescale:
            duration_ms = round(duration * 1000 / timescale)
    for kind, s, e in _boxes(moov):
        if kind != "trak":
            continue
        mdia = _child(moov, s, e, "mdia")
        if not mdia:
            continue
        hdlr = _child(moov, mdia[0], mdia[1], "hdlr")
        if not hdlr or moov[hdlr[0] + 8 : hdlr[0] + 12] != b"vide":
            continue
        tkhd = _child(moov, s, e, "tkhd")
        if tkhd:
            ts = tkhd[0]
            offset = 88 if moov[ts] == 1 else 76
            if tkhd[1] - ts >= offset + 8:
                w, h = struct.unpack(">II", moov[ts + offset : ts + offset + 8])
                width, height = (w >> 16) or None, (h >> 16) or None
        minf = _child(moov, mdia[0], mdia[1], "minf")
        stbl = _child(moov, minf[0], minf[1], "stbl") if minf else None
        stsd = _child(moov, stbl[0], stbl[1], "stsd") if stbl else None
        if stsd and stsd[1] - stsd[0] >= 16:
            fourcc = moov[stsd[0] + 12 : stsd[0] + 16]
            codec = fourcc.decode("latin-1").strip() or None
        break
    return VideoFacts(duration_ms=duration_ms, codec=codec, width=width, height=height)


async def read_video_facts(read: RangeReader, total: int) -> VideoFacts | None:
    """Walk the top-level boxes with ranged reads until the `moov`, and parse it.

    `read(start, end_inclusive)` returns those bytes. A camera writes the `moov`
    at the END (DJI does) or at the start (a «fast start» export); walking the
    box headers finds it either way in a handful of 16-byte reads, without
    touching the `mdat` in between. `None` when the file is not a box stream
    this can walk or the `moov` is larger than `MAX_MOOV_BYTES`.
    """
    pos = 0
    for _ in range(MAX_TOP_LEVEL_BOXES):
        if pos + 8 > total:
            return None
        header = await read(pos, min(total, pos + 16) - 1)
        if len(header) < 8:
            return None
        size, kind = struct.unpack(">I4s", header[:8])
        head_len = 8
        if size == 1:
            if len(header) < 16:
                return None
            size = struct.unpack(">Q", header[8:16])[0]
            head_len = 16
        elif size == 0:
            size = total - pos
        if size < head_len:
            return None
        if kind == b"moov":
            if size > MAX_MOOV_BYTES:
                return None
            body = await read(pos + head_len, pos + size - 1)
            return parse_moov(body)
        pos += size
    return None


#: The codec strings a browser's `canPlayType` understands, per fourcc. What the
#: screen asks before offering «Reproducir»; an unknown fourcc goes straight to
#: «descárgalo».
PLAYABLE_CODEC_HINT: dict[str, str] = {
    "avc1": 'video/mp4; codecs="avc1.640028"',
    "avc3": 'video/mp4; codecs="avc1.640028"',
    "hvc1": 'video/mp4; codecs="hvc1.1.6.L120.90"',
    "hev1": 'video/mp4; codecs="hev1.1.6.L120.90"',
}


def playback_hint(codec: str | None) -> str | None:
    return PLAYABLE_CODEC_HINT.get(codec or "")
