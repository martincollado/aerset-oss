# SPDX-License-Identifier: AGPL-3.0-or-later
"""The embedding of every assistant query is paid for and recorded (issue #145).

For months `agent/retrieval.py` embedded the question of EVERY query with
`gemini-embedding-2` —the backend running in stg and in pro— and did not call
`record_usage`. It was not an arithmetic error: it was a spend that existed in
no figure of the product, so there was no number that was wrong, there was a
number that was not there.

What is pinned here are the four properties that stop that coming back, and none
of them can be asserted without a database in front:

1. **It is recorded, with its model, its tokens and its cost**, and the tokens
   are the ones the PROVIDER reports, not an estimate by length.
2. **With a backend that costs no money NO cost is invented.** `dev` is a
   hash; `ollama`, `tei` and `bge-m3` are our own infrastructure. The call is
   counted, the price is left empty.
3. **It is paid per QUERY, not per answer.** A turn in which the model searches
   twice is two embeddings, and a search that finds nothing has been paid for
   all the same.
4. **It does not count towards the plan's cap.** What the user is sold are
   queries; that their question forced the model to search twice is a decision
   of ours and charging them for it would be changing the deal mid-month.

Needs the local stack. It is skipped —never silently passed— when the database
is not there.
"""

import os
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import text

import aerset_domain.retrieval as retrieval
from aerset_api.agent.retrieval import retrieve
from aerset_api.tenancy import (
    AGENT_EMBEDDING,
    AGENT_QUERY,
    enforce_agent_query,
    record_embedding_spend,
)
from aerset_domain.costs import DEFAULT_EMBEDDING_MODEL, TokenUsage
from aerset_domain.embeddings import DevEmbedder, GeminiEmbedder
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

#: Only over the tests that touch the database. The last two in this file are
#: synchronous and a global marker would make them warn on every run.
asincrona = pytest.mark.asyncio

#: What a real call would return. 12 tokens is one of the nine measurements in
#: `costs.EMBEDDING_MEDIDO_ENTRADA`.
TOKENS_MEDIDOS = 12


class EmbedderDePago:
    """A backend that IS billed, without calling anybody.

    It copies `GeminiEmbedder`'s shape —`billed_model` + `last_usage`— instead
    of inventing one: `test_the_shape_is_the_real_backends` checks that it is
    still the same, because a double that falls behind turns this file into a
    check of itself.
    """

    name = "gemini"
    billed_model = DEFAULT_EMBEDDING_MODEL

    def __init__(self) -> None:
        self.last_usage = TokenUsage()
        self._real = DevEmbedder()

    async def embed(self, texts: list[str]) -> list[list[float]]:
        vectores = await self._real.embed(texts)
        self.last_usage = TokenUsage(input_tokens=TOKENS_MEDIDOS)
        return vectores


@pytest_asyncio.fixture
async def tenant():
    """A PRO tenant, deleted at the end. PRO because it has an assistant cap and
    it is where one can assert that embeddings do NOT consume it."""
    tid = f"t-emb-{uuid.uuid4().hex[:8]}"
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"), {"t": tid}
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield tid
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
    await engine.dispose()


@pytest_asyncio.fixture
async def session_factory():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


async def _bind(session, tenant_id: str) -> None:
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


async def _eventos(session, tenant_id: str, kind: str) -> list[dict]:
    rows = await session.execute(
        text(
            "SELECT kind, model, input_tokens, output_tokens, cost_nanoeuros, unit_prices "
            "FROM usage_events WHERE tenant_id = :t AND kind = :k ORDER BY id"
        ),
        {"t": tenant_id, "k": kind},
    )
    return [dict(r) for r in rows.mappings().all()]


@asincrona
async def test_one_query_leaves_its_row_with_the_model_the_tokens_and_the_cost(
    tenant, session_factory, monkeypatch
) -> None:
    """The half that was missing: that the call goes through `record_usage`.

    And that the tokens are the ones the provider states. If they were ever
    estimated by text length, this number would stop matching — which is exactly
    what is meant to hurt.
    """
    monkeypatch.setattr(retrieval, "get_embedder", lambda *a, **k: EmbedderDePago())
    async with session_factory() as session:
        await _bind(session, tenant)
        await retrieve(
            session,
            "¿qué seguro necesito?",
            tenant_id=tenant,
            on_usage=record_embedding_spend,
            backend="gemini",
        )

        (row,) = await _eventos(session, tenant, AGENT_EMBEDDING)
        assert row["model"] == DEFAULT_EMBEDDING_MODEL
        assert row["input_tokens"] == TOKENS_MEDIDOS
        # An embedding returns a vector, not text: there is no output to bill.
        assert row["output_tokens"] == 0
        assert row["cost_nanoeuros"] > 0
        # The rate is frozen on the row, as with any other spend: the day Google
        # reprices, the history cannot move on its own.
        assert row["unit_prices"]["input_per_million_usd"] == 0.20

        await session.rollback()


@asincrona
async def test_the_development_backend_does_not_invent_a_cost(tenant, session_factory) -> None:
    """`dev` is a SHA-256 hash: there is no provider and no invoice.

    The row is written all the same —knowing how many searches there were is
    still worth something— but with no model, no tokens and no cost. A priced
    zero would be worse than this gap: it would add into the totals as if it
    were money.

    Nothing is monkeypatched here on purpose: this is the real backend, the same
    one that runs in the suite and on a laptop with no key.
    """
    async with session_factory() as session:
        await _bind(session, tenant)
        await retrieve(
            session,
            "¿qué seguro necesito?",
            tenant_id=tenant,
            on_usage=record_embedding_spend,
            backend="dev",
        )

        (row,) = await _eventos(session, tenant, AGENT_EMBEDDING)
        assert row["model"] is None
        assert row["cost_nanoeuros"] is None
        assert row["unit_prices"] is None

        await session.rollback()


