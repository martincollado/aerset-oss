# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's MEDIA LIBRARY: photo and video originals (ADR-060, issue #383).

## Who can (issue #186 audit)

**Any member** lists, uploads, downloads and deletes. The library is working
material of the studio — the same reading as documents and flights — and the
capacity it spends is the studio's, counted and refused by the plan, not by a
role. Buying more capacity (the storage add-on) is money, and that one is
`RequireAdmin`, in `routes/billing.py`.

## No byte of media crosses this process

- `POST /media/uploads` checks the quota and the plan's per-file maximum
  (`tenancy.enforce_media_upload`, 402 `storage.*`), RESERVES the declared bytes
  and opens a resumable session the BROWSER uploads to directly.
- `POST /media/uploads/{id}/complete` reads the REAL size and the first bytes of
  the object (and, for a video, its `moov` with ranged reads), refuses and
  deletes what contradicts the announcement, and turns the reservation into a
  `media_items` row in one transaction — the ledger moves with it (0161).
- `GET /media/{id}/download` counts the original against the month's download cap
  (402 `storage.downloads_exhausted`, never silently) and answers a V4 signed URL
  that lives `media.DOWNLOAD_URL_TTL_S`.
- `DELETE /media/{id}`: rows, COMMIT, bucket. The bytes stop counting at once.

The whole router answers 404 while `MEDIA_LIBRARY_ENABLED` is off.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import text

from aerset_api.auth import CurrentPrincipal
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.media_store import (
    LocalMediaStore,
    MediaStore,
    get_media_store,
    local_token_ok,
)
from aerset_api.ratelimit import hit_limit, note_excess
from aerset_api.refusals import InvalidMedia, MediaUnavailable, RateCapped
from aerset_api.routes.flight_media import image_size
from aerset_api.tenancy import (
    enforce_media_download,
    enforce_media_upload,
    media_downloads_used,
    media_library_on,
    media_storage_usage,
    record_media_download,
)
from aerset_domain import media
from aerset_domain.entitlements import MEDIA_FILE_LIMITS, limits_for
from aerset_domain.errors import NotFoundError
from aerset_domain.messages import refusal
from aerset_domain.rate_limits import MEDIA_DOWNLOADS_PER_USER, MEDIA_UPLOADS_PER_USER

log = structlog.get_logger()


async def _library_on() -> None:
    """The switch: off, the library does not exist here (404, not 403)."""
    if not media_library_on():
        raise NotFoundError("MediaLibrary", "off")


router = APIRouter(prefix="/media", tags=["media"], dependencies=[Depends(_library_on)])

#: The chunk the browser uploads in: a multiple of 256 KiB, which GCS requires for
#: every chunk but the last, and big enough that a 4 GB file is ~250 requests.
CHUNK_BYTES = 16 * 1024 * 1024
#: How many bytes of the head are read to prove what a file is.
HEAD_BYTES = 64


class UploadIn(BaseModel):
    filename: str = Field(min_length=1, max_length=500)
    content_type: str = Field(min_length=3, max_length=100)
    size_bytes: int = Field(gt=0)


class UploadOut(BaseModel):
    upload_id: uuid.UUID
    session_url: str
    chunk_bytes: int
    expires_at: datetime


class MediaItemOut(BaseModel):
    id: uuid.UUID
    kind: Literal["photo", "video"]
    content_type: str
    original_filename: str
    size_bytes: int
    duration_ms: int | None
    codec: str | None
    #: What a browser's `canPlayType` is asked before offering «Reproducir»; `None`
    #: when the codec is not one a browser can be asked about — «descárgalo».
    playback_hint: str | None
    width: int | None
    height: int | None
    poster_url: str | None
    created_at: datetime


class StorageUsageOut(BaseModel):
    used_bytes: int
    capacity_bytes: int
    stored_bytes: int
    reserved_bytes: int
    extra_bytes: int


class DownloadsOut(BaseModel):
    used_bytes: int
    limit_bytes: int


class FileLimitsOut(BaseModel):
    photo_max_bytes: int
    video_max_bytes: int


class LibraryOut(BaseModel):
    items: list[MediaItemOut]
    total: int
    page: int
    page_size: int
    storage: StorageUsageOut
    downloads: DownloadsOut
    file_limits: FileLimitsOut


class DownloadOut(BaseModel):
    url: str
    expires_in_s: int


