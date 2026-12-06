# SPDX-License-Identifier: AGPL-3.0-or-later
"""THE STUDIO ASSISTANT'S TURN TOKEN: five minutes, two routes, GET only.

2026-09-18, the owner's «dotar al agente de más inteligencia». `flight_requirements`
reads the weather window and the airspace of a point through `/v1/geo/*`, which
are tenant-scoped routes of this API, and the agent has no identity (ADR-057). So
every relayed turn carries a string THIS process signed (`auth.mint_studio_turn`)
and `current_principal` opens it into a principal for exactly two GETs.

The ways it can be wrong are all silent, so each is asserted here rather than
reasoned about: a signature that accepts anything makes the internal hop a public
tenant API; a token that opens a write makes «the agent proposes, the API
executes» a convention; a token that opens `/v1/documents/{id}/file` hands the
agent every certificate of every tenant on top of the eighteen tables it reads.
"""

from __future__ import annotations

import os
import time
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import Response
from sqlalchemy import text
from starlette.requests import Request

from aerset_api import auth as auth_mod
from aerset_api.agent_link import turn_body
from aerset_api.auth import (
    TURN_TOKEN_PATHS,
    Principal,
    current_principal,
    mint_studio_turn,
)
from aerset_api.config import Settings
from aerset_domain import turn_token
from aerset_domain.enums import MemberRole
from aerset_domain.errors import AuthenticationError, ForbiddenError
from aerset_domain.persistence.database import build_engine, build_session_factory

pytestmark = pytest.mark.asyncio

#: The application role, from the name every suite reads it from. It was a bare
#: literal until #285: on the CI's own Postgres it skipped (nothing on 5433), and on
#: a laptop running `ci_local.sh` it ran against the shared compose database instead
#: of the ephemeral one. The root `conftest.py` is what caught it, in CI.
APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
_KEY = "una-clave-de-prueba-del-turno"


def _principal(**overrides) -> Principal:
    fields = {
        "user_id": "u-turn",
        "email": "u-turn@example.test",
        "tenant_id": "t-turn",
        "role": MemberRole.MEMBER,
        "locale": "en",
    }
    fields.update(overrides)
    return Principal(**fields)


@pytest.fixture(autouse=True)
def a_key(monkeypatch: pytest.MonkeyPatch):
    """`current_principal` reads the secret from `get_settings()`; hand it one."""
    monkeypatch.setattr(
        auth_mod, "get_settings", lambda: Settings(_env_file=None, agent_turn_secret=_KEY)
    )
    auth_mod._cache.clear()
    yield
    auth_mod._cache.clear()


@pytest_asyncio.fixture
async def factory():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


def _request(factory, token: str, *, method: str = "GET", path: str = "/v1/geo/weather") -> Request:
    return Request(
        {
            "type": "http",
            "method": method,
            "path": path,
            "headers": [(b"x-turn-token", token.encode())],
            "app": SimpleNamespace(state=SimpleNamespace(session_factory=factory)),
        }
    )


class TestMinting:
    def test_the_token_carries_the_principal_and_nothing_personal(self) -> None:
        token = mint_studio_turn(_KEY, _principal(), session_id="s-1")
        opened = turn_token.read(_KEY, token)
        assert opened == {"t": "t-turn", "u": "u-turn", "r": "member", "l": "en", "s": "s-1"}
        assert "example.test" not in token, "the address does not travel: the routes never read it"

    def test_no_key_mints_nothing(self) -> None:
        """Empty degrades: the tool over there sees no token and answers without the sky."""
        assert mint_studio_turn("", _principal(), session_id="s") == ""

    def test_the_relayed_body_carries_it(self) -> None:
        body = turn_body(
            principal=_principal(),
            model=SimpleNamespace(served="gemini-3.6-flash", fallback="gemini-3.5-flash-lite"),
            question="¿puedo volar?",
            history=[],
            session_id="s-1",
            request_id="req",
            show_citations=True,
            turn_token="abc.def",
        )
        assert body["turn_token"] == "abc.def"

    def test_the_window_is_minutes(self) -> None:
        assert 60 <= turn_token.TURN_TOKEN_TTL_S <= 900


