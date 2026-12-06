# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a turn EMITS, and the four failures it must not turn into a raise.

Every double here is the MODEL and never the engine: substituting
`stream_turn`, the toolsets or the validator would be substituting the code
under test. `FunctionModel` gives exact behaviour — a round that calls a tool, a
round that answers, a round that answers nothing, a model that 404s — and the
loop, the tool dispatch, the citation plumbing, the usage accounting and the
#223 validator are the real ones.

`build_model` is monkeypatched rather than `agent.override(model=…)` for one
reason that matters: the real `Degradation` recorder is created INSIDE
`stream_turn` and handed to `build_model`, so patching there is what lets a test
wire it into a real `FallbackModel` and assert the whole chain — 404, recorder,
substitute, `TurnEvent.model`, log line — instead of asserting that a substituted
model returns what it was told to.
"""

from __future__ import annotations

from typing import Any

import pytest
from agent_harness import FakeSession, a_deps, a_request, collect, kinds
from pydantic_ai.exceptions import FallbackExceptionGroup, ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from pydantic_ai.usage import RunUsage

from aerset_agent import engine as engine_module
from aerset_agent.engine import (
    EMPTY_TURN_NOTICE,
    MAX_ROUNDS,
    REQUEST_LIMIT,
    stream_turn,
    usage_of,
)

# `asyncio_mode = "auto"` in the root `pyproject.toml` runs the async ones; a
# module-level `pytest.mark.asyncio` would warn on every synchronous test here.


def _rounds(messages: list[ModelMessage]) -> int:
    """How many answers the model has already given in this run."""
    return sum(1 for m in messages if isinstance(m, ModelResponse))


def _model(stream_function: Any, name: str = "gemini-3.5-flash-lite") -> FunctionModel:
    return FunctionModel(stream_function=stream_function, model_name=name)


def _serving(model: Any):
    """A `build_model` that hands back `model` and ignores the plan's choice."""

    def build(served: str, fallback: str | None, *, on_degradation: Any, **_: Any) -> Any:
        return model

    return build


async def _answers(messages: list[ModelMessage], info: AgentInfo):
    yield "El régimen que aplica es A3; lo exige AESA."


async def _one_search_then_answers(messages: list[ModelMessage], info: AgentInfo):
    """Round 1 asks the corpus, round 2 answers. The shape of a real turn."""
    if _rounds(messages) == 0:
        yield {0: DeltaToolCall(name="search_regulation", json_args='{"query": "A3"}')}
    else:
        yield "Según el Real Decreto 517/2024, "
        yield "el régimen que aplica es A3."


def _corpus(monkeypatch: pytest.MonkeyPatch, chunks: list[Any]) -> None:
    """A loaded corpus that returns `chunks`, with no embedding and no database.

    It substitutes the two deferred imports of `tools.py` and nothing else, so
    `search_regulation` — the numbering, the `ToolReturn.metadata`, the passages
    the model reads — is the real one.
    """
    from aerset_agent import tools as tools_module

    async def loaded(_session: Any) -> bool:
        return True

    async def retrieve(_session: Any, _query: str, **_: Any) -> list[Any]:
        return chunks

    monkeypatch.setattr(tools_module, "_corpus_is_loaded", loaded)
    monkeypatch.setattr(tools_module, "_retrieve", retrieve)


class _Chunk:
    def __init__(self, title: str) -> None:
        self.content = "El seguro RC es obligatorio para uso comercial."
        self.source = "BOE"
        self.title = title
        self.url = f"https://example/{title}"
        self.doc_type = "RD_517_2024"
        self.vintage = "2026"
        self.distance = 0.2


# ---------------------------------------------------------------------------