def _store() -> MediaStore:
    try:
        return get_media_store()
    except RuntimeError as exc:
        log.error("media_store_unconfigured", error=str(exc))
        raise MediaUnavailable(
            refusal("media.not_configured", "es"), code="media.not_configured"
        ) from None


async def _per_person(session, limit, principal) -> None:
    mark = await hit_limit(session, limit, principal.user_id)
    if mark.exceeded:
        note_excess(mark)
        raise RateCapped(
            refusal("rate.media_library", principal.locale),
            code="rate.media_library",
            retry_after=mark.reset_seconds,
            limit=limit.limit,
        )


#: Posters signed recently, so a grid render does not ask IAM for a signature per
#: card per visit (in pro each signature is a `signBlob` call). Kept while more
#: than half of the URL's life is left.
_POSTER_CACHE: dict[str, tuple[str, float]] = {}


async def _poster_url(store: MediaStore, key: str | None) -> str | None:
    if not key:
        return None
    now = datetime.now(UTC).timestamp()
    cached = _POSTER_CACHE.get(key)
    if cached and cached[1] - now > media.POSTER_URL_TTL_S / 2:
        return cached[0]
    ct = "image/webp" if key.endswith(".webp") else "image/jpeg"
    try:
        url = await store.signed_url(
            key, ttl_s=media.POSTER_URL_TTL_S, filename="poster", inline=True, content_type=ct
        )
    except Exception:
        log.exception("media_poster_not_signed", key=key)
        return None
    if len(_POSTER_CACHE) > 5000:
        _POSTER_CACHE.clear()
    _POSTER_CACHE[key] = (url, now + media.POSTER_URL_TTL_S)
    return url


def _item_out(row, poster_url: str | None) -> MediaItemOut:
    return MediaItemOut(
        id=row["id"],
        kind=row["kind"],
        content_type=row["content_type"],
        original_filename=row["original_filename"],
        size_bytes=int(row["size_bytes"]),
        duration_ms=row["duration_ms"],
        codec=row["codec"],
        playback_hint=media.playback_hint(row["codec"]) if row["kind"] == "video" else None,
        width=row["width"],
        height=row["height"],
        poster_url=poster_url,
        created_at=row["created_at"],
    )


_ITEM_COLUMNS = (
    "id, kind, content_type, original_filename, size_bytes, duration_ms, codec, width, "
    "height, poster_key, object_key, poster_bytes, created_at"
)


@router.get("", response_model=LibraryOut)
async def list_media(
    response: Response,
    session: DbSession,
    principal: CurrentPrincipal,
    kind: Annotated[Literal["photo", "video"] | None, Query()] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
) -> LibraryOut:
    """A page of the library, newest first, with the two counters beside it.

    The counters come from the SAME functions that refuse (`media_storage_usage`,
    `media_downloads_used`), so the screen never paints a number the 402 contradicts.
    """
    response.headers["Cache-Control"] = "private, no-store"
    where = "tenant_id = :t" + (" AND kind = :k" if kind else "")
    params = {"t": principal.tenant_id, "k": kind}
    total = (
        await session.execute(text(f"SELECT count(*) FROM media_items WHERE {where}"), params)
    ).scalar_one()
    rows = (
        (
            await session.execute(
                text(
                    f"SELECT {_ITEM_COLUMNS} FROM media_items WHERE {where} "
                    "ORDER BY created_at DESC, id DESC LIMIT :lim OFFSET :off"
                ),
                params | {"lim": media.PAGE_SIZE, "off": (page - 1) * media.PAGE_SIZE},
            )
        )
        .mappings()
        .all()
    )
    store = _store() if rows else None
    items = [
        _item_out(r, await _poster_url(store, r["poster_key"]) if store else None) for r in rows
    ]
    found = await media_storage_usage(session, principal.tenant_id)
    now = datetime.now(UTC)
    files = MEDIA_FILE_LIMITS[found.plan]
    return LibraryOut(
        items=items,
        total=int(total),
        page=page,
        page_size=media.PAGE_SIZE,
        storage=StorageUsageOut(
            used_bytes=found.used,
            capacity_bytes=found.capacity,
            stored_bytes=found.stored_bytes,
            reserved_bytes=found.reserved_bytes,
            extra_bytes=found.extra_bytes,
        ),
        downloads=DownloadsOut(
            used_bytes=await media_downloads_used(session, principal.tenant_id, now),
            limit_bytes=limits_for(found.plan).media_download_bytes_per_month,
        ),
        file_limits=FileLimitsOut(
            photo_max_bytes=files.photo_max_bytes, video_max_bytes=files.video_max_bytes
        ),
    )


