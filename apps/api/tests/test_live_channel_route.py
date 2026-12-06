# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rodando's TOWER through the real ASGI stack, the app role and a real Postgres (#372).

Two PEOPLE of one studio on one client — the header `x-test-user` picks who asks —
plus a stranger from another studio, so what is measured is the channel BETWEEN
participants, not one person talking to themselves:

- **the switch is the door** for every route of the channel, the stream included;
- a crew alert carries its announcer reason, its role, its rank and its sentence in
  the READER's language, and `by_me` is the reader's;
- the closed lists and the ceilings are the server's (422 with their keys), an ended
  session refuses (409), and the rate limit cuts (429);
- **the stream**: B receives what A sends through Postgres `LISTEN/NOTIFY`, resumes
  from `Last-Event-ID` without repeating, sees who is here, and is told the session
  ended;
- a voice note is stored, served, transcribed AFTER it is delivered when the studio
  has minutes (counted as `voice_stt`) and not at all when it has none — said;
- its audio goes with the shoot, and answers 410 once expired;
- **isolation**: another studio sees none of it, through the routes and through RLS,
  and the app role cannot edit or delete a message (append-only, 0158);
- the premium voice still synthesises ONLY announcer phrases: `crew.custom` is a 422.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace

import httpx2
import pytest
import pytest_asyncio
from black_box import APP_URL
from fastapi import Request
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from aerset_api import deps, elevenlabs
from aerset_api.auth import Principal, current_principal, set_tenant_context
from aerset_api.channel_hub import ChannelHub
from aerset_api.config import get_settings
from aerset_api.main import app
from aerset_api.routes import live_channel
from aerset_domain import session_channel as channel
from aerset_domain.enums import MemberRole
from aerset_domain.persistence.database import build_session_factory
from aerset_domain.persistence.storage import get_storage
from aerset_domain.rate_limits import (
    CREW_ALERTS_PER_USER,
    SESSION_MESSAGES_PER_USER,
    VOICE_NOTES_PER_USER,
)

pytestmark = pytest.mark.asyncio

#: A few bytes that are a WebM container as far as anybody here checks: the route keeps
#: the bytes it is given and never decodes them.
NOTE = b"\x1a\x45\xdf\xa3" + bytes(range(200))


@pytest.fixture(autouse=True)
def _short_windows(monkeypatch):
    """A stream window of two seconds, so a test reads a whole one in two seconds."""
    monkeypatch.setattr(channel, "WINDOW_S", 2)
    monkeypatch.setattr(channel, "HEARTBEAT_S", 0.5)


