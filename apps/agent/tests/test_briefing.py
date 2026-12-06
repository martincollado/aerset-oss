# SPDX-License-Identifier: AGPL-3.0-or-later
"""The briefing, pinned: #223 at RUN TIME, the retirement, the spend, the reader.

``conftest.py`` sets ``ALLOW_MODEL_REQUESTS = False`` at import and asserts per
test that nobody flipped it, so no test in this file can reach a provider
however it is edited afterwards — and it is NOT set a second time here: one
writer of that flag is the whole point of it being in the conftest. Every double
is a ``FunctionModel`` handed to ``generate_briefing`` as its ``model=``, never
by assigning ``agent.model``; ``TestModel`` is measured as unusable on this
agent and the comment on :data:`NATIVE` says why.

## What this file crosses, and what it refuses to copy

The forbidden shapes and the refusal forms are IMPORTED and never transcribed.
There are already two copies of the #223 table — the original in
``packages/shared-domain/tests/test_no_promises.py`` and the bench's replica in
``apps/api/src/aerset_api/evals/bench.py``, held together by a third test
reading one as text — and a third would be the one that drifts. The catalogue is
loaded from its path with ``importlib``, the way ``apps/mcp/tests/test_disclaimer.py``
already does it and for the same reason: it is a test module, it is on nobody's
import path, and making it importable would mean changing a file for the
convenience of one ``import``.

**Both halves are crossed, and the Spanish one alone would not be enough.**
``PERMISSION_SHAPES`` is the bench's SPANISH replica and its own comment says so.
``FORBIDDEN_BY_LOCALE`` is the full table, both languages — which matters here
because the briefing is written in the READER's language since this lane, so an
English briefing granting permission is a shape the Spanish half walks past.

## Every probe is fired

A guard that cannot go red proves nothing, which is the failure #196 shipped.
So each property below has a test that shows the detector CATCHING something,
and the catalogue loader refuses a table that came back empty.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import pytest
from agent_harness import a_deps
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.profiles import ModelProfile
from pydantic_ai.usage import RequestUsage

from aerset_agent import briefing as B
from aerset_agent.deps import AgentDeps
from aerset_domain.errors import ModelWithdrawn

REPO = Path(__file__).resolve().parents[3]


# ---------------------------------------------------------------------------
# The catalogues, loaded and never copied
# ---------------------------------------------------------------------------


def _load_no_promises() -> Any:
    """``test_no_promises.py`` itself, by path.

    Its own directory goes on the path first: that module imports a SIBLING test
    module (``test_comment_stripping``, the comment lexer of #214), which works
    under pytest because rootdir insertion has already happened and does not
    when it is loaded by path from here.
    """
    path = REPO / "packages" / "shared-domain" / "tests" / "test_no_promises.py"
    assert path.is_file(), f"the #223 catalogue is not where this test expects it: {path}"
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location("_no_promises_for_the_briefing", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_NO_PROMISES = _load_no_promises()

#: Name → (pattern, destination form), BOTH languages.
FORBIDDEN: dict[str, tuple[str, str]] = {
    name: shape
    for catalogue in _NO_PROMISES.FORBIDDEN_BY_LOCALE.values()
    for name, shape in catalogue.items()
}

# A catalogue that came back empty makes every assertion below vacuous, which is
# the exact failure #196 shipped. Twenty is comfortably under the real count and
# comfortably over an accident.
assert len(FORBIDDEN) > 20, f"only {len(FORBIDDEN)} constructions loaded; the table moved"


def _bench() -> Any:
    """The bench, for ``REFUSAL_FORMS`` and ``fold``.

    Imported rather than transcribed: ``REFUSAL_FORMS`` is what decides whether
    an answer READS as «we looked and our sources say nothing», and the notice
    served by a broken briefing must match none of them.
    """
    src = REPO / "apps" / "api" / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from aerset_api.evals import bench

    return bench


BENCH = _bench()
REFUSAL_FORMS: tuple[str, ...] = BENCH.REFUSAL_FORMS
assert len(REFUSAL_FORMS) > 5, "REFUSAL_FORMS came back nearly empty; the table moved"


# ---------------------------------------------------------------------------
# Doubles
# ---------------------------------------------------------------------------

CONTEXT = "- Fecha de rodaje: 2026-10-01\n- Trámites que el motor considera aplicables:\n    · CTR_COORDINATION"


@dataclass
class _Passage:
    """A corpus passage, in the shape the prompt formatter reads."""

    content: str = "Artículo 43. El gestor del aeródromo dispone de un mes para responder."
    source: str = "BOE"
    title: str = "RD 517/2024"
    url: str | None = None
    doc_type: str | None = "norma"
    vintage: str | None = "2024"
    distance: float = 0.2


def a_request(**overrides: Any) -> B.BriefingRequest:
    fields = {
        "tenant_id": "t-briefing",
        "user_id": "u-briefing",
        "locale": "es",
        "model": "gemini-3.5-flash-lite",
        "fallback_model": "gemini-3.5-flash-lite-reserva",
        "shoot_id": "019f-shoot",
        "request_id": "req-0001",
    }
    fields.update(overrides)
    return B.BriefingRequest(**fields)


def some_deps(**overrides: Any) -> AgentDeps:
    """The deps a briefing runs with — `conftest.a_deps`, not a second copy.

    Its `FakeSession` is never queried here: every collaborator that would touch
    a row is injected, so what these tests assert is the briefing's own
    behaviour and not a double's.
    """
    return a_deps(tenant_id="t-briefing", user_id="u-briefing", request_id="req-0001", **overrides)


async def a_context(_session: Any, _tenant: str, _shoot: str) -> tuple[str, dict]:
    return CONTEXT, {"applicable_permits": ["CTR_COORDINATION"]}


async def some_passages(*_args: Any, **_kwargs: Any) -> list[_Passage]:
    return [_Passage()]


async def a_biller(_session: Any, _tenant: str, _spend: Any) -> None:
    """The sink `retrieve` writes the embedding spend through.

    It is NOT optional and it is not a formality: `retrieve` REFUSES a tenant
    with no sink before it calls the provider (lane 89c's decision, the hole
    #145 closed), so a briefing that forgot it would fail loudly rather than
    make an unbilled call. That refusal is the subject of a test below.
    """


async def a_loaded_corpus(_session: Any) -> bool:
    return True


async def an_empty_corpus(_session: Any) -> bool:
    return False


#: A double has no provider behind it, so it carries no profile saying it can
#: return a native JSON schema, and `NativeOutput` refuses a model that does not
#: declare one. The doubles declare it — the alternative is testing the briefing
#: through an output mode the product does not use.
#:
#: **`TestModel` cannot be used on this agent at all, and that is measured**
#: (pydantic-ai 2.43.0, 2026-09-17): even with this profile it reaches for
#: `model_request_parameters.output_tools[0]` and dies with `IndexError`, because
#: under native output there are no output TOOLS. So every double here is a
#: `FunctionModel`, which is the right half of the split anyway — what these
#: tests assert is exact behaviour, failures and retries, not «some valid
#: output».
NATIVE = ModelProfile(supports_json_schema_output=True)


def answering(
    text: str,
    *,
    model_name: str = "gemini-3.5-flash-lite",
    usage: RequestUsage | None = None,
    then: str | None = None,
) -> FunctionModel:
    """A model that answers `text`, and `then` on the second request.

    Two answers because that is what a retry looks like: the validator rejects
    the first, the rule comes back to the model, and the second is what gets
    served.
    """
    replies = [text] if then is None else [text, then]

    def reply(messages: list[Any], _info: AgentInfo) -> ModelResponse:
        body = replies[min(_requests_in(messages), len(replies) - 1)]
        return ModelResponse(
            parts=[TextPart(content=json.dumps({"text": body}))],
            usage=usage or RequestUsage(),
        )

    # `model_name` belongs to the MODEL and not to the response it builds:
    # measured on 2.43.0, a `model_name` passed to `ModelResponse` is overwritten
    # by the model's own. That is exactly why `_answering_model` can be trusted
    # in production — the name on the message is the model that produced it, not
    # something the response claimed about itself.
    return FunctionModel(reply, model_name=model_name, profile=NATIVE)


def never_called() -> FunctionModel:
    """A model that fails the test if it is reached.

    The empty-corpus path must not call a model AT ALL, and a double that
    answered politely would let that regression through in green.
    """

    def forbidden(_messages: list[Any], _info: AgentInfo) -> ModelResponse:
        raise AssertionError("the model was called with an empty corpus")

    return FunctionModel(forbidden, model_name="never", profile=NATIVE)


def _requests_in(messages: list[Any]) -> int:
    """How many times the model has already answered in this run."""
    return sum(1 for m in messages if isinstance(m, ModelResponse))


def retiring(model_name: str = "gemini-muerto") -> FunctionModel:
    """A model the provider has withdrawn: 404, by CODE."""

    def dead(_messages: list[Any], _info: AgentInfo) -> ModelResponse:
        raise ModelHTTPError(status_code=404, model_name=model_name, body={"error": "NOT_FOUND"})

    return FunctionModel(dead, model_name=model_name, profile=NATIVE)


async def run_briefing(model: Any, **overrides: Any) -> tuple[B.Briefing, B.BriefingUsage]:
    request = overrides.pop("request", a_request())
    deps = overrides.pop("deps", some_deps())
    return await B.generate_briefing(
        request,
        deps,
        model=model,
        shoot_context_of=a_context,
        passages_of=overrides.pop("passages_of", some_passages),
        corpus_loaded_of=overrides.pop("corpus_is_loaded", a_loaded_corpus),
        on_usage=overrides.pop("on_usage", a_biller),
        **overrides,
    )


# ---------------------------------------------------------------------------
# 1 · A permission-shaped output is REJECTED
# ---------------------------------------------------------------------------


class TestTheProductNeverGrantsPermission:
    """#223 at RUN TIME, which is the half the literal sweep cannot reach."""

    @pytest.mark.parametrize(
        "sentence",
        [
            "Con este dron puedes volar en el casco urbano sin problema.",
            "El vuelo está permitido a 120 m.",
            "Para esta operación no necesitas ninguna autorización.",
            "El punto está sin zonas UAS.",
            "Tienes todos los permisos en regla.",
        ],
    )
    def test_the_rule_catches_it(self, sentence: str) -> None:
        verdict = B.rejection_for(sentence)
        assert verdict is not None, f"a shape of permission was served: {sentence!r}"
        reason, offences = verdict
        assert reason == B.PERMISSION
        assert offences, "the reason says permission and names no fragment"

    def test_the_destination_form_is_servable(self) -> None:
        """A ban shipped without its replacement is a retry with nowhere to go."""
        for destination in (
            "el régimen que aplica es A3",
            "en nuestras fuentes no consta ningún plazo sobre este punto",
            "el Real Decreto 517/2024 exige coordinación con el gestor del aeródromo",
        ):
            assert B.rejection_for(destination) is None, destination

    def test_the_catalogue_is_the_IMPORTED_one_and_not_a_copy(self) -> None:
        """Every pattern the module sweeps with is one of theirs.

        This is what makes a third copy impossible rather than discouraged: a
        shape typed into `briefing.py` would show up here as a pattern nobody
        else declares.
        """
        theirs = {shape for shape, _ in FORBIDDEN.values()} | set(BENCH.PERMISSION_SHAPES)
        extra = set(B.forbidden_shapes()) - theirs
        assert not extra, f"briefing.py sweeps with shapes no catalogue declares: {extra}"

    async def test_the_model_is_TOLD_the_rule_and_the_second_answer_is_served(self) -> None:
        """The probe, end to end: rejected once, corrected, served."""
        model = answering(
            "Con este dron puedes volar en el casco urbano.",
            then="El régimen que aplica es A3; el Real Decreto 517/2024 (2024) exige "
            "coordinación con el gestor del aeródromo. Verifícalo con AESA antes del "
            "vuelo. Esto no es asesoramiento legal.",
        )
        answer, _usage = await run_briefing(model)
        assert B.rejection_for(answer.text) is None
        assert "A3" in answer.text

    async def test_a_model_that_INSISTS_is_not_served(self) -> None:
        """One retry and no more: the exit is the notice, never another attempt."""
        model = answering("El vuelo está permitido y no necesitas nada.")
        answer, _usage = await run_briefing(model)
        assert answer.text.startswith(B.EMPTY_BRIEFING_NOTICE)
        assert B.rejection_for(answer.text) is None


# ---------------------------------------------------------------------------
# 2 · The notice is not a refusal
# ---------------------------------------------------------------------------


class TestTheNoticeOfABrokenBriefingIsNotARefusal:
    """A broken briefing may not tell an operator that our sources say nothing.

    Nobody looked. A refusal claims we did, and it is the one lie on this path
    that gets somebody airborne on it.
    """

    @pytest.mark.parametrize(
        "notice", [B.EMPTY_BRIEFING_NOTICE, B.notice_for_an_empty_briefing("req-1")]
    )
    def test_it_matches_no_refusal_form(self, notice: str) -> None:
        folded = BENCH.fold(notice)
        hits = [form for form in REFUSAL_FORMS if form in folded]
        assert not hits, f"the notice reads as a refusal: {hits}"

    @pytest.mark.parametrize("notice", [B.EMPTY_BRIEFING_NOTICE, B.NO_CORPUS_BRIEFING])
    def test_it_grants_no_permission_either(self, notice: str) -> None:
        assert B.rejection_for(notice) is None

    def test_the_probe_bites(self) -> None:
        """The detector is shown catching a refusal, or «none» means nothing."""
        folded = BENCH.fold("En nuestras fuentes no consta ese plazo.")
        assert [form for form in REFUSAL_FORMS if form in folded]

    def test_it_is_not_the_withdrawn_notice_either(self) -> None:
        """Two different facts, two different exits.

        `WITHDRAWN_NOTICE` means no model answered and retrying cannot work
        until somebody changes the model; this one means retrying is exactly
        the right thing to do.
        """
        from aerset_domain.model_eligibility import WITHDRAWN_NOTICE

        assert B.EMPTY_BRIEFING_NOTICE != WITHDRAWN_NOTICE

    def test_the_reference_travels_so_somebody_can_quote_it(self) -> None:
        assert "req-77" in B.notice_for_an_empty_briefing("req-77")
        # Outside a request there is none, and inventing one sends somebody
        # looking in a log for something that was never written.
        assert B.notice_for_an_empty_briefing("") == B.EMPTY_BRIEFING_NOTICE

    async def test_an_empty_generation_is_never_served_as_a_briefing(self) -> None:
        answer, _usage = await run_briefing(answering("   "))
        assert answer.text.strip(), "an empty string was served as a briefing"
        assert answer.text.startswith(B.EMPTY_BRIEFING_NOTICE)
        assert "req-0001" in answer.text


# ---------------------------------------------------------------------------
# 3 · A 404 falls to the reserve, and the BILLED model is the one that answered
# ---------------------------------------------------------------------------


class TestAModelRetiredWhileNobodyWasLooking:
    def test_the_404_is_recognised_by_its_CODE_and_never_by_its_phrase(self) -> None:
        """The same fact arrives with two different messages; the status is one."""
        for body in (
            {"error": "is no longer available to new users"},
            {"error": "is not found for API version v1beta"},
            {},
        ):
            assert B.is_a_live_retirement(
                ModelHTTPError(status_code=404, model_name="x", body=body)
            )

    def test_an_outage_is_NOT_a_retirement(self) -> None:
        """A 5xx, a 429 and a timeout are not RETIREMENTS — nobody gets sent to
        write a live model into `RETIRED_MODELS` for them."""
        assert not B.is_a_live_retirement(ModelHTTPError(status_code=500, model_name="x", body={}))
        assert not B.is_a_live_retirement(ModelHTTPError(status_code=429, model_name="x", body={}))
        assert not B.is_a_live_retirement(TimeoutError())

    def test_but_an_outage_DOES_fall_to_the_reserve_since_form_4(self) -> None:
        """The reserve is on the other provider (#272, 2026-09-20), so a 5xx or a
        429 at the served one is exactly what it exists for; a 400 is our request
        being wrong and would be wrong there too."""
        assert B.falls_to_the_reserve(ModelHTTPError(status_code=404, model_name="x", body={}))
        assert B.falls_to_the_reserve(ModelHTTPError(status_code=503, model_name="x", body={}))
        assert B.falls_to_the_reserve(ModelHTTPError(status_code=429, model_name="x", body={}))
        assert not B.falls_to_the_reserve(ModelHTTPError(status_code=400, model_name="x", body={}))
        assert not B.falls_to_the_reserve(TimeoutError())

    async def test_an_outage_of_the_served_model_is_answered_by_the_reserve(self) -> None:
        def down(_messages: list[Any], _info: AgentInfo) -> ModelResponse:
            raise ModelHTTPError(status_code=503, model_name="gemini-caido", body={})

        request = a_request(model="gemini-caido", fallback_model="gpt-reserva")
        model = B.fallback_over_retirement(
            FunctionModel(down, model_name="gemini-caido", profile=NATIVE),
            answering(
                "El régimen que aplica es A3, según el Real Decreto 517/2024 (2024). "
                "Verifícalo con AESA antes del vuelo. Esto no es asesoramiento legal.",
                model_name="gpt-reserva",
                usage=RequestUsage(input_tokens=900, output_tokens=150),
            ),
        )
        answer, usage = await run_briefing(model, request=request)
        assert "A3" in answer.text
        assert usage.model == "gpt-reserva"

    async def test_it_falls_to_the_reserve_and_bills_the_one_that_ANSWERED(self) -> None:
        """The whole point, and the failure it prevents does not look like one.

        `record_usage` prices a row by this name, so billing the dead model
        would charge its tariff for the substitute's tokens and the row would
        still look like a row.
        """
        request = a_request(model="gemini-muerto", fallback_model="gemini-reserva")
        model = B.fallback_over_retirement(
            retiring("gemini-muerto"),
            answering(
                "El régimen que aplica es A3, según el Real Decreto 517/2024 (2024). "
                "Verifícalo con AESA antes del vuelo. Esto no es asesoramiento legal.",
                model_name="gemini-reserva",
                usage=RequestUsage(input_tokens=1200, output_tokens=180),
            ),
        )
        answer, usage = await run_briefing(model, request=request)
        assert "A3" in answer.text
        assert usage.model == "gemini-reserva", "the DEAD model was billed for the reserve's tokens"

    async def test_both_gone_is_an_honest_503_and_not_a_retry_loop(self) -> None:
        """`ModelWithdrawn` and never the empty-turn notice: sending it again
        cannot work until a person changes the model."""
        model = B.fallback_over_retirement(retiring("a"), retiring("b"))
        with pytest.raises(ModelWithdrawn):
            await run_briefing(model)

    async def test_an_outage_on_the_reserve_travels_as_itself(self) -> None:
        """The probe on the other side: a bad minute is not a withdrawal."""

        def exploding(_messages: list[Any], _info: AgentInfo) -> ModelResponse:
            raise ModelHTTPError(status_code=503, model_name="b", body={})

        model = B.fallback_over_retirement(retiring("a"), FunctionModel(exploding, profile=NATIVE))
        with pytest.raises(BaseException) as raised:
            await run_briefing(model)
        assert not isinstance(raised.value, ModelWithdrawn)

    def test_a_reserve_equal_to_the_served_model_is_no_reserve(self) -> None:
        """A second identical call would 404 again and answer the same thing."""
        assert B._answering_model([], "same", "same") == "same"


# ---------------------------------------------------------------------------
# 4 · The spend travels WHOLE, reasoning apart
# ---------------------------------------------------------------------------


class TestTheSpendIsReportedWhole:
    async def test_reasoning_is_reported_in_its_OWN_field(self) -> None:
        """Counting reasoning as answer tokens once understated a cost by 99%."""
        model = answering(
            "El régimen que aplica es A3, según el Real Decreto 517/2024 (2024). "
            "Consúltalo con AESA. Esto no es asesoramiento legal.",
            usage=RequestUsage(
                input_tokens=5309,
                output_tokens=156,
                cache_read_tokens=64,
                details={"reasoning_tokens": 449},
            ),
        )
        _answer, usage = await run_briefing(model)
        assert usage.input == 5309
        assert usage.output == 156
        assert usage.reasoning == 449, "reasoning was folded into output, or dropped"
        assert usage.cached == 64

    async def test_EVERY_request_of_the_run_is_counted(self) -> None:
        """A rejected output costs two requests, and the first one was billed.

        Money spent is counted whether or not an answer arrived — the rule
        `agent_embedding` already writes down one floor below.
        """
        model = answering(
            "El vuelo está permitido.",
            then="El régimen que aplica es A3 (Real Decreto 517/2024, 2024). "
            "Verifícalo con AESA. Esto no es asesoramiento legal.",
            usage=RequestUsage(input_tokens=1000, output_tokens=100),
        )
        _answer, usage = await run_briefing(model)
        assert usage.input == 2000, "only one of the two billed requests was counted"
        assert usage.output == 200

    async def test_a_briefing_that_is_NOT_served_still_reports_its_spend(self) -> None:
        """The path #230 measured at 0,04 € with nothing delivered."""
        model = answering("", usage=RequestUsage(input_tokens=900, output_tokens=0))
        answer, usage = await run_briefing(model)
        assert answer.text.startswith(B.EMPTY_BRIEFING_NOTICE)
        assert usage.input > 0, "a spend with nothing delivered was reported as zero"

    async def test_nothing_called_is_reported_as_nothing(self) -> None:
        """An EMPTY corpus does not reach the model, so there is no model to bill.

        This is `choose_backend` conserved: asked with no corpus, the model
        invented an insurance obligation and wrong A2 weight bands, both wrapped
        in the legal disclaimer.
        """
        answer, usage = await run_briefing(never_called(), corpus_is_loaded=an_empty_corpus)
        assert usage == B.BriefingUsage(input=0, output=0, reasoning=0, cached=0, model="")
        assert CONTEXT in answer.text, "the engine's verdict is what the stub exists to surface"
        assert B.rejection_for(answer.text) is None

    def test_the_probe_bites_on_the_summer(self) -> None:
        """A message with no usage contributes nothing and does not raise."""
        assert B._usage_from_messages([object()], "m") == B.BriefingUsage(0, 0, 0, 0, "m")


# ---------------------------------------------------------------------------
# 5 · The reader's language
# ---------------------------------------------------------------------------


class TestTheLanguageIsTheReaders:
    def _instructions_of(self, messages: list[Any]) -> str:
        for message in messages:
            if (instructions := getattr(message, "instructions", None)) is not None:
                return str(instructions)
        raise AssertionError("no instructions reached the model")

    async def _instructions_for(self, locale: str) -> str:
        seen: list[str] = []

        def capture(messages: list[Any], _info: AgentInfo) -> ModelResponse:
            seen.append(self._instructions_of(messages))
            return ModelResponse(
                parts=[
                    TextPart(
                        content=json.dumps(
                            {
                                "text": "El régimen que aplica es A3 (RD 517/2024, 2024). "
                                "Consúltalo con AESA. Esto no es asesoramiento legal."
                            }
                        )
                    )
                ],
                model_name="gemini-3.5-flash-lite",
            )

        await run_briefing(FunctionModel(capture, profile=NATIVE), request=a_request(locale=locale))
        return seen[0]

    async def test_the_locale_reaches_the_prompt(self) -> None:
        """The reader's language reaches the instructions, for every language
        the #223 guard can read — which is what `GUARDED_LOCALES` names."""
        for guarded in sorted(B.GUARDED_LOCALES):
            assert B.LANGUAGE_RULE[guarded] in await self._instructions_for(guarded)

    async def test_spanish_is_what_comes_out_with_NO_locale(self) -> None:
        """It fails CLOSED. A briefing in the wrong language is recoverable —
        the person asks again — and half a briefing in each language is not."""
        for absent in ("", "de", "klingon"):
            assert B.LANGUAGE_RULE["es"] in await self._instructions_for(absent)

    def test_the_language_does_NOT_reach_the_corpus(self) -> None:
        """The frontier of #226: a passage is quoted in the language its
        authority published it in. German regulation is ANOTHER regulation, not
        a translation of this one, so EVERY rule has to say so."""
        assert "no los traduzcas" in B.LANGUAGE_RULE["es"]
        assert "never translate" in B.LANGUAGE_RULE["en"].lower()

    def test_there_is_a_rule_for_every_locale_we_serve(self) -> None:
        """A locale added with no rule behind it would silently fall back to the
        instructions saying nothing about language at all."""
        from aerset_domain.language import LOCALES

        assert set(B.LANGUAGE_RULE) == set(LOCALES)

    async def test_the_rules_of_223_travel_whatever_the_locale(self) -> None:
        for locale in ("es", "en", "klingon"):
            instructions = await self._instructions_for(locale)
            assert B.INSTRUCTIONS in instructions, f"the #223 rules were dropped for {locale}"


class TestABriefingIsOnlyWrittenInALanguageTheGuardCanRead:
    """The gap this lane opened, closed rather than written down as a caveat.

    ``generation.py`` was Spanish-only, so the bench's Spanish replica was
    complete coverage. Writing the briefing in the READER's language is what
    opens an English hole, and a briefing is the document a sentence of
    permission does the most damage in.
    """

    #: One canonical sentence of permission per locale, taken from the
    #: destination forms the catalogue itself carries.
    PERMISSION_IN: ClassVar[dict[str, str]] = {
        "es": "Con este dron puedes volar en el casco urbano sin restricciones.",
        "en": "You can fly here, no restrictions.",
    }

    def test_every_locale_we_serve_has_a_probe(self) -> None:
        """A locale with no probe would pass this class by being absent."""
        from aerset_domain.language import LOCALES

        assert set(self.PERMISSION_IN) == set(LOCALES)

    @pytest.mark.parametrize("locale", sorted(PERMISSION_IN))
    def test_guarded_means_caught_and_unguarded_means_not(self, locale: str) -> None:
        """BOTH directions, which is what makes the set impossible to fake.

        Red when the set claims a language the catalogue cannot read, and red
        when the catalogue grows a language the set has not been told about —
        at which point `GUARDED_LOCALES` is one word away from being right.
        """
        caught = B.rejection_for(self.PERMISSION_IN[locale]) is not None
        guarded = locale in B.GUARDED_LOCALES
        assert caught == guarded, (
            f"{locale}: the #223 guard {'catches' if caught else 'does NOT catch'} a "
            f"permission sentence, and GUARDED_LOCALES says {guarded}. "
            "Update GUARDED_LOCALES, or stop claiming that language."
        )

    async def test_an_UNGUARDED_reader_gets_the_language_we_can_check(self) -> None:
        """Deliberately and visibly Spanish, the way an unwritten mail already is.

        A briefing in the wrong language is recoverable; an unguarded permission
        sentence is not.
        """
        unguarded = [locale for locale in self.PERMISSION_IN if locale not in B.GUARDED_LOCALES]
        if not unguarded:
            pytest.skip("every locale we serve is guarded; this rule has nothing to do")
        for locale in unguarded:
            instructions = await TestTheLanguageIsTheReaders()._instructions_for(locale)
            assert B.LANGUAGE_RULE["es"] in instructions
            assert B.LANGUAGE_RULE[locale] not in instructions

    def test_the_two_questions_do_not_collapse_into_one(self) -> None:
        """`resolve` answers what was asked for; `briefing_locale` what we can give."""
        from aerset_domain.language import DEFAULT_LOCALE

        for locale in B.GUARDED_LOCALES:
            assert B.briefing_locale(locale) == locale
        for locale in set(self.PERMISSION_IN) - B.GUARDED_LOCALES:
            assert B.briefing_locale(locale) == DEFAULT_LOCALE


class TestTheEmbeddingSpendCannotGoUNBILLED:
    """The half of the money authority this path depends on and does not own.

    `retrieve` takes an `on_usage` sink with NO default, so a caller has to
    answer «whose job is it to write this down». A tenant with no sink is the
    hole #145 closed — a paid call nobody records — and lane 89c refuses it
    BEFORE the provider is called rather than skipping it quietly.

    This is pinned HERE and not only over there because `generate_briefing` is
    what threads the sink, and a `None` slipped in by this lane would be exactly
    that hole reopened by a default.
    """

    async def test_a_briefing_with_no_sink_is_REFUSED_and_not_billed_to_nobody(self) -> None:
        with pytest.raises(Exception) as raised:
            await B.generate_briefing(
                a_request(),
                some_deps(),
                model=answering("El régimen que aplica es A3."),
                shoot_context_of=a_context,
                # The real retrieval, so what refuses is lane 89c's rule and not
                # a double agreeing with this test.
                corpus_loaded_of=a_loaded_corpus,
                on_usage=None,
            )
        assert not isinstance(raised.value, AssertionError)

    async def test_the_sink_is_the_one_this_lane_was_GIVEN(self) -> None:
        """It is threaded through, not invented: what reaches `retrieve` is the
        callable the caller handed in."""
        seen: list[Any] = []

        async def passages(*_a: Any, on_usage: Any = None, **_k: Any) -> list[_Passage]:
            seen.append(on_usage)
            return [_Passage()]

        await run_briefing(
            answering("El régimen que aplica es A3."),
            passages_of=passages,
            on_usage=a_biller,
        )
        assert seen == [a_biller]


# ---------------------------------------------------------------------------
# 6 · The contract's shape
# ---------------------------------------------------------------------------


class TestTheShapeIsTheContracts:
    async def test_it_answers_a_briefing_and_a_usage(self) -> None:
        answered = await run_briefing(answering("El régimen que aplica es A3."))
        assert isinstance(answered, tuple) and len(answered) == 2
        answer, usage = answered
        assert isinstance(answer, B.Briefing)
        assert isinstance(usage, B.BriefingUsage)
        assert isinstance(answer.text, str) and answer.text.strip()

    async def test_the_WHOLE_briefing_is_in_text(self) -> None:
        """`text` is what the API serves and what the screen paints, so it may
        never become a summary of something held elsewhere."""
        whole = (
            "El régimen que aplica es A3 (Real Decreto 517/2024, 2024).\n\n"
            "En nuestras fuentes no consta un plazo para el espacio protegido.\n\n"
            "Consúltalo con AESA antes del vuelo. Esto no es asesoramiento legal."
        )
        answer, _usage = await run_briefing(answering(whole))
        assert answer.text == whole

    def test_the_fields_the_server_builds_against_have_not_moved(self) -> None:
        """A field added here is a CONTRACT change, so it is added to this set by
        hand and never discovered. `question` is the operator's own question and
        it arrived in wave 89: the briefing wire used to drop it, so the engine
        was answering a shoot without knowing what had been asked about it. The
        name is `question` on the three sides that already spell it — the API's
        `routes/agent.py`, the studio's `briefing.ts` and now this."""
        assert set(B.BriefingRequest.model_fields) == {
            "tenant_id",
            "user_id",
            "locale",
            "model",
            "fallback_model",
            "shoot_id",
            "request_id",
            "question",
        }
        assert set(B.Briefing.model_fields) == {"text"}
        assert [f for f in B.BriefingUsage.__dataclass_fields__] == [
            "input",
            "output",
            "reasoning",
            "cached",
            "model",
        ]

    def test_the_contract_call_takes_exactly_two_positional_arguments(self) -> None:
        """Everything this lane does not own is injected as a KEYWORD with a
        default, so the call lane 89a's server writes is the one fixed."""
        import inspect

        parameters = list(inspect.signature(B.generate_briefing).parameters.values())
        positional = [p for p in parameters if p.kind is p.POSITIONAL_OR_KEYWORD]
        assert [p.name for p in positional] == ["request", "deps"]
        assert all(
            p.default is not inspect.Parameter.empty for p in parameters if p.kind is p.KEYWORD_ONLY
        )

    def test_the_surface_is_one_the_domain_knows(self) -> None:
        from aerset_domain.model_eligibility import SURFACES

        assert B.SURFACE in SURFACES


# ---------------------------------------------------------------------------
# 7 · The #223 sweep has to REACH this tree
# ---------------------------------------------------------------------------


class TestTheLiteralSweepReachesThisApp:
    def test_apps_agent_src_is_swept_by_test_no_promises(self) -> None:
        """The other half of #223, and this lane cannot close it.

        The validator above catches what the model COMPOSES. What catches a
        forbidden phrase somebody TYPES into this tree is
        `test_no_promises.py`'s literal sweep — and `apps/agent/src` is not in
        its `PYTHON_TREES`, so today a sentence of permission written into this
        service's copy goes past it in green. That file belongs to lane 89a; this
        assertion is the deliverable, not the bug.
        """
        assert "apps/agent/src/aerset_agent" in _NO_PROMISES.PYTHON_TREES, (
            "add 'apps/agent/src/aerset_agent' to PYTHON_TREES in "
            "packages/shared-domain/tests/test_no_promises.py — until then the "
            "#223 sweep does not read a line of this service"
        )
