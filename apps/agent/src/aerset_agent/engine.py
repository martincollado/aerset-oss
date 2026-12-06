# SPDX-License-Identifier: AGPL-3.0-or-later
"""The turn: a Pydantic AI ``Agent`` over the nine tools.

The model never touches the database. It emits tool calls by name with arguments,
the toolsets run them under this service's own tenant context, and the results go
back as data. That indirection is the whole security design — see `tools.py` for
why no tool takes an identity.

## The round cap is TWO mechanisms, and the first one is what preserves the answer

`MAX_ROUNDS` was never «N calls and then give up»: the old loop spent N rounds
with tools available and then asked ONCE MORE with the tools switched off, so the
model had to answer with what it had instead of calling again.

**It was 4 until 2026-09-18 and it is 10 since, by the owner's decision** («lo
del max_rounds me está empezando a doler… tiene que ser por uso del agente, no en
la misma sesión»). Four was enough for «which drone, what does it weigh, what does
the rule say» and it cut real conversations short: a turn that geocodes, asks the
engine, reads the corpus and asks the person was at the cap, and the empty turn
of issue #230 was its symptom. What limits the assistant now is its USE — the
plan's monthly quota, counted and refused by the API (`enforce_agent_query`) —
and not a step inside one exchange. What stays is a BELT and not a cap: ten
rounds is more than any turn measured has used, and `TURN_TOKENS_BELT` is a
runaway-loop guard priced far above a normal turn. The cost per turn is measured
by the bench, and `costs.py` carries the number a plan is priced on.

* **The gate** (`_withhold_tools_on_the_last_round`) reproduces exactly that: from
  `run_step > MAX_ROUNDS` the toolsets publish no tools, so the fifth request is
  the tools-off ask. A plain `request_limit` alone would NOT do this — it raises
  on the fifth request with the tools still offered, so a model that called one
  more time would end the turn with no answer at all where the old engine got one.
* **`UsageLimits(request_limit=5)`** is the belt: `MAX_ROUNDS` plus the final ask.
  If it fires anyway the turn is `truncated` and whatever text arrived is served.

`truncated` is DERIVED from how many requests THIS TURN made rather than tracked
in a flag: more than `MAX_ROUNDS` of them means the cap was reached, which is the
same sentence the old loop wrote by hand and cannot go out of step with the gate.

**And «this turn» is `usage.requests`, never the captured messages — that was a
FALSE POSITIVE and it reached production.** The count used to be
`sum(1 for m in capture_run_messages() if isinstance(m, ModelResponse))`, and that
context manager captures the run's WHOLE message list, `message_history` included.
Measured on 2026-09-17 with six previous turns and a model that answered in one
request: **7 responses counted against `usage.requests == 1`**. So from the fifth
exchange on, EVERY answer of a long conversation came back flagged as shortened —
the owner's screenshot of that day is exactly this, a two-line reply carrying
«(Respuesta acortada: alcancé el límite de pasos.)» under it. `usage` is the object
this run writes into, so it counts the turn and nothing before it.

## A turn that comes back with NO TEXT is not an answer, and it is not free

Measured on 2026-08-17 (issue #230): a turn used up the rounds and the final call
came back with a tool-call part and no text at all. **28.864 input tokens and 676
output tokens billed, 0,04 €, and nothing to show.** Three decisions, unchanged:

- **The spend is recorded anyway** — the API prices `TurnEvent.usage` whether or
  not the answer arrived, and it records it under `AGENT_EMPTY_TURN`, which is
  counted by nobody. Nothing here decides that; this reports `empty`.
- **An empty answer is never served as if it were one.** `EMPTY_TURN_NOTICE` goes
  out, and **it goes out as a `delta` as well as inside the `turn`**: the client
  paints the bubble from the deltas, so persisting it without streaming it would
  leave the browser exactly as empty as before while the transcript said
  otherwise.
- **There is NO retry, and that is measured rather than assumed.** Over the whole
  32-case bench with the shipping model the cap was never reached and no turn came
  back empty — 0 of 32, against 1 of 8 refusal cases with a model that reasons. A
  retry would be a second billed call on a path the shipping model does not walk,
  and its cost would land on the turn that already failed.

## THE TEXT IS BUFFERED, and that is a measurement of Pydantic AI and not a taste

Measured on 2026-09-17 against 2.43: with `run_stream_events` an
`@agent.output_validator` runs **after the whole text of an attempt has already
been streamed**, and `ctx.partial_output` is `False` there — the partial path
(`stream_text`/`stream_output`) is a different API and it SWALLOWS a `ModelRetry`
anyway. So a validator cannot stop a sentence that is already on its way out.

Rule #223 is legal, so an answer that grants permission may not reach a reader at
all. Text is therefore accumulated and emitted once the run has produced a
VALIDATED output. **That is not a regression on what shipped**: the old streaming
loop consumed each round's stream whole and yielded it as ONE `delta` afterwards
— for the same family of reason, so a model substitution could not be visible as
a repeated chunk. What changes is that the granularity is now the TURN rather
than the round, and the answer, the transcript and what the validator approved
are provably the same three strings.

The `call` and `sources` events still travel live, which is what the panel paints
as progress while the answer is being composed.

## The events

`call`, `sources`, `delta` and exactly one `turn` — or one `error`. Never
`session` nor `done`: those are the API's, after the row is written. Nothing is
raised past the `error` event, because by then the stream is open on the other
side and an exception would close it with no explanation.
"""

