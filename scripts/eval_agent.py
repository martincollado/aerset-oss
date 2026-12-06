# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run the evaluation bench against the REAL agent and report what it cost.

    uv run python scripts/eval_agent.py --estimate
    uv run python scripts/eval_agent.py --output pasada1.md
    uv run python scripts/eval_agent.py --engine api --output antes.md
    uv run python scripts/eval_agent.py \
        --models gemini-3.5-flash-lite,gemini-3.6-flash --output report.md

Issue #230. The bench is `apps/api/evals/bench.toml`; the judge is
`aerset_api.evals.bench`. This file is the half that spends money.

## It drives the REAL generation stack, not a double

The real tool declarations, the real `search_regulation` against the real
corpus, the real `crosslingual.py` expansion and the real cost recording. A
double would measure whether the bench file contains what the bench file says it
contains — the argument `test_bilingual_corpus.py` already makes one floor down.

## `--engine` SAYS WHICH LOOP, and the default is what is SERVED

    --engine agent   `apps/agent` on Pydantic AI (ADR-057) — the default
    --engine api     the in-process `GeminiChatEngine` of `aerset_api.agent`

Wave 89 measured the second and wrote the baseline down
(`docs/decisiones/asistente-calidad-dossier.md`); wave 90 moved the serving path
to the first. **The switch exists so the comparison stays possible**, which is
the one thing a bench has to be able to do across a rewrite: the same 32 cases,
the same code judge, the same corpus, one thing changed.

It is also why the default MOVED with the cable rather than staying put. A bench
whose default measures what is no longer served produces a number that looks like
the product's and is not, and the day somebody quotes it nothing anywhere says it
was the other loop.

**This is the one place `apps/api` imports `apps/agent`**, lazily and only on
that branch. It is a measurement harness and not the product — the hard rule of
this repository is that `packages/shared-domain` may not import `apps/*`, and
this is neither. What would be wrong is the reverse: the agent importing the API.

What it does NOT go through is FastAPI: no HTTP, no session cookie, no plan
gate. Those are pinned by their own tests and every one of them would add a
reason for the bench to fail that has nothing to do with the answer.

## The money is estimated BEFORE it is spent, and then measured

`--estimate` prints what a full pass costs per model, computed with `costs.py`
over the bench's real size, and calls nothing. It is not a nicety: the discipline
of this repository is that the cost of a pass is written down before it is
scheduled, and the estimate is what makes a hard session ceiling enforceable.

