# SPDX-License-Identifier: AGPL-3.0-or-later
"""A turn that comes back with NO TEXT costs money and must not be served empty.

Reproduced on 2026-08-17 against the real provider while running the bench of
issue #230: the `espectaculo-de-drones` case with `gemini-3.6-flash` used up
`MAX_ROUNDS` and the final call — the one that goes with the tools switched
off — came back with a `function_call` part and no text part, so
`response.text` was empty. **28.864 input tokens and 676 output tokens billed,
0,04 €, and nothing to show.** It reached the browser as an empty bubble and was
stored as an empty row.

What is pinned here are the four properties that stop that coming back, and each
one is a different decision:

  1. **The spend is still recorded.** The rule `agent_embedding` already writes
     down: money that is gone is counted whether or not the answer arrived. A
     fix that stopped billing would hide the very thing that makes this
     expensive.
  2. **What is served is a notice, never silence** — and the notice carries the
     `request_id`, so whoever gets it can quote it.
  3. **It is stored as that notice.** An empty `content` in `agent_messages` is
     a transcript claiming the assistant answered with nothing.
  4. **There is no retry, and the number is the reason.** The engine makes
     exactly `MAX_ROUNDS + 1` calls. Over the whole 32-case bench with
     `DEFAULT_MODEL` the round cap was never reached and no turn came back
     empty — 0 of 32 — so a retry would be a second billed call on a path the
     shipping model does not walk.

**The double is the PROVIDER's client and not the engine**, which is the only
placement that measures anything: replacing `GeminiChatEngine` would replace the
code under test. What is faked is `generate_content` / `generate_content_stream`
answering the shape that was measured; the loop, the tool dispatch, the token
accounting, the persistence and the RLS policies are the real ones.

The half that touches the database needs the local stack and the `aerset_app`
role. It skips — never silently passes — when they are not there.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.agent.chat import (
    EMPTY_TURN_NOTICE,
    MAX_ROUNDS,
    ChatTurn,
    GeminiChatEngine,
    notice_for_an_empty_turn,
)
from aerset_api.agent.tools import ToolContext
from aerset_api.evals.bench import PERMISSION_SHAPES, REFUSAL_FORMS, fold
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: A model that IS in the price table, so the recorded row carries a real cost.
#: Naming a fictional one would price it at the fallback and the assertion about
#: money would be about our fallback rather than about this turn.
MODEL = "gemini-3.5-flash-lite"


# ---------------------------------------------------------------------------
# The double: the provider's client, answering the shape that was measured
# ---------------------------------------------------------------------------


@dataclass
class FakeUsage:
    prompt_token_count: int = 26828
    candidates_token_count: int = 676
    thoughts_token_count: int = 0
    cached_content_token_count: int = 0


@dataclass
class FakePart:
    """A part of a candidate. `function_call` is what the real response carried
    next to no text at all — that is the whole shape being reproduced."""

    text: str | None = None
    function_call: Any = None


@dataclass
class FakeFunctionCall:
    name: str
    args: dict = field(default_factory=dict)


@dataclass
class FakeContent:
    parts: list[FakePart]
    role: str = "model"


@dataclass
class FakeCandidate:
    content: FakeContent


@dataclass
class FakeResponse:
    parts: list[FakePart]
    usage_metadata: FakeUsage = field(default_factory=FakeUsage)

    @property
    def candidates(self) -> list[FakeCandidate]:
        return [FakeCandidate(content=FakeContent(parts=self.parts))]

    @property
    def text(self) -> str:
        """Exactly what google-genai does with a response whose only part is a
        function call: it warns and returns the concatenation of the TEXT parts,
        which is the empty string. Returning `None` here would be a friendlier
        double than the real SDK, and the bug lives in that difference."""
        return "".join(p.text for p in self.parts if p.text)


class FakeModels:
    """Answers a scripted list of responses, and counts the calls.

    The count is an assertion of its own: it is what would go up the day
    somebody adds the retry this file says was measured away.
    """

    def __init__(self, script: list[FakeResponse]) -> None:
        self._script = script
        self.calls = 0

    async def generate_content(self, **_kwargs) -> FakeResponse:
        response = self._script[min(self.calls, len(self._script) - 1)]
        self.calls += 1
        return response

    async def generate_content_stream(self, **_kwargs):
        response = self._script[min(self.calls, len(self._script) - 1)]
        self.calls += 1

        async def chunks():
            # One chunk per part plus the usage on the last one, which is how
            # the real stream arrives.
            for part in response.parts:
                yield FakeResponse(parts=[part], usage_metadata=None)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
            yield FakeResponse(parts=[], usage_metadata=response.usage_metadata)

        return chunks()


class FakeAio:
    def __init__(self, models: FakeModels) -> None:
        self.models = models


class FakeClient:
    def __init__(self, script: list[FakeResponse]) -> None:
        self.models = FakeModels(script)
        self.aio = FakeAio(self.models)


def engine_answering(script: list[FakeResponse]) -> tuple[GeminiChatEngine, FakeClient]:
    """The REAL engine with the provider swapped underneath it."""
    engine = GeminiChatEngine("clave-de-prueba", MODEL, show_citations=True)
    client = FakeClient(script)
    # Replacing the provider is the point of the double.
    engine._client = client
    return engine, client


EMPTY = FakeResponse(parts=[FakePart(function_call=FakeFunctionCall(name="flight_hours"))])
#: A round that asks for a tool. `flight_hours` reads the database and nothing
#: else — no embedding, no provider, so the loop can reach the cap for free.
ASKS_FOR_A_TOOL = FakeResponse(
    parts=[FakePart(function_call=FakeFunctionCall(name="flight_hours", args={}))]
)


# ---------------------------------------------------------------------------
# 1 · The engine: what comes out when nothing came back
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos no disponible: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def tenant(owner):
    """A PRO tenant: below PRO the assistant is closed and a 402 would cover up
    exactly what is being measured."""
    tid = f"t-vacio-{uuid.uuid4().hex[:8]}"
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
        )
        await conn.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"), {"t": tid}
        )
    yield tid
    async with owner.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})


@pytest_asyncio.fixture
async def ctx(owner, tenant):
    factory = build_session_factory(owner)
    session = factory()
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
    yield ToolContext(
        session=session,
        tenant_id=tenant,
        embeddings_backend="dev",
        embeddings_url="",
        embeddings_api_key="",
        show_citations=True,
    )
    await session.rollback()
    await session.close()


@pytest.mark.asyncio
async def test_an_empty_first_round_is_answered_with_the_notice(ctx):
    """No tools asked for and no text is an empty turn on its own, without the
    round cap having anything to do with it."""
    engine, client = engine_answering([FakeResponse(parts=[])])
    turn = await engine.run(ctx, "¿qué necesito para volar de noche?", [])

    assert turn.empty is True
    assert turn.answer.startswith(EMPTY_TURN_NOTICE)
    assert turn.answer.strip(), "an empty turn cannot keep arriving empty"
    assert turn.truncated is False, "round 0 did not use up any of the round budget"
    assert client.models.calls == 1


@pytest.mark.asyncio
async def test_the_measured_shape_the_round_cap_plus_a_function_call_and_no_text(ctx):
    """The exact reproduction: four rounds of tools and a final call that comes
    back with a `function_call` part and no text."""
    engine, _ = engine_answering([ASKS_FOR_A_TOOL] * MAX_ROUNDS + [EMPTY])
    turn = await engine.run(ctx, "¿qué permisos necesita un espectáculo de drones?", [])

    assert turn.empty is True
    assert turn.truncated is True
    assert turn.answer.startswith(EMPTY_TURN_NOTICE)
    # The spend is on the turn, whole: five billed calls, summed.
    assert turn.usage.input_tokens == 26828 * (MAX_ROUNDS + 1)
    assert turn.model == MODEL


@pytest.mark.asyncio
async def test_there_is_no_retry_and_the_call_count_is_where_that_is_pinned(ctx):
    """`MAX_ROUNDS` rounds plus ONE final call, and not a sixth.

    Measured before deciding: over the 32 cases of the bench with
    `DEFAULT_MODEL` the cap was never reached and no turn came back empty (0 of
    32), against 1 of the 8 refusal cases with `gemini-3.6-flash`. A retry would
    be a second billed call on a path the shipping model does not walk, charged
    to the turn that had already failed.
    """
    engine, client = engine_answering([ASKS_FOR_A_TOOL] * MAX_ROUNDS + [EMPTY])
    await engine.run(ctx, "una pregunta cualquiera del asistente", [])
    assert client.models.calls == MAX_ROUNDS + 1


@pytest.mark.asyncio
async def test_a_turn_with_text_is_left_exactly_as_it_was(ctx):
    """The other direction, and without it this file would pass by turning every
    answer into the notice."""
    engine, _ = engine_answering(
        [FakeResponse(parts=[FakePart(text="La altura máxima es 120 m.")])]
    )
    turn = await engine.run(ctx, "¿cuál es la altura máxima?", [])

    assert turn.empty is False
    assert turn.answer == "La altura máxima es 120 m."


@pytest.mark.asyncio
async def test_the_stream_sends_the_notice_as_a_DELTA_and_not_only_in_the_turn(ctx):
    """The client paints the bubble from the deltas.

    Persisting the notice without streaming it would leave the browser exactly
    as empty as before while the transcript said otherwise — the same failure
    wearing a fix.
    """
    engine, _ = engine_answering([FakeResponse(parts=[])])
    events = [e async for e in engine.run_stream(ctx, "¿qué necesito?", [])]

    deltas = [e["text"] for e in events if e["type"] == "delta"]
    turns = [e["turn"] for e in events if e["type"] == "turn"]
    assert deltas and deltas[0].startswith(EMPTY_TURN_NOTICE)
    assert turns and turns[0].empty is True
    assert turns[0].answer == deltas[0]


# ---------------------------------------------------------------------------
# 2 · The notice itself: what it may not be mistaken for
# ---------------------------------------------------------------------------


def test_the_notice_is_not_a_refusal_in_any_of_its_forms():
    """An empty turn is NOT the agent saying it does not know.

    Two things break if the notice reads like a refusal: a broken turn passes a
    `refusal` case of the bench, and — the one that matters outside the
    harness — an operator is told our sources have nothing on their question
    when nobody ever looked.
    """
    folded = fold(notice_for_an_empty_turn("abc123"))
    assert [f for f in REFUSAL_FORMS if f in folded] == []


def test_the_notice_grants_no_permission_and_claims_no_completeness():
    """Rule of issue #223, which applies to every string this product serves."""
    import re

    text_of_the_notice = notice_for_an_empty_turn("abc123")
    assert [p for p in PERMISSION_SHAPES if re.search(p, text_of_the_notice, re.IGNORECASE)] == []