@pytest_asyncio.fixture
async def tower(black_box_admin_engine, black_box_studios):
    """A shoot of studio A with an OPEN session, two people of A with the switch on
    (the second an OBSERVER on the crew), and a stranger of studio B with it on too."""
    tenant, other = black_box_studios["tenants"]
    pilot, observer, stranger = black_box_studios["users"]
    ids = {k: str(uuid.uuid4()) for k in ("project", "location", "shoot", "crew", "session")}
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO projects(id, tenant_id, title, slug, status) "
                "VALUES (:id, :t, 'Torre', :slug, 'ACTIVE')"
            ),
            {"id": ids["project"], "t": tenant, "slug": f"tower-{uuid.uuid4().hex[:8]}"},
        )
        await conn.execute(
            text(
                "INSERT INTO locations(id, tenant_id, name, environment, lat, lon) "
                "VALUES (:id, :t, 'Cuchía', 'RURAL', 43.43, -4.03)"
            ),
            {"id": ids["location"], "t": tenant},
        )
        await conn.execute(
            text(
                "INSERT INTO shoots(id, tenant_id, project_id, location_id, scheduled_date, "
                "status, max_height_m) VALUES (:id, :t, :p, :l, CURRENT_DATE, 'PLANNED', 60)"
            ),
            {"id": ids["shoot"], "t": tenant, "p": ids["project"], "l": ids["location"]},
        )
        await conn.execute(
            text(
                "INSERT INTO crew_members (id, tenant_id, first_name, user_id) "
                "VALUES (:id, :t, 'Obs', :u)"
            ),
            {"id": ids["crew"], "t": tenant, "u": observer},
        )
        await conn.execute(
            text(
                "INSERT INTO shoot_crew (tenant_id, shoot_id, crew_member_id, role) "
                "VALUES (:t, :s, :c, 'OBSERVER')"
            ),
            {"t": tenant, "s": ids["shoot"], "c": ids["crew"]},
        )
        await conn.execute(
            text(
                "INSERT INTO shoot_sessions (id, tenant_id, shoot_id, started_by) "
                "VALUES (:id, :t, :s, :u)"
            ),
            {"id": ids["session"], "t": tenant, "s": ids["shoot"], "u": pilot},
        )
        for person in (pilot, observer, stranger):
            await conn.execute(
                text(
                    "INSERT INTO user_features (user_id, feature, enabled_by) "
                    "VALUES (:u, 'live_mode', 'tests@example.test')"
                ),
                {"u": person},
            )

    async def plan(name: str) -> None:
        async with black_box_admin_engine.begin() as conn:
            await conn.execute(
                text("UPDATE tenant_settings SET plan = :p WHERE tenant_id = :t"),
                {"p": name, "t": tenant},
            )

    base = f"/shoots/{ids['shoot']}/sessions/{ids['session']}"
    yield SimpleNamespace(
        tenant=tenant,
        other=other,
        pilot=pilot,
        observer=observer,
        stranger=stranger,
        base=base,
        plan=plan,
        tenant_of={pilot: tenant, observer: tenant, stranger: other},
        **ids,
    )
    async with black_box_admin_engine.begin() as conn:
        # The shoot takes its session, the channel and the presence (CASCADE, 0158).
        await conn.execute(text("DELETE FROM shoots WHERE id = :s"), {"s": ids["shoot"]})
        await conn.execute(text("DELETE FROM crew_members WHERE id = :c"), {"c": ids["crew"]})
        await conn.execute(text("DELETE FROM locations WHERE id = :l"), {"l": ids["location"]})
        await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": ids["project"]})
        for person in (pilot, observer, stranger):
            for limit in (CREW_ALERTS_PER_USER, SESSION_MESSAGES_PER_USER, VOICE_NOTES_PER_USER):
                await conn.execute(
                    text("DELETE FROM rate_limit WHERE bucket = :b"),
                    {"b": f"{limit.prefix}{person}"},
                )


@asynccontextmanager
async def crew(engine, tenant_of: dict[str, str]):
    """ONE HTTP client for several PEOPLE: the header `x-test-user` picks who asks.

    The stream's two seams are overridden too: its short sessions come from the
    app-role engine, and its doorbell is a REAL hub listening on the test database —
    the `NOTIFY` a send rings is the one the stream wakes on.
    """
    factory = build_session_factory(engine)
    hub = ChannelHub(APP_URL)

    async def _principal(request: Request):
        user = request.headers["x-test-user"]
        return Principal(
            user,
            f"{user}@example.test",
            tenant_of[user],
            MemberRole.MEMBER,
            request.headers.get("x-test-locale", "es"),
        )

    async def _session(request: Request):
        async with factory() as session:
            await set_tenant_context(session, tenant_of[request.headers["x-test-user"]])
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[deps.get_session] = _session
    app.dependency_overrides[current_principal] = _principal
    app.dependency_overrides[live_channel.stream_factory] = lambda: factory
    app.dependency_overrides[live_channel.channel_hub] = lambda: hub
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://test/v1", timeout=30
        ) as http:
            yield http
    finally:
        app.dependency_overrides.clear()
        await hub.close()


def who(user: str, locale: str = "es") -> dict[str, str]:
    return {"x-test-user": user, "x-test-locale": locale}


