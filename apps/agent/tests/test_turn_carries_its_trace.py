# SPDX-License-Identifier: AGPL-3.0-or-later
"""The turn carries the trace of ITS OWN run, and that is a question of WHOSE SPAN.

Finding 7 of `docs/decisiones/asistente-calidad-dossier.md`, measured in stg on
2026-09-17 with the pod logging `agent_tracing_on` and all three keys inside it:
`agent_messages.trace_run_id` came back **NULL** anyway.

The first diagnosis was ORDER — `engine._trace_id()` read the span that was
current at the moment it was called, and the `turn` event is built after the
`async with agent.run_stream_events(...)` block has closed. That reading is half
right and the fix it suggests does not work, which is worth writing down because
it cost a pass: **moving the reading inside the loop still answers `""`.**

Measured here against a real `TracerProvider`: the ambient span is invalid at
EVERY point of `stream_turn` — before the context manager, just inside it, on the
first event, on the last, and after it closes — while the exporter holds two
perfectly good spans of that very run. `agent.run_stream_events` drives the graph
in a BACKGROUND TASK (`AgentRunEvents._task`; its own docstring says «the
background run starts on the first iteration»), so the run's span is current in
that task and never in the consumer's. **No placement of an ambient read can
work.**

So the turn opens a span of its OWN, before the first iteration, and reads the id
from that span object. The run's spans become its children — a task copies the
context it is created in — so the id is the run's by construction rather than by
timing.

## Why this test installs a REAL OpenTelemetry provider

Because the bug is invisible to a double. A fake that answers a trace id when
asked would answer it just as happily from the wrong context, and the assertion
is an EQUALITY against the span the run really exported — not «the id is not
empty», which a zeroed or invented one would also satisfy.

The provider is injected through `_tracer`, the engine's own seam, and never with
`trace.set_tracer_provider`: a global provider cannot be un-installed, so it would
leak into every test that ran afterwards — including
`test_with_no_instrumentation_...` below, which asserts the OFF case and would
start seeing a perfectly valid trace id. What the seam replaces is the provider
LOOKUP; the span's lifetime, its parenthood and its export are the real ones.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from agent_harness import a_deps, a_request, collect
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.instrumented import InstrumentationSettings

from aerset_agent import engine as engine_module
from aerset_agent.engine import stream_turn


async def _answers(_messages: list[ModelMessage], _info: AgentInfo):
    """One round, one answer, no tool. The shortest turn that still opens a span.

    A `stream_function` and not a plain one, because `stream_turn` drives the run
    through `run_stream_events`: `FunctionModel` refuses a streamed request with
    only a `function`, and the refusal arrives as an `AssertionError` swallowed
    into the engine's `error` event — a turn with no `trace_id` key at all, which
    reads exactly like the bug this file is about.
    """
    yield "La altura máxima es de 120 m."


def _serving(model: Any):
    def build(*_args: Any, **_kwargs: Any) -> Any:
        return model

    return build


@pytest.fixture
def exported_spans(monkeypatch: pytest.MonkeyPatch) -> Iterator[InMemorySpanExporter]:
    """Real OTel, pointed at memory, reaching the engine through its own seam.

    `SimpleSpanProcessor` and not the batching one: a batch processor flushes on
    a timer, so the assertion would race the exporter and the test would be flaky
    in exactly the direction that hides the bug.

    The SAME provider is given to both sides — the engine's tracer and Pydantic
    AI's instrumentation — because that is production's shape: `setup_tracing`
    hands `instrument_all` settings with no `tracer_provider`, so the agent reads
    the global one, which is the one `_tracer` reads too.
    """
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(engine_module, "_tracer", lambda: provider.get_tracer("test"))
    Agent.instrument_all(InstrumentationSettings(tracer_provider=provider, include_content=False))
    try:
        yield exporter
    finally:
        # Global state: without this every test that runs afterwards in this
        # process is instrumented, which is the kind of leak that turns one
        # file's fixture into another file's mystery.
        Agent.instrument_all(False)
        provider.shutdown()


async def test_the_turn_carries_the_trace_of_its_own_run(
    monkeypatch: pytest.MonkeyPatch, exported_spans: InMemorySpanExporter
) -> None:
    """The equality that finding 7 broke.

    Asserted against the spans the run EXPORTED, so a zeroed id, an invented one
    or the id of some other trace all fail. With the id read from the ambient
    span — which is what shipped, and what the first fix kept doing one loop
    deeper — `trace_id` is `""` and this fails on the first assertion with the
    exporter holding perfectly good spans.
    """
    monkeypatch.setattr(
        engine_module,
        "build_model",
        _serving(FunctionModel(stream_function=_answers, model_name="gemini-3.5-flash-lite")),
    )
    turn = (await collect(stream_turn(a_request(), a_deps())))[-1]

    spans = exported_spans.get_finished_spans()
    assert spans, "the instrumentation exported no span, so this test proves nothing"

    assert turn["trace_id"], (
        "the turn reported no trace with the run instrumented: the id is being read "
        "from the ambient span, which belongs to the run's background task (finding 7)"
    )
    assert turn["trace_id"] == f"{spans[0].get_span_context().trace_id:032x}", (
        "the turn carries a trace that is not its run's — a thumb would travel to "
        "somebody else's run"
    )


async def test_every_span_of_the_turn_shares_one_trace(
    monkeypatch: pytest.MonkeyPatch, exported_spans: InMemorySpanExporter
) -> None:
    """The run's spans are CHILDREN of the turn's, and that is the mechanism.

    The equality above would also hold if the turn's span happened to be a second
    root with a coincidental id — it cannot, but nothing in that test says so.
    This one does: every exported span of one turn, the agent's and ours, reports
    the same trace. That is what a task copying its creating context buys, and it
    is what breaks the day somebody moves the span to after the first iteration.
    """
    monkeypatch.setattr(
        engine_module,
        "build_model",
        _serving(FunctionModel(stream_function=_answers, model_name="gemini-3.5-flash-lite")),
    )
    turn = (await collect(stream_turn(a_request(), a_deps())))[-1]

    traces = {f"{s.get_span_context().trace_id:032x}" for s in exported_spans.get_finished_spans()}
    assert len(traces) == 1, f"the turn produced {len(traces)} traces instead of one: {traces}"
    assert traces == {turn["trace_id"]}
    assert engine_module.TURN_SPAN_NAME in {s.name for s in exported_spans.get_finished_spans()}, (
        "the turn did not open a span of its own"
    )


async def test_with_no_instrumentation_the_turn_says_so_instead_of_inventing_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The other half, and the one that keeps the fix honest.

    A capture that defaulted to a zeroed id «so the column is never null» would
    send whoever follows it to a run that does not exist. Empty is the answer that
    says «there is nothing to follow», and `_persist_turn` writes NULL for it.

    No fixture here on purpose: this runs with NOTHING installed, which is every
    local run and every deployment with tracing off. `_tracer` then returns
    OpenTelemetry's proxy, whose span carries an invalid context — so the empty
    answer comes out of the real mechanism rather than out of a branch.
    """
    monkeypatch.setattr(
        engine_module,
        "build_model",
        _serving(FunctionModel(stream_function=_answers, model_name="gemini-3.5-flash-lite")),
    )
    turn = (await collect(stream_turn(a_request(), a_deps())))[-1]

    assert turn["trace_id"] == ""