def _origin_of(request: Request) -> str:
    """The studio's origin the browser will upload FROM (CORS of the session).

    The BFF forwards the browser's `Origin`; without one (a script, a test) the
    API's own idea of the studio is used. Only an origin the deployment serves is
    accepted, so a session cannot be opened for somebody else's site.
    """
    allowed = {o.strip() for o in get_settings().media_upload_origins.split(",") if o.strip()}
    origin = request.headers.get("x-studio-origin") or request.headers.get("origin") or ""
    if origin in allowed:
        return origin
    return next(iter(sorted(allowed)), "")


@router.post("/uploads", response_model=UploadOut, status_code=201)
async def open_upload(
    body: UploadIn, request: Request, session: DbSession, principal: CurrentPrincipal
) -> UploadOut:
    """Reserve the bytes and open a session the browser uploads to directly."""
    kind = media.kind_of(body.content_type)
    if kind is None:
        raise InvalidMedia(
            refusal("media.type_not_supported", principal.locale), code="media.type_not_supported"
        )
    await _per_person(session, MEDIA_UPLOADS_PER_USER, principal)
    await enforce_media_upload(
        session, principal.tenant_id, body.size_bytes, kind.value, locale=principal.locale
    )
    content_type = body.content_type.split(";")[0].strip().lower()
    item_id = uuid.uuid4()
    key = media.media_key(principal.tenant_id, str(item_id), content_type)
    expires = datetime.now(UTC) + media.RESERVATION_TTL
    await session.execute(
        text(
            "INSERT INTO media_uploads (id, tenant_id, kind, object_key, declared_bytes, "
            "content_type, original_filename, created_by, expires_at) VALUES (:id, :t, :k, "
            ":key, :b, :ct, :name, :u, :exp)"
        ),
        {
            "id": item_id,
            "t": principal.tenant_id,
            "k": kind.value,
            "key": key,
            "b": body.size_bytes,
            "ct": content_type,
            "name": media.safe_filename(body.filename),
            "u": principal.user_id,
            "exp": expires,
        },
    )
    store = _store()
    try:
        session_url = await store.open_upload(
            key, content_type, body.size_bytes, _origin_of(request)
        )
    except Exception:
        log.exception("media_upload_session_failed", key=key)
        await session.rollback()
        raise MediaUnavailable(
            refusal("media.upload_not_opened", principal.locale), code="media.upload_not_opened"
        ) from None
    await session.commit()
    log.info("media_upload_opened", kind=kind.value, bytes=body.size_bytes)
    return UploadOut(
        upload_id=item_id, session_url=session_url, chunk_bytes=CHUNK_BYTES, expires_at=expires
    )


async def _discard(store: MediaStore, session, upload_id: uuid.UUID, key: str) -> None:
    """Refuse a finished upload: the reservation goes, then the object."""
    await session.execute(text("DELETE FROM media_uploads WHERE id = :id"), {"id": upload_id})
    await session.commit()
    try:
        await store.delete(key)
    except Exception:
        log.exception("media_discard_orphan", store="media", key=key)