def events(body: str) -> list[dict]:
    """A Server-Sent Events body as a list of `{event, id, data}` (comments dropped)."""
    out = []
    for block in body.split("\n\n"):
        record: dict = {}
        for line in block.splitlines():
            if not line or line.startswith(":"):
                continue
            field, _, value = line.partition(": ")
            if field == "data":
                record["data"] = json.loads(value)
            elif field in ("event", "id", "retry"):
                record[field] = value
        if "event" in record:
            out.append(record)
    return out


# --- the switch ------------------------------------------------------------------------------


async def test_without_the_switch_every_route_of_the_tower_is_a_403(
    black_box_admin_engine, black_box_engine, tower
):
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(text("DELETE FROM user_features WHERE user_id = :u"), {"u": tower.pilot})
    async with crew(black_box_engine, tower.tenant_of) as http:
        h = who(tower.pilot)
        answers = [
            await http.get(f"{tower.base}/messages", headers=h),
            await http.post(
                f"{tower.base}/messages", json={"kind": "text", "text": "x"}, headers=h
            ),
            await http.post(f"{tower.base}/presence", json={"state": "here"}, headers=h),
            await http.get(f"{tower.base}/channel", headers=h),
            await http.post(
                f"{tower.base}/voice-notes",
                files={"audio": ("n.webm", NOTE, "audio/webm")},
                data={"duration_ms": "1200"},
                headers=h,
            ),
        ]
    for answer in answers:
        assert answer.status_code == 403, answer.text
        assert answer.json()["code"] == "live.not_enabled"


# --- crew alerts and chat ----------------------------------------------------------------------


async def test_a_crew_alert_names_the_role_and_ranks_in_the_queue(black_box_engine, tower):
    async with crew(black_box_engine, tower.tenant_of) as http:
        sent = await http.post(
            f"{tower.base}/messages",
            json={"kind": "alert", "alert_type": "stop"},
            headers=who(tower.observer),
        )
        traffic = await http.post(
            f"{tower.base}/messages",
            json={"kind": "alert", "alert_type": "traffic", "sector": "ne"},
            headers=who(tower.pilot, "en"),
        )
        log_es = await http.get(f"{tower.base}/messages", headers=who(tower.pilot))
        log_en = await http.get(f"{tower.base}/messages", headers=who(tower.observer, "en"))
    assert sent.status_code == 201, sent.text
    one = sent.json()
    assert one["reason"] == "crew.stop" and one["severity"] == "warning"
    assert one["crew_role"] == "observer" and one["by_me"] is True
    assert one["message"] == "El observador pide parar."
    assert one["sender_name"] == tower.observer
    two = traffic.json()
    # The pilot is on no crew of this shoot: «crew», and the sector rides in the facts.
    assert two["crew_role"] == "crew" and two["facts"] == {
        "crew_role": "crew",
        "sector": "ne",
        "text": None,
    }
    assert two["message"] == "Someone in the crew reports traffic to the north-east."
    # The reader's language and the reader's `by_me`, on the same rows.
    es = {m["id"]: m for m in log_es.json()["messages"]}
    en = {m["id"]: m for m in log_en.json()["messages"]}
    assert es[one["id"]]["by_me"] is False and en[one["id"]]["by_me"] is True
    assert en[one["id"]]["message"] == "The observer asks to stop."
    assert [m["id"] for m in log_es.json()["messages"]] == [one["id"], two["id"]]


