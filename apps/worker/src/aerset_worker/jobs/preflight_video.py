# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Rodando»: the worker READS the pre-flight video, and forgets it after 30 days (#370).

The API stores the clip a crew recorded around the take-off point and rings
`LISTEN preflight_video`; this takes the row, asks Gemini to read the clip
(`aerset_domain.preflight_video` writes the prompt and the schema, and the
parser decides what may be shown), writes the reading back and the cost into
`usage_events`. A second, daily job retires the clips past their 30 days.

## The FOURTH queue, and the shape is the third's

A doorbell (`doorbell.listen`, transactional `pg_notify` from the API) as the
mechanism and a sweep every `QUEUE_SWEEP_S` as the net, the shape the catalogue's
3D models took (#273). A pilot IS waiting — the screen says «Analizando el
vídeo…» — so the doorbell matters; the checklist does not wait for it.

## Only the CLAIM, the FINISH and the EXPIRY cross a studio

`preflight_videos` is `FORCE` and this worker connects as the owner: a plain
`SELECT` here is zero rows and no error. The three `app_platform_*` doors of
migration 0156 cross; everything after the claim — the shoot's checklist, the
`usage_events` row — is read and written as the TENANT, because the row names its
studio (`history_export`'s reasoning, word for word).

## The model is CHOSEN BY THE API and carried on the row

The worker cannot resolve a plan's model (`served_model_for` lives in the API, and
the panel's choice is per plan and per surface); the upload resolved it and wrote
it in `model`. So a reading is billed at the model that was asked for — and
`record_usage`'s rule holds: the row is priced with the model that ANSWERED
(`model_version`, folded by `costs.dated_snapshot_base`), never with a guess.

## The video goes to Gemini INLINE

≤ 48 MiB, under the inline limit of the vendor's video-understanding page (read
2026-10-01). No Files API: an uploaded file lives two days on the vendor's side
whether we delete it or not, and inline bytes live as long as the request. At
`MEDIA_RESOLUTION_HIGH` (280 tokens a frame): a power line is a few pixels.

## Degradation: a failure is a ROW, never a raised pass

No key → `failed` with `preflight_video.not_configured` and no call. The vendor
fails → `reading_failed`. The answer is not the schema → `unreadable_answer`, and
the money spent on it is STILL counted (`preflight_video_unread`, priced, not on
the quota: the rule of `agent_empty_turn`). A clip that vanished → `video_gone`.
None of them raises: the next row is somebody else's take-off.

## What is never logged

Nothing the model wrote and nothing the clip shows: ids, sizes, tokens, timing.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain import costs, live_socket
from aerset_domain import preflight_video as pv
from aerset_domain.ai_gateway import GatewayCost, GatewayRoute, cost_of_sdk_response
from aerset_domain.ai_gateway_keys import GatewayUnavailable
from aerset_domain.checklists import house_label
from aerset_domain.entitlements import limits_for
from aerset_domain.enums import Plan
from aerset_domain.persistence.storage import ObjetoAusente, get_storage
from aerset_worker.gateway import route_for
from aerset_worker.settings import get_settings

log = structlog.get_logger(__name__)

_CLAIM = "SELECT * FROM app_platform_claim_preflight_video()"
_FINISH = (
    "SELECT app_platform_finish_preflight_video(:id, :status, :error_code, CAST(:reading AS jsonb))"
)
_EXPIRE = "SELECT * FROM app_platform_expire_preflight_videos()"

#: Clips one pass reads. Each is one model call of ~10-30 s; two keeps a pass
#: short and the next row is picked up by the next ring or the sweep.
MAX_READINGS_PER_RUN = 2

#: The money spent on an answer the parser could not use (see the header).
UNREAD_KIND = "preflight_video_unread"


@dataclass(frozen=True)
class ModelAnswer:
    text: str
    usage: costs.TokenUsage
    #: The model that ANSWERED (it can differ from the one asked for).
    model: str
    #: What the AI gateway said the call cost (None on the direct backend).
    gateway_cost: GatewayCost | None = None


Reader = Callable[..., Awaitable[ModelAnswer]]


async def gemini_reader(
    model: str,
    data: bytes,
    media_type: str,
    prompt: str,
    gateway: GatewayRoute | None = None,
) -> ModelAnswer:
    """ONE call to Gemini with the clip inline. The only place that names the SDK."""
    from google.genai import types

    from aerset_domain.gemini_sdk import gemini_client

    client = gemini_client(get_settings().gemini_api_key, gateway=gateway)
    response = await client.aio.models.generate_content(
        model=gateway.model(model) if gateway else model,
        contents=[types.Part.from_bytes(data=data, mime_type=media_type), prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_json_schema=pv.RESPONSE_SCHEMA,
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH,
            temperature=0.2,
            # No tools: the SDK's automatic function calling stays off (and quiet).
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        ),
    )
    return ModelAnswer(
        text=response.text or "",
        usage=costs.usage_from_gemini(response.usage_metadata),
        model=costs.dated_snapshot_base(getattr(response, "model_version", None) or model),
        gateway_cost=cost_of_sdk_response(response) if gateway else None,
    )


#: The seam the tests replace. A module attribute and not a default argument, so a
#: test can swap it under the scheduler's own call.
_reader: Reader = gemini_reader


def _store():
    settings = get_settings()
    return get_storage(
        settings.storage_backend,
        local_dir=settings.storage_local_dir,
        gcs_bucket=settings.gcs_bucket,
    )


async def _ring_shoot(session, row) -> None:
    """Every live socket of the clip's shoot re-reads its videos (ADR-059).

    In the CALLER's transaction, like every doorbell here: delivered if and only if
    the reading commits. The shoot is read through the session's own row under the
    studio's context (`shoot_sessions` is FORCEd and this process is the owner), and
    a failure is a line, never the reading's — a socket that misses this ring reads
    the clip on its next resync.
    """
    if row is None:
        return
    try:
        async with session.begin_nested():
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": row["tenant_id"]}
            )
            shoot = (
                await session.execute(
                    text("SELECT shoot_id FROM shoot_sessions WHERE id = :s AND tenant_id = :t"),
                    {"s": str(row["session_id"]), "t": row["tenant_id"]},
                )
            ).scalar_one_or_none()
            if shoot is not None:
                await session.execute(
                    text("SELECT pg_notify(:channel, :payload)"),
                    {
                        "channel": live_socket.NOTIFY_CHANNEL,
                        "payload": live_socket.payload(shoot, "video"),
                    },
                )
    except Exception:
        log.exception("preflight_video_socket_bell_not_rung", video=str(row["id"]))


