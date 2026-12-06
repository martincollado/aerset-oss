# SPDX-License-Identifier: AGPL-3.0-or-later
"""A model the provider retires TOMORROW, which no written list can know about.

`model_eligibility.RETIRED_MODELS` is a photograph: it can only describe retirements
somebody already measured and typed. Whatever Google retires next answers 404 to
every request that names it, and until then nothing in the request path noticed.

## What was measured before any of this was written (2026-08-19)

Against `generativelanguage.googleapis.com/v1beta` with this environment's key:

  · `generateContent` on `gemini-2.5-flash-lite` → `google.genai.errors.ClientError`,
    `code=404`, `status="NOT_FOUND"`, «This model … is no longer available to new
    users». On an invented name → the SAME code and status with a DIFFERENT
    message («… is not found for API version v1beta …»). Two messages, one fact,
    which is why the detector keys on the CODE.
  · `generate_content_stream` on a retired model returns its async generator
    happily and raises **on the first iteration**. A double that raised at the
    `await` would be friendlier than the SDK, so the ones here do not.
  · Through the local ASGI stack with the provider's own exception:
    `POST /v1/agent/chat` answered **500 `text/plain`, «Internal Server Error»**,
    and `/chat/stream` answered an `error` event saying «vuelve a intentarlo» —
    an invitation to retry something that could never work.

## What is pinned here, and each one is a different decision

  1. **One dead model is SERVICE.** The turn retries once with the plan's
     reserve, the answer comes from the substitute and `model_retired_live` at
     ERROR names both — that log line is the only thing that will ever get the
     retirement written into `RETIRED_MODELS`.
  2. **Two dead models is an HONEST ERROR**, with its own message: a 503 that
     does not read like the empty-turn notice of issue #230 (which says «send it
     again», and here sending it again cannot work) and does not read like a
     refusal (which claims we looked at our sources, and here nobody looked).
  3. **Anything that is not a retirement does NOT degrade.** A 500 from the
     provider is still an outage; the ObjetoAusente rule, one floor up.
  4. **The model that travels to `record_usage` is the one that ANSWERED.**
     Asserted on the frozen `unit_prices` of the row and not only on its name,
     because the tariff is what a wrong name would silently corrupt.

The double is the PROVIDER's client, never the engine: replacing the engine
would replace the code under test. The loop, the accounting, the persistence and
the RLS policies are the product's.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from typing import Any

import pytest
import pytest_asyncio
import structlog
from google.genai import errors as genai_errors
from sqlalchemy import text

from aerset_api.agent.chat import EMPTY_TURN_NOTICE, GeminiChatEngine
from aerset_api.agent.tools import ToolContext
from aerset_api.documents.extract import extract_document
from aerset_api.evals.bench import PERMISSION_SHAPES, REFUSAL_FORMS, fold
from aerset_domain.costs import DEFAULT_MODEL, MODEL_PRICES
from aerset_domain.errors import ModelWithdrawn
from aerset_domain.imagegen import draw
from aerset_domain.model_eligibility import (
    WITHDRAWN_NOTICE,
    call_or_fall_back,
    is_a_retired_model,
)
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: The one that dies mid-flight. Eligible today — that is the point: a model in
#: `RETIRED_MODELS` never reaches a provider call, because `resolve_choice` drops it
#: first. This file is about the OTHER half. **The two swapped roles on
#: 2026-09-18**: the reserve became `gemini-3.6-flash` for every plan (the
#: six-model bench), so with the old pair the served model WAS the reserve and
#: the route answered the honest 503 of «no second rung» instead of a retry.
DEAD = "gemini-3.5-flash-lite"
#: The plan's reserve, which is `DEFAULT_MODEL` — `gemini-3.8-flash` since
#: 2026-10-20 (it was 3.6 from 2026-09-18). Its tariff differs from DEAD's
#: (1,50/7,50 against 0,30/2,50), and that difference is what makes the
#: assertion about billing say something. Read from the code, not copied, so the
#: next move of the default does not leave this file asserting the old one.
ALIVE = DEFAULT_MODEL

assert MODEL_PRICES[DEAD].input_per_million_usd != MODEL_PRICES[ALIVE].input_per_million_usd


# ---------------------------------------------------------------------------
# The double: the provider's client, answering the shapes that were measured
# ---------------------------------------------------------------------------


def a_retirement(model: str) -> genai_errors.ClientError:
    """The exception the SDK really raises, built the way the SDK builds it.

    Body copied from the live 404 of 2026-08-19, so `code`, `status` and
    `message` come out of the same code path as a real one instead of being set
    by hand on a stand-in class.
    """
    return genai_errors.ClientError(
        404,
        {
            "error": {
                "code": 404,
                "message": (
                    f"This model models/{model} is no longer available to new users. "
                    "Please update your code to use models/gemini-3.5-flash-lite."
                ),
                "status": "NOT_FOUND",
            }
        },
        None,
    )


def an_outage() -> genai_errors.ServerError:
    """A 500 from the provider: NOT a retirement, and it must stay an error."""
    return genai_errors.ServerError(
        500,
        {"error": {"code": 500, "message": "Internal error", "status": "INTERNAL"}},
        None,
    )


@dataclass
class FakeUsage:
    prompt_token_count: int = 1200
    candidates_token_count: int = 90
    thoughts_token_count: int = 0
    cached_content_token_count: int = 0


@dataclass
class FakePart:
    text: str | None = None
    function_call: Any = None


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
    usage_metadata: FakeUsage | None = field(default_factory=FakeUsage)

    @property
    def candidates(self) -> list[FakeCandidate]:
        return [FakeCandidate(content=FakeContent(parts=self.parts))]

    @property
    def text(self) -> str:
        return "".join(p.text for p in self.parts if p.text)


ANSWER = "La altura máxima es 120 m sobre el punto de despegue."

#: What the OCR surface expects back: the JSON `extract_document` parses. Written
#: out rather than reusing `ANSWER` because a `DONE` extraction is what carries
#: the model name, and a `FAILED` one deliberately carries none — «empty is not
#: zero cost, it is an unknown one».
A_READ_CERTIFICATE = (
    '{"doc_type": "seguro", "holder": "Ana", "issuer": "Aseguradora", '
    '"number": "X-1", "issued_on": "2026-01-01", "expires_on": "2027-01-01", '
    '"kind": "INSURANCE", "kind_confidence": "HIGH"}'
)


class FakeModels:
    """404s for every model in `dead`, answers `ANSWER` for anything else.

    `asked` is an assertion of its own: it is what tells «one retry» from «a
    retry loop», and what would move the day somebody adds a second rung.
    """

    def __init__(self, dead: set[str], *, outage: bool = False, says: str = ANSWER) -> None:
        self.dead = dead
        self.outage = outage
        self.says = says
        self.asked: list[str] = []

    def _answer(self, model: str) -> FakeResponse:
        self.asked.append(model)
        if self.outage:
            raise an_outage()
        if model in self.dead:
            raise a_retirement(model)
        return FakeResponse(parts=[FakePart(text=self.says)])

    async def generate_content(self, *, model: str, **_kwargs) -> FakeResponse:
        return self._answer(model)

    async def generate_content_stream(self, *, model: str, **_kwargs):
        """Returns the generator and fails ON ITERATION, like the real SDK.

        Measured on 2026-08-19: `await generate_content_stream(...)` on a retired
        model returns an `async_generator` and the `ClientError` arrives on the
        first `__anext__`. Raising at the await instead would make this double
        kinder than the provider and would let a wrapper that only guards the
        await pass while doing nothing.
        """

        async def chunks():
            response = self._answer(model)
            for part in response.parts:
                yield FakeResponse(parts=[part], usage_metadata=None)
            yield FakeResponse(parts=[], usage_metadata=response.usage_metadata)

        return chunks()


class FakeAio:
    def __init__(self, models: FakeModels) -> None:
        self.models = models


class FakeClient:
    def __init__(self, models: FakeModels) -> None:
        self.models = models
        self.aio = FakeAio(models)


def engine_where(dead: set[str], *, served=DEAD, fallback=ALIVE, outage=False):
    """The REAL engine with the provider swapped underneath it."""
    engine = GeminiChatEngine("clave-de-prueba", served, fallback_model=fallback)
    models = FakeModels(dead, outage=outage)
    engine._client = FakeClient(models)
    return engine, models


# ---------------------------------------------------------------------------
# 1 · The detector: by TYPE and CODE, never by a phrase and never wide
# ---------------------------------------------------------------------------


def test_a_404_from_the_provider_is_a_retirement_whatever_it_says():
    """Both measured messages, one verdict. Keying on «no longer available»
    would miss the second and go blind the day Google rewords the first."""
    assert is_a_retired_model(a_retirement("gemini-2.5-flash-lite")) is True
    assert (
        is_a_retired_model(
            genai_errors.ClientError(
                404,
                {
                    "error": {
                        "code": 404,
                        "message": (
                            "models/gemini-inventado is not found for API version v1beta, "
                            "or is not supported for generateContent."
                        ),
                        "status": "NOT_FOUND",
                    }
                },
                None,
            )
        )
        is True
    )


@pytest.mark.parametrize(
    "other",
    [
        an_outage(),
        genai_errors.ClientError(
            429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}}, None
        ),
        genai_errors.ClientError(
            400, {"error": {"code": 400, "message": "bad request", "status": "INVALID"}}, None
        ),
        TimeoutError("la red"),
        ValueError("cualquier otra cosa"),
    ],
)
def test_nothing_else_is_a_retirement(other):
    """The ObjetoAusente rule: an outage of the provider is still an error, and a
    wide `except` here would turn every Gemini incident into a silent downgrade."""
    assert is_a_retired_model(other) is False


def _openai_error(status: int, code: str, message: str):
    """An error the way the OpenAI SDK raises it: `APIStatusError`, and the 404
    subclass when the status is 404. The SDK reads `status_code` and `headers`
    off the response and nothing else, so a bare namespace stands in for it —
    this file may not import the SDK's own HTTP client (`test_one_http_client`)."""
    from types import SimpleNamespace

    from openai import APIStatusError, NotFoundError

    response = SimpleNamespace(status_code=status, headers={}, request=SimpleNamespace())
    body = {"error": {"type": "invalid_request_error", "code": code, "message": message}}
    cls = NotFoundError if status == 404 else APIStatusError
    return cls(message, response=response, body=body)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]


