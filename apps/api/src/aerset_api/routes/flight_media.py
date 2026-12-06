# SPDX-License-Identifier: AGPL-3.0-or-later
"""The photos and videos of the CARD, matched to a flight (migration 0155).

## What happens where

The record of a DJI flight marks when the shutter fired and when the camera
recorded; it does not carry the pictures (the owner's Mini 3 Pro embeds none).
Those are on the aircraft's card. The studio lets a person drop them on the
flight's screen, and **the browser does the reading**: it takes each file's
capture time out of its EXIF (`DateTimeOriginal`) or its container (`mvhd`),
matches the sequence of photos against the record's own `photo` marks to find
the camera clock's offset, and draws a small WebP of the first frame or the
picture. What reaches this router is the RESULT — a moment, maybe a position,
and that thumbnail. **The original never leaves the person's machine**, which is
the owner's rule and the reason there is no size worth worrying about here.

## Why the API still checks the moment

The browser is a client and its arithmetic is not authority. Two things are
re-checked against the flight's own telemetry: that the moment falls inside the
record (plus `WINDOW_GRACE_MS`, the pilot who shoots on the ground before the
take-off is counted), and that the kind matches a file of a drone's card. A
thumbnail is re-checked for what it claims to be — WebP or JPEG, at most
`THUMB_MAX_PX` a side and `THUMB_MAX_BYTES` — by reading its header here, so a
client that sent an original would be refused rather than trusted.

## Who can (issue #186 audit)

**Any member**, to add and to remove: these are not what the aircraft measured
(the black box, owner-only to delete) but what a person chose to lay over it, and
they are as editable as the flight's own name. Reading is any member's like the
rest of the replay.

## The bytes are served HERE, with a session, never signed

`thumb_url` points back at this API, exactly as `routes/replay.py` serves the
embedded photos and for its reason: a thumbnail carries the second and the place
a picture was taken. The shared link has its own door (`routes/flight_share.py`)
and opens only when the link was minted with the photos.

## The order of a deletion: rows, COMMIT, bucket

House rule (chapter «El borrado, medido»). The commit is explicit here rather
than left to the session dependency, so an object is never deleted for a row that
a failed commit would bring back. An object whose deletion fails after the commit
is an orphan, logged in the sweep's own vocabulary (`store`, `kind`) and found
again by `storage_sweep` through `stored_objects`.

## What is NEVER logged

The file's name. It is the person's (`boda_maria.jpg` is a real shape), and a log
line is retained and read by people who are not the studio.
"""

from __future__ import annotations

import struct
import uuid
from datetime import datetime
from pathlib import PurePosixPath, PureWindowsPath
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, File, Form, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from aerset_api.auth import CurrentPrincipal
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.refusals import FlightMediaConflict, InvalidFlightMedia, StoredFileMissing
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_domain.djilog import decode_replay
from aerset_domain.errors import NotFoundError
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import Flight
from aerset_domain.persistence.storage import (
    KIND_FLIGHT_MEDIA,
    ObjetoAusente,
    build_key,
    get_storage,
)

log = structlog.get_logger(__name__)

router = APIRouter(tags=["flight-media"])

#: Files per flight. The owner's busiest record marks 21 photos; 300 thumbnails of
#: at most 64 KiB is under 20 MB for the busiest flight anybody will have.
MAX_PER_FLIGHT = 300
#: The thumbnail's ceiling. A 320 px WebP at the browser's 0,7 is 8-25 KB; 64 KiB
#: is room for a JPEG fallback (Safari cannot ENCODE WebP) and nowhere near an
#: original — the smallest DJI JPEG is megabytes.
THUMB_MAX_BYTES = 64 * 1024
THUMB_MAX_PX = 480
#: How far outside the record a file may land and still be this flight's: the
#: shot taken on the ground just before the motors, the clip stopped just after.
WINDOW_GRACE_MS = 60_000
#: The longest clip anybody shoots on one battery is under an hour.
MAX_DURATION_MS = 3_600_000

PHOTO_SUFFIXES = frozenset({".jpg", ".jpeg", ".dng"})
VIDEO_SUFFIXES = frozenset({".mp4", ".mov"})

MediaKind = Literal["photo", "video"]


def _storage():
    s = get_settings()
    return get_storage(
        s.storage_backend, local_dir=s.storage_local_dir, gcs_bucket=s.gcs_bucket or None
    )


