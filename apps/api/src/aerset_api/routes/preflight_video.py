# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Rodando»: the pre-flight video of the site, and its reading (issue #370, 0156).

Before take-off the crew records up to 30 seconds turning around the take-off
point. This router STORES the clip and up to four keyframes the client drew, and
rings the worker; the worker reads the clip with Gemini
(`apps/worker/.../jobs/preflight_video.py`) and writes back a structured reading
whose rules live in `aerset_domain.preflight_video`. What comes back here is a
reading to show and checklist lines to PROPOSE: the pilot ticks each one with the
session's existing event route (`routes/live.py::record_event`), the same door as
every other tick. Nothing here ticks anything.

## Who can (issue #186 audit)

Upload, list, read a frame and remove: any member whose ACCOUNT has «Rodando»
switched on (`require_live_mode`), like the rest of the session. Reading a
flight's clips and linking one to a flight: any member — the clip is part of the
studio's record of the day, and the flight screen is not behind the switch.

## The quota and the money

A reading spends `preflight_video.ASSISTANT_QUERIES_PER_READING` of the studio's
ASSISTANT quota (`tenancy.monthly_usage` weighs it), so the upload asks
`enforce_agent_query` first and a studio at its ceiling gets the assistant's 402
before a byte is stored. The `usage_events` row is written by the WORKER when the
reading is DONE — value delivered, not calls attempted, the OCR's rule.

## The order of a write and of a removal

Write: objects first, then the rows, then COMMIT — a failure in between deletes
the objects it put (an orphan is the only allowed intermediate state, and here it
is cleaned on the spot). Remove: rows, COMMIT, then the bucket — the house order.

## What is never logged

Nothing of what the clip shows, and not the file name the device gave it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, File, Form, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import text

from aerset_api import reservations
from aerset_api.auth import CurrentPrincipal, set_tenant_context
from aerset_api.channel_hub import ring_shoot
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.live_mode import require_live_mode
from aerset_api.model_for_request import served_model_for
from aerset_api.refusals import InvalidPreflightVideo, StoredFileMissing
from aerset_api.routes.flight_media import image_size
from aerset_api.routes.live import _already_ended
from aerset_api.tenancy import enforce_agent_query, reserve_agent_query
from aerset_domain import preflight_video as pv
from aerset_domain.checklists import house_label
from aerset_domain.errors import NotFoundError
from aerset_domain.language import Locale
from aerset_domain.messages import preflight_video_messages, refusal
from aerset_domain.persistence.storage import (
    KIND_PREFLIGHT_FRAME,
    KIND_PREFLIGHT_VIDEO,
    ObjetoAusente,
    build_key,
    get_storage,
)

log = structlog.get_logger(__name__)

router = APIRouter(tags=["live"])

MADRID = ZoneInfo("Europe/Madrid")


def _storage():
    s = get_settings()
    return get_storage(
        s.storage_backend, local_dir=s.storage_local_dir, gcs_bucket=s.gcs_bucket or None
    )


# --- the answer's shape -------------------------------------------------------------


class PreflightFrameOut(BaseModel):
    id: uuid.UUID
    #: Milliseconds into the clip.
    t_ms: int
    #: A path on this API (relative, like every `url` of the replay).
    url: str


class PreflightObservationOut(BaseModel):
    category: str
    category_label: str
    #: What the model says is SEEN, in the account's language.
    seen: str
    where: str | None
    #: The second of the clip where it is best seen, when the model said one.
    at_s: float | None
    confidence: str
    confidence_label: str


class PreflightProposalOut(BaseModel):
    """A checklist line the video may help with. PROPOSED: the pilot ticks it."""

    ref: str
    #: The line it names TODAY (`None` if the line was deleted since).
    checklist_item_id: uuid.UUID | None
    label: str
    #: The line's state now (`TODO`/`DONE`/`N_A`), so a ticked line is not offered.
    state: str | None
    reason: str


class PreflightReadingOut(BaseModel):
    observations: list[PreflightObservationOut]
    proposals: list[PreflightProposalOut]
    #: Sentences withheld because they stated a verdict (#223), and the sentence
    #: that says so (`None` when there were none).
    withheld: int
    withheld_note: str | None
    #: When nothing specific was pointed out — said, never «no hay nada».
    nothing_flagged_note: str | None
    disclaimer: str
    proposals_title: str
    proposals_hint: str
    read_at: datetime | None