def test_openais_404_is_a_retirement_too_and_by_the_same_code():
    """Measured 2026-09-19 (#272): a name that never existed and five retired
    ones all answer 404 `model_not_found` with the same sentence — so the
    predicate reads the status and nothing else, on either provider."""
    assert (
        is_a_retired_model(
            _openai_error(
                404,
                "model_not_found",
                "The model `gpt-4-32k` does not exist or you do not have access to it.",
            )
        )
        is True
    )


@pytest.mark.parametrize(
    "status, code",
    [(429, "rate_limit_exceeded"), (400, "invalid_request_error"), (500, "server_error")],
)
def test_nothing_else_from_openai_is_a_retirement(status, code):
    assert is_a_retired_model(_openai_error(status, code, "no")) is False


# ---------------------------------------------------------------------------
# 2 · The mechanism: one retry, the reserve, and the line that shouts
# ---------------------------------------------------------------------------


async def _calling(dead: set[str], *, model=DEAD, fallback=ALIVE):
    asked: list[str] = []

    async def attempt(name: str) -> str:
        asked.append(name)
        if name in dead:
            raise a_retirement(name)
        return f"respuesta de {name}"

    result = await call_or_fall_back(attempt, model=model, fallback=fallback, surface="asistente")
    return result, asked


async def test_a_dead_model_falls_back_to_the_reserve_and_ANSWERS():
    (answer, answered_with), asked = await _calling({DEAD})
    assert answer == f"respuesta de {ALIVE}"
    assert answered_with == ALIVE, "whoever answered has to come back, or the spend is priced wrong"
    assert asked == [DEAD, ALIVE], "one single fallback, one single retry"


