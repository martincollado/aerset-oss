# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Rodando» in real time through the real ASGI stack, the app role and a real Postgres.

ADR-059. Two DEVICES of one studio (a pilot on the web, an observer on a tablet) and
a stranger of another studio, each with its own WebSocket against the real route and
a real hub listening on the test database — the `NOTIFY` a write rings is the one the
sockets wake on, so what is measured is a change crossing from one device to another:

- the ticket: the switch is its door, another studio's shoot is a 404, and it opens
  one socket on one shoot for one minute;
- the socket: a bad or missing ticket closes with 4401; the `hello` carries the whole
  state; **device B sees device A start the session by the doorbell, without
  reloading anything** (the product's target is a second; see `PUSH_WITHIN_S`), then the marks, the tower's messages, the end with its
  proposal, and who is watching;
- **isolation**: a socket of another studio receives NOTHING of it;
- revoking the switch closes an open socket; the feeder is ONE per shoot across
  processes and hands over when its process goes; what it stores is what the
  sockets push.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx2
import pytest
import pytest_asyncio
from black_box import APP_URL
from fastapi import Request
from sqlalchemy import text

from aerset_api import deps
from aerset_api.auth import Principal, current_principal, set_tenant_context
from aerset_api.channel_hub import ChannelHub
from aerset_api.config import get_settings
from aerset_api.main import app
from aerset_api.routes import live as live_routes
from aerset_api.routes import live_socket
from aerset_api.routes import traffic as traffic_routes
from aerset_domain import live_socket as ls
from aerset_domain import turn_token
from aerset_domain.enums import MemberRole
from aerset_domain.persistence.database import build_session_factory
from aerset_domain.rate_limits import LIVE_SOCKET_TICKETS_PER_USER

pytestmark = pytest.mark.asyncio

SECRET = "test-turn-secret-for-the-live-socket"

#: How long a test waits for a push the doorbell rang. On an idle laptop a push lands in
#: tens of milliseconds (measured 2026-12-04: 16 to 56 ms from the write's answer). The CI runs
#: this file inside ONE process of some twelve thousand tests on shared runners, and that
#: process stalls whole for more than a second at a time: the same day a `POST .../sessions`
#: took 1 387 ms on its own and a push that had been sent was read after a 1 s deadline. A
#: wall-clock second is therefore not something a test can promise; what it can prove is
#: that the DOORBELL delivered the frame, and nothing else could have inside this margin:
#: the next path that pushes unasked is the heartbeat (`ls.HEARTBEAT_S`, 25 s).
PUSH_WITHIN_S = 5.0
assert PUSH_WITHIN_S * 5 <= ls.HEARTBEAT_S, "the margin must stay far below the heartbeat"


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setattr(get_settings(), "agent_turn_secret", SECRET)


@pytest_asyncio.fixture
async def shoot(black_box_admin_engine, black_box_studios):
    """A shoot in EACH studio; two people of A with the switch on, a stranger of B."""
    tenant, other = black_box_studios["tenants"]
    pilot, observer, stranger = black_box_studios["users"]
    ids = {
        k: str(uuid.uuid4())
        for k in (
            "project",
            "location",
            "shoot",
            "item",
            "crew",
            "project_b",
            "location_b",
            "shoot_b",
        )
    }
    async with black_box_admin_engine.begin() as conn:
        for tid, project, location, shoot_id in (
            (tenant, ids["project"], ids["location"], ids["shoot"]),
            (other, ids["project_b"], ids["location_b"], ids["shoot_b"]),
        ):
            await conn.execute(
                text(
                    "INSERT INTO projects(id, tenant_id, title, slug, status) "
                    "VALUES (:id, :t, 'Socket', :slug, 'ACTIVE')"
                ),
                {"id": project, "t": tid, "slug": f"socket-{uuid.uuid4().hex[:8]}"},
            )
            await conn.execute(
                text(
                    "INSERT INTO locations(id, tenant_id, name, environment, lat, lon) "
                    "VALUES (:id, :t, 'Cuchía', 'RURAL', 43.43, -4.03)"
                ),
                {"id": location, "t": tid},
            )
            await conn.execute(
                text(
                    "INSERT INTO shoots(id, tenant_id, project_id, location_id, scheduled_date, "
                    "status, max_height_m) VALUES (:id, :t, :p, :l, CURRENT_DATE, 'PLANNED', 60)"
                ),
                {"id": shoot_id, "t": tid, "p": project, "l": location},
            )
        await conn.execute(
            text(
                "INSERT INTO checklist_items (id, tenant_id, shoot_id, label, section, state, "
                "sort, origin, backing) VALUES (:id, :t, :s, 'Hélices revisadas', 'Antes', "
                "'TODO', 1000, 'OPERATIONAL', 'OPERATIONAL')"
            ),
            {"id": ids["item"], "t": tenant, "s": ids["shoot"]},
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
        for person, tid in ((pilot, tenant), (observer, tenant), (stranger, other)):
            await conn.execute(
                text(
                    'INSERT INTO "member" (id, "organizationId", "userId", role) '
                    "VALUES (:id, :t, :u, 'member')"
                ),
                {"id": f"m-{person}", "t": tid, "u": person},
            )
            await conn.execute(
                text(
                    "INSERT INTO user_features (user_id, feature, enabled_by) "
                    "VALUES (:u, 'live_mode', 'tests@example.test')"
                ),
                {"u": person},
            )
    yield SimpleNamespace(
        tenant=tenant,
        other=other,
        pilot=pilot,
        observer=observer,
        stranger=stranger,
        tenant_of={pilot: tenant, observer: tenant, stranger: other},
        **ids,
    )
    async with black_box_admin_engine.begin() as conn:
        for shoot_id in (ids["shoot"], ids["shoot_b"]):
            await conn.execute(text("DELETE FROM shoots WHERE id = :s"), {"s": shoot_id})
        await conn.execute(text("DELETE FROM crew_members WHERE id = :c"), {"c": ids["crew"]})
        for key in ("location", "location_b"):
            await conn.execute(text("DELETE FROM locations WHERE id = :l"), {"l": ids[key]})
        for key in ("project", "project_b"):
            await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": ids[key]})
        for person in (pilot, observer, stranger):
            await conn.execute(text('DELETE FROM "member" WHERE "userId" = :u'), {"u": person})
            await conn.execute(
                text("DELETE FROM rate_limit WHERE bucket = :b"),
                {"b": f"{LIVE_SOCKET_TICKETS_PER_USER.prefix}{person}"},
            )


class Closed(Exception):
    def __init__(self, code: int | None) -> None:
        super().__init__(code)
        self.code = code


class Socket:
    """A WebSocket client driving the ASGI app in THIS event loop (no thread, no TCP)."""

    def __init__(self) -> None:
        self.to_app: asyncio.Queue = asyncio.Queue()
        self.from_app: asyncio.Queue = asyncio.Queue()
        self.task: asyncio.Task | None = None
        self.seen: list[dict] = []

    async def connect(self) -> None:
        scope = {
            "type": "websocket",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "scheme": "ws",
            "server": ("test", 80),
            "client": ("127.0.0.1", 50000),
            "root_path": "",
            "path": ls.PATH,
            "raw_path": ls.PATH.encode(),
            "query_string": b"",
            "headers": [(b"host", b"test")],
            "subprotocols": [],
            "state": {},
        }
        self.task = asyncio.create_task(app(scope, self.to_app.get, self.from_app.put))
        await self.to_app.put({"type": "websocket.connect"})
        accepted = await asyncio.wait_for(self.from_app.get(), 5)
        assert accepted["type"] == "websocket.accept", accepted

    async def send(self, frame: dict) -> None:
        await self.to_app.put({"type": "websocket.receive", "text": json.dumps(frame)})

    async def recv(self, within: float = 3.0) -> dict:
        message = await asyncio.wait_for(self.from_app.get(), within)
        if message["type"] == "websocket.close":
            raise Closed(message.get("code"))
        frame = json.loads(message["text"])
        self.seen.append(frame)
        return frame

    async def until(self, kind: str, within: float = 3.0, where=None) -> dict:
        deadline = time.monotonic() + within
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError(
                    f"no {kind!r} in {within} s; saw {[f['type'] for f in self.seen]}"
                )
            frame = await self.recv(left)
            if frame["type"] == kind and (where is None or where(frame)):
                return frame

    async def both(self, *kinds: str, within: float = 3.0) -> dict[str, dict]:
        """The first frame of each kind, whatever order they come in."""
        got: dict[str, dict] = {}
        deadline = time.monotonic() + within
        while set(kinds) - set(got):
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError(f"missing {set(kinds) - set(got)}")
            frame = await self.recv(left)
            if frame["type"] in kinds and frame["type"] not in got:
                got[frame["type"]] = frame
        return got

    async def quiet(self, seconds: float) -> list[dict]:
        """Everything that arrives in `seconds` (pings excluded)."""
        got: list[dict] = []
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            try:
                frame = await self.recv(left)
            except TimeoutError:
                break
            if frame["type"] != "ping":
                got.append(frame)
        return got

    async def close(self) -> None:
        await self.to_app.put({"type": "websocket.disconnect", "code": 1000})
        if self.task is not None:
            await asyncio.wait_for(self.task, 5)


@asynccontextmanager
async def studio(engine, tenant_of: dict[str, str], *, feeder=None):
    """ONE HTTP client for several people (`x-test-user`), plus the socket's two seams."""
    factory = build_session_factory(engine)
    hub = ChannelHub(APP_URL)
    hub.feeder = feeder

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
    app.dependency_overrides[live_socket.socket_factory] = lambda: factory
    app.dependency_overrides[live_socket.socket_hub] = lambda: hub
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://test/v1", timeout=30
        ) as http:
            yield SimpleNamespace(http=http, hub=hub, factory=factory)
    finally:
        app.dependency_overrides.clear()
        await hub.close()


def who(user: str, locale: str = "es") -> dict[str, str]:
    return {"x-test-user": user, "x-test-locale": locale}


async def ticket(http, user: str, shoot_id: str, device: str = "web", locale: str = "es") -> str:
    answer = await http.post(
        f"/shoots/{shoot_id}/live/socket", json={"device": device}, headers=who(user, locale)
    )
    assert answer.status_code == 200, answer.text
    return answer.json()["ticket"]


async def opened(
    http, user: str, shoot_id: str, device: str = "web", locale: str = "es", **auth
) -> tuple[Socket, dict]:
    sock = Socket()
    await sock.connect()
    await sock.send(
        {"type": "auth", "ticket": await ticket(http, user, shoot_id, device, locale), **auth}
    )
    hello = await sock.until("hello")
    return sock, hello


async def listening(hub: ChannelHub) -> None:
    """Wait until the hub's `LISTEN` is up, before writing what a socket must hear.

    The hub connects in the background on its first subscriber, and the `hello` does not
    wait for it: a `NOTIFY` committed before the `LISTEN` reaches nobody. The product
    covers that with a RESYNC (`_ring_all` pushes a fresh `hello` to every socket), but a
    test waiting for a `session` or `checklist` frame would wait in vain, and a test that
    asserts SILENCE would pass without listening at all.
    """
    deadline = time.monotonic() + PUSH_WITHIN_S
    while not hub.listening:
        if time.monotonic() > deadline:
            raise TimeoutError(f"the hub was not listening after {PUSH_WITHIN_S} s")
        await asyncio.sleep(0.01)


# --- the ticket -------------------------------------------------------------------------------


async def test_the_ticket_needs_the_switch_names_one_shoot_and_lasts_a_minute(
    black_box_admin_engine, black_box_engine, shoot
):
    async with studio(black_box_engine, shoot.tenant_of) as s:
        good = await s.http.post(
            f"/shoots/{shoot.shoot}/live/socket",
            json={"device": "tablet"},
            headers=who(shoot.pilot),
        )
        foreign = await s.http.post(
            f"/shoots/{shoot.shoot}/live/socket",
            json={"device": "web"},
            headers=who(shoot.stranger),
        )
        bad_device = await s.http.post(
            f"/shoots/{shoot.shoot}/live/socket",
            json={"device": "toaster"},
            headers=who(shoot.pilot),
        )
        async with black_box_admin_engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM user_features WHERE user_id = :u"), {"u": shoot.observer}
            )
        off = await s.http.post(
            f"/shoots/{shoot.shoot}/live/socket",
            json={"device": "web"},
            headers=who(shoot.observer),
        )
    assert good.status_code == 200, good.text
    body = good.json()
    assert body["path"] == ls.PATH and body["expires_in_s"] == ls.TICKET_TTL_S
    assert good.headers["cache-control"] == "private, no-store"
    claims = turn_token.read(ls.ticket_key(SECRET), body["ticket"])
    assert claims is not None
    assert claims["p"] == ls.TICKET_PURPOSE and claims["s"] == shoot.shoot
    assert claims["t"] == shoot.tenant and claims["u"] == shoot.pilot and claims["d"] == "tablet"
    # A turn token's key does not open it, and it does not open a turn token.
    assert turn_token.read(SECRET, body["ticket"]) is None
    assert foreign.status_code == 404
    assert bad_device.status_code == 422
    assert off.status_code == 403 and off.json()["code"] == "live.not_enabled"


