# SPDX-License-Identifier: AGPL-3.0-or-later
"""Resolving a PLACE: the bias, the cache, the bucket, and what never travels.

Lane A of wave 91 (`docs/decisiones/agente-localizacion-dossier.md` §10.1). Every
test here drives the real `flight_requirements` tool over the real `httpx2`
client with a recording `MockTransport` underneath (`geo_harness.wire`), so what
is asserted is the request that LEFT and the response that was PARSED — never a
double of the tool.

The Google shape is `fixtures/google_geocode.json`; the route's response is
`fixtures/flight_requirements.json`, whose keys are exactly the model's.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx2
import pytest
import structlog
from agent_harness import OWNER_URL, a_deps, a_request, app_engine, collect
from geo_harness import (
    TEST_KEY,
    a_context,
    call,
    google_fixture,
    requirements_fixture,
    settings_with,
    to_api,
    to_google,
    wire,
)
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aerset_agent import engine as engine_module
from aerset_agent import geo
from aerset_agent.engine import stream_turn
from aerset_agent.tools import collecting_geocode_lookups
from aerset_domain.rate_limits import GEOCODE_AGENT_PER_TENANT


def _lines(captured: list[dict[str, Any]], event: str) -> list[dict[str, Any]]:
    return [line for line in captured if line.get("event") == event]


# ---------------------------------------------------------------------------
# The bias, and what a resolution hands the model
# ---------------------------------------------------------------------------


class TestTheRequestToGoogle:
    async def test_the_measured_bias_travels_on_every_call(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`region=es` — a BIAS, not a restriction. Without it «santander»
        returned zero results (measured in `apps/web/.../geocode.ts`); with it
        «Lisboa» still resolves in Portugal. The parameter is asserted on the
        wire, not on a constant."""
        seen = wire(monkeypatch, google=google_fixture("santander"), api=requirements_fixture())

        out = await call(a_context(), environment="URBAN", place="santander")

        [request] = to_google(seen)
        assert request.url.path == "/maps/api/geocode/json"
        assert request.url.params["address"] == "santander"
        assert request.url.params["region"] == geo.REGION_BIAS == "es"
        assert request.url.params["key"] == TEST_KEY
        # No restriction, ever: `components=country:ES` is the shape geocode.ts
        # rejected because it turned «Lisboa» into a box that finds nothing.
        assert "components" not in request.url.params
        assert out["place"]["formatted_address"] == "Santander, Cantabria, España"
        assert out["place"]["country"] == "ES"
        assert out["place"]["cached"] is False

    async def test_the_resolved_point_is_what_the_api_is_asked_about(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = wire(monkeypatch, google=google_fixture("santander"), api=requirements_fixture())

        out = await call(a_context(), environment="URBAN", place="santander")

        [request] = to_api(seen)
        assert float(request.url.params["lat"]) == pytest.approx(43.4623057)
        assert float(request.url.params["lon"]) == pytest.approx(-3.8099803)
        assert out["available"] is True
        assert out["requirements"]  # the engine's, whole — see the tool suite

    async def test_a_partial_match_is_reported_and_not_hidden(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Google saying «I matched something close» is a fact the model must be
        able to name to the person; it is not folded into a clean answer."""
        wire(monkeypatch, google=google_fixture("partial"), api=requirements_fixture())

        out = await call(a_context(), environment="RURAL", place="lisboa centro")

        assert out["place"]["partial_match"] is True
        assert out["place"]["country"] == "PT"


class TestZeroAndSeveral:
    async def test_zero_results_is_not_resolved_and_carries_the_measured_hint(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`ZERO_RESULTS` is a legitimate, frequent answer and not an error; the
        hint is the sentence `/api/geocode` measured («Santander» alone did
        not resolve, «Santander, España» did). And NOTHING is evaluated."""
        seen = wire(monkeypatch, google=google_fixture("zero"), api=requirements_fixture())

        out = await call(a_context(), environment="RURAL", place="xyzzy nowhere")

        assert out["resolved"] is False
        assert out["reason"] == "not_found"
        assert "provincia o el país" in out["hint"]
        assert "requirements" not in out
        assert to_api(seen) == []

    async def test_two_candidates_is_ambiguous_and_nothing_is_evaluated(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Probe 8 of the dossier («La Concha»): the tool NEVER picks. It hands
        the list back with `ambiguous: true` so the assistant asks which, and
        the API is not called — a point chosen in silence is the failure this
        tool cannot recover from."""
        seen = wire(monkeypatch, google=google_fixture("la_concha"), api=requirements_fixture())

        out = await call(a_context(), environment="COASTAL", place="La Concha")

        assert out["ambiguous"] is True
        assert out["resolved"] is False
        assert [c["formatted_address"] for c in out["candidates"]] == [
            "Playa de la Concha, San Sebastián, Gipuzkoa, España",
            "Playa de la Concha, El Puerto de Santa María, Cádiz, España",
        ]
        assert "requirements" not in out
        assert to_api(seen) == []

    def test_parse_caps_at_five_and_dedupes_nothing_on_its_own(self) -> None:
        """`parse` is pure: up to `MAX_CANDIDATES`, in Google's order, and it
        keeps duplicates — deciding that two identical addresses are one
        candidate is the tool's job, where the decision can be read."""
        one = google_fixture("santander")["results"][0]
        payload = {"status": "OK", "results": [one] * 7}

        candidates = geo.parse(payload)

        assert len(candidates) == geo.MAX_CANDIDATES == 5
        assert all(c.formatted_address == "Santander, Cantabria, España" for c in candidates)

    async def test_identical_addresses_collapse_to_one_and_evaluate(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        one = google_fixture("santander")["results"][0]
        wire(
            monkeypatch,
            google={"status": "OK", "results": [one, one]},
            api=requirements_fixture(),
        )

        out = await call(a_context(), environment="URBAN", place="santander")

        assert out["available"] is True
        assert out["place"]["formatted_address"] == "Santander, Cantabria, España"


# ---------------------------------------------------------------------------
# The cache: no request, no bucket, reported as cached
# ---------------------------------------------------------------------------


class TestTheCache:
    async def test_a_second_call_makes_no_request_and_is_reported_cached(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Same folded name — case and whitespace do not make a second question.
        The second resolution costs no request to Google, appends a
        `GeocodeCall` flagged `cached=True` (the biller writes NO row for it) and
        writes NO `agent_geocode_lookup` line: that line counts PAID calls."""
        seen = wire(monkeypatch, google=google_fixture("santander"), api=requirements_fixture())

        with structlog.testing.capture_logs() as lines, collecting_geocode_lookups() as reported:
            first = await call(a_context(), environment="URBAN", place="Santander")
            second = await call(a_context(), environment="URBAN", place="  santander ")

        assert len(to_google(seen)) == 1
        assert first["place"]["cached"] is False
        assert second["place"]["cached"] is True
        assert reported == [
            {"query_chars": 9, "results": 1, "cached": False},
            {"query_chars": 9, "results": 1, "cached": True},
        ]
        assert len(_lines(lines, "agent_geocode_lookup")) == 1

    async def test_a_cached_miss_is_a_cached_miss(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """«No such place» costs the same call as a found one, so it is cached
        too: asking Google the same misspelling twice is the exact spend this
        exists to avoid."""
        seen = wire(monkeypatch, google=google_fixture("zero"), api=requirements_fixture())

        await call(a_context(), environment="RURAL", place="xyzzy")
        out = await call(a_context(), environment="RURAL", place="xyzzy")

        assert len(to_google(seen)) == 1
        assert out["reason"] == "not_found"

    def test_the_cache_expires_and_evicts(self) -> None:
        clock = {"now": 0.0}
        cache = geo._Cache(entries=2, ttl_s=10, clock=lambda: clock["now"])
        one = geo.parse(google_fixture("santander"))

        cache.put("a", one)
        cache.put("b", one)
        cache.put("c", one)  # evicts «a», the least recently used
        assert cache.get("a") is None
        assert cache.get("b") == one
        clock["now"] = 11.0
        assert cache.get("b") is None, "past the TTL a hit is not a hit"


# ---------------------------------------------------------------------------
# The bucket: degrade past the cap, let through when unreadable
# ---------------------------------------------------------------------------


class TestTheBucket:
    async def test_an_unreadable_counter_lets_the_call_through(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A `FakeSession` has no `bind`: that is the «database blinked» path,
        and the light protects the bill, not the data — the call goes through,
        with `rate_limit_inalcanzable` on the log so it is blind but not silent."""
        seen = wire(monkeypatch, google=google_fixture("santander"), api=requirements_fixture())

        with structlog.testing.capture_logs() as lines:
            out = await call(a_context(), environment="URBAN", place="santander")

        assert out["available"] is True
        assert len(to_google(seen)) == 1
        assert len(_lines(lines, "rate_limit_inalcanzable")) == 1

    async def test_an_exhausted_bucket_degrades_and_names_the_wait(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Against the REAL traffic light (migration 0080's window function) and
        the real statement `hit_limit` copies from the API. The cap DEGRADES:
        past it the tool says it could not resolve the place, with the seconds
        left on the window, and the assistant asks for coordinates. Nothing is
        bought, nothing is reported. Skips without a database."""
        engine = await app_engine()
        tenant = f"geo-probe-{uuid.uuid4().hex[:10]}"
        bucket = f"{GEOCODE_AGENT_PER_TENANT.prefix}{tenant}"
        session = async_sessionmaker(engine, expire_on_commit=False)()
        try:
            for _ in range(GEOCODE_AGENT_PER_TENANT.limit):
                mark = await geo.hit_the_geocode_cap(session, tenant)
                assert mark.hits is not None and not mark.exceeded
            seen = wire(monkeypatch, google=google_fixture("santander"), api=requirements_fixture())

            with collecting_geocode_lookups() as reported:
                out = await call(
                    a_context(session, tenant_id=tenant), environment="URBAN", place="santander"
                )

            assert out == {
                "resolved": False,
                "reason": "rate_limited",
                "retry_after_s": out["retry_after_s"],
            }
            assert 0 < out["retry_after_s"] <= GEOCODE_AGENT_PER_TENANT.window_s
            assert to_google(seen) == [], "past the cap no request may leave the pod"
            assert reported == []
        finally:
            await session.close()
            await engine.dispose()
            # The bucket is this test's and it is named by it: the app role
            # holds no DELETE on `rate_limit` since 0098, so the owner removes it.
            owner = create_async_engine(OWNER_URL)
            try:
                async with owner.begin() as conn:
                    await conn.execute(
                        text("DELETE FROM rate_limit WHERE bucket = :b"), {"b": bucket}
                    )
            finally:
                await owner.dispose()

    async def test_a_spent_monthly_allowance_degrades_and_buys_nothing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """#612, D7: the API says how many paid geocodings the studio has left this month.
        With none left the tool asks for coordinates, and no request leaves the pod."""
        seen = wire(monkeypatch, google=google_fixture("santander"), api=requirements_fixture())

        with collecting_geocode_lookups() as reported:
            out = await call(a_context(geocodes_left=0), environment="URBAN", place="santander")

        assert out["resolved"] is False
        assert out["reason"] == "rate_limited"
        assert out["limit"] == "monthly"
        assert to_google(seen) == []
        assert reported == []

    async def test_the_allowance_is_spent_inside_the_turn_too(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The number is a photograph taken as the turn starts, so the calls the turn
        itself makes count against it: with one left, the second PAID call degrades."""
        seen = wire(monkeypatch, google=google_fixture("santander"), api=requirements_fixture())

        with collecting_geocode_lookups():
            ctx = a_context(geocodes_left=1)
            first = await call(ctx, environment="URBAN", place="santander")
            second = await call(ctx, environment="URBAN", place="otro sitio distinto")

        assert first["available"] is True
        assert second["reason"] == "rate_limited"
        assert len(to_google(seen)) == 1

    async def test_no_ceiling_is_the_behaviour_it_always_was(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = wire(monkeypatch, google=google_fixture("santander"), api=requirements_fixture())

        with collecting_geocode_lookups():
            out = await call(a_context(geocodes_left=None), environment="URBAN", place="santander")

        assert out["available"] is True
        assert len(to_google(seen)) == 1

    def test_the_enforcer_calls_hit_limit_with_the_registry_constant(self) -> None:
        """The guard in `test_rate_limits.py` looks for `hit_limit(...)` by name
        with a NAME (never a figure) as the limit; this is the same property
        read from the function itself, so the wrapper cannot drift to a copy."""
        import inspect

        source = inspect.getsource(geo.hit_the_geocode_cap)
        assert "hit_limit(source, GEOCODE_AGENT_PER_TENANT, tenant_id)" in source
        assert GEOCODE_AGENT_PER_TENANT.al_llegar == "degrada"
        assert GEOCODE_AGENT_PER_TENANT.key == "tenant"


# ---------------------------------------------------------------------------
# No key, a refused key, and what never reaches a log line
# ---------------------------------------------------------------------------


class TestWithoutAKey:
    async def test_it_is_unavailable_and_logs_exactly_one_error_line(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No key is a legitimate, degraded state: `geocoding_unavailable`, no
        request, nothing reported (nothing was bought, nothing cached) — and ONE
        error line per process, the `_warn_once` latch of `tracing.py`, so a
        pod without the key does not write at the rate of the questions."""
        seen = wire(
            monkeypatch,
            google=google_fixture("santander"),
            api=requirements_fixture(),
            settings=settings_with(google_geocoding_api_key=""),
        )

        with structlog.testing.capture_logs() as lines, collecting_geocode_lookups() as reported:
            first = await call(a_context(), environment="URBAN", place="santander")
            second = await call(a_context(), environment="URBAN", place="bilbao")

        assert first == {"resolved": False, "reason": "geocoding_unavailable"}
        assert second == first
        assert seen == []
        assert reported == []
        missing = _lines(lines, "agent_geocode_key_missing")
        assert len(missing) == 1
        assert missing[0]["log_level"] == "error"

    async def test_coordinates_still_work_without_a_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The way out the prompt names: coordinates in hand geocode nothing."""
        seen = wire(
            monkeypatch,
            api=requirements_fixture(),
            settings=settings_with(google_geocoding_api_key=""),
        )

        out = await call(a_context(), environment="URBAN", lat=43.4718, lon=-3.7998)

        assert out["available"] is True
        assert to_google(seen) == []


class TestARefusedOrFailedCall:
    async def test_a_status_google_refuses_degrades_and_is_still_reported(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`REQUEST_DENIED` is the vendor's word, kept for the log. The request
        LEFT the pod, so it is reported (paid whether or not an answer came,
        `GEOCODE_LOOKUP`'s rule) with zero results; the answer to the model is a
        degradation it can read, never a requirements list from nothing."""
        seen = wire(monkeypatch, google=google_fixture("denied"), api=requirements_fixture())

        with structlog.testing.capture_logs() as lines, collecting_geocode_lookups() as reported:
            out = await call(a_context(), environment="URBAN", place="santander")

        assert out == {"resolved": False, "reason": "geocoding_failed", "status": "REQUEST_DENIED"}
        assert len(to_google(seen)) == 1
        assert to_api(seen) == []
        assert reported == [{"query_chars": 9, "results": 0, "cached": False}]
        [failed] = _lines(lines, "agent_geocode_failed")
        assert failed["status"] == "REQUEST_DENIED"

    async def test_a_transport_failure_never_logs_the_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An httpx2 exception's `str()` carries the URL, and the URL carries the
        key. The tool logs the exception's TYPE and nothing else — asserted over
        every captured line, serialised, so a field added later cannot leak it."""

        def boom(request: httpx2.Request) -> httpx2.Response:
            raise httpx2.ReadTimeout("read timed out", request=request)

        wire(monkeypatch, google=boom, api=requirements_fixture())

        with structlog.testing.capture_logs() as lines:
            out = await call(a_context(), environment="URBAN", place="santander")

        assert out["reason"] == "geocoding_failed"
        assert out["status"] == "ReadTimeout"
        assert TEST_KEY not in json.dumps(lines, default=str)
        assert "santander" not in json.dumps(
            [line for line in lines if line.get("event", "").startswith("agent_geocode")],
            default=str,
        ), "the query is a person's words and does not reach the log"


# ---------------------------------------------------------------------------
# What travels in the GeocodeCall, and on the TurnEvent
# ---------------------------------------------------------------------------


class TestWhatIsReported:
    async def test_the_query_never_travels_in_the_geocode_call(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`GeocodeCall` is `{query_chars, results, cached}` and nothing else. The
        frame reaches the API's log; what the biller needs is that a call
        happened, not what was typed."""
        wire(monkeypatch, google=google_fixture("santander"), api=requirements_fixture())
        place = "Casino de Santander"

        with collecting_geocode_lookups() as reported:
            await call(a_context(), environment="URBAN", place=place)

        [entry] = reported
        assert set(entry) == {"query_chars", "results", "cached"}
        assert entry == {"query_chars": len(place), "results": 1, "cached": False}
        assert place.casefold() not in json.dumps(entry).casefold()

    async def test_the_log_line_carries_the_tenant_and_never_the_query(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        wire(monkeypatch, google=google_fixture("santander"), api=requirements_fixture())

        with structlog.testing.capture_logs() as lines:
            await call(a_context(), environment="URBAN", place="Casino de Santander")

        [line] = _lines(lines, "agent_geocode_lookup")
        assert line["tenant"] == "dev-tenant"
        assert line["results"] == 1
        assert line["cached"] is False
        assert line["query_chars"] == len("Casino de Santander")
        assert "Casino" not in json.dumps(line, default=str)

    async def test_a_turn_that_resolved_a_place_reports_it_on_the_turn_event(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The engine emits `geocoding=` on the `turn`: one entry per resolution,
        the same split as `embedding` — the agent REPORTS, the API bills."""
        wire(monkeypatch, google=google_fixture("santander"), api=requirements_fixture())

        def _rounds(messages: list[ModelMessage]) -> int:
            return sum(1 for m in messages if isinstance(m, ModelResponse))

        async def one_place_then_answers(messages: list[ModelMessage], info: AgentInfo):
            if _rounds(messages) == 0:
                yield {
                    0: DeltaToolCall(
                        name="flight_requirements",
                        json_args='{"environment": "URBAN", "place": "santander"}',
                    )
                }
            else:
                yield "El catálogo exige la comunicación al Ministerio del Interior."

        model = FunctionModel(stream_function=one_place_then_answers, model_name="m")
        monkeypatch.setattr(engine_module, "build_model", lambda *a, **k: model)

        turn = (await collect(stream_turn(a_request(), a_deps())))[-1]

        assert turn["type"] == "turn"
        assert turn["geocoding"] == [{"query_chars": 9, "results": 1, "cached": False}]

    async def test_a_turn_with_no_place_reports_an_empty_list(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def answers(messages: list[ModelMessage], info: AgentInfo):
            yield "El régimen que aplica es A3; lo exige AESA."

        model = FunctionModel(stream_function=answers, model_name="m")
        monkeypatch.setattr(engine_module, "build_model", lambda *a, **k: model)

        turn = (await collect(stream_turn(a_request(), a_deps())))[-1]

        assert turn["geocoding"] == []
