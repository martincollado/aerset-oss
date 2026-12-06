# SPDX-License-Identifier: AGPL-3.0-or-later
"""The provider seam: ONE name becomes ONE model, on either provider (#272).

`model_for` is the single provider configuration of this service. Since
2026-09-19 it has two branches and the border between them is the PREFIX
(`aerset_domain.model_eligibility.provider_of`): what these tests pin is that
an OpenAI name becomes an `OpenAIResponsesModel`, that the Gemini path is what it
was, that the credential is read at call time and named when it is missing —
never on argv — and that a plan pointed at a provider this pod holds no key for
is served by its reserve with a line that shouts, never with a 500.
"""

from __future__ import annotations

import pytest
import structlog

from aerset_agent import provider
from aerset_domain.model_eligibility import (
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    SURFACES_A_PROVIDER_CAN_SERVE,
    eligible_models,
    provider_of,
)

OPENAI = tuple(m for m in eligible_models("asistente") if provider_of(m) == PROVIDER_OPENAI)
GEMINI = tuple(m for m in eligible_models("asistente") if provider_of(m) == PROVIDER_GEMINI)


@pytest.fixture(autouse=True)
def _no_dotenv_key(monkeypatch: pytest.MonkeyPatch):
    """`.env` on this laptop may hold the bench's key; these tests decide the
    environment themselves, so the cached `Settings` must not answer for it."""
    from aerset_agent.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("OPENAI_API_KEY", "")
    # `Settings` reads `.env` from the repo root, which on this laptop holds the
    # bench's key: blank it on the cached object so «missing» means missing.
    monkeypatch.setattr(get_settings(), "openai_api_key", "")
    provider._reported_missing.clear()
    yield
    get_settings.cache_clear()