async def test_the_line_that_gets_the_retirement_WRITTEN_DOWN():
    """ERROR, with both models, and `served` telling the two outcomes apart.

    It is the only symptom the degraded case has: the user was served, so
    nothing else in the system will ever mention it.
    """
    with structlog.testing.capture_logs() as logs:
        await _calling({DEAD})
    lines = [entry for entry in logs if entry["event"] == "model_retired_live"]
    assert len(lines) == 1, "one fact, one line"
    assert lines[0]["log_level"] == "error"
    assert lines[0]["retired"] == DEAD
    assert lines[0]["substitute"] == ALIVE
    assert lines[0]["served"] is True
    assert lines[0]["already_written"] is False
    assert "RETIRED_MODELS" in lines[0]["hint"]


async def test_when_the_reserve_IS_the_dead_model_there_is_no_second_call():
    """Measured on 2026-08-19: all four plans carry the same three models in
    `PLAN_MODELS`, so this is the COMMON case — the served model differs from
    the reserve only where somebody chose another one in the panel. Calling the
    same name twice would 404 again and cost a round trip to learn nothing."""
    with pytest.raises(ModelWithdrawn) as caught:
        await _calling({DEAD}, model=DEAD, fallback=DEAD)
    assert caught.value.retired == DEAD
    assert caught.value.substitute is None


