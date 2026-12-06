# SPDX-License-Identifier: AGPL-3.0-or-later
"""#612: a turn on the studio's own key calls the provider with THAT key, only for banked
models, never falls back to the platform's key, and prints no key anywhere."""

from __future__ import annotations

import pytest

from aerset_agent import provider
from aerset_domain import byok

GEMINI = "AIzaSyCANARY00000000000000000000gem1"
OPENAI = "sk-proj-CANARY0000000000000000000000oai1"
PLATFORM = "AIzaSyPLATFORM000000000000000000000k"


def _route(both: bool = False) -> byok.ByokRoute:
    if both:
        return byok.ByokRoute(
            byok.PROVIDER_GEMINI,
            byok.ProviderKey(GEMINI),
            byok.PROVIDER_OPENAI,
            byok.ProviderKey(OPENAI),
        )
    return byok.ByokRoute(byok.PROVIDER_GEMINI, byok.ProviderKey(GEMINI))


def test_a_banked_gemini_model_uses_the_studios_key_not_the_environments(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", PLATFORM)
    model = provider.model_for("gemini-3.6-flash", byok=_route())
    dump = repr(model.__dict__) + repr(model)
    assert PLATFORM not in dump
    assert GEMINI not in repr(model)
    assert getattr(model.client._api_client, "api_key", GEMINI) == GEMINI  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-attribute]


def test_a_model_the_key_cannot_pay_is_refused_not_served_with_ours(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", PLATFORM)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-PLATFORM")
    with pytest.raises(byok.ByokKeyMissing):
        provider.model_for("gemini-3.8-flash", byok=_route())  # not banked
    with pytest.raises(byok.ByokKeyMissing):
        provider.model_for("gpt-5.6-terra", byok=_route())  # no OpenAI key given


def test_build_model_never_turns_a_byok_failure_into_the_platforms_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", PLATFORM)
    with pytest.raises(byok.ByokKeyMissing):
        provider.build_model(
            "gemini-3.8-flash",
            "gpt-5.6-terra",
            on_degradation=provider.Degradation(),
            byok=_route(),
        )


def test_with_one_key_there_is_no_second_rung_and_with_both_there_is():
    one = _route()
    assert (
        provider.build_model(
            one.model, one.fallback_model, on_degradation=provider.Degradation(), byok=one
        ).__class__.__name__
        == "GoogleModel"
    )
    both = _route(True)
    built = provider.build_model(
        both.model, both.fallback_model, on_degradation=provider.Degradation(), byok=both
    )
    assert built.__class__.__name__ == "FallbackModel"


def test_the_deps_print_no_key():
    from aerset_agent.deps import AgentDeps

    deps = AgentDeps(
        session=None,  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        tenant_id="t",
        user_id="u",
        role="owner",
        byok=_route(True),
    )
    text = repr(deps) + str(deps)
    assert GEMINI not in text and OPENAI not in text