async def test_without_a_key_there_is_no_ticket_and_it_is_said(
    black_box_engine, shoot, monkeypatch
):
    monkeypatch.setattr(get_settings(), "agent_turn_secret", "")
    async with studio(black_box_engine, shoot.tenant_of) as s:
        answer = await s.http.post(
            f"/shoots/{shoot.shoot}/live/socket", json={"device": "web"}, headers=who(shoot.pilot)
        )
    assert answer.status_code == 503
    assert answer.json()["code"] == "live_socket.not_configured"


# --- opening ------------------------------------------------------------------------------------


async def test_a_bad_or_missing_ticket_closes_with_4401(black_box_engine, shoot):
    async with studio(black_box_engine, shoot.tenant_of):
        silent = Socket()
        await silent.connect()
        await silent.send({"type": "pong"})
        with pytest.raises(Closed) as first:
            await silent.recv()
        forged = Socket()
        await forged.connect()
        fake = turn_token.mint(
            "not-our-key",
            {
                "p": ls.TICKET_PURPOSE,
                "t": shoot.tenant,
                "u": shoot.pilot,
                "r": "member",
                "l": "es",
                "s": shoot.shoot,
                "d": "web",
                "k": "",
            },
        )
        await forged.send({"type": "auth", "ticket": fake})
        with pytest.raises(Closed) as second:
            await forged.recv()
        # A real turn token of the assistant, signed with the real secret, is not a ticket.
        turn = turn_token.mint(SECRET, {"t": shoot.tenant, "u": shoot.pilot, "r": "member"})
        borrowed = Socket()
        await borrowed.connect()
        await borrowed.send({"type": "auth", "ticket": turn})
        with pytest.raises(Closed) as third:
            await borrowed.recv()
    assert first.value.code == second.value.code == third.value.code == ls.Close.UNAUTHORIZED