async def test_both_dead_is_an_honest_error_and_the_retry_happened_once():
    with pytest.raises(ModelWithdrawn) as caught:
        (await _calling({DEAD, ALIVE}))
    assert caught.value.retired == DEAD
    assert caught.value.substitute == ALIVE


async def test_an_outage_of_the_provider_travels_as_itself():
    async def attempt(_name: str):
        raise an_outage()

    with pytest.raises(genai_errors.ServerError):
        await call_or_fall_back(attempt, model=DEAD, fallback=ALIVE, surface="asistente")


async def test_a_failure_of_the_SUBSTITUTE_that_is_not_a_retirement_is_not_hidden():
    """The reserve answering 500 is an outage, not a withdrawal — and the
    retirement of the first model is still logged, because it still happened and
    still has to be written down."""
    calls: list[str] = []

    async def attempt(name: str):
        calls.append(name)
        if name == DEAD:
            raise a_retirement(name)
        raise an_outage()

    with structlog.testing.capture_logs() as logs, pytest.raises(genai_errors.ServerError):
        await call_or_fall_back(attempt, model=DEAD, fallback=ALIVE, surface="asistente")
    assert calls == [DEAD, ALIVE]
    line = next(e for e in logs if e["event"] == "model_retired_live")
    assert line["served"] is False


# ---------------------------------------------------------------------------
# 3 · The notice: what it may not be mistaken for
# ---------------------------------------------------------------------------


def test_the_notice_is_not_the_empty_turn_notice():
    """Two different facts and two different exits. «Vuelve a enviarla» is right
    for a turn that came back empty and wrong here: nothing will change until
    somebody changes the model, so it would be a loop with no way out."""
    assert WITHDRAWN_NOTICE != EMPTY_TURN_NOTICE
    assert "vuelve a" not in fold(WITHDRAWN_NOTICE)


def test_the_notice_is_not_a_refusal_and_grants_no_permission():
    """A refusal claims we looked and our sources say nothing. Here nobody
    looked, so reading like one would tell an operator something false about the
    regulation instead of something true about us."""
    import re

    assert [f for f in REFUSAL_FORMS if f in fold(WITHDRAWN_NOTICE)] == []
    assert [p for p in PERMISSION_SHAPES if re.search(p, WITHDRAWN_NOTICE, re.IGNORECASE)] == []


