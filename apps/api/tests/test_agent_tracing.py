# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tracing must never be able to break an answer.

`tracing.traced` sits between the agent and the Gemini client on EVERY request,
so a bug there is not a lost trace — it is the assistant going down. These tests
pin the only property that matters: whatever happens to LangSmith, the caller
gets back something it can call.

Same reasoning as `aerset_domain.mail` degrading to the console backend: a
telemetry vendor is not on the critical path of the product, and the code has to
say so somewhere that fails when it stops being true.
"""

from __future__ import annotations

import sys

import pytest

from aerset_api.agent import tracing
from aerset_api.agent.tracing import Tracing


class _FakeClient:
    """Stands in for `genai.Client`. Identity is what the tests assert on."""


@pytest.fixture(autouse=True)
def _reset_warning_latch():
    """The one-line-per-process latch is module state; tests must not inherit it."""
    tracing._warned = False
    yield
    tracing._warned = False


def test_disabled_returns_the_same_client() -> None:
    client = _FakeClient()
    status = Tracing(enabled=False, api_key="k")
    assert tracing.traced(client, surface="chat", model="m", tracing=status) is client


def test_enabled_without_key_returns_the_same_client() -> None:
    """Tracing on and no key is a misconfiguration, not a reason to fail."""
    client = _FakeClient()
    status = Tracing(enabled=True, api_key="")
    assert tracing.traced(client, surface="chat", model="m", tracing=status) is client


def test_wrapper_failure_returns_the_same_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """The wrapper is documented as BETA. If it raises, the request goes on."""
    import langsmith.wrappers

    def _explode(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(langsmith.wrappers, "wrap_gemini", _explode)
    client = _FakeClient()
    status = Tracing(enabled=True, api_key="k")
    assert tracing.traced(client, surface="chat", model="m", tracing=status) is client


def test_missing_package_returns_the_same_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dependency is opt-in; an image built without it still answers."""
    monkeypatch.setitem(sys.modules, "langsmith.wrappers", None)
    monkeypatch.setitem(sys.modules, "langsmith", None)
    client = _FakeClient()
    status = Tracing(enabled=True, api_key="k")
    assert tracing.traced(client, surface="chat", model="m", tracing=status) is client


def test_enabled_with_key_wraps(monkeypatch: pytest.MonkeyPatch) -> None:
    """And the happy path really does go through the wrapper, with our metadata.

    Without this the four tests above would all pass on a `traced` that never
    traces anything.
    """
    import langsmith.wrappers

    seen: dict = {}

    def _spy(client, *, tracing_extra=None, **kwargs):
        seen["client"] = client
        seen["tracing_extra"] = tracing_extra
        return "wrapped"

    monkeypatch.setattr(langsmith.wrappers, "wrap_gemini", _spy)
    client = _FakeClient()
    status = Tracing(
        enabled=True,
        api_key="k",
        environment="pro",
        tenant_id="t-1",
        user_id="u-1",
        email="piloto@example.com",
        role="owner",
    )
    out = tracing.traced(client, surface="chat", model="gemini-x", tracing=status)

    assert out == "wrapped"
    assert seen["client"] is client
    assert seen["tracing_extra"]["metadata"] == {
        "surface": "chat",
        "model": "gemini-x",
        "environment": "pro",
        "tenant_id": "t-1",
        "user_id": "u-1",
        "role": "owner",
        "email": "piloto@example.com",
    }
    assert seen["tracing_extra"]["tags"] == ["aerset", "env:pro", "surface:chat"]


def test_metadata_carries_the_email_on_purpose() -> None:
    """The address travels, decided on 2026-08-07.

    An id alone is a pseudonym and needs a lookup to mean anything; these traces
    exist to be read. This test is here so that the day someone decides the
    opposite, they have to come and say so rather than quietly dropping a field.

    It is also the line where LangSmith stops being a processor of content and
    becomes a processor of personal data — see the module docstring.
    """
    status = Tracing(
        enabled=True,
        api_key="k",
        environment="pro",
        tenant_id="t-1",
        user_id="u-1",
        email="piloto@example.com",
        role="owner",
    )
    metadata = status.metadata(surface="answer", model="m")
    assert metadata["email"] == "piloto@example.com"
    # The id still travels alongside: it is what joins these to our own tables,
    # and the address changes whenever somebody changes it.
    assert metadata["user_id"] == "u-1"


def test_empty_identity_is_dropped_not_sent_blank() -> None:
    """A blank field reads as «we know it is nothing», and it is not that."""
    status = Tracing(enabled=True, api_key="k", environment="stg")
    metadata = status.metadata(surface="answer", model="m")
    assert metadata == {"surface": "answer", "model": "m", "environment": "stg"}