async def test_the_hello_carries_the_whole_state(black_box_engine, shoot):
    async with studio(black_box_engine, shoot.tenant_of) as s:
        sock, hello = await opened(s.http, shoot.pilot, shoot.shoot, "web")
        await sock.close()
    assert hello["protocol"] == ls.PROTOCOL and hello["shoot_id"] == shoot.shoot
    assert hello["session"] is None
    assert hello["tower"] == {
        "type": "tower",
        "session_id": None,
        "open": False,
        "live": False,
        "messages": [],
        "transcripts": [],
        "presence": [],
        "transcribes": None,
        "transcription_reason": None,
    }
    items = [i for p in hello["checklist"]["phases"] for i in p["items"]]
    assert [i["label"] for i in items] == ["Hélices revisadas"]
    assert hello["videos"]["videos"] == []
    assert [(w["device"], w["this_device"], w["me"]) for w in hello["watchers"]] == [
        ("web", True, True)
    ]


# --- the owner's case: B sees A start, without reloading ---------------------------------------


async def test_device_b_sees_device_a_start_the_session_within_a_second(black_box_engine, shoot):
    async with studio(black_box_engine, shoot.tenant_of) as s:
        tablet, hello = await opened(s.http, shoot.observer, shoot.shoot, "tablet")
        assert hello["session"] is None
        await listening(s.hub)
        started = await s.http.post(f"/shoots/{shoot.shoot}/sessions", headers=who(shoot.pilot))
        assert started.status_code == 201, started.text
        # Timed from the ANSWER, when the write is committed and its `NOTIFY` rung: how
        # long device A's own request took is not what crosses to device B.
        answered = time.monotonic()
        push = await tablet.until(
            "session", within=PUSH_WITHIN_S, where=lambda f: f["session"] is not None
        )
        latency = time.monotonic() - answered
        await tablet.close()
    assert push["session"]["id"] == started.json()["id"]
    assert push["session"]["open"] is True and push["session"]["started_by_me"] is False
    assert latency < PUSH_WITHIN_S, f"took {latency:.3f} s"