async def _finish(
    factory, video_id, status: str, *, error: str | None = None, reading=None, row=None
):
    async with factory() as session:
        await session.execute(
            text(_FINISH),
            {
                "id": video_id,
                "status": status,
                "error_code": error,
                "reading": json.dumps(reading) if reading is not None else None,
            },
        )
        await _ring_shoot(session, row)
        await session.commit()


async def _lines(session, tenant_id: str, session_id, locale) -> list[pv.ChecklistLine]:
    """The shoot's operational checklist as the model may see it: refs and words."""
    rows = (
        (
            await session.execute(
                text(
                    "SELECT c.id, c.item_key, c.label FROM checklist_items c "
                    "JOIN shoot_sessions s ON s.shoot_id = c.shoot_id AND s.tenant_id = c.tenant_id "
                    "WHERE s.id = :s AND c.tenant_id = :t AND c.origin = 'OPERATIONAL' "
                    "ORDER BY c.sort, c.id"
                ),
                {"s": str(session_id), "t": tenant_id},
            )
        )
        .mappings()
        .all()
    )
    return [
        pv.ChecklistLine(
            ref=r["item_key"] or str(r["id"]),
            label=house_label(r["item_key"], locale) or r["label"],
        )
        for r in rows
    ]


def _usage_row(tenant_id: str, kind: str, video_id, answer: ModelAnswer) -> dict[str, Any]:
    """`record_usage`'s columns, priced by the domain (the worker has no `tenancy`)."""
    price = costs.price_for(answer.model)
    cost = costs.cost_nanoeuros(answer.model, answer.usage)
    prices: dict[str, Any] = {
        "input_per_million_usd": price.input_per_million_usd,
        "output_per_million_usd": price.output_per_million_usd,
        "usd_to_eur": price.eur_rate,
        "cached_input_ratio": price.cached_input_ratio,
        "reviewed_at": costs.PRICES_REVIEWED_AT,
    }
    gc = answer.gateway_cost
    if gc is not None and gc.usd is not None:
        nano = gc.usd * costs.USD_TO_EUR * costs.NANO
        whole = int(nano)
        cost = whole + (1 if nano > whole else 0)
        prices |= {"source": "litellm", "cost_usd": gc.usd, "call_id": gc.call_id}
    elif gc is not None:
        prices["source"] = "tokens"
    return {
        "t": tenant_id,
        "kind": kind,
        "ref": str(video_id),
        "model": answer.model,
        "input": answer.usage.input_tokens,
        "output": answer.usage.output_tokens,
        "reasoning": answer.usage.reasoning_tokens,
        "cost": cost,
        "prices": json.dumps(prices),
    }


