# SPDX-License-Identifier: AGPL-3.0-or-later
"""The check two public forms stand on. No database and no Google."""

import json
from typing import Any, cast

import httpx2
import pytest

from aerset_api import recaptcha
from aerset_api.config import get_settings
from aerset_api.routes import contacto, waitlist

ACTION = recaptcha.WAITLIST_ACTION
HOST = "aerset.com"
GOOD = {
    "tokenProperties": {"valid": True, "action": ACTION, "hostname": HOST},
    "riskAnalysis": {"score": 0.9, "reasons": []},
}


def _judge(answer: dict[str, Any]) -> str | None:
    return recaptcha.verdict(answer, action=ACTION, host=HOST, min_score=0.5)


class _Mark:
    exceeded = False


@pytest.fixture
def deployed(monkeypatch):
    """What stg and pro look like, with the daily allowance not spent."""
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "pro")
    monkeypatch.setattr(settings, "recaptcha_site_key", "site-key")
    monkeypatch.setattr(settings, "recaptcha_project", "YOUR_PROJECT")
    monkeypatch.setattr(settings, "public_site_url", f"https://{HOST}")
    monkeypatch.setattr(settings, "recaptcha_min_score", 0.5)

    async def not_spent(_session, _limit):
        return _Mark()

    monkeypatch.setattr(recaptcha, "hit_limit", not_spent)
    return settings


def _answering(monkeypatch, answer: dict[str, Any]) -> list[dict[str, Any]]:
    asked: list[dict[str, Any]] = []

    async def assess(token: str, action: str) -> dict[str, Any]:
        asked.append({"token": token, "action": action})
        return answer

    monkeypatch.setattr(recaptcha, "_assess", assess)
    return asked


NO_SESSION = cast(Any, None)


class TestTheVerdict:
    def test_a_person(self):
        assert _judge(GOOD) is None

    @pytest.mark.parametrize(
        ("change", "reason"),
        [
            ({"tokenProperties": {"valid": False, "invalidReason": "EXPIRED"}}, "invalid:EXPIRED"),
            ({"tokenProperties": {}}, "invalid:unknown"),
            ({"tokenProperties": {**GOOD["tokenProperties"], "action": "other"}}, "wrong_action"),
            ({"tokenProperties": {**GOOD["tokenProperties"], "hostname": "x.test"}}, "wrong_host"),
            ({"riskAnalysis": {}}, "no_score"),
            ({"riskAnalysis": {"score": 0.1}}, "low_score"),
        ],
    )
    def test_everything_else_says_why(self, change, reason):
        assert _judge({**GOOD, **change}) == reason

    def test_the_threshold_itself_passes(self):
        assert _judge({**GOOD, "riskAnalysis": {"score": 0.5}}) is None


@pytest.mark.asyncio
class TestIsPerson:
    async def test_a_laptop_asks_nobody(self, monkeypatch):
        monkeypatch.setattr(get_settings(), "environment", "local")
        asked = _answering(monkeypatch, GOOD)
        assert await recaptcha.is_person(NO_SESSION, "", ACTION) is True
        assert asked == []

    async def test_a_good_token_passes(self, deployed, monkeypatch):
        asked = _answering(monkeypatch, GOOD)
        assert await recaptcha.is_person(NO_SESSION, "t", ACTION) is True
        assert asked == [{"token": "t", "action": ACTION}]

    async def test_a_low_score_is_refused(self, deployed, monkeypatch):
        _answering(monkeypatch, {**GOOD, "riskAnalysis": {"score": 0.1}})
        assert await recaptcha.is_person(NO_SESSION, "t", ACTION) is False

    @pytest.mark.parametrize("token", ["", "   "])
    async def test_no_token_costs_no_assessment(self, deployed, monkeypatch, token):
        asked = _answering(monkeypatch, GOOD)
        assert await recaptcha.is_person(NO_SESSION, token, ACTION) is False
        assert asked == []

    async def test_a_missing_key_refuses_instead_of_opening(self, deployed, monkeypatch):
        monkeypatch.setattr(deployed, "recaptcha_site_key", "")
        asked = _answering(monkeypatch, GOOD)
        assert await recaptcha.is_person(NO_SESSION, "t", ACTION) is False
        assert asked == []

    async def test_google_not_answering_refuses(self, deployed, monkeypatch):
        async def down(_token, _action):
            raise httpx2.ConnectError("down")

        monkeypatch.setattr(recaptcha, "_assess", down)
        assert await recaptcha.is_person(NO_SESSION, "t", ACTION) is False

    async def test_the_daily_allowance_stops_it_before_google(self, deployed, monkeypatch):
        class Spent:
            exceeded = True

        async def spent(_session, _limit):
            return Spent()

        monkeypatch.setattr(recaptcha, "hit_limit", spent)
        monkeypatch.setattr(recaptcha, "note_excess", lambda _mark: None)
        asked = _answering(monkeypatch, GOOD)
        assert await recaptcha.is_person(NO_SESSION, "t", ACTION) is False
        assert asked == []


@pytest.mark.asyncio
async def test_the_assessment_is_what_google_expects(deployed, monkeypatch):
    seen: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=GOOD)

    monkeypatch.setattr(recaptcha, "_access_token", lambda: "bearer")
    monkeypatch.setattr(
        recaptcha,
        "_client",
        lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(answer)),
    )
    assert await recaptcha._assess("t", ACTION) == GOOD
    assert seen[0].url.path == "/v1/projects/YOUR_PROJECT/assessments"
    assert seen[0].headers["authorization"] == "Bearer bearer"
    assert json.loads(seen[0].content) == {
        "event": {"token": "t", "siteKey": "site-key", "expectedAction": ACTION}
    }


class _NoSession:
    def __getattr__(self, name):
        raise AssertionError(f"a refused form touched the session: {name}")


@pytest.mark.asyncio
@pytest.mark.parametrize(("locale", "words"), [("es", "eres una persona"), ("en", "are a person")])
class TestTheFormsRefuseBeforeWriting:
    async def test_the_waiting_list(self, deployed, monkeypatch, locale, words):
        monkeypatch.setattr(deployed, "waitlist_open", True)
        body = waitlist.SignupIn(email="a@example.com", consent=True, locale=locale)
        with pytest.raises(waitlist.WaitlistNotVerified) as caught:
            await waitlist.sign_up(body, cast(Any, _NoSession()))
        assert caught.value.status_code == 403
        assert words in str(caught.value)

    async def test_the_contact_form(self, deployed, locale, words):
        body = contacto.MessageIn(name="A", email="a@example.com", message="Hola", locale=locale)
        with pytest.raises(contacto.ContactNotVerified) as caught:
            await contacto.submit(body, cast(Any, _NoSession()))
        assert caught.value.status_code == 403
        assert words in str(caught.value)


@pytest.mark.asyncio
class TestThePolicy:
    async def test_the_list_cannot_open_without_a_key(self, deployed, monkeypatch):
        monkeypatch.setattr(deployed, "waitlist_open", True)
        monkeypatch.setattr(deployed, "recaptcha_site_key", "")
        assert (await waitlist.policy()).open is False

    async def test_both_forms_are_told_the_key(self, deployed, monkeypatch):
        monkeypatch.setattr(deployed, "waitlist_open", True)
        served = await waitlist.policy()
        assert served.open is True
        assert served.recaptcha_site_key == "site-key"
        assert (await contacto.policy()).recaptcha_site_key == "site-key"