from __future__ import annotations

import contextlib
import dataclasses
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import structlog
from opentelemetry import trace as otel_trace
from pydantic_ai import Agent, ModelRetry, RunContext, capture_run_messages
from pydantic_ai.exceptions import (
    FallbackExceptionGroup,
    ModelHTTPError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelRequest,
    ModelResponse,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.run import AgentRunResultEvent
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.usage import RunUsage, UsageLimits

from aerset_agent.config import get_settings
from aerset_agent.deps import AgentDeps, TurnRequest
from aerset_agent.prompt import (
    permission_offences,
    rejection_for,
    spoken_offences,
    spoken_rejection_for,
    system_prompt,
)
from aerset_agent.provider import SURFACE, Degradation, build_model
from aerset_agent.tools import (
    DIALOGUE_TOOL_NAMES,
    DIALOGUE_TOOLSET,
    KNOWLEDGE_TOOL_NAMES,
    KNOWLEDGE_TOOLSET,
    TENANT_TOOLSET,
    collecting_embedding_spend,
    collecting_geocode_lookups,
)
from aerset_agent.tracing import TurnTrace, annotate_turn
from aerset_domain import assistant_language
from aerset_domain.agent_events import (
    AskEvent,
    CallEvent,
    DeltaEvent,
    EmbeddingCall,
    ErrorEvent,
    GeocodeCall,
    InternalEvent,
    Source,
    SourcesEvent,
    ToolCallFull,
    TurnEvent,
    Usage,
)
from aerset_domain.costs import dated_snapshot_base
from aerset_domain.errors import ModelWithdrawn
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.observability import current_request_id

log = structlog.get_logger()

#: The agent's name in the traces and the `backend` the API persists.
BACKEND = "pydantic-ai"

#: Tool-calling rounds before the model is made to answer with what it has.
MAX_ROUNDS = 10

#: The belt: `MAX_ROUNDS` plus the final tools-off ask. See the header.
REQUEST_LIMIT = MAX_ROUNDS + 1

#: The second belt, in tokens over the WHOLE turn (every round resends the
#: prompt, the tool declarations and the results, so this grows with the rounds).
#: 300 000 tokens is roughly seven measured turns of the shipping model in one
#: exchange: a loop, never a conversation. It fires as `truncated`, like the
#: request limit, and whatever text arrived is served.
TURN_TOKENS_BELT = 300_000

#: How many times a refused answer (#223) may be asked for again before the turn
#: is served as it stands. ONE, and the number is the argument: a second retry is
#: a third billed request for a model that has already ignored the rule once, and
#: the rule is enforced anyway — what a retry buys is a better answer, not a safer
#: one. See `_forbid_a_verdict` for what happens when it keeps saying it.
OUTPUT_RETRIES = 1

#: What is served, stored and streamed when the generator produced no text.
#:
#: Deliberately NOT one of the shapes `evals/bench.py::REFUSAL_FORMS` accepts: an
#: empty turn is not the agent saying it does not know, and a notice that read
#: like one would let a broken turn pass a `refusal` case of the bench — and,
#: worse, would tell an operator that the corpus has nothing on their question
#: when nobody ever looked.
EMPTY_TURN_NOTICE = assistant_language.EMPTY_TURN["es"]

#: Appended when there IS a request id. Outside a request — a script, the
#: evaluation bench — there is none, and inventing one would print a reference
#: that appears in no log.
EMPTY_TURN_REFERENCE = assistant_language.EMPTY_TURN_REFERENCE["es"]


def notice_for_an_empty_turn(request_id: str, locale: Locale = DEFAULT_LOCALE) -> str:
    """The notice, with its reference when there is one to give.

    In the account's language (#522). The two Spanish constants above ARE the
    Spanish entries of `assistant_language`, so there is one text and not two.
    """
    return assistant_language.empty_turn_notice(request_id, locale)


# ---------------------------------------------------------------------------
# The agent, built once
# ---------------------------------------------------------------------------


async def _withhold_tools_on_the_last_round(
    ctx: RunContext[AgentDeps], defs: list[ToolDefinition]
) -> list[ToolDefinition]:
    """No tools from `run_step > MAX_ROUNDS` on. See the header.

    Applied to BOTH toolsets, because the cap is a property of the turn and not
    of a family: four rounds of corpus searches and four of tenant lookups is
    eight billed requests, which is the loop this exists to end.
    """
    if ctx.run_step > MAX_ROUNDS:
        log.warning(
            "agent_rounds_exhausted",
            tenant=ctx.deps.tenant_id,
            rounds=MAX_ROUNDS,
        )
        return []
    return defs


async def _withhold_dialogue(
    ctx: RunContext[AgentDeps], defs: list[ToolDefinition]
) -> list[ToolDefinition]:
    """`ask_user` off on the last round (like every toolset) and in voice mode."""
    if ctx.deps.mode == "voice":
        return []
    return await _withhold_tools_on_the_last_round(ctx, defs)


agent = Agent[AgentDeps, str](
    name=SURFACE,
    deps_type=AgentDeps,
    output_type=str,
    toolsets=[
        TENANT_TOOLSET.prepared(_withhold_tools_on_the_last_round),
        KNOWLEDGE_TOOLSET.prepared(_withhold_tools_on_the_last_round),
        # The question tool (wave 92c), withheld on the last round like the
        # others: a question asked with no room left to write it is a question
        # the reader never sees. And withheld in VOICE mode (#341): «Preguntar»
        # paints no buttons, so a question with options would be read aloud as a
        # menu nobody can press.
        DIALOGUE_TOOLSET.prepared(_withhold_dialogue),
    ],
    # `temperature=0.2` is what the measured engine ran and what the bench's
    # numbers were taken with; moving it invalidates them.
    model_settings=ModelSettings(temperature=0.2),
    retries={"output": OUTPUT_RETRIES},
)


@agent.instructions
def _instructions(ctx: RunContext[AgentDeps]) -> str:
    """The system prompt, per run.

    `instructions` and NOT `system_prompt`: instructions are re-evaluated on
    every run and are not persisted into the message history, so a conversation
    reopened after the prompt changed is answered under the prompt of TODAY
    rather than under a copy frozen into its first turn. What varies is the
    citation rule and nothing else — see `prompt.py`.
    """
    return system_prompt(
        show_citations=ctx.deps.show_citations,
        today=datetime.now(UTC).date(),
        spoken=ctx.deps.mode == "voice",
        locale=ctx.deps.locale,
    )


@agent.output_validator
async def _forbid_a_verdict(ctx: RunContext[AgentDeps], answer: str) -> str:
    """Rule #223: the product ADVISES; it never grants permission.

    A sentence of permission, of compliance or of completeness is REFUSED and
    the model is asked again — never edited into something acceptable, because
    rewriting would put this process in the business of composing regulatory
    prose and would hide from a transcript that the model wrote it at all.

    The catalogue is imported, not transcribed (`prompt.py`).

    **When the model insists, the turn is served anyway and says so in the log.**
    `ModelRetry` past the retry budget becomes an `UnexpectedModelBehavior`, which
    ends the turn with no answer — for a rule whose whole point is what the reader
    is shown, «no answer» and «the forbidden sentence» are both failures, and only
    one of them is visible. `agent_permission_verdict` at ERROR is what makes the
    invisible one countable, and the bench (`verdict-boundary`) is what measures
    how often it happens.
    """
    spoken = ctx.deps.mode == "voice"
    # A VOICE turn (#341) is refused for every #223 shape AND for the spoken
    # surface's own (`no_promises.SPOKEN`): «no hay», «es seguro», a «sí»/«no» up
    # front — reassurances a page can afford and a pilot hearing it mid-flight
    # cannot. Same rejection-not-filter contract, same retry budget.
    offences = spoken_offences(answer) if spoken else permission_offences(answer)
    if not offences:
        return answer
    log.error(
        "agent_permission_verdict",
        tenant=ctx.deps.tenant_id,
        retry=ctx.retry,
        mode=ctx.deps.mode,
        offences=offences[:5],
        hint="regla #223: el producto ASESORA, nunca concede permiso",
    )
    if ctx.retry >= OUTPUT_RETRIES:
        return answer
    locale = ctx.deps.locale
    raise ModelRetry(
        spoken_rejection_for(offences, locale) if spoken else rejection_for(offences, locale)
    )


# ---------------------------------------------------------------------------
# Reading a finished run
# ---------------------------------------------------------------------------


def usage_of(run: RunUsage) -> Usage:
    """Our four numbers out of Pydantic AI's.

    **MEASURED on 2026-09-17, and it is the one mapping that cannot be guessed:
    `output_tokens` ALREADY INCLUDES the reasoning.** Fed a real
    `GenerateContentResponseUsageMetadata` with `candidates_token_count=20` and
    `thoughts_token_count=7`, `models/google.py::_metadata_as_usage` answers
    `output_tokens=27` and `details['thoughts_tokens']=7`. The old
    `usage_from_gemini` read the two counts straight from the SDK and kept them
    apart, and `TokenUsage.billed_output` adds them — so copying that mapping
    here would bill 34 where the provider bills 27, on every turn of a model that
    reasons.

    So the reasoning is SUBTRACTED, which keeps both halves true at once: the
    visible output is the visible output, and `billed_output` comes out equal to
    what Pydantic AI counted. Reasoning is still reported apart because it is
    billed as output and folding it in at the call site is how it gets forgotten
    («counting only the visible ones understated the cost by 99%»).

    `max(0, …)` because the subtraction is only sound while the vendor reports
    thoughts inside the output count; if that ever inverts, an undercount of the
    visible half is visible in the totals and a negative number is a crash in a
    path that has just spent money.

    **OpenAI spells the same fact `reasoning_tokens`** (`models/openai.py` copies
    `completion_tokens_details` into `details`, and `completion_tokens` already
    includes the reasoning, same shape as Gemini). Read second, behind Gemini's
    key, so the bench's OpenAI rows bill their reasoning as output too instead
    of silently reporting zero. No product turn reaches an OpenAI model — see
    `BENCH_ONLY_MODELS` — so this is for the bench report's euro.
    """
    details = run.details
    reasoning = int(details.get("thoughts_tokens") or details.get("reasoning_tokens") or 0)
    return Usage(
        input=int(run.input_tokens or 0),
        output=max(0, int(run.output_tokens or 0) - reasoning),
        reasoning=reasoning,
        cached=int(run.cache_read_tokens or 0),
    )


def _model_that_answered(messages: list[Any], requested: str) -> str:
    """The model whose name goes on the usage row.

    The LAST `ModelResponse` and not the first: when a `FallbackModel` substitutes,
    every response after it carries the reserve, and it is the reserve's tariff the
    turn has to be priced with. Falls back to the requested name when there is no
    response at all — a turn that never reached the provider is priced against what
    it asked for, which is the only name anybody can check.

    **An OpenAI response names its dated SNAPSHOT** (`gpt-5.4-mini-2026-03-17`
    for `gpt-5.4-mini`, measured 2026-09-19, #272), and a usage row under that
    name would be priced at the dearest Gemini with no error anywhere. So the
    name is folded to its priced base here, at the one place the answering model
    is read, and the snapshot goes nowhere — Gemini answers as asked and is
    untouched by the fold.
    """
    for message in reversed(messages):
        if isinstance(message, ModelResponse) and message.model_name:
            return dated_snapshot_base(message.model_name)
    return requested


def _history_as_messages(history: list[dict[str, str]]) -> list[Any]:
    """The API's rows of `agent_messages` as Pydantic AI messages.

    Anything that is not a `user` row is read as the assistant's: the table has
    two roles and a third value there would be a bug in the writer, and dropping
    the row silently would answer a follow-up question with half the thread.
    """
    messages: list[Any] = []
    for turn in history:
        content = turn.get("content") or ""
        if turn.get("role") == "user":
            messages.append(ModelRequest(parts=[UserPromptPart(content=content)]))
        else:
            messages.append(ModelResponse(parts=[TextPart(content=content)]))
    return messages


TURN_SPAN_NAME = "turn"


def _tracer() -> Any:
    """The tracer the turn's own span comes from, from the GLOBAL provider.

    The global one and not an injected one because that is where production
    keeps it: `tracing.setup_tracing` hands `Agent.instrument_all` an
    `InstrumentationSettings` with **no** `tracer_provider`, so Pydantic AI reads
    the global provider too — the same one this returns. That is what makes the
    parent/child relationship below a property and not a coincidence.

    With tracing off nobody has installed a provider, so this is OpenTelemetry's
    proxy: it hands back a non-recording span with an invalid context, and
    `_trace_id` answers `""`. There is no branch for that on purpose — a caller
    that had to ask first is a caller that can get it wrong.
    """
    return otel_trace.get_tracer("aerset.agent")


def _trace_id(span: Any) -> str:
    """The OTel trace id of a GIVEN span, 32 lowercase hex chars, or `""`.

    Empty when the span is not recording, which is the honest answer with tracing
    off: a zeroed id printed as if it were one sends whoever follows it to a run
    that does not exist.

    **It takes the span instead of reading the ambient one, and that is finding 7
    of the quality dossier.** The first version read whatever span was current;
    measured on 2026-09-17 against a real `TracerProvider`, the answer inside
    `stream_turn` is `""` **at every point** — on entering the context manager, on
    the first event and on the last — while the exporter holds two perfectly good
    spans of that very run. The cause is not the reading being late: it is that
    `agent.run_stream_events` drives the graph in a BACKGROUND TASK
    (`AgentRunEvents._task`, and its own docstring says so), so the run's span is
    current in that task and never in this one. No placing of an ambient read can
    work, which is why the turn now opens a span of its own.
    """
    context = span.get_span_context()
    return f"{context.trace_id:032x}" if context.is_valid else ""


# ---------------------------------------------------------------------------
# The turn
# ---------------------------------------------------------------------------


async def stream_turn(request: TurnRequest, deps: AgentDeps) -> AsyncIterator[InternalEvent]:
    """Run one turn and stream it. See this module's header for the whole shape."""
    degradation = Degradation()
    calls: list[ToolCallFull] = []
    #: What the corpus search of this turn bought from the embeddings provider.
    #:
    #: **It is opened around EVERYTHING, the `except` included**, and that is the
    #: `agent_embedding` rule of «Costes» rather than tidiness: the money is gone
    #: the moment the embedding comes back, so a turn that searched and then died
    #: — the empty turn #230 measured at 0,04 €, a retired model, a raise — still
    #: has to report what it spent. A collector opened inside the happy path
    #: would report nothing on exactly the paths this exists for.
    spent: list[EmbeddingCall] = []
    #: What resolving a place name bought from the geocoder (wave 91). Opened
    #: around everything for the same reason as `spent`: a paid call is paid the
    #: instant it leaves the pod, whatever the turn does afterwards.
    geocoded: list[GeocodeCall] = []
    pending: dict[str, ToolCallFull] = {}
    #: When each call left, by call id, so its closing frame can say how long it
    #: took. Lives for the turn and is popped on the result.
    started: dict[str, float] = {}
    text_parts: list[str] = []
    answer: str | None = None
    #: The trace of THIS turn, read from the turn's OWN span (see `_trace_id`).
    #:
    #: Empty until that span is opened, and empty for good with tracing off — the
    #: API writes NULL for it, which is how the feedback path knows a thumb has
    #: nowhere to travel.
    trace_id = ""
    responses = 0
    truncated = False

    try:
        with (
            collecting_embedding_spend() as spent_here,
            collecting_geocode_lookups() as geocoded_here,
        ):
            spent = spent_here
            geocoded = geocoded_here
            model = build_model(
                request.model,
                request.fallback_model,
                on_degradation=degradation,
                gateway=deps.gateway,
                byok=deps.byok,
            )
            usage = RunUsage()
            # SEQUENTIAL, and it is not a preference: one `AsyncSession` does not
            # serve two queries at once. See the chapter in `tools.py`.
            with (
                # **The turn opens its OWN span, and that is what makes the id
                # reachable at all.** The run's spans are started inside
                # `AgentRunEvents`' background task, so their context never
                # reaches this one; opening ours here — BEFORE the first
                # iteration, which is where that task is created — makes them its
                # children instead, because a task copies the context it is
                # created in. So the id below is the run's by construction.
                #
                # It also buys the case the run cannot: a turn whose model never
                # answered — a retired model, a raise — still has a trace.
                _tracer().start_as_current_span(TURN_SPAN_NAME) as turn_span,
                capture_run_messages() as messages,
                Agent.parallel_tool_call_execution_mode("sequential"),
            ):
                trace_id = _trace_id(turn_span)
                # THE ELEVEN METADATA, on THIS span (2026-09-21). `annotate_turn`
                # had no caller since lane 89d — the list this file's header
                # promises was written on nothing, the #196 vacuity in the half
                # CLAUDE.md described as built. Now that the turn owns a span,
                # the identity goes on it here and the OUTCOME below, before
                # the span closes: an ended span drops attributes with a warning
                # nobody reads. `plan` stays absent — the API does not send it
                # to this service, and a blank field would read as «none».
                trace = TurnTrace(
                    environment=get_settings().environment,
                    tenant_id=deps.tenant_id,
                    user_id=deps.user_id,
                    role=deps.role,
                    request_id=deps.request_id or request.request_id,
                    model=request.model,
                    backend=BACKEND,
                    surface="chat",
                )
                annotate_turn(trace, span=turn_span)
                async with agent.run_stream_events(
                    user_prompt=request.question,
                    message_history=_history_as_messages(request.history),
                    deps=deps,
                    model=model,
                    usage_limits=UsageLimits(
                        request_limit=REQUEST_LIMIT, total_tokens_limit=TURN_TOKENS_BELT
                    ),
                    usage=usage,
                ) as events:
                    try:
                        async for event in events:
                            for out in _map(event, deps, calls, pending, text_parts, started):
                                yield out
                            if isinstance(event, AgentRunResultEvent):
                                answer = event.result.output
                    except UsageLimitExceeded:
                        # The belt fired. Whatever text arrived is served and the
                        # turn says it may be partial — presenting a truncated
                        # exchange as complete is the one thing that is not
                        # allowed here.
                        truncated = True
                        log.warning(
                            "agent_request_limit",
                            tenant=deps.tenant_id,
                            limit=REQUEST_LIMIT,
                            calls=len(calls),
                        )
                    except UnexpectedModelBehavior:
                        # **The empty turn, in its Pydantic AI shape, and this is
                        # MEASURED.** With `output_type=str` a response carrying
                        # neither text nor a tool call is not handed back as an empty
                        # string the way `response.text` used to be: it is retried and
                        # then raised. Which is the same FACT issue #230 named —
                        # tokens billed and nothing to show — arriving as an exception
                        # instead of as `""`, so it is read here as what it is rather
                        # than served as a broken stream.
                        #
                        # The spend is kept: `usage` is the object this run has been
                        # writing into, so the API still prices the turn. The notice
                        # is composed below by `_answer_or_notice`, from the same
                        # empty text, which is what keeps ONE exit for the four ways a
                        # turn can come back with nothing.
                        log.warning(
                            "agent_unexpected_model_behaviour",
                            tenant=deps.tenant_id,
                            calls=len(calls),
                        )

                # THIS TURN's requests, and never the captured messages — see the
                # header. `capture_run_messages` includes the history it was handed,
                # so counting responses there flagged every answer of a conversation
                # longer than `MAX_ROUNDS` as truncated.
                responses = usage.requests
                served_by = _model_that_answered(messages, request.model)
                if degradation.happened and served_by != request.model:
                    degradation.report_served(requested=request.model, substitute=served_by)

                produced = answer if answer is not None else "".join(text_parts)
                if not (produced and produced.strip()) and deps.asks:
                    # The model asked and then wrote nothing: the question IS the
                    # turn's text. Served, persisted and streamed as such, so the
                    # transcript reads as a question and the empty-turn notice — a
                    # «could not compose an answer» over a perfectly good question —
                    # never fires here.
                    produced = deps.asks[-1]["question"]
                final, empty = _answer_or_notice(
                    produced,
                    model=served_by,
                    rounds=responses,
                    tenant_id=deps.tenant_id,
                    calls=len(calls),
                    locale=deps.locale,
                )
                # The outcome, on the same span, while it is still open: the
                # model that ANSWERED (the reserve, on a bad minute), and the two
                # tri-state flags that were `None` until now.
                annotate_turn(
                    dataclasses.replace(
                        trace,
                        model=served_by,
                        truncated=truncated or responses > MAX_ROUNDS,
                        empty=empty,
                    ),
                    span=turn_span,
                )

            # The text goes out HERE and not as it arrived — see the header. The
            # notice travels the same way for the same reason: the bubble is painted
            # from the deltas.
            if final:
                yield DeltaEvent(type="delta", text=final)
            yield TurnEvent(
                type="turn",
                answer=final,
                backend=BACKEND,
                model=served_by,
                usage=usage_of(usage),
                calls=calls,
                citations=list(deps.citations),
                truncated=truncated or responses > MAX_ROUNDS,
                empty=empty,
                # The turn REPORTS what the corpus search bought; the API bills
                # it (`record_embedding_spend`). One entry per call to the
                # provider — 1,63 per turn measured in #145, because the model
                # refines its query across rounds — and an empty list when the
                # model answered without searching, which is not «it was free».
                embedding=list(spent),
                # Same split, one vendor along (wave 91): one entry per geocode,
                # cached ones flagged, and the API writes a `geocode_lookup` row
                # only for the ones that left the pod. Empty is the ordinary
                # state — a turn with no place in it geocodes nothing.
                geocoding=list(geocoded),
                trace_id=trace_id,
            )
    except Exception as exc:
        # **PLAIN `except` and not `except*`, deliberately.** `FallbackExceptionGroup`
        # is an `ExceptionGroup`, i.e. an ordinary `Exception`, so it is caught here
        # whole and inspected by `_as_a_withdrawal`; `except*` would split it into
        # clauses and would also swallow a `CancelledError` when the client hangs up,
        # which is not an error to report, it is the reader leaving.
        withdrawn = (
            exc if isinstance(exc, ModelWithdrawn) else _as_a_withdrawal(exc, request, degradation)
        )
        if withdrawn is not None:
            yield _withdrawn(withdrawn)
            return
        # The generic one: nothing is raised past this point. By here the stream is
        # open on the other side, and an exception would close it with no
        # explanation — the reader would see a bubble that simply stops.
        #
        # **What this path CANNOT carry is the embedding spend**, and it is said
        # here rather than discovered by counting rows: `ErrorEvent` has one
        # field and widening it is the contract's to decide. The three ways a
        # turn ends with something spent and nothing produced — the empty turn
        # #230 measured at 0,04 €, the request limit, a model that answers
        # nothing — all yield a `turn` above and report it there; only a hard
        # failure (both models retired, an outage, a bug) lands here, and on it
        # the `agent_embedding_spend` log line is the whole of the trace. That
        # is the reason that line is not deleted now the field exists.
        log.exception("agent_turn_failed", tenant=deps.tenant_id, model=request.model)
        yield ErrorEvent(
            type="error",
            message=assistant_language.sentence(assistant_language.TURN_FAILED, deps.locale),
        )


def _withdrawn(exc: BaseException) -> ErrorEvent:
    """The 503 message, as an event.

    Its ERROR line was already written by `Degradation`, so it is not logged again:
    two lines for one fact get counted twice.
    """
    return ErrorEvent(type="error", message=str(exc))


def _as_a_withdrawal(
    group: BaseException, request: TurnRequest, degradation: Degradation
) -> ModelWithdrawn | None:
    """Was this «both rungs of the model are gone» rather than an outage?

    `FallbackModel` raises a `FallbackExceptionGroup` when every model failed, and
    what distinguishes a retirement from an outage is the STATUS CODE of every one
    of them: a 5xx, a 429 or a timeout in that group is an outage and must keep
    travelling as one (the `ObjetoAusente` rule). A single model with no reserve
    raises the `ModelHTTPError` on its own, which is the second shape here.
    """
    flat = _flatten(group)
    http = [e for e in flat if isinstance(e, ModelHTTPError)]
    if not http or any(e.status_code != 404 for e in http):
        return None
    if not any(isinstance(e, FallbackExceptionGroup) for e in flat) and len(http) == 1:
        # One model, no reserve: there was never a second rung to try.
        return degradation.report_withdrawn(requested=request.model, substitute=None)
    return degradation.report_withdrawn(
        requested=request.model, substitute=request.fallback_model or None
    )


def _flatten(exc: BaseException) -> list[BaseException]:
    """Every exception inside a (possibly nested) group, plus the group itself."""
    found = [exc]
    if isinstance(exc, BaseExceptionGroup):
        for inner in exc.exceptions:
            found.extend(_flatten(inner))
    return found


def _answer_or_notice(
    produced: str | None,
    *,
    model: str,
    rounds: int,
    tenant_id: str,
    calls: int,
    locale: Locale = DEFAULT_LOCALE,
) -> tuple[str, bool]:
    """`(what to say, whether the turn came back empty)`.

    ERROR rather than WARNING because this is money spent with nothing delivered,
    and `agent_rounds_exhausted` — a WARNING right next to it — is a different
    fact: the cap was reached, which happens routinely and usually still answers.

    `request_id` is not passed to the log: the middleware already bound it to
    every line of the request, and binding it twice is how a field ends up with
    two values.
    """
    if produced and produced.strip():
        return produced, False
    log.error("agent_empty_turn", model=model, rounds=rounds, calls=calls, tenant=tenant_id)
    return notice_for_an_empty_turn(current_request_id(), locale), True


def shows_progress(deps: AgentDeps) -> bool:
    """Whether this turn emits its `call` frames (running → done/failed).

    The panel's list of what the assistant looked at follows `show_citations`
    (off in pro while the sources are hidden). «Preguntar» in «Rodando» (#341, the
    owner's «que por streaming te diga qué está haciendo en ese momento») paints
    the same frames as the PROGRESS of a question asked mid-flight, so a VOICE
    turn always emits them: a step names a tool («Consultando la meteo»), never a
    source — the `sources` frame stays behind `show_citations` exactly as before.
    """
    return deps.show_citations or deps.mode == "voice"


def _map(
    event: Any,
    deps: AgentDeps,
    calls: list[ToolCallFull],
    pending: dict[str, ToolCallFull],
    text_parts: list[str],
    started: dict[str, float],
) -> list[InternalEvent]:
    """One Pydantic AI event into zero or more of ours.

    Text is ACCUMULATED and not emitted (see the header); the first chunk of a
    text part arrives on `PartStartEvent` and the rest on `PartDeltaEvent`, so
    both are read — reading only the deltas loses the opening of every answer.

    `started` is when each call left, by call id, so the result frame can carry
    how long it took. `time.monotonic` and never the wall clock: this measures a
    duration, and a wall clock can go backwards under NTP.
    """
    if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart):
        text_parts.append(event.part.content or "")
        return []
    if isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
        text_parts.append(event.delta.content_delta or "")
        return []
    if isinstance(event, FunctionToolCallEvent):
        name = event.part.tool_name
        if name in DIALOGUE_TOOL_NAMES:
            # Not a consultation: no `call` event (nothing was looked at), no
            # place in `calls` (the `ask` event is the record). The event itself
            # goes out on the RESULT, once the tool has validated the options.
            return []
        record = ToolCallFull(name=name, arguments=_args_of(event.part), result={})
        pending[event.part.tool_call_id] = record
        calls.append(record)
        log.info(
            "agent_tool_call",
            tool=name,
            tenant=deps.tenant_id,
            shared=name in KNOWLEDGE_TOOL_NAMES,
        )
        # The `call` event only goes out when it has somewhere to land: the
        # panel's «what it looked at» list (the sources shown), or «Rodando»'s
        # progress card (VOICE mode, #341). See `shows_progress`.
        if not shows_progress(deps):
            return []
        started[event.part.tool_call_id] = time.monotonic()
        return [
            CallEvent(
                type="call",
                name=name,
                shared=name in KNOWLEDGE_TOOL_NAMES,
                id=event.part.tool_call_id,
                # Wave 93: it goes out when the call STARTS. What a reader gets
                # from «it consulted the corpus» after the fact is a fact; what
                # they get from it live is the knowledge that something is
                # happening, which is the whole of the owner's ask.
                state="running",
                ms=0,
            )
        ]
    if isinstance(event, FunctionToolResultEvent):
        if event.part.tool_name in DIALOGUE_TOOL_NAMES:
            return _asked(event, deps)
        return _result(event, pending) + _finished(event, deps, started)
    return []