# ---------------------------------------------------------------------------
# 4 · The assistant, through the engine: plain and streamed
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
async def ctx(owner):
    tid = f"t-retirado-{uuid.uuid4().hex[:8]}"
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
        )
        await conn.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"), {"t": tid}
        )
    factory = build_session_factory(owner)
    session = factory()
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tid})
    yield ToolContext(
        session=session,
        tenant_id=tid,
        embeddings_backend="dev",
        embeddings_url="",
        embeddings_api_key="",
        show_citations=True,
    )
    await session.rollback()
    await session.close()
    async with owner.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})


async def test_the_turn_is_answered_by_the_substitute_and_billed_to_it(ctx):
    engine, models = engine_where({DEAD})
    turn = await engine.run(ctx, "¿cuál es la altura máxima?", [])

    assert turn.answer == ANSWER
    assert turn.model == ALIVE, "`ChatTurn.model` is what `_persist_turn` prices"
    assert models.asked == [DEAD, ALIVE]
    assert turn.usage.input_tokens == 1200, "only the call that answered is counted"


async def test_the_STREAM_degrades_too_and_the_404_arrives_on_iteration(ctx):
    engine, models = engine_where({DEAD})
    events = [e async for e in engine.run_stream(ctx, "¿cuál es la altura máxima?", [])]

    deltas = [e["text"] for e in events if e["type"] == "delta"]
    turns = [e["turn"] for e in events if e["type"] == "turn"]
    assert "".join(deltas) == ANSWER
    assert turns and turns[0].model == ALIVE
    assert models.asked == [DEAD, ALIVE]


async def test_a_stream_with_BOTH_dead_raises_instead_of_streaming_half_an_answer(ctx):
    engine, _ = engine_where({DEAD, ALIVE})
    with pytest.raises(ModelWithdrawn):
        [e async for e in engine.run_stream(ctx, "¿cuál es la altura máxima?", [])]


async def test_an_outage_still_reaches_the_caller_from_the_engine(ctx):
    engine, models = engine_where(set(), outage=True)
    with pytest.raises(genai_errors.ServerError):
        await engine.run(ctx, "¿cuál es la altura máxima?", [])
    assert models.asked == [DEAD], "an outage is not retried with a different model"


# ---------------------------------------------------------------------------
# 5 · Through the REAL stack: what is served, what is stored, what is billed
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def studio(owner):
    """One PRO studio with a real `session` row, plus a PANEL CHOICE of `DEAD`.

    The choice is what makes the served model differ from the reserve, which is
    the only population this degradation can rescue — and it is written with the
    owner role because `aerset_app` has no INSERT on `model_choices` (0075).
    """
    sfx = uuid.uuid4().hex[:10]
    d = {"tenant": f"ret-{sfx}", "user": f"u-{sfx}", "token": f"tk-{sfx}"}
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
        await c.execute(
            text(
                "INSERT INTO model_choices (surface, plan, model, previous_model, changed_by) "
                "VALUES ('asistente', 'PRO', :m, NULL, :q)"
            ),
            {"m": DEAD, "q": f"prueba-{sfx}"},
        )
    yield d
    async with owner.begin() as c:
        await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        await c.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": d["user"]})
        await c.execute(
            text("DELETE FROM model_choices WHERE changed_by = :q"), {"q": f"prueba-{sfx}"}
        )


