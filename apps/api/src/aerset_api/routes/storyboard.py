# SPDX-License-Identifier: AGPL-3.0-or-later
"""A project's storyboard: frames, their order and their sketches.

The frames are perfectly ordinary tenant data — RLS by `tenant_id`, nothing
special. The only thing out of the ordinary is generating the sketch, which costs
money per call, and all of this module's care is there:

  1. `enforce_storyboard` BEFORE calling anybody (plan gate + monthly cap). It
     returns 402 with its message in Spanish.
  2. The call to the model, which can fail and does.
  3. `record_usage` AFTER and only if there is an image, with the real tokens.

That order is what makes a provider failure not cost a sketch to somebody who did
not receive it. It is the same thing the agent does and for the same reason.

## Who can (issue #186 audit)

**Any member.** The storyboard is preproduction, i.e. the day's work. The sketch
calls a model and costs money, and what bounds that is the plan's monthly cap
(`enforce_storyboard`), which is what corresponds to a spend — a role does not
count calls.

"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from aerset_api import reservations
from aerset_api.ai_route import gateway_route
from aerset_api.auth import CurrentPrincipal
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.model_for_request import served_model_for
from aerset_api.refusals import InvalidStoryboard, StoryboardUnavailable
from aerset_api.storyboard_watermark import stamp
from aerset_api.tenancy import STORYBOARD, get_plan, record_usage, reserve_storyboard
from aerset_domain.entitlements import limits_for
from aerset_domain.errors import (
    ModelWithdrawn,
    NotFoundError,
)

# It lives in the domain since the back office draws the blog covers: they are
# two services that need the same client and `apps/backoffice-api` cannot import
# from `apps/api`. See `aerset_domain/imagegen.py`.
from aerset_domain.imagegen import SURFACE, draw
from aerset_domain.language import Locale
from aerset_domain.messages import refusal
from aerset_domain.model_eligibility import WITHDRAWN_NOTICE
from aerset_domain.persistence.storage import KIND_STORYBOARD, build_key, get_storage
from aerset_domain.storyboard import (
    BANNER_SCENES,
    VOCABULARIES,
    build_banner_prompt,
    build_sketch_prompt,
    unknown_terms,
)

router = APIRouter(tags=["storyboard"])


class FrameIn(BaseModel):
    description: str = Field(min_length=1, max_length=2000)
    notes: str | None = None
    #: Where it is filmed from. It decides the whole sketch's point of view.
    shot_source: str | None = None
    shot_type: str | None = None
    camera_move: str | None = None
    time_of_day: str | None = None
    altitude_m: int | None = Field(default=None, ge=0, le=500)
    shoot_id: uuid.UUID | None = None
    #: What it is filmed with. It refines the sketch's lens, nothing more.
    equipment_id: uuid.UUID | None = None


class FrameOut(BaseModel):
    id: uuid.UUID
    position: int
    description: str
    notes: str | None
    shot_source: str | None
    shot_type: str | None
    camera_move: str | None
    time_of_day: str | None
    altitude_m: int | None
    shoot_id: uuid.UUID | None
    equipment_id: uuid.UUID | None
    #: `True` when there is a sketch. The image is asked for separately, through
    #: its own route: putting it here in base64 would multiply the list's weight
    #: by a hundred.
    has_sketch: bool
    sketch_generated_at: datetime | None


class StoryboardOut(BaseModel):
    frames: list[FrameOut]
    vocabularies: dict[str, dict[str, str]]


_COLUMNS = (
    "id, position, description, notes, shot_source, shot_type, camera_move, time_of_day, "
    "altitude_m, shoot_id, equipment_id, "
    "sketch_storage_key IS NOT NULL AS has_sketch, sketch_generated_at"
)


def _validate(payload: FrameIn, *, locale: Locale) -> None:
    """Refuse invented slugs instead of storing them.

    A term that does not exist breaks nothing visible: it is stored, it matches
    no filter and the shot disappears from any view that groups by it.
    """
    problemas = [
        f"{field}: {', '.join(invalid)}"
        for field in ("shot_sources", "shot_types", "camera_moves", "times_of_day")
        if (
            invalid := unknown_terms(
                field,
                {
                    "shot_sources": payload.shot_source,
                    "shot_types": payload.shot_type,
                    "camera_moves": payload.camera_move,
                    "times_of_day": payload.time_of_day,
                }[field],
            )
        )
    ]
    if problemas:
        raise InvalidStoryboard(
            refusal("storyboard.unknown_values", locale, problems="; ".join(problemas)),
            code="storyboard.unknown_values",
        )


async def _project_or_404(session: DbSession, tenant_id: str, project_id: uuid.UUID) -> dict:
    row = (
        (
            await session.execute(
                text("SELECT id, title, logline FROM projects WHERE id = :p"),
                {"p": project_id},
            )
        )
        .mappings()
        .first()
    )
    if not row:
        raise NotFoundError("Proyecto", str(project_id))
    return dict(row)


class StoryboardSummary(BaseModel):
    """A project and how much storyboard it has."""

    project_id: uuid.UUID
    title: str
    frames: int
    sketches: int
    updated_at: datetime | None
    #: When the storyboard's banner was drawn (#311), `None` when it has none.
    banner_generated_at: datetime | None = None


@router.get("/storyboard/summary", response_model=list[StoryboardSummary])
async def summary(session: DbSession, principal: CurrentPrincipal) -> list[StoryboardSummary]:
    """Every project with the state of its storyboard.

    One single query and not one per project: the screen that uses it is a list,
    and N+1 requests to paint N rows is the classic way for a page to turn slow
    exactly when the product starts having content.

    ALL projects come out, including those with no frame at all: the list serves
    both for going back to a storyboard and for starting one, and hiding the
    empty ones would leave out precisely the starting case.
    """
    rows = (
        (
            await session.execute(
                text("""
                SELECT p.id AS project_id, p.title,
                       count(f.id) AS frames,
                       count(f.sketch_storage_key) AS sketches,
                       max(f.updated_at) AS updated_at,
                       p.banner_generated_at
                FROM projects p
                LEFT JOIN storyboard_frames f ON f.project_id = p.id
                GROUP BY p.id, p.title, p.banner_generated_at
                ORDER BY count(f.id) DESC, p.title
                """)
            )
        )
        .mappings()
        .all()
    )
    return [StoryboardSummary(**f) for f in rows]


@router.get("/projects/{project_id}/storyboard", response_model=StoryboardOut)
async def list_frames(
    project_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> StoryboardOut:
    await _project_or_404(session, principal.tenant_id, project_id)
    rows = (
        (
            await session.execute(
                text(
                    f"SELECT {_COLUMNS} FROM storyboard_frames "
                    "WHERE project_id = :p ORDER BY position"
                ),
                {"p": project_id},
            )
        )
        .mappings()
        .all()
    )
    return StoryboardOut(
        frames=[FrameOut(**f) for f in rows],
        # Served alongside the frames for the same reason as in spots: the web
        # paints exactly what the API accepts, from a single list.
        vocabularies=VOCABULARIES,
    )


@router.post("/projects/{project_id}/storyboard", response_model=FrameOut, status_code=201)
async def create_frame(
    project_id: uuid.UUID, payload: FrameIn, session: DbSession, principal: CurrentPrincipal
) -> FrameOut:
    await _project_or_404(session, principal.tenant_id, project_id)
    _validate(payload, locale=principal.locale)

    row = (
        (
            await session.execute(
                text(
                    f"""
                INSERT INTO storyboard_frames
                    (tenant_id, project_id, position, description, notes,
                     shot_source, shot_type, camera_move, time_of_day, altitude_m,
                     shoot_id, equipment_id)
                VALUES (
                    :t, :p,
                    -- Al final de la lista. `coalesce` porque la primera viñeta
                    -- no tiene ningún máximo del que partir.
                    (SELECT coalesce(max(position), 0) + 1
                       FROM storyboard_frames WHERE project_id = :p),
                    :d, :n, :src, :st, :dm, :tod, :alt, :sh, :eq)
                RETURNING {_COLUMNS}
                """
                ),
                {
                    "t": principal.tenant_id,
                    "p": project_id,
                    "d": payload.description.strip(),
                    "n": (payload.notes or "").strip() or None,
                    "src": payload.shot_source,
                    "st": payload.shot_type,
                    "dm": payload.camera_move,
                    "tod": payload.time_of_day,
                    "alt": payload.altitude_m,
                    "sh": payload.shoot_id,
                    "eq": payload.equipment_id,
                },
            )
        )
        .mappings()
        .one()
    )
    await session.commit()
    return FrameOut(**row)


@router.patch("/storyboard/{frame_id}", response_model=FrameOut)
async def update_frame(
    frame_id: uuid.UUID, payload: FrameIn, session: DbSession, principal: CurrentPrincipal
) -> FrameOut:
    _validate(payload, locale=principal.locale)
    row = (
        (
            await session.execute(
                text(
                    f"""
                UPDATE storyboard_frames SET
                    description = :d, notes = :n, shot_source = :src,
                    shot_type = :st, camera_move = :dm,
                    time_of_day = :tod, altitude_m = :alt, shoot_id = :sh,
                    equipment_id = :eq, updated_at = now()
                WHERE id = :id
                RETURNING {_COLUMNS}
                """
                ),
                {
                    "id": frame_id,
                    "d": payload.description.strip(),
                    "n": (payload.notes or "").strip() or None,
                    "src": payload.shot_source,
                    "st": payload.shot_type,
                    "dm": payload.camera_move,
                    "tod": payload.time_of_day,
                    "alt": payload.altitude_m,
                    "sh": payload.shoot_id,
                    "eq": payload.equipment_id,
                },
            )
        )
        .mappings()
        .first()
    )
    if not row:
        raise NotFoundError("Viñeta", str(frame_id))
    await session.commit()
    return FrameOut(**row)


@router.delete("/storyboard/{frame_id}", status_code=204)
async def delete_frame(
    frame_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    row = (
        (
            await session.execute(
                text(
                    "DELETE FROM storyboard_frames WHERE id = :id "
                    "RETURNING project_id, sketch_storage_key"
                ),
                {"id": frame_id},
            )
        )
        .mappings()
        .first()
    )
    if not row:
        raise NotFoundError("Viñeta", str(frame_id))

    # Close the gap it leaves. Otherwise the next insert would clash with the
    # unique index as soon as somebody deleted from the middle and added again.
    await session.execute(
        text(
            """
            WITH ordenadas AS (
                SELECT id, row_number() OVER (ORDER BY position) AS n
                FROM storyboard_frames WHERE project_id = :p
            )
            UPDATE storyboard_frames f SET position = o.n
            FROM ordenadas o WHERE f.id = o.id AND f.position <> o.n
            """
        ),
        {"p": row["project_id"]},
    )
    await session.commit()

    if row["sketch_storage_key"]:
        settings = get_settings()
        store = get_storage(
            settings.storage_backend,
            local_dir=settings.storage_local_dir,
            gcs_bucket=settings.gcs_bucket,
        )
        try:
            await store.delete(row["sketch_storage_key"])
        except Exception:
            # The row is gone: the file is an orphan that only costs money. It
            # is logged so it can be swept, it is not retried here.
            log_orphan(row["sketch_storage_key"])


def log_orphan(key: str) -> None:
    import structlog

    structlog.get_logger().exception("storyboard_orphan_blob", storage_key=key)


class ReorderIn(BaseModel):
    """The project's frames, in the order they should end up in."""

    frame_ids: list[uuid.UUID]