# --- The turn's root run and the thumb hanging off it (issue #103) ---
#
# Same criterion as above, and it needs saying twice because they are two
# paths: `root_run` is on the route of EVERY chat request, and `send_feedback`
# on that of every vote. Neither of the two may take down what calls it.


def test_the_root_run_without_tracing_gives_no_identifier() -> None:
    """With no trace there is nothing to hook a thumb to, and that is said with `None`.

    It is not a failure: it is the normal state locally. The vote is stored in
    our table all the same and simply does not travel anywhere.
    """
    with tracing.root_run(Tracing(enabled=False), surface="chat", model="m", question="¿?") as run:
        assert run is None


def test_the_root_run_without_a_key_does_not_either() -> None:
    with tracing.root_run(
        Tracing(enabled=True, api_key=""), surface="chat", model="m", question="¿?"
    ) as run:
        assert run is None


def test_a_root_run_that_does_not_open_lets_the_turn_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If LangSmith will not let the run open, the conversation goes on."""
    import langsmith.run_helpers

    def _explota(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(langsmith.run_helpers, "trace", _explota)
    with tracing.root_run(
        Tracing(enabled=True, api_key="k"), surface="chat", model="m", question="¿?"
    ) as run:
        assert run is None


def test_the_root_run_does_not_swallow_the_failure_inside_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The opposite matters too: if the TURN blows up, it has to blow up.

    A telemetry context manager that eats the exception of its own body would
    turn a model failure into an empty, silent answer.
    """
    import langsmith.run_helpers

    class _Fake:
        def __enter__(self):
            return self

        def __exit__(self, *info):
            return False

    monkeypatch.setattr(langsmith.run_helpers, "trace", lambda *a, **k: _Fake())
    with (
        pytest.raises(ValueError, match="el modelo"),
        tracing.root_run(
            Tracing(enabled=True, api_key="k"), surface="chat", model="m", question="¿?"
        ),
    ):
        raise ValueError("el modelo se cayó")


def test_the_root_run_returns_the_id_it_was_opened_with(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """And it is the SAME one that was handed to LangSmith.

    Without this, the four tests above would all pass on a function that opens a
    run with one identifier and returns another — that is, with every vote going
    to a run that does not exist.
    """
    import langsmith.run_helpers

    seen: dict = {}

    class _Fake:
        def __enter__(self):
            return self

        def __exit__(self, *info):
            return False

    def _spy(*args, **kwargs):
        seen.update(kwargs)
        return _Fake()

    monkeypatch.setattr(langsmith.run_helpers, "trace", _spy)
    with tracing.root_run(
        Tracing(enabled=True, api_key="k", environment="pro"),
        surface="chat",
        model="gemini-x",
        question="¿altura en A2?",
    ) as run:
        assert run is not None
        assert seen["run_id"] == run
    assert seen["inputs"] == {"question": "¿altura en A2?"}
    assert seen["tags"] == ["aerset", "env:pro", "surface:chat"]


def test_the_thumb_does_not_travel_without_tracing() -> None:
    assert tracing.send_feedback(Tracing(enabled=False), run_id="x", useful=True) is False


def test_a_thumb_that_does_not_arrive_does_not_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Issue #103's criterion, in one line: scoring cannot break anything.

    And it returns `False` instead of keeping quiet, because the row is already
    written and what has been lost is only the hook to the trace.
    """
    import langsmith

    class _Roto:
        def create_feedback(self, *args, **kwargs):
            raise RuntimeError("502")

    monkeypatch.setattr(langsmith, "Client", _Roto)
    assert (
        tracing.send_feedback(Tracing(enabled=True, api_key="k"), run_id="r", useful=False) is False
    )


def test_the_thumb_travels_with_its_score_and_its_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    """And the happy path really does send something, or the two above say nothing."""
    import langsmith

    seen: dict = {}

    class _Client:
        def create_feedback(self, **kwargs):
            seen.update(kwargs)

    monkeypatch.setattr(langsmith, "Client", _Client)
    assert (
        tracing.send_feedback(
            Tracing(enabled=True, api_key="k"), run_id="r-1", useful=False, comment="flojita"
        )
        is True
    )
    assert seen["run_id"] == "r-1"
    assert seen["key"] == tracing.FEEDBACK_KEY
    # 0 and 1, not -1 and 1: LangSmith plots scores over [0, 1].
    assert seen["score"] == 0.0
    assert seen["comment"] == "flojita"