def test_the_span_is_opened_BEFORE_the_first_event_and_never_read_from_the_ambient() -> None:
    """The probe of the mechanism, because the three tests above are about OTel.

    They would all keep passing if somebody moved the span to after the first
    iteration and the instrumentation happened to leave something current — which
    is precisely the kind of coincidence the stg measurement was. This one is
    about the SHAPE: the span is opened before the loop that consumes the run's
    events, because that loop's first iteration is where the background task is
    created; and the id is read from THAT span and never from the ambient one.
    """
    import inspect

    source = inspect.getsource(engine_module.stream_turn)
    opened = source.index("start_as_current_span")
    loop = source.index("async for event in events:")

    assert opened < loop, (
        "the turn's span is opened after the loop that consumes the run: the "
        "background task is created on the first iteration, so the run's spans "
        "would belong to another trace (finding 7)"
    )
    assert source.count("_trace_id(") == 1, (
        "the trace id is read more than once: the turn's span holds one id for its "
        "whole life, and a second reading is a second answer to one question"
    )
    assert "_trace_id()" not in source, (
        "the ambient span is being read again: it belongs to the run's background "
        "task and answers empty from here, which is finding 7"
    )


async def test_the_turn_span_carries_the_identity_and_the_outcome(
    monkeypatch: pytest.MonkeyPatch, exported_spans: InMemorySpanExporter
) -> None:
    """`annotate_turn` had no caller from lane 89d (2026-09-17) until 2026-09-21:
    the eleven metadata the tracing chapter promised were written on nothing.
    They go on the turn's OWN span — identity when it opens, outcome before it
    closes — and this reads them back from the span the exporter really saw."""
    monkeypatch.setattr(
        engine_module,
        "build_model",
        _serving(FunctionModel(stream_function=_answers, model_name="gemini-3.6-flash")),
    )
    request = a_request(model="gemini-3.6-flash", fallback_model="gpt-5.6-terra")
    deps = a_deps()
    events = await collect(stream_turn(request, deps))
    assert events[-1]["type"] == "turn"

    turn = [
        s for s in exported_spans.get_finished_spans() if s.name == engine_module.TURN_SPAN_NAME
    ]
    assert len(turn) == 1, "exactly one span of the turn's own"
    attrs = dict(turn[0].attributes or {})
    meta = {
        k.removeprefix("langsmith.metadata."): v
        for k, v in attrs.items()
        if k.startswith("langsmith.metadata.")
    }
    assert meta["tenant_id"] == deps.tenant_id
    assert meta["user_id"] == deps.user_id
    assert meta["role"] == deps.role
    assert meta["surface"] == "chat"
    assert meta["backend"] == events[-1]["backend"]
    assert meta["model"] == events[-1]["model"], "the model that ANSWERED, not the one asked for"
    assert meta["environment"] == "local"
    # The outcome is written before the span closes: tri-state until then.
    assert meta["truncated"] is False and meta["empty"] is False
    assert "plan" not in meta, "the API does not send the plan here; absent, never blank"
    assert attrs["langsmith.span.tags"] == "aerset, env:local, surface:chat"