def _client(monkeypatch, dead: set[str]):
    from fastapi.testclient import TestClient

    import aerset_api.routes.agent as agent_routes
    from aerset_api.agent.chat import get_chat_engine
    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    os.environ["DEV_AUTH_BYPASS"] = "false"
    os.environ["ENVIRONMENT"] = "local"

    seen: dict[str, FakeModels] = {}

    def fake_engine(_backend, **kwargs):
        engine = get_chat_engine(
            "gemini",
            gemini_api_key="clave-de-prueba",
            gemini_model=kwargs.get("gemini_model") or DEAD,
            gemini_fallback_model=kwargs.get("gemini_fallback_model"),
        )
        seen["models"] = FakeModels(dead)
        engine._client = FakeClient(seen["models"])
        return engine

    monkeypatch.setattr(agent_routes, "get_chat_engine", fake_engine)
    return TestClient(app, raise_server_exceptions=False), seen


@pytest.fixture
def client_serving(monkeypatch):
    """The stack with the panel's model dead and the reserve alive."""
    client, seen = _client(monkeypatch, {DEAD})
    try:
        with client as c:
            yield c, seen
    finally:
        from aerset_api.config import get_settings

        get_settings.cache_clear()


@pytest.fixture
def client_with_both_dead(monkeypatch):
    client, seen = _client(monkeypatch, {DEAD, ALIVE})
    try:
        with client as c:
            yield c, seen
    finally:
        from aerset_api.config import get_settings

        get_settings.cache_clear()


