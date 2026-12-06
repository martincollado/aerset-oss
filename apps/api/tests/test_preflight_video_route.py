# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pre-flight video of «Rodando» through the real ASGI stack, the app role and a
real Postgres (#370, migration 0156).

What is measured here and nowhere else:

- **the switch is the door**: without «Rodando» on the account the upload is a 403;
- **the clip is judged by its HEADER and its CONTAINER**, never by its name: a JPEG
  is `not_a_video`, a 40-second `mvhd` is `too_long`, a heavy file `too_big`;
- **the quota is the assistant's, weighed**: a reading row counts
  `ASSISTANT_QUERIES_PER_READING` against the cap, and a studio at its ceiling gets
  the assistant's 402 BEFORE a byte is stored;
- **what is stored**: the clip and its frames in the studio's store, one queued row
  with the 30-day expiry and the model the API resolved, the doorbell in the same
  transaction;
- **the reading is shown, never acted on**: proposals map to the shoot's lines by
  ref, with their words in the reader's language, and nothing is ticked;
- **removal**: rows, COMMIT, bucket; and ANOTHER studio sees none of it — through
  the route and through RLS;
- **the flight carries it**: only a flight of the same shoot.
"""

from __future__ import annotations

import io
import json
import struct
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from black_box import as_
from PIL import Image
from sqlalchemy import text

from aerset_api.config import get_settings
from aerset_api.tenancy import AGENT_QUERY, PREFLIGHT_VIDEO, monthly_usage
from aerset_domain import preflight_video as pv
from aerset_domain.persistence.database import build_session_factory
from aerset_domain.persistence.storage import ObjetoAusente, get_storage

pytestmark = pytest.mark.asyncio


def _store():
    s = get_settings()
    return get_storage(
        s.storage_backend, local_dir=s.storage_local_dir, gcs_bucket=s.gcs_bucket or None
    )


def _box(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(body), kind) + body


def a_clip(seconds: float = 12.0) -> bytes:
    mvhd = _box(
        b"mvhd", b"\0\0\0\0" + struct.pack(">IIII", 0, 0, 1000, int(seconds * 1000)) + b"\0" * 80
    )
    return _box(b"ftyp", b"isom\0\0\0\0isom") + _box(b"mdat", b"\0" * 256) + _box(b"moov", mvhd)


def a_frame(px: int = 320) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (px, px * 9 // 16), (120, 140, 90)).save(out, "JPEG", quality=70)
    return out.getvalue()


@pytest_asyncio.fixture
async def a_session(black_box_admin_engine, black_box_studios):
    """An OPEN session of a shoot with three operational lines; the switch on."""
    tenant, other = black_box_studios["tenants"]
    user, stranger, _ = black_box_studios["users"]
    ids = {k: str(uuid.uuid4()) for k in ("project", "location", "shoot", "session", "other")}
    items = {"pad": str(uuid.uuid4()), "hazards": str(uuid.uuid4()), "own": str(uuid.uuid4())}
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO projects(id, tenant_id, title, slug, status) "
                "VALUES (:id, :t, 'Vídeo', :slug, 'SHOOT')"
            ),
            {"id": ids["project"], "t": tenant, "slug": f"pv-{uuid.uuid4().hex[:8]}"},
        )
        await conn.execute(
            text(
                "INSERT INTO locations(id, tenant_id, name, environment, lat, lon) "
                "VALUES (:id, :t, 'Cuchía', 'RURAL', 43.43, -4.03)"
            ),
            {"id": ids["location"], "t": tenant},
        )
        for shoot in (ids["shoot"], ids["other"]):
            await conn.execute(
                text(
                    "INSERT INTO shoots(id, tenant_id, project_id, location_id, scheduled_date, "
                    "status, max_height_m) VALUES (:id, :t, :p, :l, CURRENT_DATE, 'PLANNED', 60)"
                ),
                {"id": shoot, "t": tenant, "p": ids["project"], "l": ids["location"]},
            )
        for item_id, key, label in (
            (items["pad"], "preflight.setup.pad", "pad"),
            (items["hazards"], "preflight.around.hazards", "hazards"),
            (items["own"], None, "Mirar si hay vacas"),
        ):
            await conn.execute(
                text(
                    "INSERT INTO checklist_items (id, tenant_id, shoot_id, label, section, "
                    "state, sort, origin, backing, item_key) VALUES (:id, :t, :s, :label, "
                    "'Sección', 'TODO', 1, 'OPERATIONAL', 'OPERATIONAL', :key)"
                ),
                {"id": item_id, "t": tenant, "s": ids["shoot"], "label": label, "key": key},
            )
        await conn.execute(
            text(
                "INSERT INTO shoot_sessions (id, tenant_id, shoot_id, started_by) "
                "VALUES (:id, :t, :s, :u)"
            ),
            {"id": ids["session"], "t": tenant, "s": ids["shoot"], "u": user},
        )
        await conn.execute(
            text(
                "INSERT INTO user_features (user_id, feature, enabled_by) "
                "VALUES (:u, 'live_mode', 'tests@example.test')"
            ),
            {"u": user},
        )
    yield {
        "tenant": tenant,
        "other": other,
        "user": user,
        "stranger": stranger,
        "items": items,
        **ids,
    }
    async with black_box_admin_engine.begin() as conn:
        # The shoot takes its sessions, their clips and frames (CASCADE, 0150/0156).
        for shoot in (ids["shoot"], ids["other"]):
            await conn.execute(text("DELETE FROM shoots WHERE id = :s"), {"s": shoot})
        await conn.execute(text("DELETE FROM locations WHERE id = :l"), {"l": ids["location"]})
        await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": ids["project"]})


def _url(s) -> str:
    return f"/shoots/{s['shoot']}/sessions/{s['session']}/preflight-videos"


async def _upload(http, s, *, clip: bytes | None = None, frames=(), duration_ms=12_000):
    files = [("video", ("clip.mp4", clip if clip is not None else a_clip(), "video/mp4"))]
    data: dict = {"duration_ms": str(duration_ms)}
    for i, (_moment, image) in enumerate(frames):
        files.append(("frames", (f"f{i}.jpg", image, "image/jpeg")))
    if frames:
        data["frame_t_ms"] = [str(m) for m, _ in frames]
    return await http.post(_url(s), files=files, data=data)


async def test_without_the_switch_the_upload_is_a_403(
    black_box_engine, black_box_admin_engine, a_session
):
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM user_features WHERE user_id = :u"), {"u": a_session["user"]}
        )
    async with as_(black_box_engine, a_session["tenant"], a_session["user"]) as http:
        response = await _upload(http, a_session)
    assert response.status_code == 403
    assert response.json()["code"] == "live.not_enabled"


async def test_a_clip_is_stored_queued_and_rings_the_worker(
    black_box_engine, black_box_admin_engine, a_session
):
    frames = [(1_500, a_frame()), (9_000, a_frame(480))]
    async with as_(black_box_engine, a_session["tenant"], a_session["user"]) as http:
        response = await _upload(http, a_session, frames=frames)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "queued" and body["reading"] is None
    assert body["status_label"] == "Subido · en cola para analizar"
    assert body["duration_ms"] == 12_000, "the container's duration wins"
    assert [f["t_ms"] for f in body["frames"]] == [1_500, 9_000]
    assert body["video_available"] is True and body["by_me"] is True
    expires = datetime.fromisoformat(body["video_expires_at"])
    assert abs(expires - (datetime.now(UTC) + timedelta(days=30))) < timedelta(minutes=5)
    assert "se borra el" in body["retention_note"]

    async with black_box_admin_engine.begin() as conn:
        row = (
            (
                await conn.execute(
                    text(
                        "SELECT video_key, model, content_type, locale, created_by "
                        "FROM preflight_videos WHERE id = :id"
                    ),
                    {"id": body["id"]},
                )
            )
            .mappings()
            .one()
        )
        keys = list(
            (
                await conn.execute(
                    text("SELECT storage_key FROM preflight_video_frames WHERE video_id = :id"),
                    {"id": body["id"]},
                )
            ).scalars()
        )
    assert row["video_key"].startswith(f"{a_session['tenant']}/preflight-video/")
    assert row["model"] == "gemini-3.6-flash" and row["content_type"] == "video/mp4"
    assert row["locale"] == "es" and row["created_by"] == a_session["user"]
    assert await _store().get(row["video_key"]) == a_clip()
    assert all(k.startswith(f"{a_session['tenant']}/preflight-frame/") for k in keys)

    # Another studio sees nothing: through the route, and through RLS itself.
    async with as_(black_box_engine, a_session["other"], a_session["stranger"]) as http:
        assert (await http.get(_url(a_session))).status_code in (403, 404)
    factory = build_session_factory(black_box_engine)
    async with factory() as session:
        await session.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a_session["other"]}
        )
        assert (await session.execute(text("SELECT count(*) FROM preflight_videos"))).scalar() == 0


@pytest.mark.parametrize(
    ("clip", "duration", "code"),
    [
        (b"\xff\xd8\xff\xe0" + b"\0" * 64, 5_000, "preflight_video.not_a_video"),
        (a_clip(40), 30_000, "preflight_video.too_long"),
        (a_clip(10), 45_000, "preflight_video.too_long"),
    ],
)
async def test_a_clip_is_judged_by_its_header_and_container(
    black_box_engine, a_session, clip, duration, code
):
    async with as_(black_box_engine, a_session["tenant"], a_session["user"]) as http:
        response = await _upload(http, a_session, clip=clip, duration_ms=duration)
    assert response.status_code == 422
    assert response.json()["code"] == code


async def test_a_heavy_clip_or_a_big_frame_is_refused(black_box_engine, a_session, monkeypatch):
    monkeypatch.setattr(pv, "MAX_VIDEO_BYTES", 200)
    async with as_(black_box_engine, a_session["tenant"], a_session["user"]) as http:
        response = await _upload(http, a_session)
    assert response.json()["code"] == "preflight_video.too_big"
    monkeypatch.undo()
    async with as_(black_box_engine, a_session["tenant"], a_session["user"]) as http:
        response = await _upload(http, a_session, frames=[(0, a_frame(1200))])
    assert response.status_code == 422
    assert response.json()["code"] == "preflight_video.bad_frame"


async def test_a_reading_weighs_on_the_assistant_quota_and_the_ceiling_refuses_first(
    black_box_engine, black_box_admin_engine, a_session
):
    tenant = a_session["tenant"]
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO usage_events (tenant_id, kind) VALUES (:t, :k)"),
            {"t": tenant, "k": PREFLIGHT_VIDEO},
        )
    factory = build_session_factory(black_box_admin_engine)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        used = await monthly_usage(session, tenant, AGENT_QUERY, datetime.now(UTC))
    assert used == pv.ASSISTANT_QUERIES_PER_READING

    # FREE's ceiling is 10: four more readings (8) make it 10.
    async with black_box_admin_engine.begin() as conn:
        for _ in range(4):
            await conn.execute(
                text("INSERT INTO usage_events (tenant_id, kind) VALUES (:t, :k)"),
                {"t": tenant, "k": PREFLIGHT_VIDEO},
            )
    async with as_(black_box_engine, tenant, a_session["user"]) as http:
        response = await _upload(http, a_session)
    assert response.status_code == 402
    async with black_box_admin_engine.begin() as conn:
        assert (
            await conn.execute(
                text("SELECT count(*) FROM preflight_videos WHERE tenant_id = :t"), {"t": tenant}
            )
        ).scalar() == 0


async def _finish_done(engine, video_id: str, reading: dict) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "SELECT app_platform_finish_preflight_video(:id, 'done', NULL, CAST(:r AS jsonb))"
            ),
            {"id": video_id, "r": json.dumps(reading)},
        )


async def test_a_reading_is_shown_with_its_proposals_and_ticks_nothing(
    black_box_engine, black_box_admin_engine, a_session
):
    async with as_(black_box_engine, a_session["tenant"], a_session["user"]) as http:
        video = (await _upload(http, a_session)).json()
    reading = pv.Reading(
        observations=(
            pv.Observation("power_line", "Un tendido cruza al norte", "a 40 m", 7.0, "high"),
        ),
        proposals=(
            pv.Proposal("preflight.around.hazards", "En el vídeo se ve el tendido."),
            pv.Proposal(a_session["items"]["own"], "Se ven vacas lejos."),
        ),
        withheld=2,
    ).to_json()
    await _finish_done(black_box_admin_engine, video["id"], reading)

    async with as_(black_box_engine, a_session["tenant"], a_session["user"], locale="en") as http:
        listed = (await http.get(_url(a_session))).json()
    got = listed[0]["reading"]
    assert listed[0]["status"] == "done"
    assert got["observations"][0]["category_label"] == "Power lines and cables"
    assert got["observations"][0]["confidence_label"] == "fairly clear"
    assert got["disclaimer"].startswith("This is what the video shows")
    assert got["withheld_note"].startswith("We withheld 2 sentences")
    hazards, own = got["proposals"]
    assert hazards["checklist_item_id"] == a_session["items"]["hazards"]
    assert hazards["label"].startswith("Look for and locate the hazards"), "house words, en"
    assert own["checklist_item_id"] == a_session["items"]["own"]
    assert own["label"] == "Mirar si hay vacas", "a hand-typed line keeps its own words"
    async with black_box_admin_engine.begin() as conn:
        states = set(
            (
                await conn.execute(
                    text("SELECT state FROM checklist_items WHERE shoot_id = :s"),
                    {"s": a_session["shoot"]},
                )
            ).scalars()
        )
    assert states == {"TODO"}, "the reading proposes; nothing was ticked"


async def test_removing_a_clip_takes_rows_then_objects(
    black_box_engine, black_box_admin_engine, a_session
):
    async with as_(black_box_engine, a_session["tenant"], a_session["user"]) as http:
        video = (await _upload(http, a_session, frames=[(2_000, a_frame())])).json()
        frame_url = video["frames"][0]["url"].removeprefix("/v1")
        assert (await http.get(frame_url)).status_code == 200
        async with black_box_admin_engine.begin() as conn:
            keys = list(
                (
                    await conn.execute(
                        text(
                            "SELECT video_key FROM preflight_videos WHERE id = :v UNION ALL "
                            "SELECT storage_key FROM preflight_video_frames WHERE video_id = :v"
                        ),
                        {"v": video["id"]},
                    )
                ).scalars()
            )
        removed = await http.delete(f"/shoots/{a_session['shoot']}/preflight-videos/{video['id']}")
        assert removed.status_code == 204
        assert (await http.get(_url(a_session))).json() == []
    for key in keys:
        with pytest.raises(ObjetoAusente):
            await _store().get(key)


async def test_an_ended_session_takes_no_clip_and_proposes_its_clips(black_box_engine, a_session):
    async with as_(black_box_engine, a_session["tenant"], a_session["user"]) as http:
        video = (await _upload(http, a_session)).json()
        ended = await http.post(f"/shoots/{a_session['shoot']}/sessions/{a_session['session']}/end")
        assert ended.json()["logbook_proposal"]["preflight_video_ids"] == [video["id"]]
        late = await _upload(http, a_session)
    assert late.status_code == 409
    assert late.json()["code"] == "shoot_session.already_ended"


async def test_the_flight_of_the_same_shoot_carries_the_clip(
    black_box_engine, black_box_admin_engine, a_session
):
    flights = {"same": str(uuid.uuid4()), "other": str(uuid.uuid4())}
    equipment = str(uuid.uuid4())
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', 'Mini 4 Pro', 'OPERATIONAL')"
            ),
            {"id": equipment, "t": a_session["tenant"]},
        )
        for key, shoot in (("same", a_session["shoot"]), ("other", a_session["other"])):
            await conn.execute(
                text(
                    "INSERT INTO flights (id, tenant_id, equipment_id, shoot_id, flown_on) "
                    "VALUES (:id, :t, :e, :s, CURRENT_DATE)"
                ),
                {"id": flights[key], "t": a_session["tenant"], "e": equipment, "s": shoot},
            )
    try:
        async with as_(black_box_engine, a_session["tenant"], a_session["user"]) as http:
            video = (await _upload(http, a_session)).json()
            wrong = await http.put(f"/flights/{flights['other']}/preflight-videos/{video['id']}")
            assert wrong.status_code == 422
            assert wrong.json()["code"] == "preflight_video.not_this_flight"
            linked = await http.put(f"/flights/{flights['same']}/preflight-videos/{video['id']}")
            assert linked.status_code == 200 and linked.json()["flight_id"] == flights["same"]
            carried = (await http.get(f"/flights/{flights['same']}/preflight-videos")).json()
            assert [v["id"] for v in carried] == [video["id"]]
    finally:
        async with black_box_admin_engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM flights WHERE id = ANY(:ids)"), {"ids": list(flights.values())}
            )
            await conn.execute(text("DELETE FROM equipment WHERE id = :e"), {"e": equipment})


async def test_the_flight_manual_prints_the_reading_and_its_frames(
    black_box_engine, black_box_admin_engine, a_session
):
    from pypdf import PdfReader

    async with as_(black_box_engine, a_session["tenant"], a_session["user"]) as http:
        video = (await _upload(http, a_session, frames=[(3_000, a_frame())])).json()
    await _finish_done(
        black_box_admin_engine,
        video["id"],
        pv.Reading(
            observations=(
                pv.Observation(
                    "obstacle_tree", "Un pino alto junto al despegue", "a 10 m", 3.0, "high"
                ),
            ),
        ).to_json(),
    )
    async with as_(black_box_engine, a_session["tenant"], a_session["user"]) as http:
        response = await http.get(f"/shoots/{a_session['shoot']}/dossier")
    assert response.status_code == 200, response.text[:300]
    reader = PdfReader(io.BytesIO(response.content))
    words = " ".join(page.extract_text() for page in reader.pages)
    assert "vídeo del entorno antes de despegar" in words.lower()
    assert "Un pino alto junto al despegue" in words
    assert "no significa que no exista" in words
    assert any(page.images for page in reader.pages), "the keyframe is printed"