_USAGE = (
    "INSERT INTO usage_events (tenant_id, kind, ref_id, model, input_tokens, output_tokens, "
    "reasoning_tokens, cost_nanoeuros, unit_prices) VALUES (:t, :kind, CAST(:ref AS uuid), "
    ":model, :input, :output, :reasoning, :cost, CAST(:prices AS jsonb))"
)


_BIND = "SELECT set_config('app.tenant_id', :t, true)"


async def _hold_quota(factory, row) -> uuid.UUID | None:
    """The assistant's quota, checked AGAIN before a cent is spent (issue #543).

    The upload reserved the clip's units, and the reservation rides on the row. It is
    still good when it is `pending` and has not expired — nothing to do. When it is
    gone (the clip waited longer than `RESERVATION_TTL_S`, or a row from before the
    reservations has none) the quota is reserved here, atomically, exactly as the API
    does; and when the studio has meanwhile spent its month on other things the clip is
    NOT read: `None`.
    """
    tenant = row["tenant_id"]
    async with factory() as session:
        await session.execute(text(_BIND), {"t": tenant})
        held = (
            await session.execute(
                text(
                    "SELECT r.id FROM preflight_videos v JOIN quota_reservations r "
                    "ON r.id = v.reservation_id AND r.tenant_id = v.tenant_id "
                    "WHERE v.id = :v AND v.tenant_id = :t AND r.state = 'pending' "
                    "AND r.expires_at > now()"
                ),
                {"v": row["id"], "t": tenant},
            )
        ).scalar_one_or_none()
        if held is not None:
            return held
        plan = (
            await session.execute(
                text("SELECT plan FROM tenant_settings WHERE tenant_id = :t"), {"t": tenant}
            )
        ).scalar_one_or_none()
        cap = limits_for(Plan(plan)).agent_queries_per_month if plan else 0
        now = datetime.now(UTC)
        got = (
            await session.execute(
                text(
                    "SELECT id, outcome FROM app_reserve_quota(:t, 'agent_query', "
                    "CAST(:w AS jsonb), :u, :cap, :since, :ttl, 'platform', NULL, 0, NULL)"
                ),
                {
                    "t": tenant,
                    "w": json.dumps(
                        {"agent_query": 1, pv.USAGE_KIND: pv.ASSISTANT_QUERIES_PER_READING}
                    ),
                    "u": pv.ASSISTANT_QUERIES_PER_READING,
                    "cap": cap,
                    "since": datetime(now.year, now.month, 1, tzinfo=UTC),
                    "ttl": pv.RESERVATION_TTL_S,
                },
            )
        ).one()
        if got.outcome != "ok":
            await session.commit()
            return None
        await session.execute(
            text(
                "UPDATE preflight_videos SET reservation_id = :r WHERE id = :v AND tenant_id = :t"
            ),
            {"r": got.id, "v": row["id"], "t": tenant},
        )
        await session.commit()
        return got.id


async def _reservation_of(factory, row) -> uuid.UUID | None:
    """The row's reservation, for the guard of last resort (which has lost the local)."""
    try:
        async with factory() as session:
            await session.execute(text(_BIND), {"t": row["tenant_id"]})
            return (
                await session.execute(
                    text(
                        "SELECT reservation_id FROM preflight_videos WHERE id = :v AND tenant_id = :t"
                    ),
                    {"v": row["id"], "t": row["tenant_id"]},
                )
            ).scalar_one_or_none()
    except Exception:
        return None


async def _release_quota(factory, row, reservation_id) -> None:
    """Give the clip's units back: the model was not paid for. Idempotent."""
    if reservation_id is None:
        return
    try:
        async with factory() as session:
            await session.execute(text(_BIND), {"t": row["tenant_id"]})
            await session.execute(text("SELECT app_refund_quota(:r)"), {"r": reservation_id})
            await session.commit()
    except Exception:
        log.exception("preflight_video_refund_failed", video=str(row["id"]))