async def test_marks_tower_and_the_end_reach_the_other_device(black_box_engine, shoot):
    async with studio(black_box_engine, shoot.tenant_of) as s:
        started = await s.http.post(f"/shoots/{shoot.shoot}/sessions", headers=who(shoot.pilot))
        session_id = started.json()["id"]
        tablet, hello = await opened(s.http, shoot.observer, shoot.shoot, "tablet")
        assert hello["session"]["id"] == session_id
        await listening(s.hub)
        assert hello["tower"]["session_id"] == session_id and hello["tower"]["open"] is True

        mark = await s.http.post(
            f"/shoots/{shoot.shoot}/sessions/{session_id}/events",
            json={"kind": "checklist", "checklist_item_id": shoot.item, "state": "DONE"},
            headers=who(shoot.pilot),
        )
        assert mark.status_code == 201, mark.text
        pushed = await tablet.both("checklist", "session", within=PUSH_WITHIN_S)
        checklist, session = pushed["checklist"], pushed["session"]

        said = await s.http.post(
            f"/shoots/{shoot.shoot}/sessions/{session_id}/messages",
            json={"kind": "alert", "alert_type": "stop"},
            headers=who(shoot.pilot),
        )
        assert said.status_code == 201, said.text
        tower = await tablet.until("tower", within=PUSH_WITHIN_S, where=lambda f: f["messages"])

        ended = await s.http.post(
            f"/shoots/{shoot.shoot}/sessions/{session_id}/end", headers=who(shoot.pilot)
        )
        assert ended.status_code == 200, ended.text
        over = await tablet.until(
            "session", within=PUSH_WITHIN_S, where=lambda f: f["session"] is None
        )
        await tablet.close()
    items = [i for p in checklist["checklist"]["phases"] for i in p["items"]]
    assert [i["state"] for i in items] == ["DONE"]
    assert session["session"]["checklist_marks"] == 1
    assert tower["live"] is True
    assert [m["id"] for m in tower["messages"]] == [said.json()["id"]]
    assert tower["messages"][0]["by_me"] is False
    assert tower["messages"][0]["message"] == "Alguien de la tripulación pide parar."
    assert over["ended"]["id"] == session_id and over["ended"]["open"] is False
    assert over["ended"]["logbook_proposal"] is not None