async def test_the_route_answers_200_and_bills_the_SUBSTITUTES_tariff(
    client_serving, studio, owner
):
    """What used to be a 500 is an answer, and the money follows the substitute.

    The frozen `unit_prices` are asserted and not only the model name: the tariff
    is what a wrong name corrupts, and it corrupts it silently — the row still
    looks like a row.
    """
    client, _ = client_serving
    response = client.post(
        "/v1/agent/chat",
        json={"message": "¿cuál es la altura máxima?"},
        headers={"Authorization": f"Bearer {studio['token']}"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == ANSWER

    async with owner.begin() as conn:
        row = (
            (
                await conn.execute(
                    text(
                        "SELECT model, input_tokens, cost_nanoeuros, unit_prices "
                        "FROM usage_events WHERE tenant_id = :t AND kind = 'agent_query'"
                    ),
                    {"t": studio["tenant"]},
                )
            )
            .mappings()
            .all()
        )
    assert len(row) == 1
    assert row[0]["model"] == ALIVE
    assert row[0]["input_tokens"] == 1200, "the 404 generated nothing, so it billed nothing"
    assert row[0]["unit_prices"]["input_per_million_usd"] == (
        MODEL_PRICES[ALIVE].input_per_million_usd
    ), "the dead model's rate was frozen onto the replacement's tokens"
    assert row[0]["cost_nanoeuros"] > 0


async def test_with_both_dead_the_route_answers_503_and_bills_NOTHING(
    client_with_both_dead, studio, owner
):
    client, _ = client_with_both_dead
    response = client.post(
        "/v1/agent/chat",
        json={"message": "¿cuál es la altura máxima?"},
        headers={"Authorization": f"Bearer {studio['token']}"},
    )
    assert response.status_code == 503, response.text
    body = response.json()
    assert body["detail"] == WITHDRAWN_NOTICE
    assert EMPTY_TURN_NOTICE not in body["detail"]

    async with owner.begin() as conn:
        count = (
            await conn.execute(
                text("SELECT count(*) FROM usage_events WHERE tenant_id = :t"),
                {"t": studio["tenant"]},
            )
        ).scalar_one()
    assert count == 0, "nothing was generated, so there is nothing to charge for"


async def test_the_stream_of_the_route_says_what_happened_instead_of_vuelve_a_intentarlo(
    client_with_both_dead, studio
):
    """The measured «before» on this path was an `error` event inviting a retry
    that could never work. It is now the withdrawal message."""
    import json as _json

    client, _ = client_with_both_dead
    with client.stream(
        "POST",
        "/v1/agent/chat/stream",
        json={"message": "¿cuál es la altura máxima?"},
        headers={"Authorization": f"Bearer {studio['token']}"},
    ) as response:
        assert response.status_code == 200
        events = [
            _json.loads(line.removeprefix("data: "))
            for line in response.iter_lines()
            if line.startswith("data: ")
        ]
    errors = [e for e in events if e["type"] == "error"]
    assert errors and errors[0]["message"] == WITHDRAWN_NOTICE


# ---------------------------------------------------------------------------
# 6 · The other two surfaces the same mechanism serves
# ---------------------------------------------------------------------------


@pytest.fixture
def gemini_client(monkeypatch):
    """`genai.Client` swapped for the double, which is how OCR and the sketch
    reach the provider: neither of them takes a client, they build one."""

    def make(dead: set[str], *, says: str = ANSWER) -> FakeModels:
        models = FakeModels(dead, says=says)
        from google import genai

        monkeypatch.setattr(genai, "Client", lambda **_kwargs: FakeClient(models))
        return models

    return make


async def test_OCR_falls_back_and_the_row_is_priced_with_the_substitute(gemini_client):
    """`Extraction.model` is what the route bills, so returning who ANSWERED is
    the whole accounting fix on this surface."""
    models = gemini_client({DEAD}, says=A_READ_CERTIFICATE)
    extraction = await extract_document(
        b"no-es-un-pdf", "image/jpeg", api_key="k", model=DEAD, fallback_model=ALIVE
    )
    assert models.asked == [DEAD, ALIVE]
    assert extraction.status == "DONE"
    assert extraction.model == ALIVE
    assert extraction.usage.input_tokens == 1200, "the 404 read no page at all"


async def test_OCR_with_both_dead_says_WHY_instead_of_dumping_the_provider_error(gemini_client):
    """The upload succeeded and the document is stored, so this stays a FAILED
    and never a 503 — but «404 NOT_FOUND {…}» in the studio tells the one person
    who reads it nothing they can act on."""
    gemini_client({DEAD, ALIVE})
    extraction = await extract_document(
        b"no-es-un-pdf", "image/jpeg", api_key="k", model=DEAD, fallback_model=ALIVE
    )
    assert extraction.status == "FAILED"
    assert extraction.data["reason"] == WITHDRAWN_NOTICE
    assert "404" not in extraction.data["reason"]


async def test_the_sketch_falls_back_and_reports_which_model_DREW(gemini_client):
    """`Sketch.model` is what goes into `storyboard_frames.sketch_model` and into
    the usage row: a column that named a dead model would be a record of a
    drawing that model never made."""
    models = gemini_client({DEAD})
    sketch = await draw("un dron sobre el mar", api_key="k", model=DEAD, fallback_model=ALIVE)
    assert models.asked == [DEAD, ALIVE]
    assert sketch.model == ALIVE
    # The double returns text and no image, which is the `sketch_no_image` path;
    # what matters here is that the model that answered is the one reported.
    assert sketch.withdrawn is False


async def test_the_sketch_with_both_dead_is_marked_WITHDRAWN(gemini_client):
    """The flag is what lets the route answer 503 instead of its usual 422 «vuelve
    a intentarlo»: there is nothing to correct in what this person asked for."""
    gemini_client({DEAD, ALIVE})
    sketch = await draw("un dron sobre el mar", api_key="k", model=DEAD, fallback_model=ALIVE)
    assert sketch.withdrawn is True
    assert sketch.ok is False
    assert sketch.error == WITHDRAWN_NOTICE


async def test_a_caller_with_NO_reserve_still_shouts(gemini_client):
    """The back office draws blog covers with the code's constant and no plan, so
    it has no second rung. It gets the half that matters anyway: the ERROR line
    that gets the retirement written down."""
    gemini_client({DEAD})
    with structlog.testing.capture_logs() as logs:
        sketch = await draw("una portada", api_key="k", model=DEAD)
    assert sketch.withdrawn is True
    line = next(e for e in logs if e["event"] == "model_retired_live")
    assert line["substitute"] is None
    assert line["served"] is False