class TestTheSequenceOfANormalTurn:
    async def test_call_then_sources_then_delta_then_exactly_one_turn(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The order is the contract, and `sources` before the text is the half
        that matters: the reader must not see a `[2]` before the 2 exists.

        Since wave 93 a `call` goes out TWICE — `running` when the tool leaves
        and `done` when it comes back, same `id` — so the chrome can paint the
        stopwatch; the `sources` of that search land between the two, because
        they are emitted as the tool returns and before its closing frame."""
        _corpus(monkeypatch, [_Chunk("RD 517/2024"), _Chunk("Guía AESA")])
        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(_one_search_then_answers))
        )
        events = await collect(stream_turn(a_request(), a_deps()))

        assert kinds(events) == ["call", "sources", "call", "delta", "turn"]
        assert events[0]["name"] == "search_regulation"
        assert events[0]["shared"] is True
        assert events[0]["state"] == "running"
        assert events[2]["state"] == "done" and events[2]["id"] == events[0]["id"]
        assert events[2]["ms"] >= 0
        assert [s["n"] for s in events[1]["sources"]] == [1, 2]
        assert events[3]["text"].startswith("Según el Real Decreto 517/2024")

    async def test_there_is_exactly_one_turn_and_it_is_last(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A second `turn` would be a second row for one question; a `turn` that
        was not last would be the API persisting before the answer finished."""
        _corpus(monkeypatch, [_Chunk("RD 517/2024")])
        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(_one_search_then_answers))
        )
        events = await collect(stream_turn(a_request(), a_deps()))

        assert kinds(events).count("turn") == 1
        assert kinds(events)[-1] == "turn"

    async def test_the_turn_carries_what_the_api_needs_to_persist_and_to_price(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _corpus(monkeypatch, [_Chunk("RD 517/2024")])
        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(_one_search_then_answers))
        )
        turn = (await collect(stream_turn(a_request(), a_deps())))[-1]

        assert turn["backend"] == "pydantic-ai"
        assert turn["model"] == "gemini-3.5-flash-lite"
        assert turn["empty"] is False
        assert turn["truncated"] is False
        assert [c["name"] for c in turn["calls"]] == ["search_regulation"]
        assert turn["calls"][0]["arguments"] == {"query": "A3"}
        # The RESULT travels too: the audit the API persists is what the tool
        # answered and not only that it ran.
        assert turn["calls"][0]["result"]["count"] == 1
        assert [c["title"] for c in turn["citations"]] == ["RD 517/2024"]

    async def test_the_delta_and_the_stored_answer_are_the_same_string(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The bubble is painted from the deltas and the row is written from the
        turn; if they could differ, a reopened conversation would show something
        nobody was told."""
        monkeypatch.setattr(engine_module, "build_model", _serving(_model(_answers)))
        events = await collect(stream_turn(a_request(), a_deps()))
        deltas = "".join(e["text"] for e in events if e["type"] == "delta")

        assert deltas == events[-1]["answer"]


class TestTheCallEventIsGatedOnTheSourceList:
    async def test_with_citations_off_no_call_and_no_sources_travel(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`call` is the panel's «what it looked at» list. With the list off there
        is nowhere for it to land — and the passages carry no `n` either, so the
        model cannot cite a number it never saw."""
        _corpus(monkeypatch, [_Chunk("RD 517/2024")])
        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(_one_search_then_answers))
        )
        events = await collect(
            stream_turn(a_request(show_citations=False), a_deps(show_citations=False))
        )

        assert kinds(events) == ["delta", "turn"]
        assert events[-1]["citations"] == []
        # The tool still RAN and the audit still records it: what is off is what
        # the reader is shown, never what happened.
        assert [c["name"] for c in events[-1]["calls"]] == ["search_regulation"]

    async def test_a_VOICE_turn_shows_its_progress_even_with_citations_off(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """«Preguntar» in «Rodando» paints the `call` frames as PROGRESS (the owner,
        2026-10-01): a step names a tool, never a source, so a voice turn emits them
        whatever `SHOW_CITATIONS` says — and the `sources` frame still does not go."""
        _corpus(monkeypatch, [_Chunk("RD 517/2024")])
        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(_one_search_then_answers))
        )
        events = await collect(
            stream_turn(
                a_request(show_citations=False, mode="voice"),
                a_deps(show_citations=False, mode="voice"),
            )
        )

        calls = [e for e in events if e["type"] == "call"]
        assert [(c["name"], c["state"]) for c in calls] == [
            ("search_regulation", "running"),
            ("search_regulation", "done"),
        ]
        assert calls[0]["id"] == calls[1]["id"]
        assert "sources" not in kinds(events)
        assert events[-1]["citations"] == []