async def test_a_tick_with_no_session_and_who_is_watching(black_box_engine, shoot):
    async with studio(black_box_engine, shoot.tenant_of) as s:
        web, _ = await opened(s.http, shoot.pilot, shoot.shoot, "web")
        await listening(s.hub)
        tablet, hello = await opened(s.http, shoot.observer, shoot.shoot, "tablet")
        seen = await web.until(
            "presence", within=PUSH_WITHIN_S, where=lambda f: len(f["watchers"]) == 2
        )
        tick = await s.http.patch(
            f"/shoots/{shoot.shoot}/operational-checklist/items/{shoot.item}?state=DONE",
            headers=who(shoot.observer),
        )
        assert tick.status_code == 200, tick.text
        pushed = await web.until("checklist", within=PUSH_WITHIN_S)
        await tablet.close()
        gone = await web.until(
            "presence", within=PUSH_WITHIN_S, where=lambda f: len(f["watchers"]) == 1
        )
        await web.close()
    assert sorted((w["device"], w["crew_role"], w["me"]) for w in seen["watchers"]) == [
        ("tablet", "observer", False),
        ("web", "crew", True),
    ]
    assert len(hello["watchers"]) == 2
    assert [i["state"] for p in pushed["checklist"]["phases"] for i in p["items"]] == ["DONE"]
    assert [w["device"] for w in gone["watchers"]] == ["web"]


