# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tracing is optional, silent when off, and never takes a turn down with it.

Lane **D** of wave 89. Every property here was paid for once already in
`apps/api/src/aerset_api/agent/tracing.py` and would be free to lose in the
move to OpenTelemetry, because losing any of them produces NO error anywhere:

1. **With no key nothing is mounted and the engine runs whole.** Off is the
   default state of every laptop, so a turn that needs a trace to finish would be
   broken for everybody by default and green in CI.
2. **An exporter that blows up while being CONSTRUCTED does not take the process
   down.** The credential and the endpoint resolve at construction — the boto3
   lesson of `mail.py`, one vendor along.
3. **The metadata written is exactly the declared list, and not one name of it
   is redacted by `censor_sensitive`.** A field called `token_prefix` arrives as
   `<censurado>`: a well-formed span, empty of the datum it exists to carry
   (measured in lane A1 of the phone, 2026-09-10). Both directions are checked,
   because a scan that only proves the good case proves nothing.
4. **`current_trace_id()` is hex under a span and EMPTY outside one**, never an
   invented id — the rule of `observability.current_request_id()`.
5. **`send_feedback` never raises**, with tracing off or with the vendor down.
   The vote is already in our table by then; this half is the one that may fail.

**Nothing here talks to LangSmith or to a model provider.** The collaborators are
substituted by name (`langsmith.integrations.otel.configure`, `pydantic_ai`,
`langsmith.Client`), and the span is built from the OTel **API** alone —
`NonRecordingSpan` over a hand-made `SpanContext` — so the suite needs no SDK, no
exporter and no network.
"""

from __future__ import annotations

import ast
import dataclasses
import os
import sys
import types
import uuid
from typing import Any

import pytest
import structlog

from aerset_agent import tracing
from aerset_agent.tracing import (
    METADATA_FIELDS,
    METADATA_PREFIX,
    TAGS_ATTRIBUTE,
    TurnTrace,
    annotate_turn,
    content_allowed,
    current_trace_id,
    send_feedback,
    setup_tracing,
)
from aerset_domain.agent_events import TurnEvent, parse, sse
from aerset_domain.observability import censor_sensitive

# Lane 89b's `conftest.py` does not exist yet; until it does, the switch lives
# here. `ALLOW_MODEL_REQUESTS = False` makes Pydantic AI raise on any real
# request instead of spending money quietly, and it is a module-level flag, so
# whoever adds the conftest can delete these four lines.
try:  # pragma: no cover - depends on lane 89a having installed the dependency
    from pydantic_ai import models as _pydantic_ai_models

    _pydantic_ai_models.ALLOW_MODEL_REQUESTS = False
except ImportError:
    pass


#: The region the product reports to, in the form the dossier writes it.
EU_ENDPOINT = "https://eu.api.smith.langchain.com/otel"


@pytest.fixture(autouse=True)
def clean_process_state(monkeypatch):
    """The setup is process-wide, so a case that leaves it on infects the next.

    `LANGSMITH_ENDPOINT` goes through `monkeypatch` so that the module writing it
    is undone after each case and never reaches a real exporter.
    """
    monkeypatch.setenv("LANGSMITH_ENDPOINT", "")
    tracing._reset_for_tests()
    yield
    tracing._reset_for_tests()


def _module(name: str, **attrs: Any) -> types.ModuleType:
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    return module


class _Recorder:
    """A stand-in that answers and remembers, for the two collaborators."""

    def __init__(self, result: Any = True, explode: BaseException | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._result = result
        self._explode = explode

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        # Positional too: `instrument_all(settings)` passes its settings that way.
        self.calls.append({"args": args, **kwargs})
        if self._explode is not None:
            raise self._explode
        return self._result


class _FakeSpan:
    """Records attributes. A real span cannot: `NonRecordingSpan.set_attribute`
    is a no-op by OTel's contract, which is the correct behaviour with tracing
    off and useless for reading back what we wrote."""

    def __init__(self) -> None:
        self.attributes: dict[str, Any] = {}

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value


def _install(monkeypatch, *, configure: Any, instrument: Any) -> None:
    """Substitute the two imports `setup_tracing` performs at call time."""
    monkeypatch.setitem(
        sys.modules,
        "langsmith.integrations.otel",
        _module("langsmith.integrations.otel", configure=configure),
    )

    class _Agent:
        instrument_all = staticmethod(instrument)

    class _Settings:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

    monkeypatch.setitem(
        sys.modules,
        "pydantic_ai",
        _module("pydantic_ai", Agent=_Agent, InstrumentationSettings=_Settings),
    )


class TestOffIsALegitimateState:
    def test_with_no_key_nothing_is_mounted_and_nothing_warns(self, monkeypatch) -> None:
        """No key is not a failure: it is the default, and it stays quiet.

        **Sonda**: make `setup_tracing` reach its collaborators before checking
        the key and `configure.calls` stops being empty.
        """
        configure = _Recorder()
        instrument = _Recorder()
        _install(monkeypatch, configure=configure, instrument=instrument)

        with structlog.testing.capture_logs() as lines:
            assert setup_tracing(environment="pro", api_key="", endpoint=EU_ENDPOINT) is False

        assert configure.calls == [], "the exporter was built without a key"
        assert instrument.calls == [], "the agent was instrumented with nowhere to send"
        assert tracing.tracing_enabled() is False
        assert [line["log_level"] for line in lines] == ["info"], (
            "the normal state is being written as a problem"
        )

    def test_a_key_with_no_endpoint_does_not_default_to_another_region(self, monkeypatch) -> None:
        """Both halves or nothing, and the reason is measured.

        `configure()` takes no URL: its exporter reads `LANGSMITH_ENDPOINT` and
        otherwise goes to `https://api.smith.langchain.com`, the US region
        (langsmith 0.10.16). A key on its own would ship European operators'
        turns wherever the vendor's default points that week, with no error.
        """
        configure = _Recorder()
        _install(monkeypatch, configure=configure, instrument=_Recorder())

        assert setup_tracing(environment="pro", api_key="k", endpoint="") is False
        assert configure.calls == []

    def test_the_endpoint_is_normalised_to_the_base_the_sdk_wants(self, monkeypatch) -> None:
        """The dossier writes `…/otel`; the SDK appends `otel/v1/traces` to a
        base. Accepting both is one line against a 404 that reads as «no llegan
        las trazas»."""
        _install(monkeypatch, configure=_Recorder(), instrument=_Recorder())

        assert setup_tracing(environment="stg", api_key="k", endpoint=EU_ENDPOINT) is True
        assert os.environ["LANGSMITH_ENDPOINT"] == "https://eu.api.smith.langchain.com"

        tracing._reset_for_tests()
        assert (
            setup_tracing(
                environment="stg", api_key="k", endpoint="https://eu.api.smith.langchain.com/"
            )
            is True
        )
        assert os.environ["LANGSMITH_ENDPOINT"] == "https://eu.api.smith.langchain.com"

    async def test_a_whole_turn_comes_out_untraced(self, monkeypatch) -> None:
        """The engine runs END TO END with tracing off, and says so honestly.

        The engine is a double (lane 89b owns the real one) and calls no
        provider. What is pinned is that each of this module's entry points can
        be called on the untraced path without raising, and that the `TurnEvent`
        carries `trace_id=""` rather than something invented.
        """
        _install(monkeypatch, configure=_Recorder(), instrument=_Recorder())
        assert setup_tracing(environment="local", api_key="", endpoint="") is False

        async def stream_turn() -> Any:
            trace = TurnTrace(
                environment="local",
                tenant_id="t-1",
                user_id="u-1",
                role="owner",
                request_id="req-1",
                model="gemini-3-flash",
                backend="pydantic-ai",
                surface="chat",
            )
            annotate_turn(trace)
            yield {"type": "delta", "text": "Hola"}
            annotate_turn(dataclasses.replace(trace, truncated=False, empty=False))
            event: TurnEvent = {
                "type": "turn",
                "answer": "Hola",
                "backend": "pydantic-ai",
                "model": "gemini-3-flash",
                "usage": {"input": 1, "output": 1, "reasoning": 0, "cached": 0},
                "calls": [],
                "citations": [],
                "truncated": False,
                "empty": False,
                "embedding": [],
                "geocoding": [],
                "trace_id": current_trace_id(),
            }
            yield event

        events = [parse(sse(event).removeprefix("data: ").strip()) async for event in stream_turn()]

        assert [event["type"] for event in events] == ["delta", "turn"]
        assert events[-1]["trace_id"] == "", "an id was invented for a turn that has no trace"

    def test_feedback_with_tracing_off_does_not_raise_and_does_not_lie(self, monkeypatch) -> None:
        """The vote is already in OUR table; this half simply has nowhere to go.

        The assertion is that NO client was built, and not merely that this
        returned `False`: every failure inside is swallowed on purpose, so a
        client that raised would answer `False` too and the guard would be
        untested.
        """
        built: list[Any] = []
        monkeypatch.setattr("langsmith.Client", lambda **kwargs: built.append(kwargs))

        assert send_feedback("0af7651916cd43dd8448eb211c80319c", useful=True) is False
        assert built == [], "a client was built with tracing off"


class TestAVendorProblemIsNotAnOutage:
    def test_an_exporter_that_explodes_at_construction_does_not_take_the_process(
        self, monkeypatch
    ) -> None:
        """**Sonda**: remove the `try` around `configure(...)` and this raises."""
        configure = _Recorder(explode=RuntimeError("endpoint unreachable"))
        instrument = _Recorder()
        _install(monkeypatch, configure=configure, instrument=instrument)

        with structlog.testing.capture_logs() as lines:
            assert (
                setup_tracing(environment="stg", api_key="ls-secret", endpoint=EU_ENDPOINT) is False
            )

        assert configure.calls, "the exporter was never even attempted"
        assert instrument.calls == []
        assert tracing.tracing_enabled() is False
        events = [line["event"] for line in lines]
        assert "agent_tracing_exporter_failed" in events
        assert all("ls-secret" not in str(line) for line in lines), "the key reached the log"

    def test_a_provider_already_installed_is_a_no_and_not_a_crash(self, monkeypatch) -> None:
        """`configure` returns `False` when somebody else owns the provider
        (measured in langsmith 0.10.16). We do not fight them for it."""
        _install(monkeypatch, configure=_Recorder(result=False), instrument=_Recorder())
        assert setup_tracing(environment="stg", api_key="k", endpoint=EU_ENDPOINT) is False
        assert tracing.tracing_enabled() is False

    def test_an_instrumentation_that_fails_leaves_the_process_alive(self, monkeypatch) -> None:
        _install(
            monkeypatch,
            configure=_Recorder(),
            instrument=_Recorder(explode=TypeError("version= is not a parameter")),
        )
        assert setup_tracing(environment="stg", api_key="k", endpoint=EU_ENDPOINT) is False
        assert tracing.tracing_enabled() is False

    def test_the_warning_is_written_once_per_process(self, monkeypatch) -> None:
        """A vendor outage cannot write one line per turn: it would bury the log."""
        _install(monkeypatch, configure=_Recorder(result=False), instrument=_Recorder())
        with structlog.testing.capture_logs() as lines:
            setup_tracing(environment="stg", api_key="k", endpoint=EU_ENDPOINT)
            setup_tracing(environment="stg", api_key="k", endpoint=EU_ENDPOINT)
        assert [line["event"] for line in lines].count("agent_tracing_not_configured") == 1


class TestContentIsAPrivacyDecision:
    def test_content_travels_outside_production_and_not_inside_it(self) -> None:
        assert content_allowed("local") is True
        assert content_allowed("stg") is True
        assert content_allowed("pro") is False, (
            "the owner has not answered §11.2 of the dossier; until then `pro` "
            "sends structure, tokens and cost and no words"
        )

    def test_an_environment_nobody_declared_fails_CLOSED(self) -> None:
        """The opposite direction to `app_attest_allows_development_builds`.

        There, a fourth environment must keep working, so `!= "pro"` fails open.
        Here the cost of guessing is an operator's transcript at a third party.
        """
        assert content_allowed("pre") is False
        assert content_allowed("") is False

    def test_the_setup_passes_that_decision_through_untouched(self, monkeypatch) -> None:
        captured: dict[str, Any] = {}

        def instrument(settings: Any) -> None:
            captured.update(settings.kwargs)

        _install(monkeypatch, configure=_Recorder(), instrument=instrument)
        assert (
            setup_tracing(
                environment="pro", api_key="k", project_name="Aerset", endpoint=EU_ENDPOINT
            )
            is True
        )

        assert captured["include_content"] is False
        assert captured["include_binary_content"] is False, "a licence photo would travel"
        assert captured["version"] == 5, "the GenAI convention LangSmith maps is pinned"

    def test_and_sends_it_outside_production(self, monkeypatch) -> None:
        captured: dict[str, Any] = {}
        _install(
            monkeypatch,
            configure=_Recorder(),
            instrument=lambda settings: captured.update(settings.kwargs),
        )
        assert setup_tracing(environment="stg", api_key="k", endpoint=EU_ENDPOINT) is True
        assert captured["include_content"] is True


class TestTheMetadataIsExactlyWhatWasDeclared:
    def _trace(self) -> TurnTrace:
        return TurnTrace(
            environment="pro",
            tenant_id="t-1",
            user_id="u-1",
            role="owner",
            request_id="9f8e7d",
            model="gemini-3-flash",
            backend="pydantic-ai",
            plan="equipo",
            surface="chat",
            truncated=False,
            empty=False,
        )

    def test_the_written_attributes_are_the_declared_list_and_nothing_else(self) -> None:
        span = _FakeSpan()
        annotate_turn(self._trace(), span=span)

        written = {
            key.removeprefix(f"{METADATA_PREFIX}.")
            for key in span.attributes
            if key.startswith(f"{METADATA_PREFIX}.")
        }
        assert written == set(METADATA_FIELDS)
        assert set(span.attributes) == {f"{METADATA_PREFIX}.{f}" for f in METADATA_FIELDS} | {
            TAGS_ATTRIBUTE
        }

    def test_nothing_that_names_a_person_or_a_secret_is_among_them(self) -> None:
        """The email is NOT metadata here, and neither is any credential.

        With content on, the address is inside the transcript, which is its own
        decision; with content off the whole point is that nothing of the
        person's words leaves, so putting the address back as an attribute would
        be sending the one personal datum after removing everything around it.
        """
        assert "email" not in METADATA_FIELDS
        forbidden = ("email", "mail", "key", "token", "secret", "password", "credential")
        assert not [f for f in METADATA_FIELDS if any(word in f for word in forbidden)]

    def test_not_one_of_those_names_comes_out_censored(self) -> None:
        """Pushed through the REAL processor, in both directions.

        `censor_sensitive` matches by substring, so a rename to something that
        sounds like a credential produces a well-formed, empty span. The second
        assertion proves the check is live and not a tautology.
        """
        line = {field: f"valor-{field}" for field in METADATA_FIELDS}
        censored = censor_sensitive(None, "info", dict(line))
        assert censored == line, (
            "a metadata field has been renamed to something that sounds like a "
            "credential and LangSmith would receive `<censurado>`"
        )
        assert censor_sensitive(None, "info", {"token_prefix": "abc"})["token_prefix"] != "abc"

    def test_empty_fields_are_dropped_and_the_outcome_is_tri_state(self) -> None:
        trace = TurnTrace(environment="local", tenant_id="t-1")
        assert "plan" not in trace.metadata(), "a blank plan reads as «no hay plan»"
        assert "truncated" not in trace.metadata(), "the turn has not ended yet"
        assert trace.metadata()["environment"] == "local"

    def test_the_tags_are_one_comma_separated_string(self) -> None:
        span = _FakeSpan()
        annotate_turn(self._trace(), span=span)
        assert span.attributes[TAGS_ATTRIBUTE] == "aerset, env:pro, surface:chat"

    def test_annotating_with_no_span_is_a_no_op_and_not_an_error(self) -> None:
        annotate_turn(self._trace())


class TestTheTraceIdTheApiPersists:
    def test_it_is_hex_under_a_span(self) -> None:
        from opentelemetry import trace as otel_trace

        context = otel_trace.SpanContext(
            trace_id=0x0AF7651916CD43DD8448EB211C80319C,
            span_id=0x00F067AA0BA902B7,
            is_remote=False,
            trace_flags=otel_trace.TraceFlags(otel_trace.TraceFlags.SAMPLED),
        )
        with otel_trace.use_span(otel_trace.NonRecordingSpan(context), end_on_exit=False):
            found = current_trace_id()

        assert found == "0af7651916cd43dd8448eb211c80319c"
        assert len(found) == 32 and int(found, 16) == context.trace_id
        # It has to survive the round trip the thumb takes: hex → UUID → vendor.
        assert uuid.UUID(hex=found).hex == found

    def test_outside_a_span_it_is_EMPTY_and_never_invented(self) -> None:
        """The rule of `current_request_id()`: an id nobody wrote sends whoever
        reads it to look for something that was never recorded."""
        assert current_trace_id() == ""

    def test_an_invalid_span_context_is_empty_too(self) -> None:
        from opentelemetry import trace as otel_trace

        with otel_trace.use_span(otel_trace.INVALID_SPAN, end_on_exit=False):
            assert current_trace_id() == ""


class TestAgainstARealSpan:
    """Not a double: the OTel SDK, in memory, with no exporter and no network.

    Everything above proves the shapes. This proves that what we write survives
    a real span — that the attribute names reach the exported span intact and
    that `current_trace_id()` is the SAME id the exporter records, which is the
    join the thumb depends on and the one thing a fake span cannot show.
    """

    def test_what_we_write_is_what_the_exporter_sees(self) -> None:
        pytest.importorskip("opentelemetry.sdk")
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
            InMemorySpanExporter,
        )

        exporter = InMemorySpanExporter()
        # A provider of our own, NOT the global one: setting that is
        # `setup_tracing`'s job and doing it here would leak into every other
        # test in the process.
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))

        trace = TurnTrace(
            environment="pro",
            tenant_id="t-1",
            user_id="u-1",
            role="owner",
            request_id="9f8e7d",
            model="gemini-3-flash",
            backend="pydantic-ai",
            plan="equipo",
            surface="chat",
            truncated=False,
            empty=True,
        )
        with provider.get_tracer(__name__).start_as_current_span("agent_turn"):
            annotate_turn(trace)
            seen = current_trace_id()

        (span,) = exporter.get_finished_spans()
        assert format(span.context.trace_id, "032x") == seen
        assert span.attributes[f"{METADATA_PREFIX}.tenant_id"] == "t-1"
        assert span.attributes[f"{METADATA_PREFIX}.request_id"] == "9f8e7d"
        # Booleans survive as booleans — OTel accepts them, so `empty` does not
        # arrive as the string "True" and a filter on it works.
        assert span.attributes[f"{METADATA_PREFIX}.empty"] is True
        assert span.attributes[f"{METADATA_PREFIX}.truncated"] is False
        assert span.attributes[TAGS_ATTRIBUTE] == "aerset, env:pro, surface:chat"

    def test_the_settings_pydantic_ai_is_given_are_the_ones_it_accepts(self) -> None:
        """The keywords `setup_tracing` passes, against the REAL class.

        Substituted collaborators cannot catch a renamed keyword; this can, and
        the failure it prevents is tracing that never turns on in production
        while every test in this file stays green.
        """
        settings_class = pytest.importorskip("pydantic_ai").InstrumentationSettings
        settings = settings_class(include_content=False, include_binary_content=False, version=5)
        assert settings is not None


class TestTheThumb:
    def _on(self, monkeypatch) -> None:
        monkeypatch.setattr(tracing, "_enabled", True)
        monkeypatch.setattr(tracing, "_api_key", "ls-secret")

    def test_it_travels_as_a_new_feedback_under_the_one_key(self, monkeypatch) -> None:
        self._on(monkeypatch)
        calls: list[dict[str, Any]] = []

        class _Client:
            def __init__(self, **kwargs: Any) -> None:
                self.kwargs = kwargs

            def create_feedback(self, **kwargs: Any) -> None:
                calls.append(kwargs)

        monkeypatch.setattr("langsmith.Client", _Client)
        trace_id = "0af7651916cd43dd8448eb211c80319c"

        assert send_feedback(trace_id, useful=True, comment="clavado") is True
        assert send_feedback(trace_id, useful=False) is True

        assert [call["key"] for call in calls] == [tracing.FEEDBACK_KEY] * 2
        assert [call["score"] for call in calls] == [1.0, 0.0], "a -1 is drawn off the axis"
        assert all(call["trace_id"] == uuid.UUID(hex=trace_id) for call in calls)
        assert all("feedback_id" not in call for call in calls), (
            "an id here would OVERWRITE, and a run whose vote changed has to read "
            "as somebody who pressed up and then down"
        )
        assert all(call["stop_after_attempt"] == 3 for call in calls)
        assert calls[0]["comment"] == "clavado"

    def test_a_vendor_that_is_down_does_not_raise(self, monkeypatch) -> None:
        self._on(monkeypatch)

        class _Client:
            def __init__(self, **kwargs: Any) -> None:
                pass

            def create_feedback(self, **kwargs: Any) -> None:
                raise ConnectionError("smith.langchain.com unreachable")

        monkeypatch.setattr("langsmith.Client", _Client)
        with structlog.testing.capture_logs() as lines:
            assert send_feedback("0af7651916cd43dd8448eb211c80319c", useful=True) is False

        events = [line["event"] for line in lines]
        assert events.count("agent_feedback_failed") == 1, (
            "a thumb is a click, so its failure is worth a line EVERY time — the "
            "once-per-process latch belongs to the per-turn path"
        )
        assert all("ls-secret" not in str(line) for line in lines)

    def test_a_turn_with_no_trace_is_not_a_failure(self, monkeypatch) -> None:
        self._on(monkeypatch)
        built: list[Any] = []
        monkeypatch.setattr("langsmith.Client", lambda **kwargs: built.append(kwargs))

        assert send_feedback("", useful=True) is False
        assert built == [], "a client was built for a turn that has no trace"

    def test_a_malformed_id_is_refused_on_our_side(self, monkeypatch) -> None:
        """A `ValueError` here instead of a 422 from there, and the id itself
        never reaches the line — it is somebody else's input."""
        self._on(monkeypatch)
        with structlog.testing.capture_logs() as lines:
            assert send_feedback("no-soy-un-trace-id", useful=True) is False
        assert [line["event"] for line in lines] == ["agent_feedback_bad_trace_id"]

    def test_retracting_is_not_offered_anywhere_in_this_module(self) -> None:
        """What already left LangSmith cannot be pulled back, and a button that
        cleaned only our half would leave the two halves disagreeing. Textual on
        purpose: adding the function is what has to go red."""
        assert not [name for name in dir(tracing) if "retract" in name or "withdraw" in name]
        # Read as CODE and not as text: the module docstring names
        # `delete_feedback` on purpose, to say that the vendor's SDK has it for
        # feedback and nothing like it for a run.
        with open(tracing.__file__ or "", encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        called = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)} | {
            node.name
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        }
        assert "delete_feedback" not in called
