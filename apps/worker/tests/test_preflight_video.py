# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker READS the pre-flight video and forgets it at 30 days (#370, 0156).

Against a real Postgres, the queue in a schema of its own (`private_queue_factory`:
the claim spans every studio, so a stranger's row would be visible otherwise) and
the studios, shoots, sessions and checklists in `public`, removed by id. The model
is the module's `_reader` seam, replaced by a recorded answer: no network, no key.

What is pinned:

- a clip is claimed, read, and its row closed `done` with the PARSED reading — a
  verdict sentence withheld and counted, a line nobody offered dropped;
- the `usage_events` row is written AS THE TENANT with the model that answered,
  its tokens and its price, and nothing is ticked;
- every failure is a row with its key, never a raised pass: the vendor fails, the
  answer is not the schema (and that money is STILL counted, apart), the clip is
  gone, there is no key;
- the 30-day retention: the key is blanked in the door, the object deleted after,
  a clip that expired unread is closed `video_gone`.
"""

from __future__ import annotations

import json
import uuid

import pytest
from aerset_worker.jobs import preflight_video as job
from sqlalchemy import text

from aerset_domain import costs
from aerset_domain import preflight_video as pv
from aerset_domain.persistence.storage import LocalStorage, ObjetoAusente
from tests.conftest import private_queue_factory

pytestmark = pytest.mark.asyncio

ANSWER = {
    "observations": [
        {
            "category": "power_line",
            "seen": "En el vídeo se ve un tendido eléctrico al norte",
            "where": "a unos 40 m",
            "at_s": 7,
            "confidence": "high",
        },
        {"category": "takeoff_surface", "seen": "Zona segura para despegar", "confidence": "high"},
    ],
    "proposals": [
        {"ref": "preflight.around.hazards", "reason": "En el vídeo se ve el tendido."},
        {"ref": "preflight.made.up", "reason": "Una línea que no se ofreció."},
    ],
}
USAGE = costs.TokenUsage(input_tokens=9_700, output_tokens=1_200, reasoning_tokens=900)


def answering(text_: str | None = None, *, model: str = "gemini-3.6-flash", raises=None):
    calls: list[dict] = []

    async def reader(m, data, media_type, prompt):
        calls.append({"model": m, "bytes": len(data), "type": media_type, "prompt": prompt})
        if raises is not None:
            raise raises
        return job.ModelAnswer(
            text=json.dumps(ANSWER) if text_ is None else text_, usage=USAGE, model=model
        )

    reader.calls = calls
    return reader


@pytest.fixture
async def queue(monkeypatch, tmp_path):
    store = LocalStorage(str(tmp_path))
    monkeypatch.setattr(job, "_store", lambda: store)
    async with private_queue_factory(
        prefix="pfv",
        tables=("preflight_videos", "preflight_video_frames"),
        doors=(
            "app_platform_claim_preflight_video",
            "app_platform_finish_preflight_video",
            "app_platform_expire_preflight_videos",
        ),
        probes=("SELECT 1 FROM preflight_videos LIMIT 1",),
        reason="migration 0156 is not applied",
    ) as owned:
        owned.store = store
        yield owned


async def a_queued_clip(owned, *, expires_in: str = "30 days", key: bool = True) -> dict:
    tenant = owned.studio(f"pfv-{uuid.uuid4().hex[:10]}")
    ids = {k: str(uuid.uuid4()) for k in ("project", "location", "shoot", "session", "video")}
    item = str(uuid.uuid4())
    video_key = f"{tenant}/preflight-video/{uuid.uuid4()}.mp4"
    async with owned() as s:
        await s.execute(
            text('INSERT INTO "organization"(id,name,slug) VALUES (:t,:t,:t)'), {"t": tenant}
        )
        await s.execute(
            text("INSERT INTO tenant_settings(tenant_id, plan) VALUES (:t, 'FREE')"), {"t": tenant}
        )
        await s.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await s.execute(
            text(
                "INSERT INTO projects(id, tenant_id, title, slug, status) "
                "VALUES (:id, :t, 'p', :slug, 'SHOOT')"
            ),
            {"id": ids["project"], "t": tenant, "slug": ids["project"]},
        )
        await s.execute(
            text(
                "INSERT INTO locations(id, tenant_id, name, environment, lat, lon) "
                "VALUES (:id, :t, 'l', 'RURAL', 43.4, -4.0)"
            ),
            {"id": ids["location"], "t": tenant},
        )
        await s.execute(
            text(
                "INSERT INTO shoots(id, tenant_id, project_id, location_id, scheduled_date, "
                "status) VALUES (:id, :t, :p, :l, CURRENT_DATE, 'PLANNED')"
            ),
            {"id": ids["shoot"], "t": tenant, "p": ids["project"], "l": ids["location"]},
        )
        await s.execute(
            text(
                "INSERT INTO checklist_items (id, tenant_id, shoot_id, label, section, state, "
                "sort, origin, backing, item_key) VALUES (:id, :t, :s, 'x', 'S', 'TODO', 1, "
                "'OPERATIONAL', 'OPERATIONAL', 'preflight.around.hazards')"
            ),
            {"id": item, "t": tenant, "s": ids["shoot"]},
        )
        await s.execute(
            text("INSERT INTO shoot_sessions (id, tenant_id, shoot_id) VALUES (:id, :t, :s)"),
            {"id": ids["session"], "t": tenant, "s": ids["shoot"]},
        )
        await s.execute(
            text(
                "INSERT INTO preflight_videos (id, tenant_id, session_id, locale, model, "
                "video_key, video_bytes, content_type, duration_ms, video_expires_at) "
                "VALUES (:id, :t, :s, 'es', 'gemini-3.6-flash', :key, 64, 'video/mp4', 12000, "
                f"now() + interval '{expires_in}')"
            ),
            {"id": ids["video"], "t": tenant, "s": ids["session"], "key": video_key},
        )
        await s.commit()
    if key:
        await owned.store.put(video_key, b"\0" * 64, "video/mp4")
    return {"tenant": tenant, "key": video_key, "item": item, **ids}


async def _row(owned, video_id: str) -> dict:
    async with owned() as s:
        await s.execute(text("SELECT set_config('app.platform', 'on', true)"))
        return dict(
            (
                await s.execute(
                    text(
                        "SELECT status, error_code, reading, video_key, video_deleted_at "
                        "FROM preflight_videos WHERE id = :id"
                    ),
                    {"id": video_id},
                )
            )
            .mappings()
            .one()
        )


async def _usage(owned, tenant: str) -> list[dict]:
    async with owned() as s:
        await s.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        return [
            dict(r)
            for r in (
                await s.execute(
                    text(
                        "SELECT kind, model, input_tokens, output_tokens, reasoning_tokens, "
                        "cost_nanoeuros FROM usage_events WHERE tenant_id = :t"
                    ),
                    {"t": tenant},
                )
            ).mappings()
        ]


async def test_a_clip_is_read_and_its_reading_is_what_may_be_shown(queue, monkeypatch):
    clip = await a_queued_clip(queue)
    reader = answering()
    monkeypatch.setattr(job, "_reader", reader)

    assert await job.read_preflight_videos(queue) == {"done": 1, "failed": 0}

    (call,) = reader.calls
    assert call["model"] == "gemini-3.6-flash" and call["type"] == "video/mp4"
    assert "`preflight.around.hazards`" in call["prompt"], "the shoot's lines are offered"
    row = await _row(queue, clip["video"])
    assert row["status"] == "done"
    reading = pv.Reading.from_json(row["reading"])
    assert [o.category for o in reading.observations] == ["power_line"]
    assert reading.withheld == 1, "«Zona segura para despegar» is a verdict"
    assert [p.ref for p in reading.proposals] == ["preflight.around.hazards"]
    assert reading.unknown_refs == 1
    (usage,) = await _usage(queue, clip["tenant"])
    assert usage["kind"] == pv.USAGE_KIND and usage["model"] == "gemini-3.6-flash"
    assert usage["input_tokens"] == 9_700 and usage["reasoning_tokens"] == 900
    assert usage["cost_nanoeuros"] == costs.cost_nanoeuros("gemini-3.6-flash", USAGE)
    async with queue() as s:
        await s.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": clip["tenant"]})
        state = (
            await s.execute(
                text("SELECT state FROM checklist_items WHERE id = :i"), {"i": clip["item"]}
            )
        ).scalar_one()
    assert state == "TODO", "the model proposes; it never ticks"


@pytest.mark.parametrize(
    ("reader", "code", "unread"),
    [
        (answering(raises=RuntimeError("503")), "preflight_video.reading_failed", False),
        (answering("this is not json"), "preflight_video.unreadable_answer", True),
    ],
)
async def test_a_failure_is_a_row_with_its_key(queue, monkeypatch, reader, code, unread):
    clip = await a_queued_clip(queue)
    monkeypatch.setattr(job, "_reader", reader)
    assert await job.read_preflight_videos(queue) == {"done": 0, "failed": 1}
    row = await _row(queue, clip["video"])
    assert (row["status"], row["error_code"], row["reading"]) == ("failed", code, None)
    usage = await _usage(queue, clip["tenant"])
    if unread:
        assert [u["kind"] for u in usage] == [job.UNREAD_KIND], "money spent is still counted"
    else:
        assert usage == []


async def test_a_clip_that_vanished_is_closed_video_gone(queue, monkeypatch):
    clip = await a_queued_clip(queue, key=False)
    monkeypatch.setattr(job, "_reader", answering())
    await job.read_preflight_videos(queue)
    row = await _row(queue, clip["video"])
    assert (row["status"], row["error_code"]) == ("failed", "preflight_video.video_gone")


async def test_without_a_key_nothing_is_called(queue, monkeypatch):
    clip = await a_queued_clip(queue)
    monkeypatch.setattr(job, "_reader", job.gemini_reader)
    monkeypatch.setattr(job.get_settings(), "gemini_api_key", "")
    await job.read_preflight_videos(queue)
    row = await _row(queue, clip["video"])
    assert (row["status"], row["error_code"]) == ("failed", "preflight_video.not_configured")


async def test_the_retention_blanks_the_key_then_deletes_the_object(queue, monkeypatch):
    read = await a_queued_clip(queue, expires_in="-1 minute")
    monkeypatch.setattr(job, "_reader", answering())
    # One clip read before it expired, one still queued when it did, one fresh.
    async with queue() as s:
        await s.execute(
            text(
                "SELECT app_platform_finish_preflight_video(:id, 'done', NULL, CAST(:r AS jsonb))"
            ),
            {"id": read["video"], "r": json.dumps(pv.Reading().to_json())},
        )
        await s.commit()
    unread = await a_queued_clip(queue, expires_in="-1 minute")
    fresh = await a_queued_clip(queue)

    result = await job.sweep_expired_videos(queue)
    assert result["expired"] == 2 and result["deleted"] == 2
    assert result["retention_days"] == pv.VIDEO_RETENTION_DAYS == 30
    for clip in (read, unread):
        row = await _row(queue, clip["video"])
        assert row["video_key"] is None and row["video_deleted_at"] is not None
        with pytest.raises(ObjetoAusente):
            await queue.store.get(clip["key"])
    assert (await _row(queue, read["video"]))["status"] == "done", "the reading stays"
    gone = await _row(queue, unread["video"])
    assert (gone["status"], gone["error_code"]) == ("failed", "preflight_video.video_gone")
    assert (await _row(queue, fresh["video"]))["video_key"] == fresh["key"]
    assert await queue.store.get(fresh["key"])


async def test_a_reading_rings_every_live_socket_of_its_shoot(queue, monkeypatch):
    """ADR-059: the worker's reading reaches the screens the moment it is written.

    The bell rides the SAME transaction as the reading (`_ring_shoot` in `_read_one`'s
    last write), so a socket is told if and only if the row committed; its payload names
    the shoot and the topic and nothing else.
    """
    import asyncio

    import asyncpg

    from aerset_domain import live_socket
    from tests.conftest import URL as ADMIN_URL

    clip = await a_queued_clip(queue)
    monkeypatch.setattr(job, "_reader", answering())
    heard: list[str] = []
    listener = await asyncpg.connect(ADMIN_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        await listener.add_listener(
            live_socket.NOTIFY_CHANNEL, lambda _c, _p, _ch, payload: heard.append(payload)
        )
        assert await job.read_preflight_videos(queue) == {"done": 1, "failed": 0}
        for _ in range(50):
            if heard:
                break
            await asyncio.sleep(0.02)
    finally:
        await listener.close()
    assert heard == [live_socket.payload(clip["shoot"], "video")]