@router.post("/uploads/{upload_id}/complete", response_model=MediaItemOut, status_code=201)
async def complete_upload(
    upload_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    poster: Annotated[UploadFile | None, File()] = None,
) -> MediaItemOut:
    """Prove the object, then turn the reservation into the library's row."""
    row = (
        (
            await session.execute(
                text(
                    "SELECT id, kind, object_key, declared_bytes, content_type, original_filename, "
                    "created_by FROM media_uploads WHERE id = :id AND tenant_id = :t "
                    "AND expires_at > now()"
                ),
                {"id": upload_id, "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    locale = principal.locale
    if row is None:
        raise InvalidMedia(refusal("media.upload_expired", locale), code="media.upload_expired")
    store = _store()
    key = row["object_key"]
    stat = await store.stat(key)
    if stat is None:
        raise InvalidMedia(
            refusal("media.upload_incomplete", locale), code="media.upload_incomplete"
        )
    if stat.size != int(row["declared_bytes"]):
        log.warning("media_size_mismatch", declared=int(row["declared_bytes"]), real=stat.size)
        await _discard(store, session, upload_id, key)
        raise InvalidMedia(refusal("media.size_mismatch", locale), code="media.size_mismatch")
    head = await store.read_range(key, 0, min(stat.size, HEAD_BYTES) - 1)
    proven = media.sniff(head)
    if not media.sniff_matches(row["content_type"], proven):
        log.warning("media_not_what_it_says", declared=row["content_type"], proven=proven)
        await _discard(store, session, upload_id, key)
        raise InvalidMedia(refusal("media.not_what_it_says", locale), code="media.not_what_it_says")
    content_type = row["content_type"]
    if proven in media.VIDEO_TYPES and row["kind"] == "video":
        content_type = proven

    facts = media.VideoFacts(None, None, None, None)
    if row["kind"] == "video":

        async def _read(start: int, end: int) -> bytes:
            return await store.read_range(key, start, end)

        try:
            facts = await media.read_video_facts(_read, stat.size) or facts
        except Exception:
            log.exception("media_moov_unreadable", key=key)

    poster_key = None
    poster_bytes = 0
    if poster is not None:
        data = await poster.read(media.POSTER_MAX_BYTES + 1)
        sized = image_size(data) if 0 < len(data) <= media.POSTER_MAX_BYTES else None
        if sized and sized[0] in media.POSTER_TYPES:
            candidate = media.poster_key(principal.tenant_id, str(upload_id), sized[0])
            try:
                await store.put(candidate, data, sized[0])
                poster_key, poster_bytes = candidate, len(data)
            except Exception:
                # The original is kept without its poster: a thumbnail is not worth
                # throwing away a 4 GB upload over.
                log.exception("media_poster_not_stored", key=candidate)
        else:
            log.warning("media_poster_refused", bytes=len(data))

    item = (
        (
            await session.execute(
                text(
                    "INSERT INTO media_items (id, tenant_id, kind, object_key, size_bytes, "
                    "content_type, original_filename, duration_ms, codec, width, height, "
                    "poster_key, poster_bytes, created_by) VALUES (:id, :t, :k, :key, :s, :ct, "
                    ":name, :d, :codec, :w, :h, :pk, :pb, :u) "
                    f"RETURNING {_ITEM_COLUMNS}"
                ),
                {
                    "id": upload_id,
                    "t": principal.tenant_id,
                    "k": row["kind"],
                    "key": key,
                    "s": stat.size,
                    "ct": content_type,
                    "name": row["original_filename"],
                    "d": facts.duration_ms,
                    "codec": facts.codec[:12] if facts.codec else None,
                    "w": facts.width,
                    "h": facts.height,
                    "pk": poster_key,
                    "pb": poster_bytes,
                    "u": row["created_by"],
                },
            )
        )
        .mappings()
        .one()
    )
    await session.execute(text("DELETE FROM media_uploads WHERE id = :id"), {"id": upload_id})
    await session.commit()
    log.info("media_item_stored", kind=row["kind"], bytes=stat.size, codec=facts.codec)
    return _item_out(item, await _poster_url(store, poster_key))


@router.delete("/uploads/{upload_id}", status_code=204)
async def abort_upload(
    upload_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Give a reservation back (the person cancelled): rows, COMMIT, object."""
    key = (
        await session.execute(
            text(
                "DELETE FROM media_uploads WHERE id = :id AND tenant_id = :t RETURNING object_key"
            ),
            {"id": upload_id, "t": principal.tenant_id},
        )
    ).scalar_one_or_none()
    await session.commit()
    if key:
        try:
            await _store().delete(key)
        except Exception:
            log.exception("media_upload_orphan", store="media", key=key)


async def _item(session, principal, item_id: uuid.UUID):
    row = (
        (
            await session.execute(
                text(f"SELECT {_ITEM_COLUMNS} FROM media_items WHERE id = :id AND tenant_id = :t"),
                {"id": item_id, "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("MediaItem", item_id)
    return row


@router.get("/{item_id}/download", response_model=DownloadOut)
async def download(
    item_id: uuid.UUID,
    response: Response,
    session: DbSession,
    principal: CurrentPrincipal,
    inline: Annotated[bool, Query()] = False,
) -> DownloadOut:
    """A signed URL to the ORIGINAL, counted against the month's download cap.

    `inline` is the player's («Reproducir»): the same bytes and the same count — a
    video watched is a video served. The URL is signed BEFORE the count is
    committed, so a signature that fails charges nobody.
    """
    response.headers["Cache-Control"] = "private, no-store"
    await _per_person(session, MEDIA_DOWNLOADS_PER_USER, principal)
    row = await _item(session, principal, item_id)
    now = datetime.now(UTC)
    await enforce_media_download(
        session, principal.tenant_id, int(row["size_bytes"]), now, locale=principal.locale
    )
    store = _store()
    try:
        url = await store.signed_url(
            row["object_key"],
            ttl_s=media.DOWNLOAD_URL_TTL_S,
            filename=row["original_filename"],
            inline=inline,
            content_type=row["content_type"],
        )
    except Exception:
        log.exception("media_download_not_signed", item=str(item_id))
        await session.rollback()
        raise MediaUnavailable(
            refusal("media.download_not_signed", principal.locale), code="media.download_not_signed"
        ) from None
    await record_media_download(session, principal.tenant_id, item_id, int(row["size_bytes"]))
    await session.commit()
    log.info("media_download_signed", bytes=int(row["size_bytes"]), inline=inline)
    return DownloadOut(url=url, expires_in_s=media.DOWNLOAD_URL_TTL_S)


@router.delete("/{item_id}", status_code=204)
async def delete_media(item_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal) -> None:
    """Rows, COMMIT, bucket: the bytes stop counting at once (the trigger)."""
    row = await _item(session, principal, item_id)
    await session.execute(
        text("DELETE FROM media_items WHERE id = :id AND tenant_id = :t"),
        {"id": item_id, "t": principal.tenant_id},
    )
    await session.commit()
    store = _store()
    for key, variant in ((row["object_key"], "original"), (row["poster_key"], "poster")):
        if not key:
            continue
        try:
            await store.delete(key)
        except Exception:
            # Its own `except` per object, the lesson of the spot photos: a failure
            # on the original must not skip the poster.
            log.exception("media_delete_orphan", store="media", key=key, variant=variant)
    _POSTER_CACHE.pop(row["poster_key"] or "", None)


# --- the development-only door (STORAGE_BACKEND=local, ENVIRONMENT=local) --------


def _local_store() -> LocalMediaStore:
    settings = get_settings()
    if settings.environment != "local" or settings.storage_backend != "local":
        raise NotFoundError("MediaLibrary", "off")
    store = get_media_store()
    assert isinstance(store, LocalMediaStore)
    return store


@router.put("/uploads/{upload_id}/local", status_code=200)
async def local_upload_chunk(
    upload_id: uuid.UUID, request: Request, session: DbSession, principal: CurrentPrincipal
) -> Response:
    """GCS's resumable protocol, emulated for a laptop: `Content-Range` chunks, 308
    with `Range` until the last byte, then 200. Refused outside local."""
    store = _local_store()
    row = (
        (
            await session.execute(
                text(
                    "SELECT object_key, declared_bytes FROM media_uploads "
                    "WHERE id = :id AND tenant_id = :t AND expires_at > now()"
                ),
                {"id": upload_id, "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("MediaUpload", upload_id)
    path = store.path(row["object_key"])
    path.parent.mkdir(parents=True, exist_ok=True)
    total = int(row["declared_bytes"])
    spec = request.headers.get("content-range", "")
    body = await request.body()
    start = 0
    if spec.startswith("bytes ") and "-" in spec:
        start = int(spec.split(" ", 1)[1].split("-", 1)[0])
    if start + len(body) > total:
        return Response(status_code=400)
    mode = "r+b" if path.exists() else "wb"
    with path.open(mode) as f:
        f.seek(start)
        f.write(body)
    written = start + len(body)
    if written < total:
        return Response(status_code=308, headers={"Range": f"bytes=0-{written - 1}"})
    return Response(status_code=200)


@router.get("/local/file")
async def local_file(
    principal: CurrentPrincipal, k: str, t: str, m: str = "attachment"
) -> Response:
    """The "signed URL" of a laptop: the key, a token that expires, the studio's own."""
    store = _local_store()
    if not k.startswith(f"{principal.tenant_id}/") or not local_token_ok(k, t):
        raise NotFoundError("MediaFile", k)
    path = store.path(k)
    if not path.is_file():
        raise NotFoundError("MediaFile", k)
    ext = path.suffix.lstrip(".").lower()
    ctype = {
        **{v: kk for kk, v in media.PHOTO_TYPES.items()},
        **{v: kk for kk, v in media.VIDEO_TYPES.items()},
        "webp": "image/webp",
        "jpg": "image/jpeg",
    }.get(ext, "application/octet-stream")
    disposition = "inline" if m == "inline" else "attachment"
    return Response(
        content=path.read_bytes(),
        media_type=ctype,
        headers={"Content-Disposition": f'{disposition}; filename="{path.name}"'},
    )