@router.put("/projects/{project_id}/storyboard/order", status_code=204)
async def reorder(
    project_id: uuid.UUID, payload: ReorderIn, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Rewrites ALL the positions, not the ones that change.

    With twelve frames it is free, and it avoids the whole class of errors of
    relative moves («sube esta una posición»), where two simultaneous requests
    leave the list in an order nobody asked for.

    The unique index is `DEFERRABLE INITIALLY DEFERRED` precisely for this:
    during the transaction there are moments when two rows share a position, and
    without the deferral one would have to go through negative numbers.
    """
    existentes = set(
        (
            await session.execute(
                text("SELECT id FROM storyboard_frames WHERE project_id = :p"), {"p": project_id}
            )
        )
        .scalars()
        .all()
    )
    if set(payload.frame_ids) != existentes:
        # One is missing or one is extra: reordering halfway would leave gaps
        # and duplicates, so the whole thing is refused.
        raise InvalidStoryboard(
            refusal("storyboard.frames_do_not_match", principal.locale),
            code="storyboard.frames_do_not_match",
        )

    for position, frame_id in enumerate(payload.frame_ids, start=1):
        await session.execute(
            text("UPDATE storyboard_frames SET position = :n WHERE id = :id"),
            {"n": position, "id": frame_id},
        )
    await session.commit()


@router.post("/storyboard/{frame_id}/sketch", response_model=FrameOut)
async def generate_sketch(
    request: Request, frame_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> FrameOut:
    """Draw a frame's sketch.

    The module's only expensive endpoint. See the file header for the order of
    the three steps and why it is that one.
    """
    row = (
        (
            await session.execute(
                text(
                    """
                SELECT f.id, f.description, f.shot_source, f.shot_type, f.camera_move,
                       f.time_of_day,
                       f.altitude_m, f.sketch_storage_key, p.title AS proyecto,
                       l.name AS localizacion,
                       e.category AS equipo_categoria,
                       nullif(trim(coalesce(e.brand, '') || ' ' || coalesce(e.model, '')), '')
                           AS equipo_modelo
                FROM storyboard_frames f
                JOIN projects p ON p.id = f.project_id
                LEFT JOIN shoots s ON s.id = f.shoot_id
                LEFT JOIN locations l ON l.id = s.location_id
                LEFT JOIN equipment e ON e.id = f.equipment_id
                WHERE f.id = :id
                """
                ),
                {"id": frame_id},
            )
        )
        .mappings()
        .first()
    )
    if not row:
        raise NotFoundError("Viñeta", str(frame_id))

    # 1. The gate, before spending anything.
    now = datetime.now(UTC)
    plan, reservation = await reserve_storyboard(
        session, principal.tenant_id, now, locale=principal.locale, user_id=principal.user_id
    )
    async with reservations.holding(session, reservation, kind=STORYBOARD):
        # What it is drawn with depends on the plan (issue #99), and it is resolved
        # ONCE: the same name travels to the call, to the frame's `sketch_model`
        # column and to the usage row, so they cannot disagree.
        model = await served_model_for(session, SURFACE, plan)

        # The place comes from the shoot if the frame has one assigned: it is what
        # makes the sketch look like the real place and not a generic cliff.
        prompt = build_sketch_prompt(
            description=row["description"],
            shot_source=row["shot_source"],
            shot_type=row["shot_type"],
            camera_move=row["camera_move"],
            time_of_day=row["time_of_day"],
            altitude_m=row["altitude_m"],
            location=row["localizacion"],
            gear_category=row["equipo_categoria"],
            gear_model=row["equipo_modelo"],
        )

        # 2. The model, which can fail.
        settings = get_settings()
        sketch = await draw(
            prompt,
            api_key=settings.gemini_api_key,
            model=model.served,
            # The plan's fallback (issue #230): if the provider says the model is
            # retired, it is drawn ONCE with it and `sketch.model` names the one that
            # answered — which is what gets stored and what gets priced.
            fallback_model=model.fallback,
            gateway=await gateway_route(request.app, principal.tenant_id),
        )
        if sketch.withdrawn:
            # Both models retired. 503 and not the 422 below, because there is
            # nothing to correct in what this person asked for and pressing again
            # cannot fix it. `call_or_fall_back` already left the shout.
            raise ModelWithdrawn(
                sketch.error or WITHDRAWN_NOTICE, retired=model.served, substitute=model.fallback
            )
        if not sketch.ok:
            # The provider's own message when there is one, and ours when there is
            # not. That asymmetry is older than the catalogue and is kept: what
            # comes back from the model says WHAT it refused, which is worth more
            # than a sentence of ours in the right language.
            raise InvalidStoryboard(
                sketch.error or refusal("storyboard.sketch_failed", principal.locale),
                code="storyboard.sketch_failed",
            )

        store = get_storage(
            settings.storage_backend,
            local_dir=settings.storage_local_dir,
            gcs_bucket=settings.gcs_bucket,
        )
        key = build_key(principal.tenant_id, KIND_STORYBOARD, f"{frame_id}.jpg")
        await store.put(key, sketch.image, sketch.content_type)

        previous = row["sketch_storage_key"]
        actualizada = (
            (
                await session.execute(
                    text(
                        f"""
                    UPDATE storyboard_frames SET
                        sketch_storage_key = :k, sketch_prompt = :prompt,
                        sketch_model = :m, sketch_size_bytes = :bytes,
                        sketch_generated_at = now(), updated_at = now()
                    WHERE id = :id
                    RETURNING {_COLUMNS}
                    """
                    ),
                    {
                        "id": frame_id,
                        "k": key,
                        "prompt": prompt,
                        # The one that DREW, not the one that was asked for: with a
                        # live retirement they differ, and this column says what it
                        # was made with.
                        "m": sketch.model or model.served,
                        "bytes": len(sketch.image),
                    },
                )
            )
            .mappings()
            .one()
        )

        # 3. And now, finally, what was spent is recorded.
        await record_usage(
            session,
            principal.tenant_id,
            STORYBOARD,
            frame_id,
            model=sketch.model or model.served,
            usage=sketch.usage,
            gateway_cost=sketch.gateway_cost,
        )
        await reservations.settle(session, reservation)
        await session.commit()

    # Nobody can reach the previous sketch any more: the row points at the new
    # one. It is deleted after committing, so that a failure here does not leave
    # the frame pointing at a file that no longer exists.
    if previous and previous != key:
        try:
            await store.delete(previous)
        except Exception:
            log_orphan(previous)

    return FrameOut(**actualizada)


class BannerOut(BaseModel):
    project_id: uuid.UUID
    generated_at: datetime
    model: str


@router.post("/projects/{project_id}/storyboard/banner", response_model=BannerOut)
async def generate_banner(
    request: Request, project_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> BannerOut:
    """Draw ONE wide image that sums the storyboard up (issue #311).

    Same three steps as a frame's sketch and in the same order: the gate before
    spending (it counts as one sketch of the plan's storyboard quota), the model,
    and the usage row after. Needs at least one frame: a banner of nothing would
    be a picture of the title.
    """
    project = await _project_or_404(session, principal.tenant_id, project_id)
    frames = (
        (
            await session.execute(
                text(
                    """
                SELECT f.description, l.name AS location
                FROM storyboard_frames f
                LEFT JOIN shoots s ON s.id = f.shoot_id
                LEFT JOIN locations l ON l.id = s.location_id
                WHERE f.project_id = :p
                ORDER BY f.position, f.created_at, f.id
                LIMIT :n
                """
                ),
                {"p": project_id, "n": BANNER_SCENES},
            )
        )
        .mappings()
        .all()
    )
    if not frames:
        raise InvalidStoryboard(
            refusal("storyboard.banner_needs_frames", principal.locale),
            code="storyboard.banner_needs_frames",
        )

    now = datetime.now(UTC)
    plan, reservation = await reserve_storyboard(
        session, principal.tenant_id, now, locale=principal.locale, user_id=principal.user_id
    )
    async with reservations.holding(session, reservation, kind=STORYBOARD):
        model = await served_model_for(session, SURFACE, plan)
        extra = (
            await session.execute(
                text("SELECT logline, banner_storage_key FROM projects WHERE id = :p"),
                {"p": project_id},
            )
        ).one()
        prompt = build_banner_prompt(
            title=project["title"],
            logline=extra.logline,
            scenes=[f["description"] for f in frames],
            locations=[f["location"] for f in frames if f["location"]],
        )

        settings = get_settings()
        sketch = await draw(
            prompt,
            api_key=settings.gemini_api_key,
            model=model.served,
            fallback_model=model.fallback,
            gateway=await gateway_route(request.app, principal.tenant_id),
        )
        if sketch.withdrawn:
            raise ModelWithdrawn(
                sketch.error or WITHDRAWN_NOTICE, retired=model.served, substitute=model.fallback
            )
        if not sketch.ok:
            raise InvalidStoryboard(
                sketch.error or refusal("storyboard.banner_failed", principal.locale),
                code="storyboard.banner_failed",
            )

        store = get_storage(
            settings.storage_backend,
            local_dir=settings.storage_local_dir,
            gcs_bucket=settings.gcs_bucket,
        )
        # A fresh name per drawing, so a cached old banner can never be served for
        # the new one; the previous object is deleted after the commit.
        key = build_key(
            principal.tenant_id, KIND_STORYBOARD, f"banner-{project_id}-{uuid.uuid4().hex[:8]}.jpg"
        )
        await store.put(key, sketch.image, sketch.content_type)
        drawn_with = sketch.model or model.served
        await session.execute(
            text(
                """
                UPDATE projects SET banner_storage_key = :k, banner_size_bytes = :b,
                       banner_generated_at = now(), banner_model = :m
                 WHERE id = :p AND tenant_id = :t
                """
            ),
            {
                "k": key,
                "b": len(sketch.image),
                "m": drawn_with,
                "p": project_id,
                "t": principal.tenant_id,
            },
        )
        await record_usage(
            session,
            principal.tenant_id,
            STORYBOARD,
            project_id,
            model=drawn_with,
            usage=sketch.usage,
            gateway_cost=sketch.gateway_cost,
        )
        await reservations.settle(session, reservation)
        await session.commit()

    previous = extra.banner_storage_key
    if previous and previous != key:
        try:
            await store.delete(previous)
        except Exception:
            log_orphan(previous)
    return BannerOut(project_id=project_id, generated_at=now, model=drawn_with)


@router.get("/projects/{project_id}/storyboard/banner")
async def banner_bytes(
    project_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> Response:
    """The banner, through the SAME watermark gate as the sketches (#66)."""
    key = (
        await session.execute(
            text("SELECT banner_storage_key FROM projects WHERE id = :p AND tenant_id = :t"),
            {"p": project_id, "t": principal.tenant_id},
        )
    ).scalar_one_or_none()
    if not key:
        raise NotFoundError("Banner", str(project_id))
    settings = get_settings()
    store = get_storage(
        settings.storage_backend,
        local_dir=settings.storage_local_dir,
        gcs_bucket=settings.gcs_bucket,
    )
    data = await store.get(key)
    if not limits_for(await get_plan(session, principal.tenant_id)).unbranded_storyboards:
        try:
            data = stamp(data)
        except Exception:
            log_watermark_failure(key)
            raise StoryboardUnavailable(
                refusal("storyboard.banner_not_ready", principal.locale),
                code="storyboard.banner_not_ready",
            ) from None
    return Response(
        content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"}
    )


@router.get("/storyboard/{frame_id}/sketch")
async def sketch_bytes(
    frame_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> Response:
    """The image, watermarked if the plan does not remove it (issue #66).

    **This route TAKES NOT ONE PARAMETER, and that is on purpose.** What decides
    whether the frame carries a mark is `entitlements.Limits.unbranded_storyboards`
    read off the tenant's plan, and there is no way of expressing the opposite in
    the request: no query, no header, no body. A pricing lever that switches off
    by changing the URL is not a lever, so the absence of a parameter is the
    feature. `apps/api/tests/test_storyboard_watermark.py` pins it by calling with
    the parameters somebody would think of.

    And it is the ONLY door to the bytes: the board, the frame's detail view and
    the download all go through here (the web is only a proxy), so there is no
    second path that forgets to stamp it.
    """
    key = (
        await session.execute(
            text("SELECT sketch_storage_key FROM storyboard_frames WHERE id = :id"),
            {"id": frame_id},
        )
    ).scalar_one_or_none()
    if not key:
        raise NotFoundError("Boceto", str(frame_id))

    settings = get_settings()
    store = get_storage(
        settings.storage_backend,
        local_dir=settings.storage_local_dir,
        gcs_bucket=settings.gcs_bucket,
    )
    data = await store.get(key)

    if not limits_for(await get_plan(session, principal.tenant_id)).unbranded_storyboards:
        try:
            data = stamp(data)
        except Exception:
            # Fail CLOSED. Returning the image unmarked would be the only way
            # for this gate to be escaped without leaving a trace, and the file is
            # ours: `generate_sketch` wrote it and nobody else can upload
            # sketches, so getting here is an incident, not a normal case.
            log_watermark_failure(key)
            raise StoryboardUnavailable(
                refusal("storyboard.sketch_not_ready", principal.locale),
                code="storyboard.sketch_not_ready",
            ) from None

    # No long cache: regenerating reuses the SAME key, so a year of immutability
    # would show the old sketch for ever. That is the difference with the spot
    # photos, whose key carries a fresh uuid on every upload. And since #66 there
    # is a second reason for it to be short and `private`: the answer depends on
    # the PLAN, so a shared or long cache would serve the marked frame to somebody
    # who has just upgraded — or the other way round.
    return Response(
        content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=60"}
    )


def log_watermark_failure(key: str) -> None:
    import structlog

    structlog.get_logger().exception("storyboard_watermark_failed", storage_key=key)