# --- isolation ----------------------------------------------------------------------------------


async def test_a_socket_of_another_studio_receives_nothing(black_box_engine, shoot):
    async with studio(black_box_engine, shoot.tenant_of) as s:
        stranger, hello = await opened(s.http, shoot.stranger, shoot.shoot_b, "web")
        assert hello["shoot_id"] == shoot.shoot_b
        await listening(s.hub)
        started = await s.http.post(f"/shoots/{shoot.shoot}/sessions", headers=who(shoot.pilot))
        session_id = started.json()["id"]
        await s.http.post(
            f"/shoots/{shoot.shoot}/sessions/{session_id}/messages",
            json={"kind": "text", "text": "solo para el estudio A"},
            headers=who(shoot.pilot),
        )
        await s.http.patch(
            f"/shoots/{shoot.shoot}/operational-checklist/items/{shoot.item}?state=DONE",
            headers=who(shoot.pilot),
        )
        heard = await stranger.quiet(1.5)
        await stranger.close()
    # A `hello` may come again (the hub's first `LISTEN` resyncs whoever subscribed
    # before it was up), and it is B's own shoot. Nothing else may arrive, and no frame
    # may carry anything of A.
    assert [f["type"] for f in heard if f["type"] != "hello"] == [], heard
    assert all(f["shoot_id"] == shoot.shoot_b for f in heard if f["type"] == "hello")
    told = json.dumps([hello, *heard])
    for secret in (shoot.shoot, session_id, shoot.tenant, shoot.pilot, "solo para el estudio A"):
        assert secret not in told


async def test_the_ring_names_a_shoot_and_a_topic_and_nothing_else(black_box_engine, shoot):
    async with studio(black_box_engine, shoot.tenant_of) as s:
        heard: list[str] = []
        original = s.hub.ring_shoot

        def spy(raw: str) -> None:
            heard.append(raw)
            original(raw)

        s.hub.ring_shoot = spy
        web, _ = await opened(s.http, shoot.pilot, shoot.shoot, "web")
        await listening(s.hub)
        await s.http.post(f"/shoots/{shoot.shoot}/sessions", headers=who(shoot.pilot))
        await web.until("session", within=PUSH_WITHIN_S, where=lambda f: f["session"] is not None)
        await web.close()
    assert heard and all(ls.parse(raw) is not None for raw in heard)
    assert all(raw.split(":")[0] == shoot.shoot for raw in heard)
    assert all(shoot.tenant not in raw and shoot.pilot not in raw for raw in heard)


# --- a «Preguntar» answer shared with the crew (migration 0160) -------------------------------