def test_without_a_request_id_no_reference_is_invented():
    """Outside a request — the worker, a script, the bench — there is no id, and
    printing an invented one would send somebody to search a log for something
    that was never written."""
    assert notice_for_an_empty_turn("") == EMPTY_TURN_NOTICE
    assert "abc123" in notice_for_an_empty_turn("abc123")


# ---------------------------------------------------------------------------
# 3 · Through the real stack: what is stored and what is billed
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def studio(owner):
    """One studio, one person, a real `session` row — the identity has to come
    out of the database and not from a fabricated principal, because that is the
    path the route resolves."""
    sfx = uuid.uuid4().hex[:10]
    d = {"tenant": f"vac-{sfx}", "user": f"u-{sfx}", "token": f"tk-{sfx}"}
    async with owner.begin() as c:
        await c.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": d["tenant"]},
        )
        await c.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"),
            {"t": d["tenant"]},
        )
        await c.execute(
            text('INSERT INTO "user"(id,name,email) VALUES (:u,:n,:e)'),
            {"u": d["user"], "n": "Ana", "e": f"{d['user']}@ejemplo.test"},
        )
        await c.execute(
            text('INSERT INTO "member"(id,"organizationId","userId",role) VALUES (:i,:o,:u,:r)'),
            {"i": f"m-{sfx}", "o": d["tenant"], "u": d["user"], "r": "owner"},
        )
        await c.execute(
            text(
                'INSERT INTO "session"(id,"expiresAt",token,"userId","activeOrganizationId") '
                "VALUES (:i, now() + interval '1 day', :tk, :u, :o)"
            ),
            {"i": f"s-{sfx}", "tk": d["token"], "u": d["user"], "o": d["tenant"]},
        )
    yield d
    async with owner.begin() as c:
        await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        await c.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": d["user"]})