async def test_the_closed_lists_and_the_ceilings_are_the_servers(black_box_engine, tower):
    async with crew(black_box_engine, tower.tenant_of) as http:
        h = who(tower.pilot)
        no_type = await http.post(f"{tower.base}/messages", json={"kind": "alert"}, headers=h)
        unknown = await http.post(
            f"{tower.base}/messages", json={"kind": "alert", "alert_type": "dance"}, headers=h
        )
        long_custom = await http.post(
            f"{tower.base}/messages",
            json={"kind": "alert", "alert_type": "custom", "text": "x" * 81},
            headers=h,
        )
        long_text = await http.post(
            f"{tower.base}/messages", json={"kind": "text", "text": "y" * 501}, headers=h
        )
        blank = await http.post(
            f"{tower.base}/messages", json={"kind": "text", "text": "  \n\t "}, headers=h
        )
        custom = await http.post(
            f"{tower.base}/messages",
            json={"kind": "alert", "alert_type": "custom", "text": "  Cable\tbajo \n al SE  "},
            headers=h,
        )
        # A sector on a call that is not traffic is not kept: a second channel nobody reads.
        stop = await http.post(
            f"{tower.base}/messages",
            json={"kind": "alert", "alert_type": "stop", "sector": "n", "text": "ignored"},
            headers=h,
        )
        line = await http.post(
            f"{tower.base}/messages", json={"kind": "text", "text": "Primera\nsegunda"}, headers=h
        )
    assert no_type.json()["code"] == "shoot_session.message_incomplete"
    assert unknown.status_code == 422
    assert long_custom.json()["code"] == "shoot_session.message_too_long"
    assert long_text.json()["code"] == "shoot_session.message_too_long"
    assert blank.json()["code"] == "shoot_session.message_incomplete"
    assert custom.status_code == 201
    assert custom.json()["text"] == "Cable bajo al SE"
    assert custom.json()["reason"] == "crew.custom"
    assert custom.json()["message"] == "Alguien de la tripulación dice: Cable bajo al SE"
    assert stop.json()["sector"] is None and stop.json()["text"] is None
    assert line.json()["text"] == "Primera\nsegunda" and line.json()["reason"] is None


async def test_an_ended_session_refuses_and_its_stream_is_a_409(
    black_box_admin_engine, black_box_engine, tower
):
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE shoot_sessions SET ended_at = now() WHERE id = :s"),
            {"s": tower.session},
        )
    async with crew(black_box_engine, tower.tenant_of) as http:
        h = who(tower.pilot)
        sent = await http.post(
            f"{tower.base}/messages", json={"kind": "text", "text": "x"}, headers=h
        )
        stream = await http.get(f"{tower.base}/channel", headers=h)
        log = await http.get(f"{tower.base}/messages", headers=h)
    assert sent.status_code == 409 and sent.json()["code"] == "shoot_session.already_ended"
    assert stream.status_code == 409
    # The log of an ended session is still read: it is the day's record.
    assert log.status_code == 200 and log.json()["open"] is False


async def test_the_alert_limit_cuts_at_its_number(black_box_engine, tower):
    async with crew(black_box_engine, tower.tenant_of) as http:
        h = who(tower.pilot)
        answers = [
            await http.post(
                f"{tower.base}/messages", json={"kind": "alert", "alert_type": "hold"}, headers=h
            )
            for _ in range(CREW_ALERTS_PER_USER.limit + 1)
        ]
    assert [a.status_code for a in answers[:-1]] == [201] * CREW_ALERTS_PER_USER.limit
    assert answers[-1].status_code == 429
    assert int(answers[-1].headers["retry-after"]) > 0


# --- the stream ---------------------------------------------------------------------------------


async def test_the_other_participant_hears_it_through_listen_notify(black_box_engine, tower):
    async with crew(black_box_engine, tower.tenant_of) as http:
        listening = asyncio.create_task(
            http.get(f"{tower.base}/channel", headers=who(tower.observer))
        )
        await asyncio.sleep(0.5)
        # The DATABASE's clock and not this process's: `created_at` is the row's
        # `now()`, and on the CI runner Postgres lives in Docker's VM, whose clock
        # can sit milliseconds behind the host's (measured: 8 ms) — comparing the
        # two clocks failed the test with the message correctly delivered.
        async with black_box_engine.connect() as conn:
            sent_at = (await conn.execute(text("SELECT clock_timestamp()"))).scalar_one()
        sent = await http.post(
            f"{tower.base}/messages",
            json={"kind": "alert", "alert_type": "land"},
            headers=who(tower.pilot),
        )
        stream = await listening
    assert stream.status_code == 200
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert "no-store" in stream.headers["cache-control"]
    got = events(stream.text)
    assert got[0]["event"] == "hello"
    assert got[0]["data"]["window_s"] == 2
    messages = [e for e in got if e["event"] == "message"]
    assert [m["id"] for m in messages] == [sent.json()["id"]]
    assert messages[0]["data"]["reason"] == "crew.land"
    assert messages[0]["data"]["by_me"] is False
    assert sent_at < datetime.fromisoformat(messages[0]["data"]["created_at"])
    # Who is here: the observer streamed, so the observer is — with the role.
    hello_presence = got[0]["data"]["presence"]
    assert [(p["crew_role"], p["me"]) for p in hello_presence] == [("observer", True)]