class PreflightVideoOut(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    shoot_id: uuid.UUID
    flight_id: uuid.UUID | None
    #: `queued` | `running` | `done` | `failed`, and its words.
    status: str
    status_label: str
    #: Why it failed, in words; `None` unless `failed`.
    error: str | None
    error_code: str | None
    created_at: datetime
    by_me: bool
    duration_ms: int
    video_bytes: int
    #: Whether the clip itself is still stored (it goes after 30 days).
    video_available: bool
    video_expires_at: datetime
    video_deleted_at: datetime | None
    retention_note: str
    frames: list[PreflightFrameOut]
    reading: PreflightReadingOut | None


_COLUMNS = (
    "v.id, v.session_id, s.shoot_id, v.flight_id, v.status, v.error_code, v.created_at, "
    "v.created_by, v.duration_ms, v.video_bytes, v.video_key, v.video_expires_at, "
    "v.video_deleted_at, v.reading, v.read_at"
)


def _date(at: datetime, locale: Locale) -> str:
    """The day, on the Madrid calendar (the studio's), in the reader's form."""
    local = at.astimezone(MADRID)
    return local.strftime("%d/%m/%Y") if locale == "es" else local.strftime("%d %b %Y")


async def _checklist_by_ref(session, tenant_id: str, shoot_id) -> dict[str, Any]:
    rows = (
        (
            await session.execute(
                text(
                    "SELECT id, item_key, label, state FROM checklist_items "
                    "WHERE tenant_id = :t AND shoot_id = :s AND origin = 'OPERATIONAL'"
                ),
                {"t": tenant_id, "s": str(shoot_id)},
            )
        )
        .mappings()
        .all()
    )
    out: dict[str, Any] = {}
    for row in rows:
        out[str(row["id"])] = row
        if row["item_key"]:
            out[row["item_key"]] = row
    return out


def _reading_out(raw: dict | None, read_at, locale: Locale, lines: dict[str, Any]):
    reading = pv.Reading.from_json(raw)
    if reading is None:
        return None
    t = preflight_video_messages(locale)
    observations = [
        PreflightObservationOut(
            category=o.category,
            category_label=getattr(t, f"category_{o.category}", t.category_other),
            seen=o.seen,
            where=o.where,
            at_s=o.at_s,
            confidence=o.confidence,
            confidence_label=getattr(t, f"confidence_{o.confidence}", t.confidence_low),
        )
        for o in reading.observations
    ]
    proposals = []
    for p in reading.proposals:
        line = lines.get(p.ref)
        if line is None:
            continue
        proposals.append(
            PreflightProposalOut(
                ref=p.ref,
                checklist_item_id=line["id"],
                label=house_label(line["item_key"], locale) or line["label"],
                state=str(
                    line["state"].value if hasattr(line["state"], "value") else line["state"]
                ),
                reason=p.reason,
            )
        )
    withheld_note = None
    if reading.withheld == 1:
        withheld_note = t.withheld_one
    elif reading.withheld > 1:
        withheld_note = t.withheld_many.format(count=reading.withheld)
    return PreflightReadingOut(
        observations=observations,
        proposals=proposals,
        withheld=reading.withheld,
        withheld_note=withheld_note,
        nothing_flagged_note=t.nothing_flagged if not observations else None,
        disclaimer=t.disclaimer,
        proposals_title=t.proposals_title,
        proposals_hint=t.proposals_hint,
        read_at=read_at,
    )


async def videos_out(session, principal, where: str, params: dict) -> list[PreflightVideoOut]:
    """Every clip matching `where` (a fragment over `v`), as a screen draws it.

    ONE reader for the session list, the single clip, the flight list and the
    flight manual's caller — so the words around a reading cannot differ by door.
    """
    rows = (
        (
            await session.execute(
                text(
                    f"SELECT {_COLUMNS} FROM preflight_videos v "
                    "JOIN shoot_sessions s ON s.id = v.session_id AND s.tenant_id = v.tenant_id "
                    f"WHERE v.tenant_id = :t AND {where} ORDER BY v.created_at, v.id"
                ),
                {"t": principal.tenant_id, **params},
            )
        )
        .mappings()
        .all()
    )
    if not rows:
        return []
    frames = (
        (
            await session.execute(
                text(
                    "SELECT id, video_id, t_ms FROM preflight_video_frames "
                    "WHERE tenant_id = :t AND video_id = ANY(:ids) ORDER BY t_ms, id"
                ),
                {"t": principal.tenant_id, "ids": [r["id"] for r in rows]},
            )
        )
        .mappings()
        .all()
    )
    by_video: dict[Any, list] = {}
    for f in frames:
        by_video.setdefault(f["video_id"], []).append(f)
    lines_by_shoot: dict[Any, dict] = {}
    t = preflight_video_messages(principal.locale)
    out = []
    for r in rows:
        shoot_id = r["shoot_id"]
        if r["reading"] is not None and shoot_id not in lines_by_shoot:
            lines_by_shoot[shoot_id] = await _checklist_by_ref(
                session, principal.tenant_id, shoot_id
            )
        status = r["status"]
        error = None
        if status == "failed" and r["error_code"]:
            key = r["error_code"].split(".", 1)[-1]
            error = getattr(t, f"failure_{key}", t.failure_reading_failed)
        retention = (
            t.video_deleted.format(date=_date(r["video_deleted_at"], principal.locale))
            if r["video_deleted_at"]
            else t.video_expires.format(date=_date(r["video_expires_at"], principal.locale))
        )
        out.append(
            PreflightVideoOut(
                id=r["id"],
                session_id=r["session_id"],
                shoot_id=shoot_id,
                flight_id=r["flight_id"],
                status=status,
                status_label=getattr(t, f"status_{status}"),
                error=error,
                error_code=r["error_code"],
                created_at=r["created_at"],
                by_me=r["created_by"] == principal.user_id,
                duration_ms=r["duration_ms"],
                video_bytes=r["video_bytes"],
                video_available=r["video_key"] is not None,
                video_expires_at=r["video_expires_at"],
                video_deleted_at=r["video_deleted_at"],
                retention_note=retention,
                frames=[
                    PreflightFrameOut(
                        id=f["id"],
                        t_ms=f["t_ms"],
                        url=f"/v1/shoots/{shoot_id}/preflight-videos/{r['id']}/frames/{f['id']}",
                    )
                    for f in by_video.get(r["id"], [])
                ],
                reading=_reading_out(
                    r["reading"], r["read_at"], principal.locale, lines_by_shoot.get(shoot_id, {})
                ),
            )
        )
    return out


async def _session_row(session, tenant_id: str, shoot_id: uuid.UUID, session_id: uuid.UUID):
    row = (
        (
            await session.execute(
                text(
                    "SELECT id, ended_at FROM shoot_sessions "
                    "WHERE id = :id AND shoot_id = :shoot AND tenant_id = :t"
                ),
                {"id": str(session_id), "shoot": str(shoot_id), "t": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFoundError("ShootSession", session_id)
    return row


async def _forget(keys: list[str], *, video: str, kind: str) -> None:
    """Objects whose rows are gone (or were never written). An outage is an orphan."""
    store = _storage()
    for key in keys:
        try:
            await store.delete(key)
        except Exception:
            log.exception("preflight_video_orphan", store="documents", kind=kind, video=video)


# --- the routes ------------------------------------------------------------------


@router.post(
    "/shoots/{shoot_id}/sessions/{session_id}/preflight-videos",
    response_model=PreflightVideoOut,
    status_code=201,
)
async def upload_preflight_video(
    shoot_id: uuid.UUID,
    session_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
    video: Annotated[UploadFile, File()],
    duration_ms: Annotated[int, Form()],
    frames: Annotated[list[UploadFile] | None, File()] = None,
    frame_t_ms: Annotated[list[int] | None, Form()] = None,
) -> PreflightVideoOut:
    """Store the clip (and its keyframes) and ring the worker that reads it."""
    await require_live_mode(session, principal)
    locale = principal.locale
    row = await _session_row(session, principal.tenant_id, shoot_id, session_id)
    if row["ended_at"] is not None:
        _already_ended(locale)
    count = (
        await session.execute(
            text("SELECT count(*) FROM preflight_videos WHERE session_id = :s AND tenant_id = :t"),
            {"s": str(session_id), "t": principal.tenant_id},
        )
    ).scalar_one()
    if count >= pv.MAX_VIDEOS_PER_SESSION:
        raise InvalidPreflightVideo(
            refusal("preflight_video.too_many", locale, max=pv.MAX_VIDEOS_PER_SESSION),
            code="preflight_video.too_many",
        )

    now = datetime.now(UTC)
    # The assistant's gate and quota, BEFORE a byte is stored: a 402 here is the
    # assistant's own sentence (the reading spends its quota).
    plan = await enforce_agent_query(session, principal.tenant_id, now, locale=locale)

    data = await video.read(pv.MAX_VIDEO_BYTES + 1)
    if len(data) > pv.MAX_VIDEO_BYTES:
        raise InvalidPreflightVideo(
            refusal("preflight_video.too_big", locale, max_mb=pv.MAX_VIDEO_BYTES // (1024 * 1024)),
            code="preflight_video.too_big",
        )
    media_type = pv.sniff_container(data[:16])
    if not data or media_type is None:
        raise InvalidPreflightVideo(
            refusal("preflight_video.not_a_video", locale),
            code="preflight_video.not_a_video",
        )
    ceiling = pv.MAX_DURATION_MS + pv.DURATION_TOLERANCE_MS
    declared = pv.container_duration_ms(media_type, data)
    # The container's own duration when it declares one (mp4/mov always, webm from
    # a file); the client's otherwise (a browser's MediaRecorder writes none).
    if (declared is not None and declared > ceiling) or not 0 < duration_ms <= ceiling:
        raise InvalidPreflightVideo(
            refusal("preflight_video.too_long", locale, seconds=pv.MAX_DURATION_MS // 1000),
            code="preflight_video.too_long",
        )
    length = declared if declared and declared > 0 else duration_ms

    frames = frames or []
    frame_t_ms = frame_t_ms or []
    if len(frames) > pv.MAX_FRAMES or len(frame_t_ms) != len(frames):
        raise InvalidPreflightVideo(
            refusal("preflight_video.too_many_frames", locale, max=pv.MAX_FRAMES),
            code="preflight_video.too_many_frames",
        )
    images: list[tuple[int, bytes, str]] = []
    for upload, moment in zip(frames, frame_t_ms, strict=True):
        image = await upload.read(pv.FRAME_MAX_BYTES + 1)
        size = image_size(image) if image else None
        if (
            moment in {m for m, _, _ in images}
            or len(image) > pv.FRAME_MAX_BYTES
            or size is None
            or not (0 < size[1] <= pv.FRAME_MAX_PX and 0 < size[2] <= pv.FRAME_MAX_PX)
            or not 0 <= moment <= ceiling
        ):
            raise InvalidPreflightVideo(
                refusal(
                    "preflight_video.bad_frame",
                    locale,
                    max_px=pv.FRAME_MAX_PX,
                    max_kb=pv.FRAME_MAX_BYTES // 1024,
                ),
                code="preflight_video.bad_frame",
            )
        images.append((moment, image, size[0]))

    # THE RESERVATION (#543): the check above only gave the early 402 before reading
    # the upload; this is the atomic one. The clip weighs
    # `ASSISTANT_QUERIES_PER_READING` units of the assistant's cap, and the reservation
    # rides on the row: the worker settles it when the reading is paid for, and
    # re-checks it (re-reserving if it expired) before spending a cent.
    plan, reservation = await reserve_agent_query(
        session,
        principal.tenant_id,
        now,
        locale=locale,
        user_id=principal.user_id,
        units=pv.ASSISTANT_QUERIES_PER_READING,
        ttl_s=pv.RESERVATION_TTL_S,
    )
    try:
        model = (await served_model_for(session, pv.SURFACE, plan)).served
    except BaseException:
        await reservations.refund(session, reservation)
        raise

    store = _storage()
    video_key = build_key(
        principal.tenant_id, KIND_PREFLIGHT_VIDEO, f"clip{pv.CONTAINERS[media_type]}"
    )
    written = [video_key]
    try:
        await store.put(video_key, data, media_type)
        frame_keys = []
        for moment, image, image_type in images:
            key = build_key(
                principal.tenant_id,
                KIND_PREFLIGHT_FRAME,
                "frame.webp" if image_type == "image/webp" else "frame.jpg",
            )
            await store.put(key, image, image_type)
            written.append(key)
            frame_keys.append((moment, key, len(image)))
        video_id = (
            await session.execute(
                text(
                    "INSERT INTO preflight_videos (tenant_id, session_id, created_by, locale, "
                    "model, video_key, video_bytes, content_type, duration_ms, "
                    "video_expires_at, reservation_id) VALUES (:t, :s, :u, :locale, :model, "
                    ":key, :bytes, :ctype, :duration, :expires, :reservation) RETURNING id"
                ),
                {
                    "t": principal.tenant_id,
                    "s": str(session_id),
                    "u": principal.user_id,
                    "locale": locale,
                    "model": model,
                    "key": video_key,
                    "bytes": len(data),
                    "ctype": media_type,
                    "duration": length,
                    "expires": now + timedelta(days=pv.VIDEO_RETENTION_DAYS),
                    "reservation": str(reservation.id),
                },
            )
        ).scalar_one()
        for moment, key, size in frame_keys:
            await session.execute(
                text(
                    "INSERT INTO preflight_video_frames (tenant_id, video_id, t_ms, "
                    "storage_key, size_bytes) VALUES (:t, :v, :m, :k, :b)"
                ),
                {"t": principal.tenant_id, "v": video_id, "m": moment, "k": key, "b": size},
            )
        # The doorbell rides in this transaction: delivered if and only if the row
        # commits (the DJI import's argument, `routes/logbook.py`). Empty payload:
        # the worker claims from the queue, it is not told which row.
        try:
            async with session.begin_nested():
                await session.execute(
                    text("SELECT pg_notify(:channel, '')"), {"channel": pv.CHANNEL}
                )
        except Exception:
            log.exception("preflight_video_doorbell_not_rung", video=str(video_id))
        # And every live socket of the shoot sees the clip arrive (ADR-059).
        await ring_shoot(session, shoot_id, "video")
        await session.commit()
    except BaseException:
        await session.rollback()
        await _forget(written, video="unwritten", kind="preflight_video")
        # Nothing was stored, so nothing will be read: the units go back.
        await reservations.refund(session, reservation)
        raise

    log.info(
        "preflight_video_stored",
        shoot=str(shoot_id),
        session=str(session_id),
        video=str(video_id),
        bytes=len(data),
        content_type=media_type,
        duration_ms=length,
        frames=len(images),
        model=model,
    )
    # The COMMIT ended the transaction and `set_config(..., true)` with it: without
    # the context again, the read-back below is zero rows under FORCE.
    await set_tenant_context(session, principal.tenant_id)
    found = await videos_out(session, principal, "v.id = :id", {"id": video_id})
    return found[0]


@router.get(
    "/shoots/{shoot_id}/sessions/{session_id}/preflight-videos",
    response_model=list[PreflightVideoOut],
)
async def list_preflight_videos(
    shoot_id: uuid.UUID,
    session_id: uuid.UUID,
    response: Response,
    session: DbSession,
    principal: CurrentPrincipal,
) -> list[PreflightVideoOut]:
    """The clips of a session, oldest first — what a screen polls while one is read."""
    await require_live_mode(session, principal)
    await _session_row(session, principal.tenant_id, shoot_id, session_id)
    response.headers["Cache-Control"] = "private, no-store"
    return await videos_out(session, principal, "v.session_id = :s", {"s": str(session_id)})


@router.get(
    "/shoots/{shoot_id}/preflight-videos/{video_id}/frames/{frame_id}",
    responses={200: {"content": {"image/jpeg": {}, "image/webp": {}}}},
)
async def preflight_frame(
    shoot_id: uuid.UUID,
    video_id: uuid.UUID,
    frame_id: uuid.UUID,
    session: DbSession,
    principal: CurrentPrincipal,
) -> Response:
    """One keyframe. The studio is checked before a byte moves; a ghost is a 404."""
    key = (
        await session.execute(
            text(
                "SELECT f.storage_key FROM preflight_video_frames f "
                "JOIN preflight_videos v ON v.id = f.video_id AND v.tenant_id = f.tenant_id "
                "JOIN shoot_sessions s ON s.id = v.session_id AND s.tenant_id = v.tenant_id "
                "WHERE f.id = :f AND f.video_id = :v AND s.shoot_id = :shoot AND f.tenant_id = :t"
            ),
            {
                "f": str(frame_id),
                "v": str(video_id),
                "shoot": str(shoot_id),
                "t": principal.tenant_id,
            },
        )
    ).scalar_one_or_none()
    if key is None:
        raise NotFoundError("PreflightVideoFrame", frame_id)
    try:
        data = await _storage().get(key)
    except ObjetoAusente as exc:
        log.error(
            "preflight_video_ghost",
            store="documents",
            kind="preflight_frame",
            video=str(video_id),
            key=key,
        )
        raise StoredFileMissing(
            refusal("stored_file.preflight_frame_missing", principal.locale),
            code="stored_file.preflight_frame_missing",
        ) from exc
    return Response(
        content=data,
        media_type="image/webp" if key.endswith(".webp") else "image/jpeg",
        headers={"Cache-Control": "private, max-age=3600", "Vary": "Cookie, Authorization"},
    )


@router.delete("/shoots/{shoot_id}/preflight-videos/{video_id}", status_code=204)
async def remove_preflight_video(
    shoot_id: uuid.UUID, video_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """«Quitar»: the clip, its frames and its reading. Rows, COMMIT, bucket.

    NOT behind the «Rodando» switch, on purpose: a clip can show somebody who did
    not want to be in it, and removing it is a privacy act no experiment flag may
    stand in front of. A clip that is not this studio's is a 404, never a 403.
    """
    frame_keys = list(
        (
            await session.execute(
                text(
                    "DELETE FROM preflight_video_frames WHERE video_id = :v AND tenant_id = :t "
                    "AND EXISTS (SELECT 1 FROM preflight_videos v JOIN shoot_sessions s "
                    "ON s.id = v.session_id AND s.tenant_id = v.tenant_id "
                    "WHERE v.id = :v AND s.shoot_id = :shoot) RETURNING storage_key"
                ),
                {"v": str(video_id), "t": principal.tenant_id, "shoot": str(shoot_id)},
            )
        ).scalars()
    )
    found = (
        (
            await session.execute(
                text(
                    "DELETE FROM preflight_videos v USING shoot_sessions s "
                    "WHERE v.id = :v AND v.tenant_id = :t AND s.id = v.session_id "
                    "AND s.tenant_id = v.tenant_id AND s.shoot_id = :shoot "
                    "RETURNING v.video_key"
                ),
                {"v": str(video_id), "t": principal.tenant_id, "shoot": str(shoot_id)},
            )
        )
        .mappings()
        .first()
    )
    if found is None:
        raise NotFoundError("PreflightVideo", video_id)
    await ring_shoot(session, shoot_id, "video")
    await session.commit()
    log.info("preflight_video_removed", shoot=str(shoot_id), video=str(video_id))
    keys = [*frame_keys, *([found["video_key"]] if found["video_key"] else [])]
    await _forget(keys, video=str(video_id), kind="preflight_video")


@router.get("/flights/{flight_id}/preflight-videos", response_model=list[PreflightVideoOut])
async def flight_preflight_videos(
    flight_id: uuid.UUID, response: Response, session: DbSession, principal: CurrentPrincipal
) -> list[PreflightVideoOut]:
    """The clips carried to this flight from the session that proposed it."""
    exists = (
        await session.execute(
            text("SELECT 1 FROM flights WHERE id = :f AND tenant_id = :t"),
            {"f": str(flight_id), "t": principal.tenant_id},
        )
    ).scalar_one_or_none()
    if exists is None:
        raise NotFoundError("Flight", flight_id)
    response.headers["Cache-Control"] = "private, no-store"
    return await videos_out(session, principal, "v.flight_id = :f", {"f": str(flight_id)})


@router.put("/flights/{flight_id}/preflight-videos/{video_id}", response_model=PreflightVideoOut)
async def link_preflight_video(
    flight_id: uuid.UUID, video_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> PreflightVideoOut:
    """Carry a clip to the flight the session proposed. Same shoot, or a 422."""
    flight = (
        (
            await session.execute(
                text("SELECT id, shoot_id FROM flights WHERE id = :f AND tenant_id = :t"),
                {"f": str(flight_id), "t": principal.tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if flight is None:
        raise NotFoundError("Flight", flight_id)
    shoot = (
        await session.execute(
            text(
                "SELECT s.shoot_id FROM preflight_videos v JOIN shoot_sessions s "
                "ON s.id = v.session_id AND s.tenant_id = v.tenant_id "
                "WHERE v.id = :v AND v.tenant_id = :t"
            ),
            {"v": str(video_id), "t": principal.tenant_id},
        )
    ).scalar_one_or_none()
    if shoot is None:
        raise NotFoundError("PreflightVideo", video_id)
    if flight["shoot_id"] != shoot:
        raise InvalidPreflightVideo(
            refusal("preflight_video.not_this_flight", principal.locale),
            code="preflight_video.not_this_flight",
        )
    await session.execute(
        text("UPDATE preflight_videos SET flight_id = :f WHERE id = :v AND tenant_id = :t"),
        {"f": str(flight_id), "v": str(video_id), "t": principal.tenant_id},
    )
    await ring_shoot(session, shoot, "video")
    found = await videos_out(session, principal, "v.id = :id", {"id": str(video_id)})
    return found[0]


async def preflight_on_paper(session, tenant_id: str, shoot_id, storage) -> tuple:
    """The shoot's pre-flight videos, worded for the FLIGHT MANUAL (`dossier.py`).

    Spanish, like the rest of the manual. A clip still being read is not printed
    (there is nothing to say yet); a failed one prints its failure; a frame whose
    object is missing is skipped — the manual is still useful without a picture.
    """
    from aerset_api.dossier import PreflightOnPaper

    rows = (
        (
            await session.execute(
                text(
                    "SELECT v.id, v.status, v.error_code, v.created_at, v.duration_ms, "
                    "v.reading FROM preflight_videos v JOIN shoot_sessions s "
                    "ON s.id = v.session_id AND s.tenant_id = v.tenant_id "
                    "WHERE v.tenant_id = :t AND s.shoot_id = :shoot "
                    "AND v.status IN ('done', 'failed') ORDER BY v.created_at, v.id"
                ),
                {"t": tenant_id, "shoot": str(shoot_id)},
            )
        )
        .mappings()
        .all()
    )
    words = preflight_video_messages("es")
    out = []
    for r in rows:
        frames = []
        for f in (
            await session.execute(
                text(
                    "SELECT t_ms, storage_key FROM preflight_video_frames "
                    "WHERE video_id = :v AND tenant_id = :t ORDER BY t_ms, id"
                ),
                {"v": r["id"], "t": tenant_id},
            )
        ).mappings():
            try:
                frames.append(
                    (
                        await storage.get(f["storage_key"]),
                        words.manual_keyframe_at.format(second=round(f["t_ms"] / 1000)),
                    )
                )
            except Exception:
                log.error("preflight_video_ghost", store="documents", kind="preflight_frame")
        reading = pv.Reading.from_json(r["reading"])
        observations = tuple(
            (
                getattr(words, f"category_{o.category}", words.category_other),
                o.seen,
                o.where,
                words.manual_keyframe_at.format(second=round(o.at_s))
                if o.at_s is not None
                else None,
            )
            for o in (reading.observations if reading else ())
        )
        note = None
        if r["status"] == "failed":
            key = (r["error_code"] or "").split(".", 1)[-1]
            note = getattr(words, f"failure_{key}", words.failure_reading_failed)
        elif reading and reading.withheld:
            note = (
                words.withheld_one
                if reading.withheld == 1
                else words.withheld_many.format(count=reading.withheld)
            )
        elif not observations:
            note = words.nothing_flagged
        out.append(
            PreflightOnPaper(
                recorded=words.manual_recorded.format(
                    time=r["created_at"].astimezone(MADRID).strftime("%H:%M"),
                    seconds=round(r["duration_ms"] / 1000),
                ),
                observations=observations,
                note=note,
                frames=tuple(frames),
            )
        )
    return tuple(out)