@asincrona
async def test_it_is_paid_per_search_and_one_that_finds_nothing_is_paid_all_the_same(
    tenant, session_factory, monkeypatch
) -> None:
    """The heart of the issue: **per query, not per answer.**

    Two calls —what the chat does when the question has two parts— are two
    spends. And the record does not depend on the search returning anything:
    with the `dev` backend the vectors are not semantic, so this also covers the
    case of the search that misses. The money was already spent by the time the
    embedding came back.
    """
    monkeypatch.setattr(retrieval, "get_embedder", lambda *a, **k: EmbedderDePago())
    async with session_factory() as session:
        await _bind(session, tenant)
        await retrieve(
            session,
            "vuelo nocturno A2",
            tenant_id=tenant,
            on_usage=record_embedding_spend,
            backend="gemini",
        )
        chunks = await retrieve(
            session,
            "asdkjfh qwoieur zxcvbnm",
            tenant_id=tenant,
            on_usage=record_embedding_spend,
            backend="gemini",
        )

        rows = await _eventos(session, tenant, AGENT_EMBEDDING)
        assert len(rows) == 2, "every search the model runs is a billable call"
        assert all(f["cost_nanoeuros"] > 0 for f in rows), (
            "a search whose result is useless was paid for just the same "
            f"(it returned {len(chunks)} chunks)"
        )

        await session.rollback()


@asincrona
async def test_embeddings_do_not_consume_the_plans_query_cap(tenant, session_factory) -> None:
    """They are recorded to carry the COST, not to spend the quota.

    A PRO has 100 queries a month. Two hundred embeddings —a hundred questions
    that forced the model to search twice— cannot leave them without an
    assistant: the number of searches is decided by the model, not by whoever
    asks. Same separation as in `DOCUMENT_OCR`, where the quota counts documents
    and the events carry the spend.
    """
    async with session_factory() as session:
        await _bind(session, tenant)
        for _ in range(200):
            await retrieve(
                session,
                "seguro",
                tenant_id=tenant,
                on_usage=record_embedding_spend,
                backend="dev",
            )

        assert len(await _eventos(session, tenant, AGENT_EMBEDDING)) == 200
        assert await _eventos(session, tenant, AGENT_QUERY) == []
        # It does not raise: the cap looks at `agent_query` and there is not a
        # single row there.
        await enforce_agent_query(session, tenant, datetime.now(tz=UTC))

        await session.rollback()


def test_the_shape_is_the_real_backends() -> None:
    """The double above is only worth anything while production keeps that shape.

    Without this, renaming `billed_model` in `GeminiEmbedder` would leave the
    tests green and the spend unrecorded in production — which is the exact way
    a test file stops protecting anything.
    """
    real = GeminiEmbedder(api_key="no-se-usa")
    assert real.billed_model == DEFAULT_EMBEDDING_MODEL == EmbedderDePago.billed_model
    assert isinstance(real.last_usage, TokenUsage)
    # And the ones that cost no money say so with a `None`, not with an empty
    # string nor with a zero: `record_usage` tells «no hay modelo» apart from
    # «modelo raro».
    assert DevEmbedder.billed_model is None


def test_a_provider_that_stops_reporting_is_not_free() -> None:
    """If `usageMetadata` disappears, it is ESTIMATED high and it is flagged.

    Returning zero would be indistinguishable from the feature being free, and
    that is exactly the state this issue comes from. The estimate is pessimistic
    on purpose: overestimating a cost shows up in the margin, underestimating it
    shows up nowhere.
    """
    embedder = GeminiEmbedder(api_key="no-se-usa")
    question = "¿qué necesito para volar un dron de 900 g en Santander?"
    estimated = embedder._tokens_facturados({}, [question])
    assert estimated > 0
    # Above what the real call for that same question measured (16), which is
    # what «pessimistic» means.
    assert estimated > 16


@asincrona
async def test_a_tenant_with_no_sink_is_REFUSED_before_anybody_is_called() -> None:
    """The half wave 89 lane C had to add when `retrieve()` came down to the domain.

    `packages/shared-domain` cannot import `record_usage`, so the row is written
    by an injected sink. That opens a hole this file exists to keep shut: a call
    site that passes a tenant and forgets the sink would be a paid embedding
    nobody records — issue #145 walking straight back in, silently.

    So it raises, and it raises BEFORE the embedder is built: afterwards the
    money is already gone. `get_embedder` is replaced with something that
    explodes, which is how «before» is asserted rather than described.
    """

    def nobody(*a, **k):  # pragma: no cover - it must not be reached
        raise AssertionError("the provider was called before the pair was checked")

    import aerset_domain.retrieval as domain_retrieval

    original = domain_retrieval.get_embedder
    domain_retrieval.get_embedder = nobody
    try:
        with pytest.raises(ValueError, match="on_usage"):
            await retrieve(
                None, "¿qué seguro necesito?", tenant_id="t-x", on_usage=None, backend="dev"
            )
    finally:
        domain_retrieval.get_embedder = original


def test_the_anonymous_path_is_the_only_one_that_may_pass_no_sink() -> None:
    """`tenant_id` and `on_usage` both have NO DEFAULT, and that is the property.

    A new caller cannot answer «whose money is this» or «who writes it down» by
    accident, which is what #195 bought for the first and what the move bought
    for the second. Read off the signature, so removing a default's absence
    cannot pass unnoticed.
    """
    import inspect

    parameters = inspect.signature(retrieve).parameters
    for name in ("tenant_id", "on_usage"):
        assert parameters[name].default is inspect.Parameter.empty, (
            f"`{name}` grew a default: a call site can now forget to answer it"
        )
        assert parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