async def test_the_bell_rings_the_stream_awake_long_before_its_heartbeat(
    black_box_engine, tower, monkeypatch
):
    """With a heartbeat longer than the window, only the doorbell can deliver."""
    monkeypatch.setattr(channel, "HEARTBEAT_S", 30)
    async with crew(black_box_engine, tower.tenant_of) as http:
        listening = asyncio.create_task(
            http.get(f"{tower.base}/channel", headers=who(tower.observer))
        )
        await asyncio.sleep(0.5)
        await http.post(
            f"{tower.base}/messages",
            json={"kind": "text", "text": "¿Me oyes?"},
            headers=who(tower.pilot),
        )
        stream = await listening
    assert [e["data"]["text"] for e in events(stream.text) if e["event"] == "message"] == [
        "¿Me oyes?"
    ]


async def test_last_event_id_resumes_without_repeating(black_box_engine, tower):
    async with crew(black_box_engine, tower.tenant_of) as http:
        h = who(tower.pilot)
        first = (
            await http.post(
                f"{tower.base}/messages", json={"kind": "text", "text": "uno"}, headers=h
            )
        ).json()
        second = (
            await http.post(
                f"{tower.base}/messages", json={"kind": "text", "text": "dos"}, headers=h
            )
        ).json()
        resumed = await http.get(
            f"{tower.base}/channel",
            headers={**who(tower.observer), "Last-Event-ID": first["id"]},
        )
        after = await http.get(f"{tower.base}/messages?after={first['id']}", headers=h)
    got = [e for e in events(resumed.text) if e["event"] == "message"]
    assert [e["id"] for e in got] == [second["id"]]
    assert [m["id"] for m in after.json()["messages"]] == [second["id"]]


async def test_presence_says_who_is_here_and_who_left(black_box_engine, tower):
    async with crew(black_box_engine, tower.tenant_of) as http:
        await http.post(f"{tower.base}/presence", json={"state": "here"}, headers=who(tower.pilot))
        both = await http.get(f"{tower.base}/messages", headers=who(tower.observer))
        await http.post(
            f"{tower.base}/presence", json={"state": "here"}, headers=who(tower.observer)
        )
        both = await http.get(f"{tower.base}/messages", headers=who(tower.observer))
        await http.post(f"{tower.base}/presence", json={"state": "left"}, headers=who(tower.pilot))
        one = await http.get(f"{tower.base}/messages", headers=who(tower.observer))
    names = {p["user_name"]: p for p in both.json()["presence"]}
    assert set(names) == {tower.pilot, tower.observer}
    assert names[tower.observer]["me"] is True and names[tower.observer]["crew_role"] == "observer"
    assert [p["user_name"] for p in one.json()["presence"]] == [tower.observer]


async def test_the_stream_says_the_session_ended(black_box_admin_engine, black_box_engine, tower):
    async with crew(black_box_engine, tower.tenant_of) as http:
        listening = asyncio.create_task(
            http.get(f"{tower.base}/channel", headers=who(tower.observer))
        )
        await asyncio.sleep(0.4)
        ended = await http.post(
            f"/shoots/{tower.shoot}/sessions/{tower.session}/end", headers=who(tower.pilot)
        )
        # Ending rings the bell (routes/live.py), so the stream says it at once.
        stream = await listening
    assert ended.status_code == 200
    assert [e["event"] for e in events(stream.text)][-1] == "ended"