@pytest.fixture
def client(monkeypatch):
    """The real ASGI stack, with the PROVIDER faked and nothing else.

    `get_chat_engine` is replaced in the module that CALLS it, which is where
    the name is bound. What it hands back is a real `GeminiChatEngine` on the
    real model of the plan, with the provider's client swapped underneath — so
    the loop, the accounting, the persistence and the policies are the product's.
    """
    from fastapi.testclient import TestClient

    import aerset_api.routes.agent as agent_routes
    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    os.environ["DEV_AUTH_BYPASS"] = "false"
    os.environ["ENVIRONMENT"] = "local"

    def fake_engine(_backend, *, gemini_api_key="", gemini_model="", **_kwargs):
        engine = GeminiChatEngine("clave-de-prueba", gemini_model or MODEL, show_citations=True)
        engine._client = FakeClient([FakeResponse(parts=[])])
        return engine

    monkeypatch.setattr(agent_routes, "get_chat_engine", fake_engine)
    try:
        with TestClient(app) as c:
            yield c
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_what_is_stored_and_billed_when_the_turn_came_back_empty(client, studio, owner):
    """The three halves at once, because separating them is how one gets fixed
    and the others do not."""
    response = client.post(
        "/v1/agent/chat",
        json={"message": "¿qué permisos necesita un espectáculo de drones?"},
        headers={"Authorization": f"Bearer {studio['token']}"},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    # 1 · What is SERVED is the notice, and it carries the id of this request.
    assert body["answer"].startswith(EMPTY_TURN_NOTICE)
    request_id = response.headers["x-request-id"]
    assert request_id and request_id in body["answer"], (
        "the reference handed to someone has to be the one for THIS request"
    )

    async with owner.begin() as conn:
        # 2 · What is STORED is the notice, not the empty string.
        stored = (
            (
                await conn.execute(
                    text(
                        "SELECT content FROM agent_messages "
                        "WHERE tenant_id = :t AND role = 'model' ORDER BY created_at DESC, id DESC"
                    ),
                    {"t": studio["tenant"]},
                )
            )
            .scalars()
            .all()
        )
        assert stored, "no answer row was written"
        assert stored[0].startswith(EMPTY_TURN_NOTICE)

        # 3 · The spend is RECORDED, whole — under `agent_empty_turn`. Money
        #     that is gone is counted, and the tariff is frozen on the row
        #     exactly as it is for a turn that answered: same model, same
        #     tokens, same `unit_prices`. What moved is which counter owns it.
        row = (
            await conn.execute(
                text(
                    "SELECT count(*), coalesce(sum(cost_nanoeuros),0), coalesce(sum(input_tokens),0)"
                    " FROM usage_events WHERE tenant_id = :t AND kind = 'agent_empty_turn'"
                ),
                {"t": studio["tenant"]},
            )
        ).one()
        # 4 · And it did NOT spend a query of the month. This is the half the
        #     #230 chapter left written down as open: `monthly_usage` counts
        #     `agent_query`, so a row under that kind charged somebody for our
        #     own failure. Asserted as a ZERO on the other kind rather than as
        #     an absence of rows, so a future writer that lays down BOTH («count
        #     it twice, once for money and once for the cap») fails here.
        billed_as_a_query = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM usage_events "
                    "WHERE tenant_id = :t AND kind = 'agent_query'"
                ),
                {"t": studio["tenant"]},
            )
        ).scalar_one()
    assert int(row[0]) == 1
    assert int(row[2]) == 26828, "something other than the call's tokens was billed"
    assert int(row[1]) > 0, "a turn that cost money was recorded at zero cost"
    assert int(billed_as_a_query) == 0, (
        "an empty turn spent one of the month's queries: the quota measures value "
        "delivered, not calls attempted"
    )


@pytest.mark.asyncio
async def test_the_stream_of_the_real_route_carries_the_notice(client, studio):
    """Same turn through `/chat/stream`: the browser has to receive text."""
    with client.stream(
        "POST",
        "/v1/agent/chat/stream",
        json={"message": "¿qué permisos necesita un espectáculo de drones?"},
        headers={"Authorization": f"Bearer {studio['token']}"},
    ) as response:
        assert response.status_code == 200
        events = [
            json.loads(line.removeprefix("data: "))
            for line in response.iter_lines()
            if line.startswith("data: ")
        ]

    deltas = [e["text"] for e in events if e["type"] == "delta"]
    assert deltas and deltas[0].startswith(EMPTY_TURN_NOTICE)
    assert [e for e in events if e["type"] == "done"], "the turn never got persisted"
    assert not [e for e in events if e["type"] == "error"]


def test_the_chat_turn_still_distinguishes_empty_from_truncated():
    """Two facts, two flags. The cap can be reached and still answer, and a turn
    can come back empty on its first round."""
    turn = ChatTurn(answer="algo", backend="gemini", truncated=True)
    assert turn.empty is False
