# SPDX-License-Identifier: AGPL-3.0-or-later
"""The wiring the two `flight_requirements` suites share, in a module of its OWN name.

Same reason as `agent_harness.py`: `apps/agent/tests` is not a package, so a
helper has to live under a basename nothing else in the full run claims.

## Real transports, never doubles of the tool

Both suites drive the REAL tool through the REAL `httpx2.AsyncClient`, with an
`httpx2.MockTransport` at the bottom — httpx2's own transport, so what is
exercised is the request the tool composes (path, query string, timeouts) and
the response it parses, not a stand-in for either. The handler dispatches by
HOST, because one turn may talk to two servers: Google's geocoder and our own
API. Every request is recorded in `seen`, which is how a test asserts what went
ON THE WIRE — the parameter names and the values — and, just as important, what
did NOT go: «with `lat`/`lon` Google is never called» is an assertion about an
absence, and only a recording transport can make it.

## The two seams the tool exposes, and why they are the only ones

`tools._settings` (the key and the API URL, from `Settings` and nothing else)
and `tools._http_client` (the client, so a test can hand it a transport). The
bucket is NOT a seam on purpose: it is the real `hit_limit` against whatever
session the test provides — a `FakeSession` has no `bind`, which is the
«counter unreadable → let through» path, and a real engine is the real counter.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2
import pytest
from agent_harness import a_deps
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

from aerset_agent import tools as tools_module
from aerset_agent.config import Settings

FIXTURES = Path(__file__).parent / "fixtures"

#: The host the test settings point the API at. A hostname that resolves nowhere,
#: so a test whose transport is not mounted fails with a connection error instead
#: of reaching a laptop's real API by accident.
API_HOST = "api.test"
API_URL = f"http://{API_HOST}"
GOOGLE_HOST = "maps.googleapis.com"

#: A key that is obviously not a key. What matters is that the tests can assert it
#: never reaches a log line, so it has to be a string that would be recognisable
#: there.
TEST_KEY = "AIza-test-key-never-logged"


def google_fixture(case: str) -> dict[str, Any]:
    """One recorded shape of the Geocoding API, by case name (see the JSON)."""
    return json.loads((FIXTURES / "google_geocode.json").read_text(encoding="utf-8"))[case]


def requirements_fixture() -> dict[str, Any]:
    """The route's response, RECORDED verbatim from the real route by lane B.

    `fixtures/flight_requirements.json` is not this lane's to write: lane B owns
    the cable, recorded it from `GET /v1/public/regulation/requirements`
    (Santander, `environment=URBAN`, 2026-09-17) and a test in `apps/api`
    crosses it with `FlightRequirements` by key EQUALITY — a fixture written to
    the reader's shape is the `battery-health.ts` incident, and that cross is
    what catches it. These suites read it as-is and assert on what it carries.
    """
    return json.loads((FIXTURES / "flight_requirements.json").read_text(encoding="utf-8"))


def settings_with(**overrides: Any) -> Settings:
    """A `Settings` that reads NO `.env`: the key comes from the test or nowhere."""
    fields: dict[str, Any] = {"google_geocoding_api_key": TEST_KEY, "api_url": API_URL}
    fields.update(overrides)
    return Settings(_env_file=None, **fields)


def airspace_fixture() -> dict[str, Any]:
    """`GET /v1/geo/airspace`, RECORDED from the real route (2026-09-18, Santander,
    `height_m=80`, ENAIRE answering for real). Crossed against `AirspaceLookup`
    by `apps/api/tests/test_agent_fixtures.py`."""
    return json.loads((FIXTURES / "airspace.json").read_text(encoding="utf-8"))


def weather_fixture() -> dict[str, Any]:
    """`GET /v1/geo/weather`, recorded the same day for the same point on a FREE
    plan (seven days, 48 hours). Crossed against `WeatherForecast` over there."""
    return json.loads((FIXTURES / "weather.json").read_text(encoding="utf-8"))


def wire(
    monkeypatch: pytest.MonkeyPatch,
    *,
    google: dict[str, Any] | Callable[[httpx2.Request], httpx2.Response] | None = None,
    api: dict[str, Any] | Callable[[httpx2.Request], httpx2.Response] | None = None,
    api_status: int = 200,
    airspace: dict[str, Any] | Callable[[httpx2.Request], httpx2.Response] | None = None,
    weather: dict[str, Any] | Callable[[httpx2.Request], httpx2.Response] | None = None,
    inventory: list[dict[str, Any]] | None = None,
    settings: Settings | None = None,
) -> list[httpx2.Request]:
    """Mount a recording transport behind the tool and return what it sees.

    `google` and `api` are either a JSON body or a handler of their own (for a
    test that needs the transport to RAISE, e.g. a timeout). `None` means «this
    host must not be reached»: a request to it is answered 599 and recorded, so
    the assertion «Google was never called» is checked on `seen` rather than on
    a crash inside the tool that its own `except` would have swallowed.

    Since 2026-09-18 the API host answers THREE paths — the requirements route
    (`api`), and the two the turn token opens (`airspace`, `weather`), dispatched
    by path — and `inventory` is what the tenant's `equipment` holds (empty by
    default: a `FakeSession` reads no row, and the tool now asks for the
    aircraft before evaluating).
    """
    seen: list[httpx2.Request] = []
    resolved = settings or settings_with()
    monkeypatch.setattr(tools_module, "_settings", lambda: resolved)

    async def owned(_session: Any, _tenant: str) -> list[dict[str, Any]]:
        return list(inventory or [])

    monkeypatch.setattr(tools_module, "_inventory_aircraft", owned)

    def answer(
        body: dict[str, Any] | Callable[[httpx2.Request], httpx2.Response] | None,
        request: httpx2.Request,
        status: int,
    ) -> httpx2.Response:
        if body is None:
            return httpx2.Response(599, json={"error": "this host must not be reached"})
        if callable(body):
            return body(request)
        return httpx2.Response(status, json=body)

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        if request.url.host == GOOGLE_HOST:
            return answer(google, request, 200)
        if request.url.host == API_HOST:
            if request.url.path == tools_module.AIRSPACE_PATH:
                return answer(airspace, request, 200)
            if request.url.path == tools_module.WEATHER_PATH:
                return answer(weather, request, 200)
            return answer(api, request, api_status)
        return httpx2.Response(599, json={"error": f"unexpected host {request.url.host}"})

    def client(timeout: httpx2.Timeout) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=httpx2.MockTransport(handler), timeout=timeout)

    monkeypatch.setattr(tools_module, "_http_client", client)
    return seen


def a_context(session: Any = None, **overrides: Any) -> RunContext[Any]:
    """A REAL `RunContext` over the harness deps, the way `test_agent_tools` builds one."""
    return RunContext(deps=a_deps(session, **overrides), model=TestModel(), usage=RunUsage())


async def call(ctx: RunContext[Any], **kwargs: Any) -> dict[str, Any]:
    """Call the real `flight_requirements` and hand back what the MODEL would read."""
    tool = tools_module.knowledge_tools.tools["flight_requirements"]
    result = await tool.function(ctx, **kwargs)
    return result.return_value


def to_google(seen: list[httpx2.Request]) -> list[httpx2.Request]:
    return [r for r in seen if r.url.host == GOOGLE_HOST]


def to_api(seen: list[httpx2.Request]) -> list[httpx2.Request]:
    """The requests to the REQUIREMENTS route: the sky's two have helpers of their own."""
    return [
        r
        for r in seen
        if r.url.host == API_HOST
        and r.url.path not in (tools_module.AIRSPACE_PATH, tools_module.WEATHER_PATH)
    ]


def to_sky(seen: list[httpx2.Request]) -> list[httpx2.Request]:
    return [
        r
        for r in seen
        if r.url.host == API_HOST
        and r.url.path in (tools_module.AIRSPACE_PATH, tools_module.WEATHER_PATH)
    ]
