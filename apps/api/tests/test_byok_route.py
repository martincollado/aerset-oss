# SPDX-License-Identifier: AGPL-3.0-or-later
"""The assistant route with the studio's OWN key, through the real ASGI stack (#612, D5-D7).

The agent is doubled at the NETWORK (`httpx2.MockTransport` behind the real `relay_turn`,
the way `test_agent_cable.py` does), so what is asserted is what this API actually sends and
writes:

  1. The headers carry the studio's key; the gateway (our credits) key is NOT there.
  2. The model in the body is the banked model of the key, not the plan's.
  3. A Gratis studio OVER its monthly cap still gets the turn, and the row says whose money
     it was: `agent_query_byok`, tokens kept, cost zero, and the plan's counter unmoved.
  4. A key the provider refused is a refusal BEFORE anything is relayed: no fallback to ours.
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from typing import Any

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.agent_link import relay_turn
from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
AGENT_URL = "http://aerset-agent-svc"
GEMINI_KEY = "AIzaSyCANARY-route-do-not-leak-0000x7Qp"

TURN = {
    "type": "turn",
    "answer": "No consta ningún plazo.",
    "backend": "pydantic-ai",
    "model": "gemini-3.6-flash",
    "usage": {"input": 5820, "output": 61, "reasoning": 0, "cached": 0},
    "calls": [],
    "citations": [],
    "truncated": False,
    "empty": False,
    "embedding": [],
    "geocoding": [],
    "trace_id": "abcdef0123456789abcdef0123456789",
}


def _sse(*events: dict[str, Any]) -> bytes:
    return b"".join(f"data: {json.dumps(e, ensure_ascii=False)}\n\n".encode() for e in events)


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover
        await engine.dispose()
        pytest.skip(f"no database: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def studio(owner):
    s = uuid.uuid4().hex[:10]
    d = {"org": f"byokr-{s}", "user": f"u-{s}", "token": f"tk-{s}"}
    async with owner.begin() as c:
        await c.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": d["org"]},
        )
        await c.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": d["org"]}
        )
        await c.execute(
            text('INSERT INTO "user"(id,name,email) VALUES (:u,:u,:e)'),
            {"u": d["user"], "e": f"{d['user']}@ejemplo.test"},
        )
        await c.execute(
            text('INSERT INTO "member"(id,"organizationId","userId",role) VALUES (:i,:o,:u,:r)'),
            {"i": f"m-{s}", "o": d["org"], "u": d["user"], "r": "owner"},
        )
        await c.execute(
            text(
                'INSERT INTO "session"(id,"expiresAt",token,"userId","activeOrganizationId") '
                "VALUES (:i, now() + interval '1 day', :tk, :u, :o)"
            ),
            {"i": f"s-{s}", "tk": d["token"], "u": d["user"], "o": d["org"]},
        )
        # Gratis allows 9 platform turns a month plus the one-time trial of 10: spend both.
        for kind in ("agent_query", "agent_query_trial"):
            for _ in range(10):
                await c.execute(
                    text("INSERT INTO usage_events (tenant_id, kind) VALUES (:t, :k)"),
                    {"t": d["org"], "k": kind},
                )
    yield d
    async with owner.begin() as c:
        await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["org"]})
        await c.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": d["user"]})


@pytest.fixture
def relaying(monkeypatch):
    from fastapi.testclient import TestClient

    import aerset_api.routes.agent as agent_routes
    from aerset_api import auth as auth_mod
    from aerset_api.config import get_settings
    from aerset_api.main import app

    monkeypatch.setenv("BYOK_KEK", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("AGENT_URL", AGENT_URL)
    monkeypatch.setenv("DEV_AUTH_BYPASS", "false")
    monkeypatch.setenv("ENVIRONMENT", "local")

    async def valid(provider, plaintext, **_):
        return "valid"

    monkeypatch.setattr("aerset_domain.byok.validate", valid)
    get_settings.cache_clear()
    auth_mod._cache.clear()
    seen: list[dict[str, Any]] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            content=_sse({"type": "delta", "text": "No consta ningún plazo."}, TURN),
            headers={"content-type": "text/event-stream"},
        )

    transport = httpx2.MockTransport(handle)

    def wrapped(base_url, body, **kwargs):
        seen.append({"body": body, **kwargs})
        return relay_turn(base_url, body, transport=transport, **kwargs)

    monkeypatch.setattr(agent_routes, "relay_turn", wrapped)
    try:
        with TestClient(app) as client:
            yield client, seen
    finally:
        get_settings.cache_clear()


def _as(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _ask(client, token):
    with client.stream(
        "POST",
        "/v1/agent/chat/stream",
        json={"message": "¿plazo para un vuelo nocturno?"},
        headers=_as(token),
    ) as response:
        body = response.read().decode()
        return response.status_code, body


@pytest.mark.asyncio
async def test_over_the_plan_cap_with_an_own_key_the_turn_goes_direct_and_costs_us_nothing(
    relaying, studio, owner
):
    client, seen = relaying
    assert (
        client.put(
            "/v1/ai/keys/gemini", json={"key": GEMINI_KEY}, headers=_as(studio["token"])
        ).status_code
        == 200
    )
    status, payload = _ask(client, studio["token"])
    assert status == 200 and "No consta" in payload
    assert GEMINI_KEY not in payload

    assert len(seen) == 1
    relayed = seen[0]
    route = relayed["byok"]
    assert route is not None and route.model == "gemini-3.6-flash"
    assert relayed.get("gateway") is None, "our credits' key must not ride on a BYOK turn"
    assert relayed["body"]["model"] == "gemini-3.6-flash"
    assert GEMINI_KEY not in json.dumps(relayed["body"]), "the key must never be in the body"
    assert GEMINI_KEY not in repr(route) and GEMINI_KEY not in repr(relayed)

    async with owner.connect() as c:
        rows = (
            (
                await c.execute(
                    text(
                        "SELECT kind, cost_nanoeuros, input_tokens, unit_prices "
                        "FROM usage_events WHERE tenant_id = :t ORDER BY created_at"
                    ),
                    {"t": studio["org"]},
                )
            )
            .mappings()
            .all()
        )
    mine = [r for r in rows if r["kind"] == "agent_query_byok"]
    assert len(mine) == 1
    assert mine[0]["cost_nanoeuros"] == 0 and mine[0]["input_tokens"] == 5820
    assert mine[0]["unit_prices"]["payer"] == "byok"
    assert sum(r["kind"] == "agent_query" for r in rows) == 10, "the plan's counter moved"


@pytest.mark.asyncio
async def test_without_a_key_the_same_studio_is_refused_by_its_cap(relaying, studio):
    client, seen = relaying
    status, _payload = _ask(client, studio["token"])
    assert status == 402
    assert seen == [], "a refused turn must relay nothing"


@pytest.mark.asyncio
async def test_a_key_the_provider_refused_is_a_refusal_never_a_turn_on_ours(
    relaying, studio, owner
):
    client, seen = relaying
    client.put("/v1/ai/keys/gemini", json={"key": GEMINI_KEY}, headers=_as(studio["token"]))
    async with owner.begin() as c:
        await c.execute(
            text("UPDATE ai_provider_keys SET status = 'invalid' WHERE tenant_id = :t"),
            {"t": studio["org"]},
        )
    status, payload = _ask(client, studio["token"])
    assert seen == [], "a BYOK studio whose key failed must NOT fall to the platform's"
    assert status == 422
    assert GEMINI_KEY not in payload


@pytest.mark.asyncio
async def test_without_a_row_a_missing_kek_never_matters(relaying, studio, monkeypatch):
    """stg has no `BYOK_KEK` until the rotation: a studio with NO key must see the platform's
    ordinary answer (here its cap, 402), never a 500 from opening a key it does not have."""
    from aerset_api.config import get_settings

    client, seen = relaying
    monkeypatch.delenv("BYOK_KEK", raising=False)
    get_settings.cache_clear()
    status, _payload = _ask(client, studio["token"])
    assert status == 402 and seen == []


@pytest.mark.asyncio
async def test_a_key_without_an_agent_is_refused_never_run_on_our_key(
    relaying, studio, monkeypatch
):
    """The in-process engine would spend OUR key on a turn reserved as the studio's own."""
    from aerset_api.config import get_settings

    client, seen = relaying
    client.put("/v1/ai/keys/gemini", json={"key": GEMINI_KEY}, headers=_as(studio["token"]))
    monkeypatch.setenv("AGENT_URL", "")
    get_settings.cache_clear()
    status, payload = _ask(client, studio["token"])
    assert seen == []
    assert status == 409 and GEMINI_KEY not in payload


@pytest.mark.asyncio
async def test_a_fresh_free_studio_is_served_on_its_trial_and_the_row_says_so(
    relaying, studio, owner
):
    client, seen = relaying
    async with owner.begin() as c:
        await c.execute(
            text("DELETE FROM usage_events WHERE tenant_id = :t AND kind = 'agent_query_trial'"),
            {"t": studio["org"]},
        )
    status, _payload = _ask(client, studio["token"])
    assert status == 200 and len(seen) == 1
    assert seen[0]["byok"] is None, "the trial is OUR turn, not a studio key's"
    async with owner.connect() as c:
        kinds = (
            await c.execute(
                text("SELECT kind, count(*) FROM usage_events WHERE tenant_id = :t GROUP BY kind"),
                {"t": studio["org"]},
            )
        ).all()
    by_kind = dict(kinds)
    assert by_kind.get("agent_query_trial") == 1
    assert by_kind["agent_query"] == 10, "the plan's monthly counter did not move"