# --- voice notes ----------------------------------------------------------------------------------


class Vendor:
    def __init__(self) -> None:
        self.calls = 0

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/speech-to-text"
        self.calls += 1
        return httpx2.Response(
            200,
            json={
                "language_code": "spa",
                "text": "Aterriza ya, que viene viento",
                "words": [{"text": "viento", "start": 0.2, "end": 2.1, "type": "word"}],
            },
        )


@pytest.fixture
def vendor(monkeypatch):
    found = Vendor()
    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "test-key")
    monkeypatch.setattr(
        elevenlabs,
        "_client",
        lambda: httpx2.AsyncClient(
            base_url=elevenlabs.BASE_URL, transport=httpx2.MockTransport(found.handler)
        ),
    )
    return found


async def _stored(key: str) -> bytes | None:
    settings = get_settings()
    store = get_storage(
        settings.storage_backend,
        local_dir=settings.storage_local_dir,
        gcs_bucket=settings.gcs_bucket or None,
    )
    try:
        return await store.get(key)
    except LookupError:
        return None


async def _key_of(engine, message_id: str) -> str | None:
    async with engine.begin() as conn:
        return (
            await conn.execute(
                text("SELECT audio_key FROM shoot_session_messages WHERE id = :m"),
                {"m": message_id},
            )
        ).scalar_one()


async def test_a_voice_note_is_delivered_then_transcribed_with_minutes(
    black_box_admin_engine, black_box_engine, tower, vendor
):
    await tower.plan("BASIC")
    async with crew(black_box_engine, tower.tenant_of) as http:
        listening = asyncio.create_task(
            http.get(f"{tower.base}/channel", headers=who(tower.observer))
        )
        await asyncio.sleep(0.5)
        sent = await http.post(
            f"{tower.base}/voice-notes",
            files={"audio": ("n.webm", NOTE, "audio/webm;codecs=opus")},
            data={"duration_ms": "2300"},
            headers=who(tower.pilot),
        )
        stream = await listening
        audio = await http.get(
            f"{tower.base}/messages/{sent.json()['id']}/audio", headers=who(tower.observer)
        )
        log = await http.get(f"{tower.base}/messages", headers=who(tower.observer))
    assert sent.status_code == 201, sent.text
    note = sent.json()
    # Delivered BEFORE the transcription: the 201 says pending.
    assert note["kind"] == "voice" and note["transcript_status"] == "pending"
    assert note["audio_ms"] == 2300 and note["audio_available"] is True
    assert note["audio_mime"] == "audio/webm"
    got = events(stream.text)
    assert [e["event"] for e in got if e["event"] in ("message", "transcript")] == [
        "message",
        "transcript",
    ]
    transcript = next(e for e in got if e["event"] == "transcript")["data"]
    assert transcript == {
        "id": note["id"],
        "transcript_status": "done",
        "transcript": "Aterriza ya, que viene viento",
    }
    assert audio.status_code == 200 and audio.content == NOTE
    assert audio.headers["content-type"].startswith("audio/webm")
    assert log.json()["messages"][-1]["transcript"] == "Aterriza ya, que viene viento"
    assert vendor.calls == 1
    async with black_box_admin_engine.begin() as conn:
        spent = (
            await conn.execute(
                text(
                    "SELECT kind, audio_ms FROM usage_events WHERE tenant_id = :t "
                    "AND kind = 'voice_stt'"
                ),
                {"t": tower.tenant},
            )
        ).all()
    # The minutes are counted as «Preguntar» counts them: the note's length.
    assert [(k, ms) for k, ms in spent] == [("voice_stt", 2300)]