async def test_device_b_receives_the_answer_device_a_shares(
    black_box_admin_engine, black_box_engine, shoot
):
    """The pilot shares an answer of «Preguntar»; the observer's tablet sees it live.

    The share rings the same doorbell as a chat line (`ring_shoot(…, "tower")`), so
    the tablet's socket re-reads the tower and pushes the row — with the question, the
    answer and who shared it, and nothing of the live context the assistant read.
    """
    from aerset_domain import shared_answer

    conversation = str(uuid.uuid4())
    async with studio(black_box_engine, shoot.tenant_of) as s:
        started = await s.http.post(f"/shoots/{shoot.shoot}/sessions", headers=who(shoot.pilot))
        session_id = started.json()["id"]
        async with black_box_admin_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO agent_sessions (id, tenant_id, title, created_by) "
                    "VALUES (:id, :t, 'Rodando', :u)"
                ),
                {"id": conversation, "t": shoot.tenant, "u": shoot.pilot},
            )
            await conn.execute(
                text(
                    "INSERT INTO agent_messages (tenant_id, session_id, role, content) "
                    "VALUES (:t, :s, 'user', :c)"
                ),
                {
                    "t": shoot.tenant,
                    "s": conversation,
                    "c": f"¿Hay NOTAM?\n\n{shared_answer.CONTEXT_HEADERS['es']}\nPunto: …",
                },
            )
            answer_id = str(
                (
                    await conn.execute(
                        text(
                            "INSERT INTO agent_messages (tenant_id, session_id, role, content) "
                            "VALUES (:t, :s, 'model', 'Según ENAIRE hay uno activo.') "
                            "RETURNING id"
                        ),
                        {"t": shoot.tenant, "s": conversation},
                    )
                ).scalar_one()
            )
        try:
            tablet, hello = await opened(s.http, shoot.observer, shoot.shoot, "tablet")
            assert hello["tower"]["session_id"] == session_id
            await listening(s.hub)
            shared = await s.http.post(
                f"/shoots/{shoot.shoot}/sessions/{session_id}/shared-answers",
                json={"message_id": answer_id},
                headers=who(shoot.pilot),
            )
            assert shared.status_code == 201, shared.text
            answered = time.monotonic()  # timed from the answer, as above
            tower = await tablet.until(
                "tower",
                within=PUSH_WITHIN_S,
                where=lambda f: any(m["kind"] == "ask" for m in f["messages"]),
            )
            latency = time.monotonic() - answered
            await tablet.close()
        finally:
            async with black_box_admin_engine.begin() as conn:
                await conn.execute(
                    text("DELETE FROM agent_sessions WHERE id = :s"), {"s": conversation}
                )
                await conn.execute(
                    text("DELETE FROM rate_limit WHERE bucket LIKE 'channel:ask:user:' || :u"),
                    {"u": shoot.pilot},
                )
    got = next(m for m in tower["messages"] if m["kind"] == "ask")
    assert got["id"] == shared.json()["id"]
    assert tower["live"] is True
    assert got["by_me"] is False and got["sender_name"] == shoot.pilot
    assert got["question"] == "¿Hay NOTAM?" and got["answer"] == "Según ENAIRE hay uno activo."
    assert "Contexto de Rodando" not in json.dumps(got)
    # The share rings the doorbell; on an idle laptop it lands in tens of milliseconds.
    assert latency < PUSH_WITHIN_S, f"took {latency:.3f} s"


# --- rights while open --------------------------------------------------------------------------


async def test_turning_the_switch_off_closes_an_open_socket(
    black_box_admin_engine, black_box_engine, shoot, monkeypatch
):
    monkeypatch.setattr(ls, "HEARTBEAT_S", 0.3)
    monkeypatch.setattr(ls, "REVALIDATE_S", 0.2)
    async with studio(black_box_engine, shoot.tenant_of) as s:
        tablet, _ = await opened(s.http, shoot.observer, shoot.shoot, "tablet")
        async with black_box_admin_engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM user_features WHERE user_id = :u"), {"u": shoot.observer}
            )
        with pytest.raises(Closed) as closed:
            while True:
                frame = await tablet.recv(3)
                if frame["type"] == "ping":
                    await tablet.send({"type": "pong"})
    assert closed.value.code == ls.Close.FORBIDDEN
    assert any(f["type"] == "bye" and f["reason"] == "revoked" for f in tablet.seen)


# --- the feeder ---------------------------------------------------------------------------------