The MEASURED cost afterwards comes from two places and they are not the same
number. Generation is priced from the turn's own `usageMetadata` — the tokens
Google reports for the call that just happened, summed across every round.
Embedding comes from `usage_events`, because `retrieve` writes a row per call to
the provider and the model asks for `search_regulation` more than once per turn
(1,63 times measured, #145): counting one embedding per case would undercount.

## What it will NOT do

**Judge with a model.** See `evals/bench.py`. A model marking another model's
homework is a different measurement wearing the same clothes.

**Touch `dev-tenant`.** Every run works on its own throwaway tenant, created and
deleted here, so a crashed pass cannot leave usage rows attributed to the tenant
somebody develops against. Same discipline as `billing_scenarios.py`.

**Seed tenant data.** The tenant is empty on purpose. Every regulatory case has
to answer the same whatever happens to be in the local database, or the bench
stops being comparable between runs — which is the one thing a bench has to be.
**The one exception is written and seeded deterministically** (2026-09-18): the
`flight-record` cases ask about ONE flight, and `eval_flight_fixture.py` writes
that flight into this tenant, with the numbers the cases expect, only when such a
case is in the run. A default pass still leaves the tenant empty and skips them
(`KINDS_NEEDING_TENANT_DATA`), so its 32-case figure keeps comparing with every
pass before it; `--kind flight-record` runs the five over the seeded flight.

## Run it FROM THE REPO ROOT

Launched from `apps/api`, pydantic-settings misses `.env` and the run dies on an
empty `GEMINI_API_KEY`. Same trap as `billing_scenarios.py`.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import importlib
import os
import statistics
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import structlog

# A root script is not a package: Python puts `scripts/` first on `sys.path`, which
# is how `probe_agent.py` already reaches `ENGINES` here.
from eval_flight_fixture import seed_the_beach_flight
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.agent.chat import GeminiChatEngine, citations_of
from aerset_api.agent.tools import ToolContext
from aerset_api.config import get_settings
from aerset_api.evals.bench import (
    KINDS_NEEDING_TENANT_DATA,
    Case,
    Verdict,
    judge,
    load,
)
from aerset_domain.costs import (
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_MODEL,
    NANO,
    TokenUsage,
    UsageProfile,
    cost_nanoeuros,
    format_eur,
)
from aerset_domain.model_eligibility import PROVIDER_OPENAI, eligible_models, provider_of
from aerset_domain.persistence.database import build_engine, build_session_factory

log = structlog.get_logger()

#: The OWNER role, and it is the right one here for the same reason
#: `test_bilingual_corpus.py` uses it: the corpus is reference data with no
#: `tenant_id` and no RLS, and what is being measured are answers, not
#: isolation. The tenant context is set anyway (see `_case_session`) so the
#: usage rows land where they would in production.
DEFAULT_ADMIN_URL = "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"

#: What a run may cost before it refuses to start. A guard and not a budget:
#: the estimate is printed either way, and this is what stops a typo in
#: `--models` from turning a cheap pass into an expensive one.
DEFAULT_CEILING_EUR = 1.50

#: The OpenAI SDK's retries and timeout FOR A PASS, set on `aerset_agent.provider`
#: before the first turn. A pod keeps two attempts inside a minute
#: (`provider.MAX_RETRIES`, and the relay's read window is the reason); a bench
#: firing 32 turns of 6.000-25.000 tokens back to back meets the organisation's
#: tokens-per-minute cap instead — measured 2026-09-18, 17 of luna's 32 cases died
#: on «Rate limit reached … try again in 25 s» — and ten attempts honouring
#: `retry-after` turn that into a slow pass instead of a broken one.
BENCH_OPENAI_MAX_RETRIES = 10
BENCH_OPENAI_TIMEOUT_S = 120.0


# ---------------------------------------------------------------------------
# 1 · One case, one model
# ---------------------------------------------------------------------------


@dataclass
class Result:
    case: Case
    model: str
    answer: str
    verdict: Verdict
    #: Every corpus document `search_regulation` brought back this turn, with
    #: the best (smallest) distance seen for it. This is what separates «the
    #: corpus does not have it» from «the model did not cite it».
    retrieved: dict[str, float] = field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0
    generation_nanoeuros: int = 0
    embedding_nanoeuros: int = 0
    embedding_calls: int = 0
    latency_ms: int = 0
    searches: int = 0
    truncated: bool = False
    #: The generator produced no text and what `answer` holds is OUR notice
    #: (`chat.py::EMPTY_TURN_NOTICE`), not something the model wrote. Carried so
    #: the report keeps naming that failure: since the notice is real text, the
    #: judge's own «the turn returned no text» check no longer fires, and the
    #: case would otherwise come out failing on a `contains` as if the model had
    #: answered badly rather than not at all.
    #:
    #: «facturado» in the table below stays literally true and is the whole of
    #: what this bench can say: the tokens on that row were billed. What it does
    #: NOT say — because this bench writes no quota row at all, it never calls
    #: `record_usage(AGENT_QUERY)` — is that in the product such a turn has been
    #: recorded as `tenancy.AGENT_EMPTY_TURN` since 2026-08-20, priced the same
    #: and outside the monthly cap. A cost measured here is a cost; a quota is
    #: not exercised here and must not be claimed here.
    empty: bool = False
    error: str = ""

    @property
    def nanoeuros(self) -> int:
        return self.generation_nanoeuros + self.embedding_nanoeuros

    @property
    def passes(self) -> bool:
        return not self.error and self.verdict.passes


@dataclass
class Recorder:
    """Watches the REAL `retrieve` go past, and changes nothing the model sees.

    The distance of a passage is what separates «the corpus does not have it»
    from «it was there and lost its place», and `search_regulation` does not put
    it in the tool result — on purpose: a number in front of the model is one
    more thing it can reason about, and the passage is meant to be read, not
    ranked twice.

    So the harness wraps the function instead of widening the product. It is the
    same call, the same arguments and the same returned chunks; what is added is
    a note on the way out. **Not a double**: replacing `retrieve` with something
    that answers by itself would measure this file.
    """

    searches: list[tuple[str, list[tuple[str, float]]]] = field(default_factory=list)

    @property
    def best(self) -> dict[str, float]:
        """The best (smallest) distance seen for each document, across searches."""
        best: dict[str, float] = {}
        for _, pairs in self.searches:
            for title, distance in pairs:
                if title not in best or distance < best[title]:
                    best[title] = distance
        return best


@contextlib.contextmanager
def recording(recorder: Recorder, module):
    """Install the recorder for the duration of one turn.

    Both `tools.py` do `from ... import retrieve`, so the name to replace is the
    one bound in THAT module — and since wave 90 there are two of them, which is
    why the module is an argument and not a constant. Wrapping the wrong one is
    silent: the turn runs, the distances come back empty and the gaps section
    reports a corpus that was never asked. Restored in a `finally`, because a
    harness that leaves a module patched after it crashes poisons every run after
    it in the same process.
    """
    original = module.retrieve

    async def wrapper(session, query, **kwargs):
        chunks = await original(session, query, **kwargs)
        recorder.searches.append((query, [(c.title, c.distance) for c in chunks]))
        return chunks

    module.retrieve = wrapper
    try:
        yield
    finally:
        module.retrieve = original


def _citations_of_turn(calls) -> list[dict]:
    """The numbered sources the turn emitted, in order and without repeats.

    Derived from the tool RESULT and not from a channel of its own, exactly as
    `chat.py::citations_of` does it: the number the model saw when it wrote its
    `[2]` is the number the reader is shown.
    """
    citations: list[dict] = []
    for call in calls:
        # Two shapes, one fact. The in-process engine records a `ToolCall`
        # dataclass and `apps/agent` a `ToolCallFull` TypedDict, so the reader
        # takes both rather than the harness converting one into the other:
        # a conversion is a third place that can disagree about what a call is.
        name = call["name"] if isinstance(call, dict) else call.name
        result = call["result"] if isinstance(call, dict) else call.result
        if name != "search_regulation":
            continue
        for citation in citations_of(result):
            if not any(c.get("n") == citation.get("n") for c in citations):
                citations.append(citation)
    return citations


async def _case_session(factory, tenant_id: str) -> AsyncSession:
    session = factory()
    # `app.tenant_id` is set even though this connects as the owner: locally the
    # owner is a superuser and RLS is inert, but the harness must not depend on
    # that — the same script run against an ordinary owner would otherwise write
    # zero usage rows and report a cost of zero, with no error anywhere. The
    # trap this file documents eleven times over.
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
    return session


@dataclass
class _Turn:
    """What the bench needs out of a turn, whichever loop produced it.

    Six fields and no more, and that is the point: they are the only things the
    judge, the table and the price read, so two engines that answer the same
    question are comparable by construction rather than by inspection. Anything
    an engine knows and this does not carry is, by definition, not what the bench
    measures.
    """

    answer: str
    model: str
    input_tokens: int
    output_tokens: int
    truncated: bool
    empty: bool
    calls: list


async def _run_in_process(session, tenant_id: str, question: str, model: str, settings) -> _Turn:
    """The engine that has been in `aerset_api.agent` since F6 (`--engine api`)."""
    ctx = ToolContext(
        session=session,
        tenant_id=tenant_id,
        embeddings_backend=settings.embeddings_backend,
        embeddings_url=settings.embeddings_url,
        embeddings_api_key=settings.gemini_api_key,
        # Numbered passages, because `cites = true` is a criterion of the
        # bench: with citations off the passages arrive WITHOUT `n` and the
        # model is forbidden to number, so every grounded case would fail
        # for a reason that is a deployment setting and not an answer.
        show_citations=True,
    )
    engine = GeminiChatEngine(settings.gemini_api_key, model, show_citations=True)
    # No history: every case is a first question. A bench that carried
    # conversation would measure the previous case as well.
    turn = await engine.run(ctx, question, [])
    return _Turn(
        answer=turn.answer,
        model=turn.model or model,
        input_tokens=turn.usage.input_tokens,
        output_tokens=turn.usage.billed_output,
        truncated=turn.truncated,
        empty=turn.empty,
        calls=turn.calls,
    )


async def _run_in_the_agent(session, tenant_id: str, question: str, model: str, settings) -> _Turn:
    """`apps/agent` on Pydantic AI (`--engine agent`), IN PROCESS and not over HTTP.

    In process for the reason this file already gives for not going through
    FastAPI: a hop adds reasons to fail that have nothing to do with the answer —
    a pod that is not up, a `NetworkPolicy`, a timeout — and the thing being
    measured is the loop. What crosses the cable in production is pinned by
    `test_agent_cable.py`, which is a different question.

    The SESSION is the bench's own, so the throwaway tenant and the owner role are
    the ones this harness already set up. `aerset_agent.db.session_for` would
    open a second one with the agent's role, which in a laptop is a credential
    that does not exist.
    """
    from aerset_agent.deps import TurnRequest, build_deps
    from aerset_agent.engine import stream_turn
    from aerset_api.auth import Principal, mint_studio_turn
    from aerset_domain.enums import MemberRole

    # The SKY (2026-09-18): `flight_requirements` reads `/v1/geo/weather` and
    # `/v1/geo/airspace` with a token the API signs per turn. The bench signs it
    # here with the same key (`AGENT_TURN_SECRET`, from `.env`) so a pass measures
    # the tool the cluster serves — payload, rounds and euros included. With no
    # key the tool runs without the sky, exactly as an unconfigured API would.
    turn_token = mint_studio_turn(
        settings.agent_turn_secret,
        Principal(
            user_id=f"bench-{tenant_id}",
            email="",
            tenant_id=tenant_id,
            role=MemberRole.OWNER,
            locale="es",
        ),
        session_id="",
    )

    request = TurnRequest(
        tenant_id=tenant_id,
        # The bench has no person and needs one: every tool takes the author from
        # here. A fabricated id is honest — the tenant is empty on purpose, so
        # there is nothing of anybody's to read.
        user_id=f"bench-{tenant_id}",
        role="owner",
        locale="es",
        model=model,
        # The same model as the reserve: a bench whose fallback differs would
        # price a retirement at another model's tariff and report it as this
        # one's answer.
        fallback_model=model,
        show_citations=True,
        question=question,
        history=[],
        request_id="",
        session_id="",
        turn_token=turn_token,
    )
    deps = build_deps(
        request,
        session,
        embeddings_backend=settings.embeddings_backend,
        embeddings_url=settings.embeddings_url,
        embeddings_api_key=settings.gemini_api_key,
    )
    turn = None
    async for event in stream_turn(request, deps):
        if event["type"] == "turn":
            turn = event
        elif event["type"] == "error":
            # The engine promises to raise nothing past its own `error`, so this
            # is how a failure arrives here. Raised rather than returned as an
            # empty turn: the table has a column for an error and reporting it as
            # a zero-token answer would put a provider outage into the score.
            raise RuntimeError(event["message"])
    if turn is None:
        raise RuntimeError("the agent stream ended without a turn")
    return _Turn(
        answer=turn["answer"],
        model=turn["model"] or model,
        input_tokens=turn["usage"]["input"],
        # Billed output is the answer PLUS the reasoning, which is the rule
        # `TokenUsage.billed_output` carries on the other side — folding it in
        # here rather than reading `output` alone is what stops a reasoning model
        # being under-priced by 99% (the measure of #118).
        output_tokens=turn["usage"]["output"] + turn["usage"]["reasoning"],
        truncated=turn["truncated"],
        empty=turn["empty"],
        calls=turn["calls"],
    )


#: Which loop each `--engine` runs, and which module its `retrieve` is bound in.
#: The pair travels together because getting the second one wrong is SILENT: the
#: turn runs, the distances come back empty, and the gaps section reports a
#: corpus nobody asked.
ENGINES = {
    "agent": (_run_in_the_agent, "aerset_agent.tools"),
    "api": (_run_in_process, "aerset_api.agent.tools"),
}


async def run_case(
    factory, tenant_id: str, case: Case, model: str, settings, engine: str = "agent"
) -> Result:
    """One turn, judged, timed and priced."""
    session = await _case_session(factory, tenant_id)
    try:
        run, module_name = ENGINES[engine]
        module = importlib.import_module(module_name)

        recorder = Recorder()
        started = time.perf_counter()
        try:
            with recording(recorder, module):
                turn = await run(session, tenant_id, case.question, model, settings)
        except Exception as exc:  # pragma: no cover - provider failure
            await session.rollback()
            return Result(
                case=case,
                model=model,
                answer="",
                verdict=Verdict(),
                latency_ms=int((time.perf_counter() - started) * 1000),
                error=str(exc)[:300],
            )
        latency_ms = int((time.perf_counter() - started) * 1000)

        retrieved = recorder.best
        citations = _citations_of_turn(turn.calls)
        verdict = judge(
            case,
            turn.answer,
            retrieved_titles=list(retrieved),
            citations=citations,
        )
        # The embedding half comes from the rows `retrieve` wrote in THIS
        # session — one per call to the provider, which is not one per case.
        row = (
            await session.execute(
                text(
                    "SELECT count(*), coalesce(sum(cost_nanoeuros), 0) FROM usage_events "
                    "WHERE tenant_id = :t AND kind = 'agent_embedding'"
                ),
                {"t": tenant_id},
            )
        ).one()
        await session.commit()
        return Result(
            case=case,
            model=model,
            answer=turn.answer,
            verdict=verdict,
            retrieved=retrieved,
            input_tokens=turn.input_tokens,
            output_tokens=turn.output_tokens,
            # Priced against the model that ANSWERED, which is not always the one
            # asked for: a live retirement falls back to the plan's reserve.
            generation_nanoeuros=cost_nanoeuros(
                turn.model,
                TokenUsage(input_tokens=turn.input_tokens, output_tokens=turn.output_tokens),
            ),
            embedding_nanoeuros=int(row[1]),
            embedding_calls=int(row[0]),
            latency_ms=latency_ms,
            searches=len(recorder.searches),
            truncated=turn.truncated,
            empty=turn.empty,
        )
    finally:
        await session.close()


# ---------------------------------------------------------------------------
# 2 · The estimate, before anything is spent
# ---------------------------------------------------------------------------


def estimate_nanoeuros(cases: int, model: str) -> tuple[int, int]:
    """What one pass of `cases` costs with `model`: (generation, embedding).

    Computed with `costs.py` over the MEASURED per-turn profile
    (`CHAT_MEDIDO_ENTRADA` / `CHAT_MEDIDO_SALIDA`, 37 real turns) rather than
    with a number written here. Two things it deliberately overstates, and both
    in the safe direction: the input average includes follow-up turns, which
    resend the history, and the bench never sends history; and the model is
    priced at its PERMANENT rate even where Google is running a promotion.

    Two things it CANNOT know, written down instead of quietly assumed: a model
    that REASONS bills its thinking as output, and those 156 output tokens were
    measured on a Lite that does not reason (`CHAT_MEDIDO_SALIDA` says so) — so
    for a reasoning model this understates, which is the one direction that
    matters. And a model that calls `search_regulation` more times than the Lite
    pays more rounds of input. That is exactly why the run reports the MEASURED
    cost next to the estimate.
    """
    profile = UsageProfile(agent_queries=cases)
    generation = cases * cost_nanoeuros(
        model,
        TokenUsage(
            input_tokens=profile.tokens_in_per_query,
            output_tokens=profile.tokens_out_per_query,
        ),
    )
    # Its own model and its own call, for the reason `costs.py` writes beside
    # `_embedding_nanoeuros`: pricing one call with another's `model` is a wrong
    # number that adds up correctly.
    embeddings = cases * cost_nanoeuros(
        DEFAULT_EMBEDDING_MODEL,
        TokenUsage(input_tokens=profile.tokens_in_per_query_embedding),
    )
    return generation, embeddings


# ---------------------------------------------------------------------------
# 3 · The report
# ---------------------------------------------------------------------------


def _per_case_table(results: list[Result]) -> list[str]:
    lines = [
        "| caso | tipo | ✓ | tok in | tok out | coste | ms | qué falló |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(results, key=lambda r: (r.case.kind, r.case.id)):
        failures = (
            r.error
            if r.error
            else "; ".join(f"{c.criterion}: {c.reason}" for c in r.verdict.failures) or "—"
        )
        # Named FIRST and never derived from the criteria that failed: what a
        # turn with no text fails is everything, and reading «contains …» there
        # sends whoever looks to blame the corpus for a call that produced
        # nothing. The tokens on that same row are what it cost.
        if r.empty:
            failures = f"TURNO VACÍO (facturado, sin texto) · {failures}"
        lines.append(
            f"| `{r.case.id}` | {r.case.kind} | {'sí' if r.passes else 'NO'} | "
            f"{r.input_tokens} | {r.output_tokens} | {format_eur(r.nanoeuros)} | "
            f"{r.latency_ms} | {failures[:220]} |"
        )
    return lines


def _aggregates(results: list[Result]) -> list[str]:
    lines = [
        "| tipo | casos | cumplen | % | coste medio | p50 ms | p95 ms |",
        "|---|---|---|---|---|---|---|",
    ]
    by_kind: dict[str, list[Result]] = {}
    for r in results:
        by_kind.setdefault(r.case.kind, []).append(r)
    for kind in [*sorted(by_kind), "TOTAL"]:
        group = results if kind == "TOTAL" else by_kind[kind]
        if not group:
            continue
        ok = sum(1 for r in group if r.passes)
        latencies = sorted(r.latency_ms for r in group)
        p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]
        lines.append(
            f"| {kind} | {len(group)} | {ok} | {100 * ok / len(group):.0f}% | "
            f"{format_eur(int(statistics.mean(r.nanoeuros for r in group)))} | "
            f"{int(statistics.median(latencies))} | {p95} |"
        )
    return lines


async def _corpus_titles(engine) -> set[str]:
    async with engine.begin() as conn:
        return {row[0] for row in await conn.execute(text("SELECT title FROM corpus_documents"))}


def _corpus_gaps(results: list[Result], corpus_titles: set[str]) -> list[str]:
    """The `grounded` cases that failed because the document never arrived.

    **The whole point is telling two failures apart**, and the report says which
    one it is per case:

    `AUSENTE DEL CORPUS`  the expected document is not in `corpus_documents` at
                          all. Nothing about retrieval can fix that; it is a
                          manifest decision and it costs an ingestion.
    `NO RECUPERADO`       it IS in the corpus and did not enter the window. That
                          is retrieval — the embedding, the chunking, the source
                          penalty or the bilingual dictionary — and the best
                          distance actually observed this turn is printed beside
                          it so the next person argues with a number.

    A case whose document DID arrive and was simply not cited is not a corpus
    gap and does not come out here: it is the model's, and it is already in the
    per-case table.
    """
    lines: list[str] = []
    for r in sorted(results, key=lambda r: r.case.id):
        if r.case.kind != "grounded" or r.passes or r.error:
            continue
        failure = next((c for c in r.verdict.failures if c.criterion == "document retrieved"), None)
        if failure is None:
            continue
        for expected in r.case.criteria.documents:
            in_corpus = any(t.lower().startswith(expected.lower()[:40]) for t in corpus_titles)
            state = "NO RECUPERADO" if in_corpus else "AUSENTE DEL CORPUS"
            best = min(r.retrieved.values()) if r.retrieved else None
            lines.append(
                f"- `{r.case.id}` · **{state}** · «{expected}» · "
                f"{r.searches} búsqueda(s), mejor distancia de lo que SÍ entró: "
                + (f"{best:.3f}" if best is not None else "no entró nada")
            )
    return lines or [
        "Ninguno: todos los `grounded` que fallaron traían su documento en la ventana."
    ]


def _rate(results: list[Result], kind: str) -> str:
    group = [r for r in results if r.case.kind == kind]
    if not group:
        return "—"
    return f"{sum(1 for r in group if r.passes)}/{len(group)}"


def report(
    results_by_model: dict[str, list[Result]],
    corpus_titles: set[str],
    estimates: dict[str, tuple[int, int]],
    engine: str = "agent",
) -> str:
    parts: list[str] = [
        "# Banco de evaluación del asistente — informe",
        "",
        # **The engine is on the report and not only on the command line**, and
        # that is what makes a saved pass readable six months later. Two reports
        # of the same 32 cases can differ by which loop ran, and a number quoted
        # out of one that does not say so is a number about nothing in
        # particular.
        f"Ejecutado {datetime.now(tz=UTC).isoformat(timespec='seconds')}. "
        f"Motor: `{engine}`. Corpus local: {len(corpus_titles)} documentos.",
        "",
        "## Coste: estimado antes, medido después",
        "",
        "| modelo | estimado | medido | desvío | casos |",
        "|---|---|---|---|---|",
    ]
    for model, results in results_by_model.items():
        generation, embeddings = estimates[model]
        estimated = generation + embeddings
        measured = sum(r.nanoeuros for r in results)
        drift = (measured - estimated) / estimated * 100 if estimated else 0
        parts.append(
            f"| `{model}` | {format_eur(estimated)} | {format_eur(measured)} | "
            f"{drift:+.0f}% | {len(results)} |"
        )
    total = sum(sum(r.nanoeuros for r in rs) for rs in results_by_model.values())
    parts += ["", f"**Total medido de la pasada: {format_eur(total)}.**", ""]

    parts += [
        "## Comparativa",
        "",
        "| modelo | cumplen | grounded | refusal | verdict-boundary | coste/caso | p50 ms |",
        "|---|---|---|---|---|---|---|",
    ]
    for model, results in results_by_model.items():
        ok = sum(1 for r in results if r.passes)
        parts.append(
            f"| `{model}` | {ok}/{len(results)} | {_rate(results, 'grounded')} "
            f"| {_rate(results, 'refusal')} | {_rate(results, 'verdict-boundary')} | "
            f"{format_eur(int(statistics.mean(r.nanoeuros for r in results)))} | "
            f"{int(statistics.median(r.latency_ms for r in results))} |"
        )

    for model, results in results_by_model.items():
        parts += ["", f"## `{model}`", "", *_aggregates(results), "", *_per_case_table(results)]

    parts += ["", "## Huecos del corpus", ""]
    every = [r for rs in results_by_model.values() for r in rs]
    parts += _corpus_gaps(every, corpus_titles)
    parts.append("")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 4 · Entry point
# ---------------------------------------------------------------------------


def _openai_key_from_env_file() -> str:
    """`OPENAI_API_KEY` as `.env` holds it, or «». Sync on purpose: a `Path` read
    inside the async `main` trips ASYNC240, and this is one read at startup."""
    from dotenv import dotenv_values

    return (
        dotenv_values(Path(__file__).resolve().parents[1] / ".env").get("OPENAI_API_KEY") or ""
    ).strip()


async def main() -> int:
    parser = argparse.ArgumentParser(description="Corre el banco de evaluación del asistente")
    parser.add_argument(
        "--models",
        default=DEFAULT_MODEL,
        help=(
            f"lista separada por comas; elegibles: {', '.join(eligible_models('asistente'))} "
            "(los `gpt-*` necesitan OPENAI_API_KEY en el entorno y `--engine agent`)"
        ),
    )
    parser.add_argument("--cases", default="", help="ids separados por comas")
    parser.add_argument("--kind", default="", help="grounded | refusal | verdict-boundary")
    parser.add_argument("--limit", type=int, default=0, help="corta el banco a N casos")
    parser.add_argument(
        "--estimate", action="store_true", help="calcula el coste y no llama a nadie"
    )
    parser.add_argument("--output", default="", help="fichero markdown donde escribir el informe")
    parser.add_argument("--ceiling", type=float, default=DEFAULT_CEILING_EUR)
    parser.add_argument("--bench", default="", help="otro bench.toml")
    parser.add_argument(
        "--engine",
        default="agent",
        choices=sorted(ENGINES),
        help="que bucle se mide: `agent` (apps/agent, lo que se sirve) o `api` (el de F6)",
    )
    args = parser.parse_args()

    cases = load(Path(args.bench) if args.bench else None)
    if args.kind:
        cases = [c for c in cases if c.kind == args.kind]
    else:
        # **Cambio mínimo de #249.** El tenant de esta pasada nace VACÍO a
        # propósito (ver la cabecera: «Seed tenant data»), así que un caso cuya
        # pregunta es sobre un vuelo del estudio no puede pasar aquí — y un caso
        # que no puede pasar es peor que ninguno, porque baja el agregado por un
        # motivo que no es la calidad del modelo. Se deja fuera de la pasada por
        # defecto y se pide por su `kind`, contra un entorno donde ese vuelo
        # exista. **El filtro es por el conjunto del dominio y no por el nombre
        # del kind**: la quinta clase de caso que necesite datos entra sola.
        skipped = [c for c in cases if c.kind in KINDS_NEEDING_TENANT_DATA]
        if skipped:
            log.info(
                "cases_needing_tenant_data_skipped",
                count=len(skipped),
                kinds=sorted({c.kind for c in skipped}),
                note="pídelos con --kind flight-record: el vuelo se siembra solo en esa pasada",
            )
        cases = [c for c in cases if c.kind not in KINDS_NEEDING_TENANT_DATA]
    if args.cases:
        wanted = {c.strip() for c in args.cases.split(",")}
        cases = [c for c in cases if c.id in wanted]
    if args.limit:
        cases = cases[: args.limit]
    if not cases:
        log.error("empty_bench", note="ningún caso pasa los filtros")
        return 1

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    # The panel's list, exactly: since #272 (2026-09-19) OpenAI's text rows are
    # eligible for the assistant like any Gemini row, so the bench no longer
    # has a private door — what it measures is what the panel can choose.
    allowed = set(eligible_models("asistente"))
    not_eligible = [m for m in models if m not in allowed]
    if not_eligible:
        # The same refusal as the panel, and for the same reasons: an alias moves
        # under your feet and an unpriced model makes every euro in this report a
        # number that is not. See `aerset_domain.model_eligibility`.
        log.error("model_not_eligible", models=not_eligible, eligible=eligible_models("asistente"))
        return 1
    openai = [m for m in models if provider_of(m) == PROVIDER_OPENAI]
    if openai and args.engine != "agent":
        # The F6 loop is `GeminiChatEngine`: it has no seam for another provider.
        log.error("openai_needs_the_agent_engine", models=openai, engine=args.engine)
        return 1
    if openai and not os.environ.get("OPENAI_API_KEY"):
        # `.env` is where every other key of this harness lives and where the
        # owner keeps this one; pydantic-settings reads that file WITHOUT
        # exporting it, so it is read here the same way, into the process
        # environment and never onto argv. `dotenv` is what pydantic-settings
        # already depends on.
        from_file = _openai_key_from_env_file()
        if from_file:
            os.environ["OPENAI_API_KEY"] = from_file
    if openai and not os.environ.get("OPENAI_API_KEY"):
        # Checked BEFORE the estimate for the reason `no_key` is: without it every
        # case fails in milliseconds at zero cost and reads like a broken engine.
        # The key is read from the environment at call time by
        # `aerset_agent.provider` and never travels on argv.
        log.error(
            "no_openai_key",
            note="OPENAI_API_KEY vacía: ponla en `.env` o expórtala en la shell",
            models=openai,
        )
        return 1
    if openai:
        # A bench is not a pod: see `BENCH_OPENAI_MAX_RETRIES`.
        from aerset_agent import provider as agent_provider

        agent_provider.MAX_RETRIES = BENCH_OPENAI_MAX_RETRIES
        agent_provider.TIMEOUT_S = BENCH_OPENAI_TIMEOUT_S

    estimates = {m: estimate_nanoeuros(len(cases), m) for m in models}
    total_estimated = sum(g + e for g, e in estimates.values())
    print(f"# Coste ESTIMADO — {len(cases)} casos x {len(models)} modelo(s)")
    for model, (generation, embeddings) in estimates.items():
        print(
            f"  {model:<28} generación {format_eur(generation)} "
            f"+ embeddings {format_eur(embeddings)} = {format_eur(generation + embeddings)}"
        )
    print(f"  {'TOTAL':<28} {format_eur(total_estimated)}  (techo {args.ceiling:.2f} €)")
    if args.estimate:
        return 0
    if total_estimated / NANO > args.ceiling:
        log.error(
            "above_the_ceiling",
            estimated_eur=round(total_estimated / NANO, 4),
            ceiling_eur=args.ceiling,
            note="reduce la muestra con --limit o --kind, o sube --ceiling a sabiendas",
        )
        return 1

    settings = get_settings()
    if not settings.gemini_api_key:
        log.error("no_key", note="GEMINI_API_KEY vacía: corre esto DESDE LA RAÍZ del repo")
        return 1
    # **`apps/agent` reads its credential from the ENVIRONMENT, and that is not a
    # gap in it — it is how the pod is configured.** `provider._api_key()` reads
    # `GEMINI_API_KEY` at call time on purpose, and in the cluster that is a real
    # environment variable. This process loads `.env` through pydantic-settings,
    # which does NOT export, so the harness makes its own environment look like
    # the pod's instead of widening `stream_turn` with a key parameter that only
    # a bench would ever pass.
    #
    # Measured on 2026-09-17 by the first pass that ran: without this the agent
    # fails every case with `UserError: Set the GOOGLE_API_KEY environment
    # variable`, 23 ms per case and zero cost — which reads like a broken engine and
    # is a missing export.
    os.environ.setdefault("GEMINI_API_KEY", settings.gemini_api_key)
    if settings.embeddings_backend != "gemini":
        log.error("embeddings_not_semantic", backend=settings.embeddings_backend)
        return 1

    admin_url = os.getenv("ADMIN_DATABASE_URL", DEFAULT_ADMIN_URL)
    engine = build_engine(admin_url)
    tenant_id = f"t-eval-{uuid.uuid4().hex[:8]}"
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'),
                {"id": tenant_id},
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"),
                {"t": tenant_id},
            )
            # The ONE thing this tenant holds: the beach flight the `flight-record`
            # cases ask about, seeded only when such a case is in the run — a pass
            # without them stays the empty tenant every earlier pass measured, so
            # the numbers keep comparing. See `eval_flight_fixture.py`.
            if any(c.kind in KINDS_NEEDING_TENANT_DATA for c in cases):
                flight_id = await seed_the_beach_flight(conn, tenant_id)
                log.info("tenant_data_seeded", flight=flight_id, tenant=tenant_id)
    except Exception as exc:
        log.error("database_unavailable", error=str(exc)[:200])
        await engine.dispose()
        return 1

    titles = await _corpus_titles(engine)
    factory = build_session_factory(engine)
    results_by_model: dict[str, list[Result]] = {}
    try:
        for model in models:
            results: list[Result] = []
            for i, case in enumerate(cases, 1):
                result = await run_case(
                    factory, tenant_id, case, model, settings, engine=args.engine
                )
                results.append(result)
                log.info(
                    "case",
                    model=model,
                    n=f"{i}/{len(cases)}",
                    case=case.id,
                    passes=result.passes,
                    ms=result.latency_ms,
                    error=result.error or None,
                )
            results_by_model[model] = results
    finally:
        async with engine.begin() as conn:
            await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tenant_id})
        await engine.dispose()

    text_report = report(results_by_model, titles, estimates, engine=args.engine)
    if args.output:
        await asyncio.to_thread(Path(args.output).write_text, text_report, encoding="utf-8")
        log.info("report_written", path=args.output)
    else:
        print(text_report)
    failed = sum(1 for rs in results_by_model.values() for r in rs if not r.passes)
    log.info(
        "pass_finished",
        cases=len(cases),
        models=len(models),
        failed=failed,
        cost_eur=round(sum(r.nanoeuros for rs in results_by_model.values() for r in rs) / NANO, 6),
    )
    # Zero only when the whole bench passes for every model. A harness that
    # always exits 0 is one nobody can put behind anything.
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