class TestTheGate:
    async def test_a_good_token_opens_a_GET_on_the_weather_as_the_tenant(self, factory) -> None:
        token = mint_studio_turn(_KEY, _principal(), session_id="s-1")
        async with factory() as session:
            principal = await current_principal(_request(factory, token), Response(), session)
            seen = (
                await session.execute(text("SELECT current_setting('app.tenant_id', true)"))
            ).scalar_one()
        assert principal.tenant_id == "t-turn"
        assert principal.user_id == "u-turn"
        assert principal.role is MemberRole.MEMBER
        assert principal.locale == "en"
        assert principal.email == "", "not in the token, so not resolved"
        assert seen == "t-turn", "the RLS context is the tenant the token names"

    async def test_the_airspace_is_the_other_route_it_opens(self, factory) -> None:
        token = mint_studio_turn(_KEY, _principal(), session_id="s-1")
        async with factory() as session:
            principal = await current_principal(
                _request(factory, token, path="/v1/geo/airspace"), Response(), session
            )
        assert principal.tenant_id == "t-turn"

    @pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
    async def test_it_never_opens_a_write(self, factory, method: str) -> None:
        """«The agent proposes, the API executes», made mechanical."""
        token = mint_studio_turn(_KEY, _principal(), session_id="s-1")
        async with factory() as session:
            with pytest.raises(ForbiddenError):
                await current_principal(
                    _request(factory, token, method=method), Response(), session
                )

    @pytest.mark.parametrize(
        "path",
        ["/v1/tenant", "/v1/documents/abc/file", "/v1/geo/aerodromes", "/v1/agent/sessions", "/"],
    )
    async def test_it_opens_nothing_off_the_allow_list(self, factory, path: str) -> None:
        """The agent already reads eighteen tables; «any GET» would add every
        document download. The list is the frontier."""
        assert path not in TURN_TOKEN_PATHS
        token = mint_studio_turn(_KEY, _principal(), session_id="s-1")
        async with factory() as session:
            with pytest.raises(ForbiddenError):
                await current_principal(_request(factory, token, path=path), Response(), session)

    async def test_the_allow_list_is_exactly_the_two_the_tool_reads(self) -> None:
        assert {"/v1/geo/weather", "/v1/geo/airspace"} == TURN_TOKEN_PATHS

    async def test_a_token_signed_with_another_key_is_refused(self, factory) -> None:
        token = mint_studio_turn("otra-clave", _principal(), session_id="s-1")
        async with factory() as session:
            with pytest.raises(AuthenticationError):
                await current_principal(_request(factory, token), Response(), session)

    async def test_an_expired_token_is_refused(self, factory) -> None:
        stale = turn_token.mint(
            _KEY,
            {"t": "t-turn", "u": "u-turn", "r": "member", "l": "es", "s": "s"},
            now=time.time() - turn_token.TURN_TOKEN_TTL_S - 5,
        )
        async with factory() as session:
            with pytest.raises(AuthenticationError):
                await current_principal(_request(factory, stale), Response(), session)

    async def test_a_tampered_payload_is_refused(self, factory) -> None:
        token = mint_studio_turn(_KEY, _principal(), session_id="s-1")
        _raw, signature = token.split(".", 1)
        other = turn_token.mint(
            _KEY, {"t": "t-otro", "u": "u-turn", "r": "owner", "l": "es", "s": "s"}
        )
        swapped = f"{other.split('.', 1)[0]}.{signature}"
        async with factory() as session:
            with pytest.raises(AuthenticationError):
                await current_principal(_request(factory, swapped), Response(), session)

    async def test_an_unknown_role_is_refused(self, factory) -> None:
        token = turn_token.mint(_KEY, {"t": "t", "u": "u", "r": "superuser", "l": "es", "s": "s"})
        async with factory() as session:
            with pytest.raises(AuthenticationError):
                await current_principal(_request(factory, token), Response(), session)

    async def test_with_no_key_configured_nothing_opens(self, factory, monkeypatch) -> None:
        """The degraded state is «no sky», never «any string is a tenant»."""
        token = mint_studio_turn(_KEY, _principal(), session_id="s-1")
        monkeypatch.setattr(
            auth_mod, "get_settings", lambda: Settings(_env_file=None, agent_turn_secret="")
        )
        async with factory() as session:
            with pytest.raises(AuthenticationError):
                await current_principal(_request(factory, token), Response(), session)

    async def test_garbage_is_a_refusal_and_not_a_500(self, factory) -> None:
        for bad in (".", "a.b", "sin-punto", "x." + "y" * 43):
            async with factory() as session:
                with pytest.raises(AuthenticationError):
                    await current_principal(_request(factory, bad), Response(), session)