def _finished(
    event: FunctionToolResultEvent, deps: AgentDeps, started: dict[str, float]
) -> list[InternalEvent]:
    """The closing frame of a call: same `id`, terminal state, and its duration.

    `failed` is a tool that RAISED — `RetryPromptPart` is what a tool error
    arrives as. A tool that answered `available: false` did run and is `done`:
    the distinction is «could not look» against «looked and the vendor was
    down», and only the first one is a step that did not happen.
    """
    part = event.part
    call_id = getattr(part, "tool_call_id", "")
    if not shows_progress(deps) or call_id not in started:
        return []
    elapsed = time.monotonic() - started.pop(call_id)
    return [
        CallEvent(
            type="call",
            name=getattr(part, "tool_name", "") or "",
            shared=getattr(part, "tool_name", "") in KNOWLEDGE_TOOL_NAMES,
            id=call_id,
            state="done" if isinstance(part, ToolReturnPart) else "failed",
            ms=max(0, round(elapsed * 1000)),
        )
    ]


def _asked(event: FunctionToolResultEvent, deps: AgentDeps) -> list[InternalEvent]:
    """The `ask` event, from what the tool recorded — never from the model's
    arguments as they arrived, which the tool may have refused (too few options,
    an empty question). A refused ask records nothing and emits nothing; the
    model reads the refusal and tries again or answers in prose."""
    part = event.part
    if not isinstance(part, ToolReturnPart) or not isinstance(part.content, dict):
        return []
    if not part.content.get("asked") or not deps.asks:
        return []
    log.info("agent_asked", tenant=deps.tenant_id, options=len(deps.asks[-1]["options"]))
    return [AskEvent(**deps.asks[-1])]


