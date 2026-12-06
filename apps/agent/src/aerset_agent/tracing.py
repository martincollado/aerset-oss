# SPDX-License-Identifier: AGPL-3.0-or-later
"""LangSmith for the assistant, reached through OpenTelemetry — wave 89, lane D.

What this answers has not changed since `aerset_api/agent/tracing.py`: *why did
the answer come out like that* — which corpus chunks were retrieved, which tools
the model asked for, how many rounds the loop took. What changed is the road.
Pydantic AI emits the turn as OTel spans with the GenAI conventions (version 5),
LangSmith ingests OTLP, so the hand-rolled `wrap_gemini` + `root_run` of 325
lines becomes: set the exporter up once, annotate the span, read its trace id.

**Tracing never decides whether the operator gets an answer.** Same discipline as
`aerset_domain.mail.build_mailer`: an optional channel cannot take down what
triggers it. Off is a legitimate, DEFAULT state — with no key nothing is mounted,
nothing is logged per request and the engine runs whole. An exporter that blows
up while being CONSTRUCTED does not take the process down either; that is
literally boto3's lesson in `mail.py`, where the credential chain resolves at
construction and not at send.

## This is the ONLY OpenTelemetry in the product, and that is the decision

CLAUDE.md, «Avisos»: no OTel for the rest — «LangSmith cubre el agente, que es lo
único con varios saltos de verdad, y para el resto la unidad de trabajo ya está
atada de punta a punta por `request_id`». Nothing here asks for a collector: the
span processor talks to LangSmith over HTTPS from inside this process. A service
that adopts OTel for its own sake would be reopening a decision this file is
downstream of, not extending this one.

**And it does not touch `observability.py`.** That module owns `request_id` and
the JSON line for the three (now four) Python services — ADR-019, ONE setup. This
goes ALONGSIDE it: `setup_tracing` installs a `TracerProvider` and no logging
handler. Two ordering rules that come from the measured trap of the worker's
Lilya panel (a panel built after `setup_logging` undoes the setup):

1. `setup_logging` FIRST, then `setup_tracing` — so that whatever this warns
   about comes out in JSON like everything else.
2. Whoever builds the ASGI app after that re-does `setup_logging` if the
   framework installs a root handler. Not this module's job; written here
   because this is the module that runs next to it.

## What leaves the building, and the part that is a privacy decision

With `include_content=True` the questions, the answers and the tool arguments
travel. That is customer content going to a third party, so the value is DERIVED
FROM THE ENVIRONMENT (`content_allowed`) and not from a switch somebody can flip
by accident — and in `pro` it fails towards NOT sending, until the owner answers
§11.2 of `docs/decisiones/agente-pydantic-ai-dossier.md`. Written down in
`docs/PENDIENTE-DUENO.md` §14 with its checkbox, because a question nobody can
see is a question nobody answers.

The email is NOT a metadata field here, and that is a change from what
`aerset_api/agent/tracing.py` did. It was sent as metadata on 2026-08-07 so a
trace would be readable without a database lookup; with content on it is already
inside the transcript, which is where it now travels, and with content off the
whole point is that nothing about the person's words leaves — so adding the
address back as an attribute would be sending the one personal datum after
removing everything around it. `user_id` and `role` stay: they are the same
pseudonymous identifiers `bind_principal` binds on every log line, which is the
join that makes a trace attributable — the alternative, anonymous traces, was
tried first and is useless for understanding usage.

**LangSmith remains a processor of personal data, not only of content**: with
content on it holds the transcript, and a transcript says who is asking about
their own licences. Two consequences that have not changed and must not be
re-discovered: the vendor belongs in the record of processing, and deleting an
account here does not delete their traces there (measured in langsmith 0.10.16:
there is `delete_project`, `delete_feedback`, `delete_dataset`, `delete_example`
— and NOTHING that removes one run).

**Retention is 14 DAYS, measured on 2026-08-13 (issue #203) and NOT re-measured
today.** `GET /api/v1/info` → `instance_flags.trace_tier_duration_days =
{"longlived": 400, "shortlived": 14}`, and the `Aerset` project carries
`trace_tier: "shortlived"`. It is a property of the PROJECT, not of the plan;
there is no configurable number of days at all — only those two rungs exist, and
we are on the short one. The only lever below 14 is to stop sending the trace,
which is exactly what `content_allowed` returning `False` is.

## The thumb

`send_feedback` hangs the vote on the turn's trace. The order is not negotiable
and it is the API's, not ours: **the vote is written to OUR table first and
always**, and the trip to LangSmith is the secondary half — with tracing off the
vote is stored just the same and simply has nowhere to travel. This function
never raises, runs in a background task, and sends **a NEW feedback under the
same key every time** rather than overwriting, so a run whose vote changed reads
as what it is. **Retracting is not offered**: what already left cannot be pulled
back from there, and a button that cleaned only our half would leave the two
halves saying different things. That is why there is no `retract_feedback` in
this module, and `test_tracing.py` says so in text.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from typing import Any

import structlog

log = structlog.get_logger(__name__)

#: The name the thumb travels under. Just one, so that in LangSmith it can be
#: filtered with one click and compared across environments.
FEEDBACK_KEY = "useful"

#: Where LangSmith reads our own fields from, on a span it did not create.
#: MEASURED in langsmith 0.10.16, not copied from a blog post:
#: `langsmith/_internal/otel/_attribute_utils.py::LANGSMITH_METADATA_PREFIX` and
#: `langsmith/_internal/otel/_otel_exporter.py::LANGSMITH_TAGS`. Kept as
#: constants here so that the day the vendor renames one, ONE line changes and
#: the test that pins the attribute names goes red first.
METADATA_PREFIX = "langsmith.metadata"
TAGS_ATTRIBUTE = "langsmith.span.tags"

#: The GenAI semantic-convention version Pydantic AI emits (`gen_ai.*`). Pinned
#: rather than defaulted: the attribute names are what LangSmith maps into its
#: own fields, so an implicit bump is a silent change of what the UI shows.
GENAI_SEMCONV_VERSION = 5

#: The environments whose turns travel with their content. **Fails CLOSED, and
#: the shape is the OPPOSITE of `Settings.app_attest_allows_development_builds`
#: (`!= "pro"`) on purpose.** There, a fourth environment nobody added to a list
#: must keep working, so failing open is the safe direction. Here the cost of
#: guessing wrong is an operator's transcript at a third party, so an
#: environment this tuple does not name sends structure, tokens and cost and no
#: words at all. `pro` is absent because the owner has not answered §11.2 of the
#: dossier; when the answer arrives it is this tuple that changes, and nothing
#: else.
CONTENT_ENVIRONMENTS = ("local", "stg")

#: Exactly the fields that become `langsmith.metadata.*`. Two rules decided them:
#: everything here has to be crossable with a log line or a row of ours
#: (`request_id`, `tenant_id`, `user_id`, `role` are what `bind_principal`
#: binds; `model` and `backend` are columns of `agent_messages`), and NOTHING
#: here may be a secret or an address — see the module docstring and
#: `test_tracing.py`, which pushes every one of these names through
#: `aerset_domain.observability.censor_sensitive` to prove that none of them
#: SOUNDS like a credential. That is not hypothetical: a field called
#: `token_prefix` arrives as `<censurado>`, i.e. a well-formed span empty of the
#: one datum it exists to carry (measured in lane A1 of the phone, 2026-09-10).
METADATA_FIELDS: tuple[str, ...] = (
    "environment",
    "tenant_id",
    "user_id",
    "role",
    "request_id",
    "model",
    "backend",
    "plan",
    "surface",
    "truncated",
    "empty",
)


@dataclass(frozen=True)
class TurnTrace:
    """Everything a turn's span has to carry to be findable afterwards.

    One object rather than eleven keyword arguments threaded through the engine:
    adding a field here touches this file and the test that pins the list, and
    nothing in between.

    `truncated` and `empty` are `None` until the turn ends, which is why they are
    tri-state and not `False`: «no lo sabemos todavía» and «salió entero» are
    different things, and a span that claims the second one while the turn is
    still running is a lie that nobody would ever catch. Lane 89b annotates
    twice — once with the identity when the run opens, once with
    `dataclasses.replace(trace, truncated=…, empty=…)` when it closes.
    """

    #: `local` | `stg` | `pro`. All three report to the SAME LangSmith project on
    #: purpose: separate projects would make them impossible to compare, and
    #: comparing them is how a regression in stg gets noticed before it ships.
    environment: str = "local"
    tenant_id: str = ""
    user_id: str = ""
    role: str = ""
    #: The API's `x-request-id`, PROPAGATED and never regenerated. This is the
    #: single field that joins a trace to the JSON log of the request that
    #: caused it; minting a new one here would print an identifier that appears
    #: in no log, which is the failure `current_request_id()` refuses by
    #: returning the empty string.
    request_id: str = ""
    model: str = ""
    backend: str = ""
    #: The plan, when the caller knows it. Absent rather than `""` when it does
    #: not: a field that is present and blank reads as «sabemos que no hay
    #: nada», and here it would mean «nadie lo rellenó».
    plan: str = ""
    #: `chat` | `briefing`. The two shapes of turn, kept apart because mixing
    #: them makes both harder to read.
    surface: str = "chat"
    truncated: bool | None = None
    empty: bool | None = None

    def metadata(self) -> dict[str, str | bool]:
        values: dict[str, Any] = {
            "environment": self.environment,
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "role": self.role,
            "request_id": self.request_id,
            "model": self.model,
            "backend": self.backend,
            "plan": self.plan,
            "surface": self.surface,
            "truncated": self.truncated,
            "empty": self.empty,
        }
        return {k: v for k, v in values.items() if v is not None and v != ""}

    def tags(self) -> list[str]:
        # Tags are what the LangSmith UI filters on with one click; metadata
        # needs a query. These are the ones that get filtered constantly.
        parts = ["aerset"]
        if self.environment:
            parts.append(f"env:{self.environment}")
        if self.surface:
            parts.append(f"surface:{self.surface}")
        return parts


def content_allowed(environment: str) -> bool:
    """Whether the questions, answers and tool arguments travel to LangSmith.

    A PRIVACY decision derived from the environment, not a tuning knob — see
    `CONTENT_ENVIRONMENTS` for why it fails closed and why `pro` is not in it.
    """
    return environment in CONTENT_ENVIRONMENTS


#: Logged once per process per kind of failure, never once per request. A vendor
#: outage would otherwise write the same line at the rate of the traffic and bury
#: whatever else was happening. Per KIND and not one global latch, so that a
#: second, different failure still gets its line.
_warned: set[str] = set()

#: Process state. `_enabled` is the ONE answer to «is there anywhere to send
#: this», so the feedback path and the engine cannot disagree. The key is held
#: because the LangSmith client takes it as an argument and the process already
#: has it in its environment; it is NEVER logged, never put in a span and never
#: passed on a command line.
_enabled = False
_api_key = ""


def _warn_once(event: str, **fields: Any) -> None:
    if event in _warned:
        return
    _warned.add(event)
    log.warning(event, **fields)


def _reset_for_tests() -> None:
    """Undo the process state. Called by `test_tracing.py` between cases only."""
    global _enabled, _api_key
    _enabled = False
    _api_key = ""
    _warned.clear()


def tracing_enabled() -> bool:
    """Whether `setup_tracing` found somewhere to send a span. Never raises."""
    return _enabled


def setup_tracing(
    *,
    environment: str,
    api_key: str = "",
    project_name: str = "",
    endpoint: str = "",
) -> bool:
    """Point Pydantic AI's spans at LangSmith. Returns whether it is on.

    **Called ONCE, when the process starts, and never per request** — the same
    shape `aerset_domain.observability.setup_logging` has and `apps/mcp`'s
    `main.py` uses at import time. It sets the global `TracerProvider`, which can
    only be done once per application; calling it per turn would either warn on
    every request or leave a span processor per request behind it.

    The three arguments are `Settings.langsmith_api_key`,
    `Settings.langsmith_project` and `Settings.otel_exporter_otlp_endpoint`, and
    **BOTH the key and the endpoint have to be set** — which is the rule
    `config.py` already writes and `main.py` already logs. Requiring the endpoint
    is not ceremony: measured in langsmith 0.10.16, `configure()` with no URL
    builds its exporter against `LANGSMITH_ENDPOINT` or, failing that,
    `https://api.smith.langchain.com` — the US region. A key alone would
    therefore send European operators' turns to whatever the default of the day
    is, silently. Naming the region is the point.

    **Returns `False` instead of raising, in every direction**: no key, no
    endpoint, packages missing, an exporter that blows up while being
    constructed, an instrumentation call that fails. None of them is an error
    condition for the caller — the engine has to run whole with tracing off,
    which is the state every developer's laptop is in.

    Order: AFTER `setup_logging`. See the module docstring.
    """
    global _enabled, _api_key

    if not api_key or not endpoint:
        # Not a warning. Off is the default and the correct state everywhere
        # nobody deliberately turned this on; a line per process start saying so
        # is how a normal state gets read as a problem.
        log.info(
            "agent_tracing_off",
            environment=environment,
            has_key=bool(api_key),
            has_endpoint=bool(endpoint),
        )
        return False

    # `configure()` takes no URL (measured, 0.10.16): its processor reads
    # `LANGSMITH_ENDPOINT` and appends `otel/v1/traces` itself. So the region is
    # published the only way the vendor reads it. Written rather than defaulted,
    # and the value is a hostname — nothing here is a secret.
    os.environ["LANGSMITH_ENDPOINT"] = _base_url(endpoint)

    try:
        from langsmith.integrations.otel import configure
    except ImportError:  # pragma: no cover - opt-in dependency, declared by lane 89a
        _warn_once("agent_tracing_langsmith_missing")
        return False

    try:
        # **The credential and the endpoint are resolved HERE, at construction.**
        # `configure` builds the exporter and the span processor, so an
        # unreachable endpoint or a malformed key fails at THIS line and not on
        # the first span. Unguarded, that is the process dying at startup over
        # an optional channel — the boto3 lesson of `mail.py`, one vendor along.
        # It returns `False` (rather than raising) when a `TracerProvider` is
        # already installed, which is measured in 0.10.16 and treated the same:
        # somebody else owns the provider and we do not fight them for it.
        configured = configure(api_key=api_key, project_name=project_name or None)
    except Exception as exc:
        _warn_once("agent_tracing_exporter_failed", error=str(exc)[:200])
        return False

    if not configured:
        _warn_once("agent_tracing_not_configured")
        return False

    include_content = content_allowed(environment)
    try:
        from pydantic_ai import Agent

        settings_class = _instrumentation_settings_class()
        Agent.instrument_all(
            settings_class(
                include_content=include_content,
                # Never, in any environment. A photo of a licence is the heavy,
                # most personal thing a turn can carry, and it answers no
                # question these traces exist to answer.
                include_binary_content=False,
                version=GENAI_SEMCONV_VERSION,
            )
        )
    except Exception as exc:
        # Including `ImportError`: with the exporter up and the agent
        # un-instrumented there is simply nothing to export, which is the same
        # place as tracing off — and the same place the caller already handles.
        _warn_once("agent_tracing_instrument_failed", error=str(exc)[:200])
        return False

    _enabled = True
    _api_key = api_key
    # The one line that says what a reader of the log needs: it is on, and
    # whether the operator's words are travelling. No key and no project id.
    log.info("agent_tracing_on", environment=environment, include_content=include_content)
    return True


def _base_url(endpoint: str) -> str:
    """The LangSmith API base the exporter wants, from whatever form is set.

    The dossier writes the endpoint in its OTLP form
    (`https://eu.api.smith.langchain.com/otel`, which is what the raw-OTLP
    variant of LangSmith's guide uses) and the SDK wants the base
    (`https://eu.api.smith.langchain.com`), to which it appends
    `otel/v1/traces`. Accepting both and normalising here is one line against a
    404 that would look like «no llegan las trazas» and nothing else.
    """
    trimmed = endpoint.rstrip("/")
    for suffix in ("/otel/v1/traces", "/otel"):
        if trimmed.endswith(suffix):
            return trimmed[: -len(suffix)]
    return trimmed


def _instrumentation_settings_class() -> Any:
    """`InstrumentationSettings`, from wherever this Pydantic AI keeps it.

    **Measured against `pydantic-ai-slim` 2.43.0** (2026-09-17): the top-level
    import works and the class actually lives in
    `pydantic_ai.models.instrumented`, whose keywords are
    `include_content`, `include_binary_content` and
    `version: Literal[2, 3, 4, 5, 6] = 5`. The second path is kept because the
    top-level re-export is the kind of thing a minor moves, and the cost of
    being wrong is not a crash: an `ImportError` here is caught by
    `setup_tracing`, i.e. tracing off and the turn intact.
    """
    try:
        from pydantic_ai import InstrumentationSettings

        return InstrumentationSettings
    except ImportError:
        from pydantic_ai.models.instrumented import (
            InstrumentationSettings as Settings,
        )

        return Settings


def annotate_turn(trace: TurnTrace, *, span: Any = None) -> None:
    """Write the turn's metadata and tags onto its span. Never raises.

    `span` is the seam the test uses and the escape hatch for a caller that holds
    the span itself; by default this writes on whatever span is ACTIVE, which
    inside `agent.run()` is the run's own span.

    Writing on a span that is not recording (tracing off) is a no-op by OTel's
    own contract — there is no branch here for that, on purpose: a caller that
    had to ask first would be a caller that can get it wrong.
    """
    try:
        target = span if span is not None else _active_span()
        if target is None:
            return
        for key, value in trace.metadata().items():
            target.set_attribute(f"{METADATA_PREFIX}.{key}", value)
        tags = trace.tags()
        if tags:
            # Comma-separated and not a list: that is what LangSmith's own
            # exporter writes into this attribute (measured, 0.10.16
            # `_otel_exporter.py:600`), so it is what the other side parses.
            target.set_attribute(TAGS_ATTRIBUTE, ", ".join(tags))
    except Exception as exc:  # pragma: no cover - defensive, same latch
        _warn_once("agent_tracing_annotate_failed", error=str(exc)[:200])


def _active_span() -> Any:
    try:
        from opentelemetry import trace as otel_trace
    except ImportError:  # pragma: no cover - opt-in dependency
        return None
    return otel_trace.get_current_span()


def current_trace_id() -> str:
    """The active span's OpenTelemetry trace id, 32 lowercase hex chars, or `""`.

    **This is the contract lane 89b calls** to fill `TurnEvent.trace_id`
    (`aerset_domain.agent_events`), which is what lets a thumb reach the
    LangSmith run afterwards.

    **Empty is a legitimate answer, never an invented id.** It is the rule of
    `observability.current_request_id()`, and for the same measured reason:
    printing an identifier nobody wrote sends whoever reads it to look for
    something that was never recorded. With tracing off, outside a span, or with
    an invalid span context, the answer is `""` — and the API persists that,
    which is precisely how the feedback path knows this answer has no trace.
    """
    try:
        span = _active_span()
        if span is None:
            return ""
        context = span.get_span_context()
        if context is None or not context.is_valid:
            return ""
        return format(context.trace_id, "032x")
    except Exception:  # pragma: no cover - defensive; a trace id is never worth a 500
        return ""


def send_feedback(trace_id: str, *, useful: bool, comment: str = "") -> bool:
    """Hang the operator's thumb on that turn's trace. Returns whether it landed.

    **The vote is already in our own table by the time this runs, and that order
    is the whole design** (CLAUDE.md, «Las conversaciones del asistente»): this
    is the secondary half. `False` means «no viajó», never «no se guardó».

    **Called from a background task, and synchronous on purpose**: it is an HTTP
    round trip to a third party and the person who clicked has already been
    answered. Never raises, in any direction — tracing off, package missing, no
    trace id, vendor down.

    Failures are logged EVERY time, not on the once-per-process latch the setup
    path uses. Volume decides it: a span happens on every turn, a thumb is a
    click, so there are a handful a day and each one that did not arrive is worth
    a line. The comment is NOT in that line — it is a request body, and the Logs
    chapter leaves bodies out; being short does not make it an exception. It does
    travel to LangSmith, because it is the same class of content as the question.

    **What the API calls, from wave 90**: the route that receives the thumb lives
    in `apps/api` today and moves with the rest. Its order does not change —
    `UPDATE agent_messages SET feedback_* …` first, always, and only then a
    background task that reaches this function with the `trace_id` it persisted
    in `trace_run_id` (the value `TurnEvent.trace_id` carried). Since the API and
    this service are two processes, that call is an HTTP one to this service, not
    an import: `POST /internal/feedback` with `{trace_id, useful, comment}`,
    answered `204` whatever this returns, because the vote is already stored and
    a vendor's silence is not the clicker's problem.

    There is deliberately no counterpart that retracts. See the module docstring.
    """
    if not _enabled or not trace_id:
        return False

    try:
        from langsmith import Client
    except ImportError:  # pragma: no cover - opt-in dependency
        _warn_once("agent_tracing_langsmith_missing")
        return False

    try:
        # The OTel trace id is 128 bits, i.e. exactly a UUID's worth of hex —
        # which is how LangSmith reads it (measured in 0.10.16:
        # `get_otel_trace_id_from_uuid` is `int(uuid.hex, 16)`). Converting here
        # rather than sending the bare hex is what makes a malformed id a
        # `ValueError` on OUR side instead of a 422 from theirs.
        run = uuid.UUID(hex=trace_id)
    except ValueError:
        log.warning("agent_feedback_bad_trace_id", length=len(trace_id))
        return False

    try:
        Client(api_key=_api_key).create_feedback(
            # `trace_id` and not `run_id`: with OTel ingestion the id we hold is
            # the TRACE's. The client collapses the two (`run_id = run_id or
            # trace_id`, measured in 0.10.16), so this is the honest name for
            # what we are actually passing.
            trace_id=run,
            key=FEEDBACK_KEY,
            # 1 / 0 and not 1 / -1: LangSmith plots scores over [0, 1], and a -1
            # is drawn off the axis.
            score=1.0 if useful else 0.0,
            comment=comment or None,
            # A NEW feedback under the same key every time, never an update: no
            # `feedback_id` is passed, so LangSmith keeps them all and a run
            # whose vote changed reads as what it is — somebody who pressed up
            # and then down.
            #
            # Three attempts and not the default ten. This runs behind an answer
            # that has already been given; insisting for a whole minute over a
            # thumb is occupying a thread for nothing.
            stop_after_attempt=3,
        )
    except Exception as exc:
        log.warning("agent_feedback_failed", trace=trace_id, error=str(exc)[:200])
        return False
    return True