class MediaOut(BaseModel):
    """One matched file, as a screen draws it. The original is not here: it never left."""

    id: uuid.UUID
    kind: str
    filename: str
    t_ms: int
    duration_ms: int | None
    lat: float | None
    lon: float | None
    #: `camera` (the file's own GPS) or `track` (where the aircraft was then).
    position_source: str | None
    #: The camera's wall clock as the file wrote it, ISO without a zone.
    captured_local: str | None
    #: The camera clock against the flight's ANNOTATED start, in milliseconds —
    #: the «ajustado +43 s» the person saw and could correct. `null` when the
    #: flight had no annotated start to measure against.
    clock_offset_ms: int | None
    #: Where to fetch the thumbnail: a path on this API, `null` when the browser
    #: could not draw one. Relative, like every `url` of the replay.
    thumb_url: str | None


_COLUMNS = (
    "id, kind, filename, t_ms, duration_ms, lat, lon, position_source, captured_local, "
    "clock_offset_ms, thumb_key"
)


def media_out(row, flight_id: uuid.UUID, *, base: str | None = None) -> dict:
    """A row on the wire. `base` is where the thumbnail door is — the member's by
    default, the shared link's when that route composes it."""
    door = base or f"/v1/flights/{flight_id}/media"
    return {
        "id": str(row["id"]),
        "kind": row["kind"],
        "filename": row["filename"],
        "t_ms": row["t_ms"],
        "duration_ms": row["duration_ms"],
        "lat": row["lat"],
        "lon": row["lon"],
        "position_source": row["position_source"],
        "captured_local": row["captured_local"].isoformat() if row["captured_local"] else None,
        "clock_offset_ms": row["clock_offset_ms"],
        "thumb_url": f"{door}/{row['id']}/thumb" if row["thumb_key"] else None,
    }


async def media_rows(session: DbSession, tenant_id: str, flight_id: uuid.UUID) -> list:
    """Every matched file of a flight, in the order of the flight's clock."""
    rows = await session.execute(
        text(
            f"SELECT {_COLUMNS} FROM flight_media "
            "WHERE flight_id = :f AND tenant_id = :t ORDER BY t_ms, filename"
        ),
        {"f": flight_id, "t": tenant_id},
    )
    return list(rows.mappings())


def image_size(data: bytes) -> tuple[str, int, int] | None:
    """`(media type, width, height)` read off a WebP or a JPEG header, or `None`.

    Twenty lines and no Pillow on purpose: the API only needs to know that the
    bytes are a SMALL image of one of two formats, and decoding them to learn that
    would be decoding untrusted input for no gain.
    """
    if len(data) >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        chunk = data[12:16]
        if chunk == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
            w, h = struct.unpack("<HH", data[26:30])
            return "image/webp", w & 0x3FFF, h & 0x3FFF
        if chunk == b"VP8L" and data[20] == 0x2F:
            b = data[21:25]
            w = 1 + (b[0] | ((b[1] & 0x3F) << 8))
            h = 1 + ((b[1] >> 6) | (b[2] << 2) | ((b[3] & 0x0F) << 10))
            return "image/webp", w, h
        if chunk == b"VP8X":
            w = 1 + int.from_bytes(data[24:27], "little")
            h = 1 + int.from_bytes(data[27:30], "little")
            return "image/webp", w, h
        return None
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                return None
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            length = int.from_bytes(data[i + 2 : i + 4], "big")
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                return "image/jpeg", w, h
            i += 2 + length
    return None


def _bare_name(raw: str) -> str:
    """The last segment of whatever name the browser sent, never a path."""
    name = PureWindowsPath(PurePosixPath(raw.strip()).name).name
    return name[:255]


async def _flight_end_ms(session: DbSession, tenant_id: str, flight_id: uuid.UUID) -> int:
    """The last sample's moment, or the keyed refusal when there is no black box."""
    blob = (
        await session.execute(
            text("SELECT blob FROM flight_telemetry WHERE flight_id = :f AND tenant_id = :t"),
            {"f": flight_id, "t": tenant_id},
        )
    ).scalar_one_or_none()
    if blob is None:
        return -1
    t_ms = decode_replay(bytes(blob)).get("t_ms") or [0]
    return int(t_ms[-1])