async def _read_one(factory, row, *, store) -> str:
    """Read ONE claimed clip; its outcome is the row's status, returned."""
    video_id = row["id"]
    tenant_id = row["tenant_id"]
    settings = get_settings()
    reservation = await _hold_quota(factory, row)
    if reservation is None:
        await _finish(factory, video_id, "failed", error="preflight_video.quota_exhausted", row=row)
        log.warning("preflight_video_quota_exhausted", video=str(video_id), tenant=tenant_id)
        return "failed"
    gateway = None
    if settings.ai_backend == "litellm" and _reader is gemini_reader:
        try:
            gateway = await route_for(factory, tenant_id)
        except GatewayUnavailable:
            await _release_quota(factory, row, reservation)
            await _finish(
                factory, video_id, "failed", error="preflight_video.not_configured", row=row
            )
            log.error("preflight_video_gateway_unavailable", video=str(video_id))
            return "failed"
    if not settings.gemini_api_key and gateway is None and _reader is gemini_reader:
        await _release_quota(factory, row, reservation)
        await _finish(factory, video_id, "failed", error="preflight_video.not_configured", row=row)
        log.warning("preflight_video_not_configured", video=str(video_id))
        return "failed"
    try:
        data = await store.get(row["video_key"])
    except ObjetoAusente:
        await _release_quota(factory, row, reservation)
        await _finish(factory, video_id, "failed", error="preflight_video.video_gone", row=row)
        log.error(
            "preflight_video_ghost", store="documents", kind="preflight_video", video=str(video_id)
        )
        return "failed"

    async with factory() as session:
        await session.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
        )
        lines = await _lines(session, tenant_id, row["session_id"], row["locale"])
    prompt = pv.build_prompt(row["locale"], lines, row["duration_ms"])

    started = time.monotonic()
    try:
        if gateway is not None:
            answer = await _reader(row["model"], data, row["content_type"], prompt, gateway=gateway)
        else:
            answer = await _reader(row["model"], data, row["content_type"], prompt)
    except Exception as exc:
        await _release_quota(factory, row, reservation)
        await _finish(factory, video_id, "failed", error="preflight_video.reading_failed", row=row)
        log.error(
            "preflight_video_reading_failed",
            video=str(video_id),
            model=row["model"],
            error=type(exc).__name__,
            ms=int((time.monotonic() - started) * 1000),
        )
        return "failed"

    try:
        reading = pv.parse_reading(answer.text, lines, row["duration_ms"])
    except pv.UnreadableReading:
        reading = None

    async with factory() as session:
        await session.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
        )
        kind = pv.USAGE_KIND if reading is not None else UNREAD_KIND
        await session.execute(text(_USAGE), _usage_row(tenant_id, kind, video_id, answer))
        # The reservation becomes the row above, in THIS transaction (#543).
        await session.execute(text("SELECT app_settle_quota(:r)"), {"r": reservation})
        await session.execute(
            text(_FINISH),
            {
                "id": video_id,
                "status": "done" if reading is not None else "failed",
                "error_code": None if reading is not None else "preflight_video.unreadable_answer",
                "reading": json.dumps(reading.to_json()) if reading is not None else None,
            },
        )
        await _ring_shoot(session, row)
        await session.commit()

    log.info(
        "preflight_video_read",
        video=str(video_id),
        model=answer.model,
        ms=int((time.monotonic() - started) * 1000),
        input_tokens=answer.usage.input_tokens,
        output_tokens=answer.usage.output_tokens,
        reasoning_tokens=answer.usage.reasoning_tokens,
        cost_nanoeuros=costs.cost_nanoeuros(answer.model, answer.usage),
        observations=len(reading.observations) if reading else 0,
        proposals=len(reading.proposals) if reading else 0,
        withheld=reading.withheld if reading else 0,
        readable=reading is not None,
    )
    return "done" if reading is not None else "failed"


async def read_preflight_videos(factory: async_sessionmaker) -> dict[str, int]:
    """Claim and read up to `MAX_READINGS_PER_RUN` clips. Never raises for a row."""
    result = {"done": 0, "failed": 0}
    store = _store()
    for _ in range(MAX_READINGS_PER_RUN):
        async with factory() as session:
            row = (await session.execute(text(_CLAIM))).mappings().first()
            await session.commit()
        if row is None:
            break
        try:
            outcome = await _read_one(factory, row, store=store)
        except Exception:
            # The guard of last resort: a bug here must close THIS row, not the pass.
            log.exception("preflight_video_pass_failed", video=str(row["id"]))
            await _release_quota(factory, row, await _reservation_of(factory, row))
            await _finish(
                factory, row["id"], "failed", error="preflight_video.reading_failed", row=row
            )
            outcome = "failed"
        result[outcome] += 1
    return result


async def sweep_expired_videos(factory: async_sessionmaker) -> dict[str, int]:
    """The 30-day retention, executed: rows first (in the door), COMMIT, then the bucket."""
    async with factory() as session:
        gone = (await session.execute(text(_EXPIRE))).mappings().all()
        await session.commit()
    store = _store()
    deleted = orphaned = 0
    for row in gone:
        try:
            await store.delete(row["video_key"])
            deleted += 1
        except Exception:
            orphaned += 1
            log.exception(
                "preflight_video_orphan",
                store="documents",
                kind="preflight_video",
                video=str(row["video_id"]),
            )
    result = {
        "expired": len(gone),
        "deleted": deleted,
        "orphaned": orphaned,
        "retention_days": pv.VIDEO_RETENTION_DAYS,
    }
    log.info("preflight_video_retention_done", **result)
    return result