class TestTheOpenAIBranch:
    def test_the_assistant_offers_openai_models_at_all(self) -> None:
        """Without this the class below would pass vacuously."""
        assert OPENAI and GEMINI
        assert SURFACES_A_PROVIDER_CAN_SERVE[PROVIDER_OPENAI] == frozenset({"asistente"})

    @pytest.mark.parametrize("name", OPENAI)
    def test_an_openai_name_becomes_a_responses_model(
        self, name: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from pydantic_ai.models.openai import OpenAIResponsesModel

        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
        model = provider.model_for(name)

        assert isinstance(model, OpenAIResponsesModel)
        assert model.model_name == name

    def test_a_pod_keeps_the_retry_short_and_the_bench_may_lengthen_it(self) -> None:
        """Two attempts inside one minute keeps the SDK's back-off under the
        relay's 90-second read window (`agent_link.TIMEOUT`); the bench sets
        ten and 120 s on the module for a pass, which is why they are
        attributes and not constants."""
        assert provider.MAX_RETRIES == 2
        assert provider.TIMEOUT_S == 60.0

    def test_the_missing_key_is_named_and_the_sdk_is_not_left_to_guess(self) -> None:
        with pytest.raises(provider.ProviderKeyMissing, match="OPENAI_API_KEY"):
            provider.model_for(OPENAI[0])

    def test_the_key_is_read_at_call_time_and_not_at_import(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Same rule as `_api_key`: a test that never reaches a provider needs no
        key, and there is no module-level value somebody can print."""
        assert not hasattr(provider, "OPENAI_API_KEY")
        monkeypatch.setenv("OPENAI_API_KEY", "sk-later")
        assert provider._openai_api_key() == "sk-later"

    def test_the_key_falls_back_to_settings_which_is_what_reads_dotenv(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from aerset_agent.config import get_settings

        monkeypatch.setattr(get_settings(), "openai_api_key", "sk-from-settings")
        assert provider._openai_api_key() == "sk-from-settings"


class TestAMissingKeyIsServedByTheReserveAndShouts:
    def test_the_reserve_serves_and_the_line_names_the_variable(self) -> None:
        """The panel can point a plan at OpenAI before the owner has put the key
        in the Secret (`optional: true` in the Deployment): the person asking
        reads an answer from the Gemini reserve, and the log reads why."""
        from pydantic_ai.models.google import GoogleModel

        with structlog.testing.capture_logs() as lines:
            model = provider.build_model(
                OPENAI[0], GEMINI[0], on_degradation=provider.Degradation(), api_key="g"
            )

        assert isinstance(model, GoogleModel)
        assert model.model_name == GEMINI[0]
        shouted = [line for line in lines if line["event"] == "provider_key_missing"]
        assert shouted and shouted[0]["log_level"] == "error"
        assert shouted[0]["requested"] == OPENAI[0] and shouted[0]["model"] == GEMINI[0]

    def test_with_no_reserve_the_error_is_the_named_one(self) -> None:
        with pytest.raises(provider.ProviderKeyMissing):
            provider.build_model(OPENAI[0], None, on_degradation=provider.Degradation())
        with pytest.raises(provider.ProviderKeyMissing):
            provider.build_model(OPENAI[0], OPENAI[0], on_degradation=provider.Degradation())

    def test_a_reserve_on_the_same_missing_provider_does_not_hide_it(self) -> None:
        with pytest.raises(provider.ProviderKeyMissing):
            provider.build_model(OPENAI[0], OPENAI[1], on_degradation=provider.Degradation())

    def test_with_the_key_present_the_fallback_model_is_built_over_both(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from pydantic_ai.models.fallback import FallbackModel

        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
        model = provider.build_model(
            OPENAI[0], GEMINI[0], on_degradation=provider.Degradation(), api_key="g"
        )
        assert isinstance(model, FallbackModel)


class TestTheGeminiPathIsUntouched:
    @pytest.mark.parametrize("name", GEMINI)
    def test_every_gemini_model_is_still_a_google_model(self, name: str) -> None:
        from pydantic_ai.models.google import GoogleModel

        model = provider.model_for(name, api_key="gemini-test-key")

        assert isinstance(model, GoogleModel)
        assert model.model_name == name

    def test_the_border_is_the_prefix_and_never_a_list(self) -> None:
        assert provider._is_openai("gpt-inventado")
        assert not provider._is_openai("gemini-inventado")
        for surface in ("ocr", "storyboard"):
            assert not any(provider._is_openai(m) for m in eligible_models(surface))


class TestTheReserveWithNoKeyDegradesOnceAndOutLoud:
    """Form 4 (#272): the reserve behind every Gemini plan is `gpt-5.6-terra`,
    and until the owner puts the key in the Secret that is every turn of every
    tenant. So a missing RESERVE key serves with no second rung, logs ONCE per
    process, and never 500s."""

    def test_the_served_model_is_built_alone_and_the_line_is_written_once(self) -> None:
        from pydantic_ai.models.google import GoogleModel

        with structlog.testing.capture_logs() as lines:
            first = provider.build_model(
                GEMINI[0], OPENAI[0], on_degradation=provider.Degradation(), api_key="g"
            )
            second = provider.build_model(
                GEMINI[0], OPENAI[0], on_degradation=provider.Degradation(), api_key="g"
            )

        assert isinstance(first, GoogleModel) and isinstance(second, GoogleModel)
        missing = [x for x in lines if x["event"] == "reserve_key_missing"]
        assert len(missing) == 1 and missing[0]["log_level"] == "error"
        assert missing[0]["reserve"] == OPENAI[0] and missing[0]["served"] == GEMINI[0]

    def test_with_the_key_the_reserve_is_wired_behind_the_served_model(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from pydantic_ai.models.fallback import FallbackModel

        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
        model = provider.build_model(
            GEMINI[0], OPENAI[0], on_degradation=provider.Degradation(), api_key="g"
        )
        assert isinstance(model, FallbackModel)


class TestWhatFallsOverAndWhatDoesNot:
    def test_the_two_reasons_and_the_one_that_is_neither(self) -> None:
        from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError

        assert (
            provider.should_fall_back(ModelHTTPError(status_code=404, model_name="m", body=""))
            == provider.RETIRED
        )
        for status in (500, 502, 503, 429):
            assert (
                provider.should_fall_back(
                    ModelHTTPError(status_code=status, model_name="m", body="")
                )
                == provider.OUTAGE
            )
        assert (
            provider.should_fall_back(ModelAPIError(model_name="m", message="connection refused"))
            == provider.OUTAGE
        )
        for status in (400, 401, 403, 422):
            assert (
                provider.should_fall_back(
                    ModelHTTPError(status_code=status, model_name="m", body="")
                )
                is None
            )
        assert provider.should_fall_back(RuntimeError("anything")) is None