async def test_without_minutes_a_note_is_not_transcribed_and_says_why(
    black_box_engine, tower, vendor
):
    await tower.plan("FREE")
    async with crew(black_box_engine, tower.tenant_of) as http:
        sent = await http.post(
            f"{tower.base}/voice-notes",
            files={"audio": ("n.m4a", NOTE, "audio/mp4")},
            data={"duration_ms": "900"},
            headers=who(tower.pilot),
        )
        log = await http.get(f"{tower.base}/messages", headers=who(tower.pilot))
    assert sent.json()["transcript_status"] == "none"
    assert log.json()["transcribes"] is False
    assert log.json()["transcription_reason"] == "not_in_plan"
    assert vendor.calls == 0


async def test_a_note_too_long_or_in_another_format_is_refused(black_box_engine, tower):
    async with crew(black_box_engine, tower.tenant_of) as http:
        h = who(tower.pilot)
        too_long = await http.post(
            f"{tower.base}/voice-notes",
            files={"audio": ("n.webm", NOTE, "audio/webm")},
            data={"duration_ms": str(channel.MAX_VOICE_NOTE_MS + 600)},
            headers=h,
        )
        clamped = await http.post(
            f"{tower.base}/voice-notes",
            files={"audio": ("n.webm", NOTE, "audio/webm")},
            data={"duration_ms": str(channel.MAX_VOICE_NOTE_MS + 300)},
            headers=h,
        )
        video = await http.post(
            f"{tower.base}/voice-notes",
            files={"audio": ("n.mp4", NOTE, "video/mp4")},
            data={"duration_ms": "900"},
            headers=h,
        )
        empty = await http.post(
            f"{tower.base}/voice-notes",
            files={"audio": ("n.webm", b"", "audio/webm")},
            data={"duration_ms": "900"},
            headers=h,
        )
    assert too_long.json()["code"] == "shoot_session.voice_note_too_long"
    assert clamped.status_code == 201 and clamped.json()["audio_ms"] == channel.MAX_VOICE_NOTE_MS
    assert video.json()["code"] == "shoot_session.voice_note_format"
    assert empty.json()["code"] == "shoot_session.voice_note_empty"


async def test_an_expired_note_answers_410_and_keeps_its_row(
    black_box_admin_engine, black_box_engine, tower
):
    async with crew(black_box_engine, tower.tenant_of) as http:
        note = (
            await http.post(
                f"{tower.base}/voice-notes",
                files={"audio": ("n.webm", NOTE, "audio/webm")},
                data={"duration_ms": "900"},
                headers=who(tower.pilot),
            )
        ).json()
        async with black_box_admin_engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE shoot_session_messages SET audio_key = NULL, audio_bytes = NULL, "
                    "audio_expired_at = now() WHERE id = :m"
                ),
                {"m": note["id"]},
            )
        gone = await http.get(f"{tower.base}/messages/{note['id']}/audio", headers=who(tower.pilot))
        log = await http.get(f"{tower.base}/messages", headers=who(tower.pilot))
    assert gone.status_code == 410
    assert gone.json()["code"] == "shoot_session.voice_note_expired"
    assert "30 días" in gone.json()["detail"]
    row = log.json()["messages"][-1]
    assert row["id"] == note["id"] and row["audio_available"] is False


async def test_deleting_the_shoot_takes_the_notes_objects(
    black_box_admin_engine, black_box_engine, tower
):
    async with crew(black_box_engine, tower.tenant_of) as http:
        note = (
            await http.post(
                f"{tower.base}/voice-notes",
                files={"audio": ("n.webm", NOTE, "audio/webm")},
                data={"duration_ms": "900"},
                headers=who(tower.pilot),
            )
        ).json()
        key = await _key_of(black_box_admin_engine, note["id"])
        assert key and await _stored(key) == NOTE
        deleted = await http.delete(f"/shoots/{tower.shoot}", headers=who(tower.pilot))
    assert deleted.status_code == 204, deleted.text
    # Rows → COMMIT → bucket: the object went after the cascade took the row.
    assert await _stored(key) is None