@router.get("/flights/{flight_id}/media", response_model=list[MediaOut])
async def list_media(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> list[dict]:
    """The files matched to a flight. It also rides inside `replay.v1` (`media`)."""
    await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    return [
        media_out(r, flight_id) for r in await media_rows(session, principal.tenant_id, flight_id)
    ]


@router.post("/flights/{flight_id}/media", response_model=MediaOut, status_code=201)
async def add_media(
    flight_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    kind: Annotated[MediaKind, Form()],
    filename: Annotated[str, Form(max_length=1024)],
    t_ms: Annotated[int, Form()],
    duration_ms: Annotated[int | None, Form()] = None,
    lat: Annotated[float | None, Form()] = None,
    lon: Annotated[float | None, Form()] = None,
    position_source: Annotated[Literal["camera", "track"] | None, Form()] = None,
    captured_local: Annotated[str | None, Form(max_length=40)] = None,
    clock_offset_ms: Annotated[int | None, Form()] = None,
    thumb: Annotated[UploadFile | None, File()] = None,
) -> dict:
    """Match one file of the card to this flight: a moment, maybe a place, a thumbnail.

    One file per request. A card of thirty photos is thirty small requests the
    screen sends four at a time, and each one is a whole answer — a refusal names
    one file, and a failure half way leaves the ones before it matched rather than
    rolling back a batch the person already watched arrive.
    """
    await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    locale = principal.locale

    end_ms = await _flight_end_ms(session, principal.tenant_id, flight_id)
    if end_ms < 0:
        raise InvalidFlightMedia(
            refusal("flight_media.no_telemetry", locale), code="flight_media.no_telemetry"
        )

    name = _bare_name(filename)
    suffix = PurePosixPath(name).suffix.lower()
    allowed = PHOTO_SUFFIXES if kind == "photo" else VIDEO_SUFFIXES
    if not name or suffix not in allowed:
        raise InvalidFlightMedia(
            refusal("flight_media.not_a_card_file", locale), code="flight_media.not_a_card_file"
        )

    # The window: the record's own clock, with the grace on both sides. A file
    # outside it is another flight's, which is the sentence the screen shows too.
    span_end = t_ms + (duration_ms or 0)
    if t_ms > end_ms + WINDOW_GRACE_MS or span_end < -WINDOW_GRACE_MS:
        raise InvalidFlightMedia(
            refusal("flight_media.outside_the_flight", locale),
            code="flight_media.outside_the_flight",
        )

    stamp: datetime | None = None
    if captured_local:
        try:
            stamp = datetime.fromisoformat(captured_local).replace(tzinfo=None)
        except ValueError:
            stamp = None
    bad = (
        (duration_ms is not None and (kind != "video" or not 0 < duration_ms <= MAX_DURATION_MS))
        or ((lat is None) != (lon is None))
        or (lat is not None and not (-90 <= lat <= 90 and -180 <= (lon or 0) <= 180))
        or ((lat is None) != (position_source is None))
        or (captured_local is not None and stamp is None)
        or (clock_offset_ms is not None and abs(clock_offset_ms) > 366 * 86_400_000)
    )
    if bad:
        raise InvalidFlightMedia(
            refusal("flight_media.bad_moment", locale), code="flight_media.bad_moment"
        )

    count = (
        await session.execute(
            text("SELECT count(*) FROM flight_media WHERE flight_id = :f AND tenant_id = :t"),
            {"f": flight_id, "t": principal.tenant_id},
        )
    ).scalar_one()
    if count >= MAX_PER_FLIGHT:
        raise InvalidFlightMedia(
            refusal("flight_media.too_many", locale, max=MAX_PER_FLIGHT),
            code="flight_media.too_many",
        )

    data: bytes | None = None
    media_type: str | None = None
    if thumb is not None:
        data = await thumb.read(THUMB_MAX_BYTES + 1)
        if len(data) > THUMB_MAX_BYTES:
            raise InvalidFlightMedia(
                refusal("flight_media.thumbnail_too_big", locale, max_kb=THUMB_MAX_BYTES // 1024),
                code="flight_media.thumbnail_too_big",
            )
        size = image_size(data) if data else None
        if size is None or not (0 < size[1] <= THUMB_MAX_PX and 0 < size[2] <= THUMB_MAX_PX):
            raise InvalidFlightMedia(
                refusal("flight_media.thumbnail_not_an_image", locale, max_px=THUMB_MAX_PX),
                code="flight_media.thumbnail_not_an_image",
            )
        media_type = size[0]

    # The window was checked with the grace; the row holds the record's clock.
    moment = max(0, min(t_ms, end_ms))
    key = None
    if data is not None:
        key = build_key(
            principal.tenant_id,
            KIND_FLIGHT_MEDIA,
            "thumb.webp" if media_type == "image/webp" else "thumb.jpg",
        )
        await _storage().put(key, data, media_type)

    try:
        row = (
            (
                await session.execute(
                    text(
                        "INSERT INTO flight_media (flight_id, tenant_id, kind, filename, "
                        "  captured_local, clock_offset_ms, t_ms, duration_ms, lat, lon, "
                        "  position_source, thumb_key, thumb_bytes) "
                        "VALUES (:f, :t, :kind, :name, :stamp, :offset, :t_ms, :dur, :lat, "
                        "  :lon, :src, :key, :bytes) "
                        f"RETURNING {_COLUMNS}"
                    ),
                    {
                        "f": flight_id,
                        "t": principal.tenant_id,
                        "kind": kind,
                        "name": name,
                        "stamp": stamp,
                        "offset": clock_offset_ms,
                        "t_ms": moment,
                        "dur": duration_ms,
                        "lat": lat,
                        "lon": lon,
                        "src": position_source,
                        "key": key,
                        "bytes": len(data) if data is not None else None,
                    },
                )
            )
            .mappings()
            .one()
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if key:
            await _storage().delete(key)
        if "uq_flight_media_file" in str(exc.orig):
            raise FlightMediaConflict(
                refusal("flight_media.already_matched", locale),
                code="flight_media.already_matched",
            ) from None
        raise
    log.info(
        "flight_media_added",
        flight=str(flight_id),
        media=str(row["id"]),
        kind=kind,
        thumb_bytes=len(data) if data is not None else 0,
    )
    return media_out(row, flight_id)


async def thumb_bytes(
    session: DbSession,
    tenant_id: str,
    flight_id: uuid.UUID,
    media_id: uuid.UUID,
    locale: Locale = DEFAULT_LOCALE,
) -> Response:
    """The thumbnail behind one row, or a 404 with a reason — for BOTH doors.

    `locale` is the member's on the studio's door; the shared link's passes none
    and so answers Spanish, which is the language of every `/p/*` page (the public
    replay is Spanish-only by decision, `test_i18n_frontier.py`'s K1 row).

    The member's route below and the shared link's in `routes/flight_share.py`
    establish who may ask; this establishes that the row is this flight's and this
    studio's, and answers a ghost the way `replay.photo_bytes` does.
    """
    key = (
        await session.execute(
            text(
                "SELECT thumb_key FROM flight_media "
                "WHERE id = :m AND flight_id = :f AND tenant_id = :t"
            ),
            {"m": media_id, "f": flight_id, "t": tenant_id},
        )
    ).scalar_one_or_none()
    if key is None:
        raise NotFoundError("FlightMedia", media_id)
    try:
        data = await _storage().get(key)
    except ObjetoAusente as exc:
        log.error(
            "flight_media_ghost",
            store="documents",
            kind="flight_media",
            flight=str(flight_id),
            media=str(media_id),
            key=key,
        )
        raise StoredFileMissing(
            refusal("stored_file.flight_thumbnail_missing", locale),
            code="stored_file.flight_thumbnail_missing",
        ) from exc
    return Response(
        content=data,
        media_type="image/webp" if key.endswith(".webp") else "image/jpeg",
        headers={"Cache-Control": "no-store", "Vary": "Cookie, Authorization"},
    )


@router.get(
    "/flights/{flight_id}/media/{media_id}/thumb",
    responses={200: {"content": {"image/webp": {}, "image/jpeg": {}}}},
)
async def media_thumb(
    flight_id: uuid.UUID, media_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> Response:
    """One thumbnail. The session and the studio are checked before a byte moves."""
    await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    return await thumb_bytes(session, principal.tenant_id, flight_id, media_id, principal.locale)


async def forget_thumbs(
    keys: list[str], *, flight_id: uuid.UUID, kind: str = "flight_media"
) -> None:
    """The objects, AFTER their rows are committed. An outage is an orphan, not a 500.

    `kind` is `stored_objects.kind` of the family, so one search finds the orphan a
    route made and the one the sweep denounces.
    """
    store = _storage()
    for key in keys:
        try:
            await store.delete(key)
        except Exception:
            # `delete` is idempotent in both backends, so this is a real outage.
            log.exception(
                "flight_media_orphan",
                store="documents",
                kind=kind,
                flight=str(flight_id),
                key=key,
            )


@router.delete("/flights/{flight_id}/media/{media_id}", status_code=204)
async def remove_media(
    flight_id: uuid.UUID, media_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """«Quitar»: one file. A file that is not there is a 404, like the photo's route."""
    await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    found = (
        (
            await session.execute(
                text(
                    "DELETE FROM flight_media "
                    "WHERE id = :m AND flight_id = :f AND tenant_id = :t "
                    "RETURNING id, thumb_key"
                ),
                {"m": media_id, "f": flight_id, "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if found is None:
        raise NotFoundError("FlightMedia", media_id)
    await session.commit()
    log.info("flight_media_removed", flight=str(flight_id), media=str(media_id))
    if found["thumb_key"]:
        await forget_thumbs([found["thumb_key"]], flight_id=flight_id)


@router.delete("/flights/{flight_id}/media", status_code=204)
async def remove_all_media(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """«Quitar todas»: every file matched to this flight. Idempotent: it names a SET."""
    await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    keys = [
        k
        for k in (
            await session.execute(
                text(
                    "DELETE FROM flight_media WHERE flight_id = :f AND tenant_id = :t "
                    "RETURNING thumb_key"
                ),
                {"f": flight_id, "t": principal.tenant_id},
            )
        ).scalars()
        if k
    ]
    await session.commit()
    log.info("flight_media_removed_all", flight=str(flight_id), objects=len(keys))
    await forget_thumbs(keys, flight_id=flight_id)