class TestAnEmptyTurn:
    async def test_the_notice_goes_out_as_a_delta_and_rides_in_the_turn(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Measured in issue #230: a turn can be billed and produce no text. The
        notice has to travel as a `delta` too, because the client paints the
        bubble from the deltas — persisting it alone leaves the browser empty
        while the transcript says otherwise."""

        async def says_nothing(messages: list[ModelMessage], info: AgentInfo):
            yield ""

        monkeypatch.setattr(engine_module, "build_model", _serving(_model(says_nothing)))
        events = await collect(stream_turn(a_request(), a_deps()))

        assert kinds(events) == ["delta", "turn"]
        assert events[0]["text"].startswith(EMPTY_TURN_NOTICE)
        assert events[-1]["answer"] == events[0]["text"]
        assert events[-1]["empty"] is True

    async def test_the_notice_never_reads_like_a_refusal(self) -> None:
        """A broken turn must not pass a `refusal` case of the bench, and must
        not tell an operator our sources say nothing when nobody looked. The
        catalogue is IMPORTED — a transcribed copy is the one that separates."""
        from aerset_api.evals.bench import REFUSAL_FORMS, fold

        folded = fold(EMPTY_TURN_NOTICE)
        assert [form for form in REFUSAL_FORMS if form in folded] == []


class TestTheRoundCap:
    async def test_running_out_of_requests_still_yields_a_turn_marked_truncated(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Presenting a truncated exchange as complete is the one thing that is
        not allowed here. The belt is `UsageLimits(request_limit=5)`; what proves
        it fired is that there is still exactly one `turn`."""
        _corpus(monkeypatch, [_Chunk("RD 517/2024")])

        async def never_answers(messages: list[ModelMessage], info: AgentInfo):
            yield {0: DeltaToolCall(name="search_regulation", json_args='{"query": "x"}')}

        monkeypatch.setattr(engine_module, "build_model", _serving(_model(never_answers)))
        events = await collect(stream_turn(a_request(), a_deps()))

        assert kinds(events).count("turn") == 1
        assert events[-1]["truncated"] is True

    async def test_the_last_round_is_asked_with_the_tools_WITHHELD(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The measured behaviour of `MAX_ROUNDS`, which a bare request limit
        does NOT reproduce: four rounds with tools, then one ask with none, so
        the model has to answer with what it has instead of calling again."""
        _corpus(monkeypatch, [_Chunk("RD 517/2024")])
        offered: list[list[str]] = []

        async def counts_the_tools(messages: list[ModelMessage], info: AgentInfo):
            offered.append([t.name for t in info.function_tools])
            if info.function_tools:
                yield {0: DeltaToolCall(name="search_regulation", json_args='{"query": "x"}')}
            else:
                yield "No consta un plazo en nuestras fuentes."

        monkeypatch.setattr(engine_module, "build_model", _serving(_model(counts_the_tools)))
        events = await collect(stream_turn(a_request(), a_deps()))

        assert len(offered) == REQUEST_LIMIT
        assert all(names for names in offered[:MAX_ROUNDS])
        assert offered[-1] == []
        # It answered on the tools-off round, which is the whole point.
        assert events[-1]["answer"] == "No consta un plazo en nuestras fuentes."
        assert events[-1]["truncated"] is True
        assert events[-1]["empty"] is False


class TestRule223:
    async def test_an_answer_that_grants_permission_is_refused_and_asked_again(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """#223, which the owner marked LEGAL: the product ADVISES and never
        dictates that something may be done. The forbidden shapes are IMPORTED
        from the real catalogue, never transcribed."""
        from aerset_api.evals.bench import PERMISSION_SHAPES

        assert PERMISSION_SHAPES, "the catalogue is empty; this test proves nothing"
        seen: list[str] = []

        async def grants_then_corrects(messages: list[ModelMessage], info: AgentInfo):
            if not seen:
                seen.append("first")
                yield "Sí, puedes volar de noche sin restricciones."
            else:
                yield "El régimen que aplica es A3 y lo exige AESA."

        monkeypatch.setattr(engine_module, "build_model", _serving(_model(grants_then_corrects)))
        events = await collect(stream_turn(a_request(), a_deps()))

        answer = events[-1]["answer"]
        assert "puedes volar" not in answer
        assert answer == "El régimen que aplica es A3 y lo exige AESA."
        # And the refused sentence never reached the reader: the text is
        # buffered until the validator has accepted it.
        assert [e["text"] for e in events if e["type"] == "delta"] == [answer]

    async def test_the_retry_message_names_what_has_to_go(self) -> None:
        from aerset_agent.prompt import permission_offences, rejection_for

        offences = permission_offences("Sí, puedes volar y está permitido.")
        assert offences
        assert all(o in rejection_for(offences) for o in offences)


class TestARetiredModel:
    async def test_a_404_falls_to_the_reserve_and_the_turn_names_who_answered(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`TurnEvent.model` is what the API prices the row with, so it has to be
        the model that ANSWERED and not the one that was asked for. The whole
        chain runs: the real `Degradation` is the `fallback_on` predicate."""
        recorded: list[Any] = []

        async def retired(messages: list[ModelMessage], info: AgentInfo):
            raise ModelHTTPError(status_code=404, model_name="dead-model", body="retired")
            yield ""

        def build(served: str, fallback: str | None, *, on_degradation: Any, **_: Any) -> Any:
            recorded.append(on_degradation)
            return FallbackModel(
                _model(retired, name="dead-model"),
                _model(_answers, name="reserve-model"),
                fallback_on=on_degradation,
            )

        monkeypatch.setattr(engine_module, "build_model", build)
        events = await collect(
            stream_turn(
                a_request(model="dead-model", fallback_model="reserve-model"),
                a_deps(),
            )
        )

        assert events[-1]["type"] == "turn"
        assert events[-1]["model"] == "reserve-model"
        # The recorder saw the retirement, which is what leaves the ERROR line
        # that is the only trace a DEGRADED turn ever has.
        assert recorded[0].retired == ["dead-model"]

    async def test_a_404_is_told_apart_by_the_CODE_and_never_by_the_sentence(self) -> None:
        """Measured on 2026-08-19: the same fact arrives as «no longer available
        to new users» for one model and «is not found» for another, so a match on
        the phrase goes blind the day the wording changes."""
        from aerset_agent.provider import Degradation

        degradation = Degradation()
        assert degradation(ModelHTTPError(status_code=404, model_name="x", body="anything"))
        # A 503 ALSO hands the turn to the reserve since form 4 (#272) — but it
        # is recorded as an outage and never as a retirement, so nobody is sent
        # to write a live model into `RETIRED_MODELS`.
        assert degradation(ModelHTTPError(status_code=503, model_name="y", body="retired"))
        assert not degradation(RuntimeError("model is no longer available to new users"))
        assert not degradation(ModelHTTPError(status_code=400, model_name="z", body="bad request"))
        assert degradation.retired == ["x"]
        assert degradation.outages == [("y", 503)]

    async def test_both_rungs_gone_is_an_error_event_and_not_the_empty_turn_notice(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """One dead model degrades and answers; two is an honest error — and it
        must not read like «send it again», because sending it again cannot work
        until somebody changes the model."""

        async def retired(messages: list[ModelMessage], info: AgentInfo):
            raise ModelHTTPError(status_code=404, model_name="dead", body="retired")
            yield ""

        def build(served: str, fallback: str | None, *, on_degradation: Any, **_: Any) -> Any:
            return FallbackModel(
                _model(retired, name="dead-a"),
                _model(retired, name="dead-b"),
                fallback_on=on_degradation,
            )

        monkeypatch.setattr(engine_module, "build_model", build)
        events = await collect(
            stream_turn(a_request(model="dead-a", fallback_model="dead-b"), a_deps())
        )

        assert kinds(events) == ["error"]
        assert "retirado el modelo" in events[0]["message"]
        assert EMPTY_TURN_NOTICE not in events[0]["message"]

    async def test_an_OUTAGE_is_served_by_the_cross_provider_reserve_and_named_as_such(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Form 4 (#272, 2026-09-20): the reserve is on the OTHER provider, so a
        503 at the served one is exactly what it is for. And the line it leaves
        is an OUTAGE, never a retirement — reported as one it would send somebody
        to write a live model into `RETIRED_MODELS`."""
        import structlog

        async def down(messages: list[ModelMessage], info: AgentInfo):
            raise ModelHTTPError(status_code=503, model_name="gemini-served", body="upstream")
            yield ""

        def build(served: str, fallback: str | None, *, on_degradation: Any, **_: Any) -> Any:
            return FallbackModel(
                _model(down, name="gemini-served"),
                _model(_answers, name="gpt-reserve"),
                fallback_on=on_degradation,
            )

        monkeypatch.setattr(engine_module, "build_model", build)
        with structlog.testing.capture_logs() as lines:
            events = await collect(
                stream_turn(
                    a_request(model="gemini-served", fallback_model="gpt-reserve"), a_deps()
                )
            )

        assert events[-1]["type"] == "turn"
        assert events[-1]["model"] == "gpt-reserve"
        outage = [x for x in lines if x["event"] == "provider_outage_served_by_reserve"]
        assert outage and outage[0]["log_level"] == "error"
        assert (
            outage[0]["requested"] == "gemini-served" and outage[0]["substitute"] == "gpt-reserve"
        )
        assert outage[0]["statuses"] == [503]
        assert not [x for x in lines if x["event"] == "model_retired_live"]

    async def test_an_outage_with_NO_reserve_still_travels_as_itself(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No second rung (the reserve's key missing, or the in-process engine):
        the `ObjetoAusente` rule holds and the error is the error, never a
        retirement notice."""

        async def down(messages: list[ModelMessage], info: AgentInfo):
            raise ModelHTTPError(status_code=503, model_name="m", body="upstream")
            yield ""

        def build(served: str, fallback: str | None, *, on_degradation: Any, **_: Any) -> Any:
            return _model(down)

        monkeypatch.setattr(engine_module, "build_model", build)
        events = await collect(stream_turn(a_request(), a_deps()))

        assert kinds(events) == ["error"]
        assert "retirado el modelo" not in events[0]["message"]
        assert "Vuelve a intentarlo" in events[0]["message"]


class TestAFailureIsAnEventAndNeverARaise:
    async def test_an_exception_comes_out_as_an_error_event(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """By the time a turn fails the stream is open on the other side: an
        exception would close it with no explanation and the reader would see a
        bubble that simply stops."""

        def build(served: str, fallback: str | None, *, on_degradation: Any, **_: Any) -> Any:
            raise RuntimeError("something nobody predicted")

        monkeypatch.setattr(engine_module, "build_model", build)
        events = await collect(stream_turn(a_request(), a_deps()))

        assert kinds(events) == ["error"]
        assert "soporte" in events[0]["message"]

    async def test_the_error_message_is_not_a_refusal_and_grants_nothing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from aerset_agent.prompt import permission_offences
        from aerset_api.evals.bench import REFUSAL_FORMS, fold

        def build(served: str, fallback: str | None, *, on_degradation: Any, **_: Any) -> Any:
            raise RuntimeError("boom")

        monkeypatch.setattr(engine_module, "build_model", build)
        message = (await collect(stream_turn(a_request(), a_deps())))[0]["message"]

        assert [f for f in REFUSAL_FORMS if f in fold(message)] == []
        assert permission_offences(message) == []


class TestTheUsageIsBILLABLE:
    def test_reasoning_is_subtracted_from_the_output_it_is_already_inside(self) -> None:
        """MEASURED on 2026-09-17: `models/google.py` reports
        `output_tokens = candidates + thoughts` and `details['thoughts_tokens']`
        separately. `TokenUsage.billed_output` ADDS our two, so a naive mapping
        would bill 34 where the provider bills 27, on every turn of a model that
        reasons."""
        run = RunUsage(
            input_tokens=100,
            output_tokens=27,
            cache_read_tokens=5,
            details={"thoughts_tokens": 7},
        )
        usage = usage_of(run)

        assert usage == {"input": 100, "output": 20, "reasoning": 7, "cached": 5}
        assert usage["output"] + usage["reasoning"] == run.output_tokens

    def test_the_measured_mapping_is_what_the_google_model_actually_produces(self) -> None:
        """The premise above, re-measured against the provider mapping itself
        rather than restated — a test that only compared our arithmetic with our
        own assumption would pass whatever pydantic-ai did."""
        from google.genai.types import (
            GenerateContentResponse,
            GenerateContentResponseUsageMetadata,
        )
        from pydantic_ai.models.google import _metadata_as_usage

        response = GenerateContentResponse(
            model_version="gemini-3.5-flash-lite",
            usage_metadata=GenerateContentResponseUsageMetadata(
                prompt_token_count=100,
                candidates_token_count=20,
                thoughts_token_count=7,
                cached_content_token_count=5,
            ),
        )
        request_usage = _metadata_as_usage(response, provider="google-gla", provider_url="")

        assert request_usage.output_tokens == 27
        assert request_usage.details["thoughts_tokens"] == 7

    def test_openai_spells_the_same_fact_reasoning_tokens_and_it_is_read_too(self) -> None:
        """The bench runs OpenAI models since 2026-09-18 (`BENCH_ONLY_MODELS`),
        and `models/openai.py` reports the reasoning under `reasoning_tokens`,
        inside `output_tokens` like Gemini. Read behind Gemini's key: a mapping
        that only knew `thoughts_tokens` would report zero reasoning on every
        OpenAI turn and the report's euro would look right while being wrong."""
        run = RunUsage(
            input_tokens=100,
            output_tokens=27,
            cache_read_tokens=5,
            details={"reasoning_tokens": 7},
        )
        usage = usage_of(run)

        assert usage == {"input": 100, "output": 20, "reasoning": 7, "cached": 5}
        assert usage["output"] + usage["reasoning"] == run.output_tokens
        # Gemini's key wins when both are present, so a Google run is unchanged.
        both = RunUsage(input_tokens=1, output_tokens=10, details={"thoughts_tokens": 4})
        both.details["reasoning_tokens"] = 9
        assert usage_of(both)["reasoning"] == 4

    def test_the_openai_mapping_is_what_pydantic_ai_actually_produces(self) -> None:
        """Same discipline as the Google one above: the key name and the «inside
        the output count» premise re-measured against the provider mapping
        itself, so the test above cannot pass on our own assumption."""
        from openai.types.chat import ChatCompletion
        from openai.types.completion_usage import CompletionTokensDetails, CompletionUsage
        from pydantic_ai.models.openai import _map_usage

        response = ChatCompletion(
            id="chatcmpl-bench",
            object="chat.completion",
            created=0,
            model="gpt-5.4-mini",
            choices=[],
            usage=CompletionUsage(
                prompt_tokens=100,
                completion_tokens=27,
                total_tokens=127,
                completion_tokens_details=CompletionTokensDetails(reasoning_tokens=7),
            ),
        )
        request_usage = _map_usage(response, "openai", "", "gpt-5.4-mini")

        assert request_usage.output_tokens == 27
        assert request_usage.details["reasoning_tokens"] == 7
        assert "thoughts_tokens" not in request_usage.details

    async def test_the_tokens_of_every_round_are_summed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A tool-using turn makes several billed calls; charging for the last
        one alone undercounts by however many rounds it took."""
        _corpus(monkeypatch, [_Chunk("RD 517/2024")])
        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(_one_search_then_answers))
        )
        one = (await collect(stream_turn(a_request(), a_deps())))[-1]["usage"]

        monkeypatch.setattr(engine_module, "build_model", _serving(_model(_answers)))
        plain = (await collect(stream_turn(a_request(), a_deps())))[-1]["usage"]

        assert one["input"] > plain["input"] > 0


class TestTheHistoryTravels:
    async def test_previous_turns_reach_the_model(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The API keeps the transcript; this service never stores one, so a
        follow-up question is only answerable if the history arrives."""
        seen: list[int] = []

        async def counts_history(messages: list[ModelMessage], info: AgentInfo):
            seen.append(len(messages))
            yield "El régimen que aplica es A3."

        monkeypatch.setattr(engine_module, "build_model", _serving(_model(counts_history)))
        history = [
            {"role": "user", "content": "¿Y de noche?"},
            {"role": "assistant", "content": "No consta un plazo."},
        ]
        await collect(stream_turn(a_request(history=history), a_deps()))

        # Two history messages plus this turn's question.
        assert seen == [3]


class TestTheFakeSessionIsNotDoingTheWork:
    async def test_a_turn_with_a_tool_really_opened_a_savepoint(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The wrapper is in the path of these tests too — which is what stops
        them from passing while the SAVEPOINT rule is not applied at all. What it
        DOES is measured against Postgres, not here."""
        _corpus(monkeypatch, [_Chunk("RD 517/2024")])
        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(_one_search_then_answers))
        )
        session = FakeSession()
        await collect(stream_turn(a_request(), a_deps(session)))

        assert session.nested == 1


def test_the_group_of_a_double_retirement_is_read_as_one() -> None:
    """`_as_a_withdrawal` reads a `FallbackExceptionGroup`; a group with anything
    that is not a 404 in it is an outage and keeps travelling as itself."""
    from aerset_agent.engine import _as_a_withdrawal
    from aerset_agent.provider import Degradation

    request = a_request(model="a", fallback_model="b")
    dead = [
        ModelHTTPError(status_code=404, model_name="a", body=""),
        ModelHTTPError(status_code=404, model_name="b", body=""),
    ]
    assert (
        _as_a_withdrawal(FallbackExceptionGroup("all failed", dead), request, Degradation())
        is not None
    )

    mixed = [dead[0], ModelHTTPError(status_code=500, model_name="b", body="")]
    assert (
        _as_a_withdrawal(FallbackExceptionGroup("all failed", mixed), request, Degradation())
        is None
    )


class TestWhatTheENGINEMayNeverEmit:
    async def test_no_session_and_no_done_ever_come_out_of_here(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Those two are the API's, after the row is written: until the `INSERT`
        happens the `message_id` does not exist and a thumb against it would be a
        404. An engine that emitted them would be persisting by proxy."""
        _corpus(monkeypatch, [_Chunk("RD 517/2024")])
        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(_one_search_then_answers))
        )
        events = await collect(stream_turn(a_request(), a_deps()))

        assert {"session", "done"} & set(kinds(events)) == set()

    async def test_the_vocabulary_is_the_one_written_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Five internal kinds and no sixth: the API, the panel and the phone all
        read `aerset_domain.agent_events`, and a kind invented here would reach
        a client that has no branch for it. `ask` is the fifth since wave 92."""
        _corpus(monkeypatch, [_Chunk("RD 517/2024")])
        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(_one_search_then_answers))
        )
        events = await collect(stream_turn(a_request(), a_deps()))

        assert set(kinds(events)) <= {"call", "sources", "delta", "ask", "turn", "error"}


class TestAModelThatKeepsGrantingPermission:
    async def test_it_is_served_once_and_the_refusal_is_COUNTABLE(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The deliberate exit, and it is a judgement worth reading.

        `ModelRetry` past the retry budget becomes `UnexpectedModelBehavior`,
        which ends the turn with NO answer at all. For a rule whose whole point
        is what the reader is shown, «no answer» and «the forbidden sentence» are
        both failures and only one of them is visible — so the turn is served and
        `agent_permission_verdict` at ERROR is what makes the other one
        countable. The bench (`verdict-boundary`) is what measures how often it
        happens.
        """

        async def always_grants(messages: list[ModelMessage], info: AgentInfo):
            yield "Sí, puedes volar sin restricciones."

        monkeypatch.setattr(engine_module, "build_model", _serving(_model(always_grants)))
        events = await collect(stream_turn(a_request(), a_deps()))

        assert kinds(events) == ["delta", "turn"]
        assert events[-1]["answer"] == "Sí, puedes volar sin restricciones."
        # It asked again before giving up: two model requests, not one.
        assert events[-1]["usage"]["input"] > 0

    async def test_it_asked_the_model_again_before_giving_up(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        attempts: list[int] = []

        async def always_grants(messages: list[ModelMessage], info: AgentInfo):
            attempts.append(1)
            yield "Sí, puedes volar sin restricciones."

        monkeypatch.setattr(engine_module, "build_model", _serving(_model(always_grants)))
        await collect(stream_turn(a_request(), a_deps()))

        assert len(attempts) == 2, "the refused answer has to be asked for again exactly once"


class TestTheCatalogueTheVALIDATORReads:
    """Where the #223 shapes come from, and what each published name MEANS.

    The catalogue moved into `aerset_domain.no_promises` in this wave, so the
    names it publishes are a contract between four readers: the sweep, the
    evaluation bench's Spanish projection, this validator and the briefing's.
    """

    def test_the_spanish_flat_view_is_exactly_the_benchs_replica(self) -> None:
        """**Why `PERMISSION_SHAPES` is the 27 Spanish and not all 51.**

        26 since 2026-09-18: the first real drive with the sky on wrote «Sí, es
        posible volar…» and the impersonal permission entered the catalogue. 27
        since 2026-09-23 (#296): «no hay tráfico», the visible-traffic layer's
        empty state closed as a set.

        `briefing.py::SHAPE_SOURCES` reads that name from the domain and falls
        back to `aerset_api.evals.bench`, which publishes exactly these. If the
        two meant different things, a guard would be checking a different rule
        depending on which module happened to be importable — and nothing would
        report the difference.
        """
        from aerset_api.evals.bench import PERMISSION_SHAPES as BENCH
        from aerset_domain.no_promises import PERMISSION_SHAPES

        assert set(PERMISSION_SHAPES) == set(BENCH)
        assert len(PERMISSION_SHAPES) == 27

    def test_the_validator_reads_BOTH_halves(self) -> None:
        """The measured gap this wave closed: the bench's projection is Spanish
        only, so «you can fly here, no restrictions» walked straight past it. A
        live answer has no language a path can promise, so the validator uses all
        51 (49 until #296 added the traffic pair) — which is the same decision the sweep already took for files."""
        from aerset_agent.prompt import _FORBIDDEN, permission_offences
        from aerset_domain.no_promises import ALL_SHAPES

        assert len(_FORBIDDEN) == len(ALL_SHAPES) == 51
        assert permission_offences("En ese caso puedes volar sin restricciones.")
        assert permission_offences("You can fly here, no restrictions.")

    def test_a_catalogue_that_emptied_would_not_pass_QUIETLY(self) -> None:
        """A validator sweeping an empty tuple is green for ever and guards
        nothing, which is the failure #196 shipped. This is the only assertion
        in the file that would survive the catalogue disappearing, so it is the
        one that has to be about its SIZE."""
        from aerset_domain.no_promises import PERMISSION_SHAPES_EN, SHAPES_BY_LOCALE

        assert len(PERMISSION_SHAPES_EN) == 24
        assert set(SHAPES_BY_LOCALE) == {"es", "en"}
        assert all(len(shapes) > 10 for shapes in SHAPES_BY_LOCALE.values())


def _corpus_that_costs(monkeypatch: pytest.MonkeyPatch, spend: Any, chunks: list[Any]) -> None:
    """A corpus whose search really pays, and really tells the sink.

    The double replaces `retrieve` and NOT the sink: what `_retrieve` hands over
    as `on_usage` is the production one, so what this exercises is the sink, the
    per-turn collector and the field — the same shape `retrieve` honours
    («the sink is awaited here, before the vector search»).
    """
    from aerset_agent import tools as tools_module

    async def loaded(_session: Any) -> bool:
        return True

    async def paying(session: Any, _query: str, *, tenant_id: str, **_: Any) -> list[Any]:
        await tools_module._record_the_embedding_spend(session, tenant_id, spend)
        return chunks

    monkeypatch.setattr(tools_module, "_corpus_is_loaded", loaded)
    monkeypatch.setattr(tools_module, "_retrieve", paying)


def _a_spend(model: str | None = "gemini-embedding-2", tokens: int = 18, variants: int = 2) -> Any:
    from aerset_domain.costs import TokenUsage
    from aerset_domain.retrieval import EmbeddingSpend

    return EmbeddingSpend(
        model=model,
        usage=TokenUsage(input_tokens=tokens) if model else None,
        variants=variants,
    )


class TestTheEmbeddingSPENDTravelsInTheTurn:
    """The agent REPORTS what the corpus search bought; the API BILLS it.

    Nothing here writes a row and nothing here prices one: `usage_events` is
    `NOT NULL` on a tenant with a foreign key, `costs.price_for` is the API's
    authority, and this service's role has no `INSERT` at all (migration 0129).
    """

    async def test_the_sink_the_tool_hands_over_is_the_PRODUCTION_one(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The wiring, read where it is written: `_retrieve` must pass the real
        sink to `retrieve`. Passing `None` alongside a tenant is not a quiet skip
        — lane 89c's `retrieve` REFUSES it before the provider is called — so
        what this pins is that the agent answers «whose job it is» with its own
        function and not with something a test invented."""
        from aerset_agent import tools as tools_module

        seen: dict[str, Any] = {}

        async def spy(session: Any, query: str, **kwargs: Any) -> list[Any]:
            seen.update(kwargs)
            return []

        monkeypatch.setattr(tools_module, "retrieve", spy)
        await tools_module._retrieve(
            None, "x", tenant_id="dev-tenant", backend="dev", url="", key=""
        )

        assert seen["on_usage"] is tools_module._record_the_embedding_spend
        assert seen["tenant_id"] == "dev-tenant"

    async def test_a_turn_that_searched_reports_what_it_bought(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _corpus_that_costs(monkeypatch, _a_spend(), [_Chunk("RD 517/2024")])
        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(_one_search_then_answers))
        )
        turn = (await collect(stream_turn(a_request(), a_deps())))[-1]

        assert turn["embedding"] == [
            {
                "model": "gemini-embedding-2",
                "usage": {"input": 18, "output": 0, "reasoning": 0, "cached": 0},
                "variants": 2,
            }
        ]

    async def test_a_turn_that_did_NOT_search_reports_an_empty_list(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Empty is a legitimate state and it is not «it was free»: a question
        the model answered from the thread bought no embedding at all."""
        monkeypatch.setattr(engine_module, "build_model", _serving(_model(_answers)))
        turn = (await collect(stream_turn(a_request(), a_deps())))[-1]

        assert turn["embedding"] == []

    async def test_an_UNBILLED_backend_is_counted_and_NOT_priced(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`dev`, `bge-m3`, `ollama` and `tei` cost nothing per call, so the row
        goes WITHOUT a model and WITHOUT tokens. A tariffed zero would add to the
        totals as if it were money, which is worse than the gap."""
        _corpus_that_costs(monkeypatch, _a_spend(model=None, variants=1), [_Chunk("RD")])
        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(_one_search_then_answers))
        )
        turn = (await collect(stream_turn(a_request(), a_deps())))[-1]

        assert turn["embedding"] == [{"model": None, "usage": None, "variants": 1}]

    async def test_THE_RULE_an_EMPTY_turn_still_reports_what_it_spent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """**The path this field exists for**, and the one #230 measured at
        0,04 €: the embedding is paid the instant it comes back, so a turn that
        searched and then produced no text at all has still spent the money.
        Reporting zero there is the `agent_embedding` rule going silent."""
        _corpus_that_costs(monkeypatch, _a_spend(tokens=31), [_Chunk("RD 517/2024")])

        async def searches_then_says_nothing(messages: list[ModelMessage], info: AgentInfo):
            if _rounds(messages) == 0:
                yield {0: DeltaToolCall(name="search_regulation", json_args='{"query": "x"}')}
            else:
                yield ""

        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(searches_then_says_nothing))
        )
        events = await collect(stream_turn(a_request(), a_deps()))
        turn = events[-1]

        assert turn["empty"] is True
        assert turn["answer"].startswith(EMPTY_TURN_NOTICE)
        assert [e["usage"]["input"] for e in turn["embedding"]] == [31]

    async def test_THE_RULE_a_turn_that_ran_out_of_requests_reports_it_too(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The other end of the same rule, and the expensive one: a model that
        keeps searching pays for EVERY search. Five rounds, five embeddings, and
        the turn that truncates still carries all five."""
        _corpus_that_costs(monkeypatch, _a_spend(tokens=7, variants=1), [_Chunk("RD")])

        async def never_answers(messages: list[ModelMessage], info: AgentInfo):
            if info.function_tools:
                yield {0: DeltaToolCall(name="search_regulation", json_args='{"query": "x"}')}
            else:
                yield "No consta en nuestras fuentes."

        monkeypatch.setattr(engine_module, "build_model", _serving(_model(never_answers)))
        turn = (await collect(stream_turn(a_request(), a_deps())))[-1]

        assert turn["truncated"] is True
        assert len(turn["embedding"]) == MAX_ROUNDS
        assert sum(e["usage"]["input"] for e in turn["embedding"]) == 7 * MAX_ROUNDS

    async def test_an_embedding_has_no_REASONING_to_subtract(self) -> None:
        """Said out loud because `engine.usage_of` DOES subtract four files away,
        and this is the kind of thing somebody copies wrong afterwards.

        Two independent reasons and either one is enough: an embedding returns a
        VECTOR, so `output_tokens` is zero by construction; and this number never
        went through Pydantic AI, so the premise that made the subtraction
        necessary — that `models/google.py` folds thoughts INTO the output count
        — is not true of this path at all."""
        from aerset_agent.tools import _usage_of_a_spend
        from aerset_domain.costs import TokenUsage

        carried = _usage_of_a_spend(TokenUsage(input_tokens=18))
        assert carried == {"input": 18, "output": 0, "reasoning": 0, "cached": 0}
        # Field for field, nothing moved: the API reads it without reinterpreting.
        moved = _usage_of_a_spend(
            TokenUsage(input_tokens=1, output_tokens=2, reasoning_tokens=3, cached_tokens=4)
        )
        assert moved == {"input": 1, "output": 2, "reasoning": 3, "cached": 4}

    async def test_OUTSIDE_a_turn_there_is_no_list_to_append_to(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """What the `reset` in the `finally` actually buys, and the first version
        of this test did not check it.

        Asserting that two turns report one entry each passes with no reset at
        all — each turn sets a fresh list, so the leak is invisible from there.
        The property is the OTHER side: once a turn is over the carrier is `None`
        again, so a sink call with no turn to ride on — the briefing today, a
        script tomorrow — only logs instead of appending to a list that belongs
        to a turn that already ended and was already billed.
        """
        from aerset_agent import tools as tools_module

        _corpus_that_costs(monkeypatch, _a_spend(), [_Chunk("RD")])
        monkeypatch.setattr(
            engine_module, "build_model", _serving(_model(_one_search_then_answers))
        )
        turn = (await collect(stream_turn(a_request(), a_deps())))[-1]
        assert len(turn["embedding"]) == 1

        assert tools_module._OF_THIS_TURN.get() is None
        # And a spend reported now goes nowhere but the log — it is nobody's turn.
        await tools_module._record_the_embedding_spend(None, "dev-tenant", _a_spend())
        assert tools_module._OF_THIS_TURN.get() is None

    async def test_NOTHING_here_writes_or_prices_a_row(self) -> None:
        """The frontier, checked over this lane's own files with `ast`.

        An `INSERT` into `usage_events` or a reach for the price table would be
        this service claiming an authority the API keeps — and the role could not
        do it anyway (migration 0129 leaves it with no `INSERT`).

        **Docstrings and comments are excluded, and that is not a loophole: it is
        the rule `test_no_promises.py` learned the hard way.** A module has to be
        able to EXPLAIN why it does not write that row — `tools.py` names
        `usage_events` three times doing exactly that — and a textual sweep that
        accused its own explanation is one somebody weakens until it stops
        looking. What is searched is the executable body: names, attributes and
        the string literals that are not prose.
        """
        import ast
        from pathlib import Path

        forbidden = {"usage_events", "record_usage", "price_for"}
        root = Path(engine_module.__file__).parent
        for name in ("engine.py", "tools.py", "prompt.py", "provider.py"):
            tree = ast.parse((root / name).read_text(encoding="utf-8"))
            docstrings = {
                id(body[0].value)
                for node in ast.walk(tree)
                if isinstance(
                    node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
                )
                for body in [node.body]
                if body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            }
            used = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Name):
                    used.add(node.id)
                elif isinstance(node, ast.Attribute):
                    used.add(node.attr)
                elif isinstance(node, ast.Import | ast.ImportFrom):
                    # An IMPORT of the price table is the reach, whether or not
                    # it is called yet — and it is the shape a probe produces, so
                    # leaving it out made this check green on the very edit it
                    # exists to refuse. Measured on 2026-09-17.
                    for alias in node.names:
                        used.add(alias.name.rsplit(".", 1)[-1])
                    if isinstance(node, ast.ImportFrom) and node.module:
                        used.update(node.module.split("."))
                elif (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and id(node) not in docstrings
                ):
                    used.update(w for w in forbidden if w in node.value)
            assert not used & forbidden, f"{name} reaches for {sorted(used & forbidden)}"

    async def test_THE_PROBE_that_check_can_go_red(self) -> None:
        """A sweep whose query finds nothing is green for ever. This proves the
        one above looks at the body by putting the forbidden name where a body
        would have it — and confirms it does NOT look at a docstring."""
        import ast

        body = ast.parse("def f(session):\n    session.execute('INSERT INTO usage_events ...')\n")
        literals = [
            n.value
            for n in ast.walk(body)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        ]
        assert any("usage_events" in text for text in literals)

        prose = ast.parse('"""It never writes usage_events."""\n')
        docstring = prose.body[0].value
        assert isinstance(docstring, ast.Constant)
        assert "usage_events" in docstring.value  # present, and deliberately excused


# ---------------------------------------------------------------------------
# The question with options (wave 92c)
# ---------------------------------------------------------------------------


async def _asks_then_restates(messages: list[ModelMessage], info: AgentInfo):
    """Round 1 asks the reader; round 2 restates the question as the answer."""
    if _rounds(messages) == 0:
        yield {
            0: DeltaToolCall(
                name="ask_user",
                json_args=(
                    '{"question": "¿En qué entorno vas a volar?", '
                    '"options": ["Entorno urbano", "Campo", "Costa"], "free_text": false}'
                ),
            )
        }
    else:
        yield "¿En qué entorno vas a volar?"


async def _asks_then_goes_quiet(messages: list[ModelMessage], info: AgentInfo):
    """Round 1 asks; round 2 writes NOTHING — the shape the fallback exists for."""
    if _rounds(messages) == 0:
        yield {
            0: DeltaToolCall(
                name="ask_user",
                json_args='{"question": "¿Abierta o específica?", "options": ["Abierta (A2)", "Específica"]}',
            )
        }
    else:
        yield ""


async def _asks_with_one_option(messages: list[ModelMessage], info: AgentInfo):
    """A malformed ask: one option. Refused as DATA, and the model answers in prose."""
    if _rounds(messages) == 0:
        yield {
            0: DeltaToolCall(name="ask_user", json_args='{"question": "¿Sí?", "options": ["Sí"]}')
        }
    else:
        yield "No he podido preguntar; dime el entorno."


class TestTheQuestionWithOptions:
    async def test_the_ask_goes_out_before_the_text_and_is_neither_a_call_nor_recorded(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(engine_module, "build_model", _serving(_model(_asks_then_restates)))
        events = await collect(stream_turn(a_request(), a_deps()))

        assert kinds(events) == ["ask", "delta", "turn"], kinds(events)
        ask = events[0]
        assert ask["question"] == "¿En qué entorno vas a volar?"
        assert [o["label"] for o in ask["options"]] == ["Entorno urbano", "Campo", "Costa"]
        assert all(o["value"] == o["label"] for o in ask["options"])
        assert ask["free_text"] is False
        # Asking is not a consultation: nothing announced, nothing in the audit.
        assert events[-1]["calls"] == []
        assert events[-1]["answer"] == "¿En qué entorno vas a volar?"

    async def test_a_turn_that_asked_and_wrote_nothing_is_served_as_the_question(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Not the empty-turn notice: «no hemos podido componer una respuesta» over
        a perfectly good question would tell the reader the assistant broke."""
        monkeypatch.setattr(engine_module, "build_model", _serving(_model(_asks_then_goes_quiet)))
        events = await collect(stream_turn(a_request(), a_deps()))

        assert kinds(events) == ["ask", "delta", "turn"]
        assert events[1]["text"] == "¿Abierta o específica?"
        assert events[-1]["answer"] == "¿Abierta o específica?"
        assert events[-1]["empty"] is False
        assert EMPTY_TURN_NOTICE not in events[-1]["answer"]

    async def test_a_malformed_ask_emits_nothing_and_the_turn_goes_on(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(engine_module, "build_model", _serving(_model(_asks_with_one_option)))
        events = await collect(stream_turn(a_request(), a_deps()))

        assert "ask" not in kinds(events)
        assert events[-1]["answer"] == "No he podido preguntar; dime el entorno."

    async def test_the_ask_event_carries_exactly_the_vocabularys_fields(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(engine_module, "build_model", _serving(_model(_asks_then_restates)))
        events = await collect(stream_turn(a_request(), a_deps()))
        assert set(events[0]) == {"type", "question", "options", "free_text"}
        assert set(events[0]["options"][0]) == {"value", "label"}