def _args_of(part: Any) -> dict[str, Any]:
    """A tool call's arguments as a dict, whatever the provider sent.

    A model sends malformed JSON now and then; that is data about the call and
    never a reason to lose the whole turn's audit trail.
    """
    with contextlib.suppress(Exception):
        args = part.args_as_dict()
        if isinstance(args, dict):
            return args
    return {}


def _result(
    event: FunctionToolResultEvent, pending: dict[str, ToolCallFull]
) -> list[InternalEvent]:
    """The tool's result onto its call, and its NEW citations out as `sources`.

    The sources come from `ToolReturn.metadata`, which the model never sees: the
    numbered passages are the model's `return_value` and the list under the answer
    is ours, and they are the same numbering because `search_regulation` hands it
    out once.

    They are emitted only when the tool added some, and they arrive BEFORE the
    text that cites them, because the reader must not see a `[2]` before the 2
    exists.
    """
    part = event.part
    if not isinstance(part, ToolReturnPart):
        return []
    record = pending.pop(part.tool_call_id, None)
    if record is not None and isinstance(part.content, dict):
        record["result"] = part.content
    metadata = part.metadata if isinstance(part.metadata, dict) else {}
    sources = metadata.get("sources") or []
    if not sources:
        return []
    return [SourcesEvent(type="sources", sources=[Source(**s) for s in sources])]