async def set_tenant_context_conn(conn, tenant: str) -> None:
    await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})


# --- the premium voice keeps its guarantee ----------------------------------------------------


async def test_speak_refuses_the_crews_free_text_and_any_text_field(black_box_engine, tower):
    async with crew(black_box_engine, tower.tenant_of) as http:
        h = who(tower.pilot)
        custom = await http.post(
            "/live/voice/speak",
            json={"reason": "crew.custom", "facts": {"crew_role": "pilot"}, "locale": "es"},
            headers=h,
        )
        smuggled = await http.post(
            "/live/voice/speak",
            json={
                "reason": "crew.stop",
                "facts": {"crew_role": "pilot", "text": "hola"},
                "locale": "es",
            },
            headers=h,
        )
        closed = await http.post(
            "/live/voice/speak",
            json={"reason": "crew.stop", "facts": {"crew_role": "observer"}, "locale": "es"},
            headers=h,
        )
        # The facts AS SERVED (`text: null`, `sector: null`) pass the gate: the web
        # forwards them untouched.
        as_served = await http.post(
            "/live/voice/speak",
            json={
                "reason": "crew.stop",
                "facts": {"crew_role": "observer", "sector": None, "text": None},
                "locale": "es",
            },
            headers=h,
        )
    assert custom.status_code == 422 and custom.json()["code"] == "voice.invalid_phrase"
    assert smuggled.status_code == 422
    assert as_served.status_code in (402, 503), as_served.text
    # A closed call passes the announcer's gate; FREE has no minutes, so the voice says so.
    assert closed.status_code in (402, 503), closed.text


# --- isolation ----------------------------------------------------------------------------------


async def test_another_studio_sees_nothing_through_the_routes(black_box_engine, tower):
    async with crew(black_box_engine, tower.tenant_of) as http:
        await http.post(
            f"{tower.base}/messages",
            json={"kind": "text", "text": "privado"},
            headers=who(tower.pilot),
        )
        h = who(tower.stranger)
        answers = [
            await http.get(f"{tower.base}/messages", headers=h),
            await http.post(
                f"{tower.base}/messages", json={"kind": "text", "text": "x"}, headers=h
            ),
            await http.get(f"{tower.base}/channel", headers=h),
            await http.post(f"{tower.base}/presence", json={"state": "here"}, headers=h),
        ]
    assert [a.status_code for a in answers] == [404, 404, 404, 404]


async def test_rls_hides_the_channel_and_the_app_role_cannot_edit_it(black_box_engine, tower):
    async with crew(black_box_engine, tower.tenant_of) as http:
        sent = (
            await http.post(
                f"{tower.base}/messages",
                json={"kind": "text", "text": "solo nuestro"},
                headers=who(tower.pilot),
            )
        ).json()
        await http.post(f"{tower.base}/presence", json={"state": "here"}, headers=who(tower.pilot))
    async with black_box_engine.connect() as conn:
        async with conn.begin():
            await set_tenant_context_conn(conn, tower.other)
            seen = (
                await conn.execute(text("SELECT count(*) FROM shoot_session_messages"))
            ).scalar_one()
            present = (
                await conn.execute(text("SELECT count(*) FROM shoot_session_presence"))
            ).scalar_one()
        assert seen == 0 and present == 0
        async with conn.begin():
            nothing = (
                await conn.execute(text("SELECT count(*) FROM shoot_session_messages"))
            ).scalar_one()
        assert nothing == 0  # no context = zero rows (fail closed)
        for statement in (
            "UPDATE shoot_session_messages SET body = 'editado' WHERE id = :m",
            "DELETE FROM shoot_session_messages WHERE id = :m",
            "UPDATE shoot_session_messages SET audio_key = 'x' WHERE id = :m",
        ):
            with pytest.raises(DBAPIError, match="permission denied"):
                async with conn.begin():
                    await set_tenant_context_conn(conn, tower.tenant)
                    await conn.execute(text(statement), {"m": sent["id"]})