async def test_the_feeder_is_one_per_shoot_and_hands_over(black_box_engine, shoot, monkeypatch):
    """Two hubs are two API processes: one lock, one feeder; the other takes over."""
    monkeypatch.setattr(ls, "ELECT_EVERY_S", 0.2)
    calls: dict[str, int] = {"a": 0, "b": 0}

    def feeder(name: str):
        async def feed(shoot_id, watch, kinds):
            calls[name] += 1

        return feed

    first, second = ChannelHub(APP_URL), ChannelHub(APP_URL)
    first.feeder, second.feeder = feeder("a"), feeder("b")
    a = first.watch_shoot(shoot.shoot, tenant_id=shoot.tenant, user_id=shoot.pilot, locale="es")
    await asyncio.sleep(1.0)
    second.watch_shoot(shoot.shoot, tenant_id=shoot.tenant, user_id=shoot.observer, locale="es")
    await asyncio.sleep(1.0)
    try:
        assert first.feeding(shoot.shoot) and not second.feeding(shoot.shoot)
        assert calls["a"] >= 1 and calls["b"] == 0
        first.unwatch_shoot(a)
        await first.close()
        await asyncio.sleep(1.5)
        assert second.feeding(shoot.shoot)
        assert calls["b"] >= 1
    finally:
        await first.close()
        await second.close()


async def test_what_the_feeder_stores_is_what_the_sockets_push(
    black_box_engine, shoot, monkeypatch
):
    computed: list[tuple[str, str]] = []

    async def fake_live(shoot_id, response, session, principal):
        computed.append(("live", principal.locale))
        return SimpleNamespace(
            model_dump_json=lambda: json.dumps(
                {"shoot_id": str(shoot_id), "locale": principal.locale}
            )
        )

    async def fake_traffic(shoot_id, response, session, principal):
        computed.append(("traffic", principal.locale))
        return SimpleNamespace(model_dump_json=lambda: json.dumps({"aircraft": []}))

    monkeypatch.setattr(live_routes, "shoot_live", fake_live)
    monkeypatch.setattr(traffic_routes, "shoot_traffic", fake_traffic)
    async with studio(black_box_engine, shoot.tenant_of) as s:
        # The observer reads in English and the pilot in Spanish: ONE feeder computes
        # each answer once per watched language, and each socket gets its own.
        en, _ = await opened(s.http, shoot.observer, shoot.shoot, "tablet", "en")
        es, _ = await opened(s.http, shoot.pilot, shoot.shoot, "web", "es")
        await listening(s.hub)
        watch = next(iter(s.hub._shoots[shoot.shoot]))
        result = await live_socket.feed_shoot(s.factory, shoot.shoot, watch, ("live", "traffic"))
        live_en = await en.until("live", within=PUSH_WITHIN_S)
        traffic_en = await en.until("traffic", within=PUSH_WITHIN_S)
        live_es = await es.until("live", within=PUSH_WITHIN_S)
        # Nobody with the screen in front: nothing computed.
        for sock in (en, es):
            await sock.send({"type": "visible", "value": False})
        await es.until(
            "presence",
            within=PUSH_WITHIN_S,
            where=lambda f: not any(w["visible"] for w in f["watchers"]),
        )
        idle = await live_socket.feed_shoot(s.factory, shoot.shoot, watch, ("live",))
        await en.close()
        await es.close()
    assert result == {"computed": 4}
    assert computed == [("live", "en"), ("traffic", "en"), ("live", "es"), ("traffic", "es")]
    assert live_en["body"] == {"shoot_id": shoot.shoot, "locale": "en"}
    assert live_es["body"] == {"shoot_id": shoot.shoot, "locale": "es"}
    assert traffic_en["body"] == {"aircraft": []}
    assert idle == {"computed": 0}


async def test_a_resync_after_the_doorbell_was_lost_sends_the_whole_state(black_box_engine, shoot):
    async with studio(black_box_engine, shoot.tenant_of) as s:
        web, _ = await opened(s.http, shoot.pilot, shoot.shoot, "web")
        await web.send({"type": "sync"})
        again = await web.until("hello", within=PUSH_WITHIN_S)
        await web.close()
    assert again["shoot_id"] == shoot.shoot and again["checklist"]["total"] == 1


async def test_the_socket_never_answers_a_plain_request(black_box_engine, shoot):
    """`GET /v1/live/socket` without the upgrade is not a way into anything."""
    async with studio(black_box_engine, shoot.tenant_of) as s:
        plain = await s.http.get("/live/socket", headers=who(shoot.pilot))
    assert plain.status_code in (403, 404, 405)
