# SPDX-License-Identifier: AGPL-3.0-or-later
"""`flight_requirements`: what it asks the API, what it hands back WHOLE, and what it refuses.

Lane A of wave 91 (`docs/decisiones/agente-localizacion-dossier.md` §10.1). The
resolution of a NAME is `test_geocoding.py`; this file is the other entry
(`lat`/`lon`), the request to `GET /v1/public/regulation/requirements`, the
aircraft lookup, and the shape of the answer.

Real `httpx2` client over a recording `MockTransport` (`geo_harness.wire`); the
route's response is lane B's recording (`fixtures/flight_requirements.json`,
Santander, `environment=URBAN`), read as-is.
"""

from __future__ import annotations

import inspect
from typing import Any

import httpx2
import pytest
from agent_harness import app_engine
from geo_harness import (
    a_context,
    airspace_fixture,
    call,
    google_fixture,
    requirements_fixture,
    to_api,
    to_google,
    to_sky,
    weather_fixture,
    wire,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_agent import tools as tools_module
from aerset_agent.tools import (
    AIRSPACE_PATH,
    ENVIRONMENTS,
    FORBIDDEN_TOOL_ARGS,
    NOT_REACHED,
    REQUIREMENTS_PATH,
    TERRAIN_NOT_REACHED,
    TURN_TOKEN_HEADER,
    WEATHER_PATH,
    knowledge_tools,
)
from aerset_domain.enums import Environment

#: A point in Santander, the owner's capture. Any coordinates would do: what the
#: tests assert is that THESE travel, untouched, and that Google is not asked.
LAT, LON = 43.4623, -3.81


def _models(rows: list[dict[str, Any]]):
    """A catalogue that answers `rows`: substitutes the one helper both
    `drone_specs` and the tool share, never the tool."""

    async def catalogue(_session: Any, _query: str) -> list[dict[str, Any]]:
        return rows

    return catalogue


def _row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "brand": "DJI",
        "model": "Mini 3 Pro",
        "category": "DRONE_STAB",
        "weight_g": 249,
        "max_wind_ms": 10.7,
        "temp_min_c": -10,
        "temp_max_c": 40,
        "eas_class": "C0",
        "ip_rating": None,
        "source_url": "https://www.dji.com/global/mini-3-pro/specs",
    }
    row.update(overrides)
    return row


# ---------------------------------------------------------------------------
# The coordinate entry, and the wire
# ---------------------------------------------------------------------------


class TestWithCoordinates:
    async def test_google_is_never_called(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Probe 10 of the dossier: coordinates in hand pay no geocoding. The
        transport records every host, so this is an absence measured on the
        wire and not a crash the tool's own `except` could have hidden."""
        seen = wire(monkeypatch, google=google_fixture("santander"), api=requirements_fixture())

        out = await call(a_context(), environment="URBAN", lat=LAT, lon=LON)

        assert to_google(seen) == []
        assert len(to_api(seen)) == 1
        assert out["available"] is True
        assert "place" not in out, "nothing was geocoded, so nothing says it was"

    async def test_the_request_carries_exactly_the_parameters(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every argument the model gave, under the route's own names, and not
        one more: FastAPI ignores an unknown parameter and uses the default, so
        a mistranslation here is silent (the MCP's own lesson). `night` goes as
        the word its bool parser accepts, never `str(True)`."""
        seen = wire(monkeypatch, api=requirements_fixture())
        monkeypatch.setattr(tools_module, "_catalogue_models", _models([_row()]))

        await call(
            a_context(),
            environment="urban",
            lat=LAT,
            lon=LON,
            night=True,
            date="2026-09-26",
            drone_model="Mini 3 Pro",
        )

        [request] = to_api(seen)
        assert request.method == "GET"
        assert request.url.path == REQUIREMENTS_PATH == "/v1/public/regulation/requirements"
        assert dict(request.url.params) == {
            "lat": str(LAT),
            "lon": str(LON),
            "environment": "URBAN",
            "night": "true",
            "date": "2026-09-26",
            "drone_weight_g": "249",
            "class_marking": "C0",
        }

    async def test_the_defaults_send_the_minimum(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """No date, no aircraft, not night: the route decides its own defaults
        (today, unknown weight kept applicable, `RURAL` is NOT sent because the
        tool has no default for it)."""
        seen = wire(monkeypatch, api=requirements_fixture())

        await call(a_context(), environment="RURAL", lat=LAT, lon=LON)

        [request] = to_api(seen)
        assert dict(request.url.params) == {
            "lat": str(LAT),
            "lon": str(LON),
            "environment": "RURAL",
            "night": "false",
        }

    async def test_the_client_has_the_agreed_timeouts(self) -> None:
        """5 s to connect, 15 s to read (dossier §10.1): the route's own ENAIRE
        budget is 10 s, so 15 leaves it whole and a margin."""
        assert tools_module.API_TIMEOUT.connect == 5.0
        assert tools_module.API_TIMEOUT.read == 15.0


class TestTheAnswerTravelsWhole:
    async def test_the_json_is_returned_entire_plus_available(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Nothing is trimmed: `not_covered`, `zones_available`,
        `protected_available`, `judged_at_height_m`, `attribution`, `viewer_url`
        and `disclaimer` are what makes the answer auditable, and the prompt
        tells the model to say them."""
        fixture = requirements_fixture()
        wire(monkeypatch, api=fixture)

        out = await call(a_context(), environment="URBAN", lat=LAT, lon=LON)

        for key, value in fixture.items():
            assert out[key] == value, key
        assert out["available"] is True
        assert out["not_reached"] == list(NOT_REACHED)
        assert set(out) == set(fixture) | {"available", "not_reached"}

    async def test_the_engines_requirements_carry_their_provenance(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """F6 in the payload: each requirement with its authority, days, source
        and review date — and the verified ABSENCE of a lead time as its own
        fact (`lead_time_verified` beside a `lead_time_days` the model must not
        read as «no information»). Read off lane B's recording, not invented."""
        wire(monkeypatch, api=requirements_fixture())

        out = await call(a_context(), environment="URBAN", lat=LAT, lon=LON)

        by_code = {r["code"]: r for r in out["requirements"]}
        interior = by_code["URBAN_INTERIOR"]
        assert interior["authority"] == "Ministerio del Interior"
        assert interior["lead_time_days"] == 5
        assert interior["lead_time_verified"] is True
        assert interior["source_url"] and interior["reviewed_at"]
        for requirement in out["requirements"]:
            assert {
                "code",
                "authority",
                "lead_time_days",
                "lead_time_verified",
                "source_url",
                "reviewed_at",
            } <= set(requirement)


class TestWhenTheApiDoesNotAnswer:
    async def test_a_5xx_is_available_false_and_never_an_empty_list(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """«Could not ask» is not «nothing applies». A 502 comes back as
        `available: false` with the status named, and the key `requirements`
        does not exist — an empty list there would read as a clean verdict."""
        wire(monkeypatch, api={"detail": "bad gateway"}, api_status=502)

        out = await call(a_context(), environment="URBAN", lat=LAT, lon=LON)

        assert out["available"] is False
        assert out["reason"] == "api_502"
        assert "requirements" not in out

    async def test_a_timeout_is_api_unreachable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def boom(request: httpx2.Request) -> httpx2.Response:
            raise httpx2.ReadTimeout("read timed out", request=request)

        wire(monkeypatch, api=boom)

        out = await call(a_context(), environment="URBAN", lat=LAT, lon=LON)

        assert out == {"available": False, "reason": "api_unreachable"}

    async def test_a_4xx_carries_the_detail_for_the_model_to_fix(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A 422 is the model's to correct (a coordinate off the planet is the
        route's own range check); the detail is data it can read."""
        wire(
            monkeypatch, api={"detail": [{"loc": ["query", "lat"], "msg": "le 90"}]}, api_status=422
        )

        out = await call(a_context(), environment="URBAN", lat=LAT, lon=LON)

        assert out["available"] is False
        assert out["reason"] == "api_422"
        assert "le 90" in out["detail"]
        assert "requirements" not in out


# ---------------------------------------------------------------------------
# The aircraft
# ---------------------------------------------------------------------------


class TestDroneModel:
    async def test_it_resolves_weight_and_class_from_one_matching_row(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = wire(monkeypatch, api=requirements_fixture())
        monkeypatch.setattr(tools_module, "_catalogue_models", _models([_row()]))

        out = await call(
            a_context(), environment="URBAN", lat=LAT, lon=LON, drone_model="mini 3 pro"
        )

        [request] = to_api(seen)
        assert request.url.params["drone_weight_g"] == "249"
        assert request.url.params["class_marking"] == "C0"
        assert out["drone"] == {
            "matched": True,
            "brand": "DJI",
            "model": "Mini 3 Pro",
            "weight_g": 249,
            "class_marking": "C0",
            # The maker's wind limit rides along since 2026-09-18: the weather
            # verdict of the day is read against it.
            "max_wind_ms": 10.7,
        }

    async def test_legacy_only_if_the_row_says_so(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The catalogue stores NULL for an unmarked aircraft and NULL is not a
        class marking: nothing is sent, the route treats the class as unknown
        and fails towards the restrictive side. `LEGACY` travels only when the
        row literally carries it."""
        seen = wire(monkeypatch, api=requirements_fixture())
        monkeypatch.setattr(tools_module, "_catalogue_models", _models([_row(eas_class=None)]))
        await call(a_context(), environment="RURAL", lat=LAT, lon=LON, drone_model="Mini 3 Pro")
        assert "class_marking" not in to_api(seen)[-1].url.params
        assert to_api(seen)[-1].url.params["drone_weight_g"] == "249"

        monkeypatch.setattr(tools_module, "_catalogue_models", _models([_row(eas_class="LEGACY")]))
        await call(a_context(), environment="RURAL", lat=LAT, lon=LON, drone_model="Mini 3 Pro")
        assert to_api(seen)[-1].url.params["class_marking"] == "LEGACY"

    async def test_an_exact_model_name_wins_over_a_substring(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """«Mini 3» is a row of its own and a substring of «Mini 3 Pro»: the
        exact match is the aircraft, not an ambiguity."""
        seen = wire(monkeypatch, api=requirements_fixture())
        rows = [_row(model="Mini 3", weight_g=248, eas_class=None), _row(model="Mini 3 Pro")]
        monkeypatch.setattr(tools_module, "_catalogue_models", _models(rows))

        out = await call(a_context(), environment="RURAL", lat=LAT, lon=LON, drone_model="mini 3")

        assert out["drone"]["model"] == "Mini 3"
        assert to_api(seen)[-1].url.params["drone_weight_g"] == "248"

    async def test_several_matches_evaluate_without_the_aircraft_and_say_so(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The tool NEVER picks. Without weight and class the engine keeps every
        weight-conditioned rule applicable (the route's own rule), which is the
        safe side, and the candidates go back so the assistant can ask."""
        seen = wire(monkeypatch, api=requirements_fixture())
        rows = [_row(model="Mavic 3"), _row(model="Mavic 3 Pro"), _row(model="Mavic 3 Classic")]
        monkeypatch.setattr(tools_module, "_catalogue_models", _models(rows))

        out = await call(a_context(), environment="RURAL", lat=LAT, lon=LON, drone_model="mavic")

        [request] = to_api(seen)
        assert "drone_weight_g" not in request.url.params
        assert "class_marking" not in request.url.params
        assert out["available"] is True
        assert out["drone"]["matched"] is False
        assert out["drone"]["candidates"] == [
            "DJI Mavic 3",
            "DJI Mavic 3 Pro",
            "DJI Mavic 3 Classic",
        ]

    async def test_no_match_evaluates_and_reports_an_empty_candidate_list(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        wire(monkeypatch, api=requirements_fixture())
        monkeypatch.setattr(tools_module, "_catalogue_models", _models([]))

        out = await call(a_context(), environment="RURAL", lat=LAT, lon=LON, drone_model="zzz")

        assert out["available"] is True
        assert out["drone"] == {
            "matched": False,
            "candidates": [],
            "note": "Sin aeronave: el motor mantiene aplicables las reglas por peso.",
        }

    async def test_drone_specs_and_the_tool_share_the_one_catalogue_query(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Factored, not copied: both go through `_catalogue_models`, so «which
        rows match a name» has one answer in a turn."""
        calls: list[str] = []

        async def spy(_session: Any, query: str) -> list[dict[str, Any]]:
            calls.append(query)
            return [_row()]

        monkeypatch.setattr(tools_module, "_catalogue_models", spy)
        wire(monkeypatch, api=requirements_fixture())

        specs = await knowledge_tools.tools["drone_specs"].function(a_context(), query="mini")
        await call(a_context(), environment="RURAL", lat=LAT, lon=LON, drone_model="mini")

        assert calls == ["mini", "mini"]
        assert specs["count"] == 1

    async def test_against_the_real_catalogue(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The helper's SQL against Postgres, with the application role: a real
        row's weight and class travel. Skips without a database."""
        engine = await app_engine()
        session = async_sessionmaker(engine, expire_on_commit=False)()
        try:
            row = (
                (
                    await session.execute(
                        text(
                            "SELECT brand, model, weight_g, eas_class FROM equipment_models "
                            "WHERE category IN ('DRONE_STAB', 'DRONE_FPV') AND eas_class IS NOT NULL "
                            "ORDER BY model LIMIT 1"
                        )
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                pytest.skip("no aircraft with a class marking in the local catalogue")
            seen = wire(monkeypatch, api=requirements_fixture())

            out = await call(
                a_context(session), environment="RURAL", lat=LAT, lon=LON, drone_model=row["model"]
            )

            [request] = to_api(seen)
            assert request.url.params["drone_weight_g"] == str(int(row["weight_g"]))
            assert request.url.params["class_marking"] == row["eas_class"]
            assert out["drone"]["matched"] is True
            assert out["drone"]["brand"] == row["brand"]
        finally:
            await session.close()
            await engine.dispose()


# ---------------------------------------------------------------------------
# What it refuses, and the signature
# ---------------------------------------------------------------------------


class TestRefusals:
    async def test_an_invalid_environment_is_a_refusal_naming_the_list(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = wire(monkeypatch, api=requirements_fixture())

        out = await call(a_context(), environment="CIUDAD", lat=LAT, lon=LON)

        assert "CIUDAD" in out["error"]
        assert out["valid_environments"] == list(ENVIRONMENTS)
        assert set(ENVIRONMENTS) == {member.value for member in Environment}
        assert seen == [], "a refusal costs no request"

    async def test_neither_place_nor_coordinates_is_a_refusal(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = wire(monkeypatch, api=requirements_fixture())

        out = await call(a_context(), environment="URBAN")

        assert out["resolved"] is False
        assert out["reason"] == "missing_place"
        assert seen == []

    async def test_a_malformed_date_is_a_refusal_before_any_request(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = wire(monkeypatch, api=requirements_fixture())

        out = await call(a_context(), environment="URBAN", lat=LAT, lon=LON, date="26/09/2026")

        assert "AAAA-MM-DD" in out["error"]
        assert seen == []

    def test_environment_has_no_default_in_the_signature_or_the_schema(self) -> None:
        """Dossier §5.2: the model supplies it or asks. A default here would be
        the tool deciding «urban» for somebody, which is what triggers the MIR."""
        tool = knowledge_tools.tools["flight_requirements"]
        parameter = inspect.signature(tool.function).parameters["environment"]
        assert parameter.default is inspect.Parameter.empty
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
        assert tool.tool_def.parameters_json_schema["required"] == ["environment"]

    def test_the_tool_takes_no_identity_argument(self) -> None:
        tool = knowledge_tools.tools["flight_requirements"]
        params = set(inspect.signature(tool.function).parameters) - {"ctx"}
        assert params == {
            "environment",
            "place",
            "lat",
            "lon",
            "night",
            "date",
            "drone_model",
            "height_m",
        }
        assert not params & FORBIDDEN_TOOL_ARGS
        published = set(tool.tool_def.parameters_json_schema["properties"])
        assert not published & FORBIDDEN_TOOL_ARGS

    def test_the_description_is_bilingual_and_names_the_boundary(self) -> None:
        """`description=` and not a docstring — what `test_no_promises.py`
        sweeps — naming the two entries, that `environment` is the asker's, and
        that the answer is what the catalogue DEMANDS and never a verdict."""
        tool = knowledge_tools.tools["flight_requirements"]
        description = tool.tool_def.description or ""
        assert tool.function.__doc__ is None
        assert " · " in description, "the Spanish half and the English half, like the MCP's"
        assert "`place`" in description and "`lat`/`lon`" in description
        assert "QUIEN PREGUNTA" in description and "ASKER" in description
        assert "EXIGE" in description and "DEMANDS" in description
        assert "nunca un veredicto" in description and "never a verdict" in description
        # And every parameter tells the model its shape (the `TOOL_DECLARATIONS`
        # discipline): `Field(description=…)`, swept as any other literal.
        properties = tool.tool_def.parameters_json_schema["properties"]
        assert all("description" in spec for spec in properties.values())
        assert "AAAA-MM-DD" in properties["date"]["description"]


# ---------------------------------------------------------------------------
# The aircraft comes from the INVENTORY (2026-09-18)
# ---------------------------------------------------------------------------


def _owned(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "brand": "DJI",
        "model": "Mini 3 Pro",
        "weight_g": 249,
        "eas_class": "C0",
        "max_wind_ms": 10.7,
        "status": "ACTIVE",
    }
    row.update(overrides)
    return row


class TestTheAircraftComesFromTheInventory:
    """The owner's rule: «se asume o nombra, pero se pregunta también». With ONE
    aircraft the tool evaluates for it and says so; with several it hands the
    list back; with none it behaves as before. Never silently."""

    async def test_one_aircraft_is_assumed_and_its_numbers_travel(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = wire(monkeypatch, api=requirements_fixture(), inventory=[_owned()])

        out = await call(a_context(), environment="URBAN", lat=LAT, lon=LON)

        [request] = to_api(seen)
        assert request.url.params["drone_weight_g"] == "249"
        assert request.url.params["class_marking"] == "C0"
        assert out["drone"]["matched"] is True
        assert out["drone"]["assumed_from_inventory"] is True
        assert out["drone"]["model"] == "Mini 3 Pro"
        assert out["drone"]["max_wind_ms"] == 10.7, "the weather verdict compares against it"
        assert "aircraft_candidates" not in out

    async def test_an_unmarked_unit_travels_as_LEGACY(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`equipment.eas_class` is the UNIT's answer (#232): `LEGACY` is what the
        route wants for an airframe whose owner never confirmed the label."""
        seen = wire(monkeypatch, api=requirements_fixture(), inventory=[_owned(eas_class="LEGACY")])
        await call(a_context(), environment="URBAN", lat=LAT, lon=LON)
        [request] = to_api(seen)
        assert request.url.params["class_marking"] == "LEGACY"

    async def test_several_aircraft_are_handed_back_and_none_is_picked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Choosing one in silence would evaluate the wrong regime for the other;
        the prompt asks which, with these names as the buttons."""
        seen = wire(
            monkeypatch,
            api=requirements_fixture(),
            inventory=[_owned(), _owned(model="Mavic 3 Pro", weight_g=958, eas_class="C2")],
        )

        out = await call(a_context(), environment="URBAN", lat=LAT, lon=LON)

        [request] = to_api(seen)
        assert "drone_weight_g" not in request.url.params
        assert "class_marking" not in request.url.params
        assert out["aircraft_candidates"] == ["DJI Mini 3 Pro", "DJI Mavic 3 Pro"]
        assert out["drone"]["matched"] is False

    async def test_a_named_aircraft_wins_over_the_inventory(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """«mi Mavic 3» names the aircraft: the catalogue answers and the
        inventory is not asked, whatever it holds."""
        seen = wire(
            monkeypatch,
            api=requirements_fixture(),
            inventory=[_owned(), _owned(model="Avata 2")],
        )
        monkeypatch.setattr(
            tools_module,
            "_catalogue_models",
            _models([_row(model="Mavic 3 Pro", weight_g=958, eas_class="C2")]),
        )

        out = await call(
            a_context(), environment="URBAN", lat=LAT, lon=LON, drone_model="Mavic 3 Pro"
        )

        [request] = to_api(seen)
        assert request.url.params["drone_weight_g"] == "958"
        assert out["drone"]["model"] == "Mavic 3 Pro"
        assert "assumed_from_inventory" not in out["drone"]
        assert "aircraft_candidates" not in out

    async def test_the_inventory_query_names_the_two_aircraft_categories_only(self) -> None:
        source = inspect.getsource(tools_module._inventory_aircraft)
        assert "category = ANY(:categories)" in source
        assert tools_module.AIRCRAFT_CATEGORIES == ("DRONE_FPV", "DRONE_STAB")


# ---------------------------------------------------------------------------
# The SKY over the point, with the turn token (2026-09-18)
# ---------------------------------------------------------------------------

TOKEN = "eyJ0.firma-de-prueba"
TODAY = "2026-09-18"


def _sky_context(**overrides: Any):
    return a_context(turn_token=TOKEN, **overrides)


class TestWithoutATurnTokenTheSkyIsNotAsked:
    async def test_no_token_means_no_sky_requests_and_no_sky_keys(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An API older than the token, or one with no key configured, sends
        none: the tool degrades to what it was and the answer carries neither
        `airspace` nor `weather` — the prompt reads that absence as «say nothing
        about the weather», which is the owner's rule."""
        seen = wire(
            monkeypatch,
            api=requirements_fixture(),
            airspace=airspace_fixture(),
            weather=weather_fixture(),
        )
        out = await call(a_context(), environment="URBAN", lat=LAT, lon=LON)
        assert to_sky(seen) == []
        assert "airspace" not in out and "weather" not in out
        assert out["not_reached"] == list(NOT_REACHED)


class TestWithATurnTokenTheSkyTravels:
    async def test_two_gets_with_the_token_in_the_header_and_the_date(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = wire(
            monkeypatch,
            api=requirements_fixture(),
            airspace=airspace_fixture(),
            weather=weather_fixture(),
        )

        await call(_sky_context(), environment="URBAN", lat=LAT, lon=LON, date=TODAY, height_m=80)

        sky = {r.url.path: r for r in to_sky(seen)}
        assert set(sky) == {AIRSPACE_PATH, WEATHER_PATH}
        for request in sky.values():
            assert request.method == "GET"
            assert request.headers[TURN_TOKEN_HEADER] == TOKEN
            assert "authorization" not in request.headers, "the token IS the credential"
            assert request.url.params["date"] == TODAY
            assert request.url.params["lat"] == str(LAT)
        assert sky[AIRSPACE_PATH].url.params["height_m"] == "80"
        # The weather at the SAME height since 2026-10-02: without it the forecast
        # carries no wind aloft and «¿qué viento hay a 80 m?» had nothing to read.
        assert sky[WEATHER_PATH].url.params["height_m"] == "80"
        # The requirements route judges the zones at the same height (2026-09-18):
        # a 60 m CTR floor stops demanding coordination for a 30 m flight.
        [requirements] = to_api(seen)
        assert requirements.url.params["height_m"] == "80"
        # And NOT the public requirements route: the token opens nothing else.
        assert TURN_TOKEN_HEADER not in requirements.headers

    async def test_the_airspace_is_trimmed_to_what_a_model_acts_on(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fixture = airspace_fixture()
        wire(
            monkeypatch,
            api=requirements_fixture(),
            airspace=fixture,
            weather=weather_fixture(),
        )

        out = await call(
            _sky_context(), environment="URBAN", lat=LAT, lon=LON, date=TODAY, height_m=80
        )

        sky = out["airspace"]
        assert sky["available"] is True
        assert sky["judged_at_height_m"] == 80
        assert sky["terrain_elevation_m"] == fixture["terrain_elevation_m"]
        assert len(sky["zones"]) == len(fixture["zones"])
        assert len(sky["notams"]) == len(fixture["notams"])
        zone = sky["zones"][0]
        assert {"name", "lower", "lower_reference", "upper", "applies_at_height", "message"} <= set(
            zone
        )
        assert "rings" not in zone, "geometry is bytes nobody draws"
        assert all(len(z["message"] or "") <= tools_module.ZONE_MESSAGE_CHARS for z in sky["zones"])
        notam = sky["notams"][0]
        assert {"notam_id", "valid_from", "valid_to", "applies", "text"} <= set(notam)
        assert all(len(n["text"] or "") <= tools_module.NOTAM_TEXT_CHARS for n in sky["notams"])
        assert sky["obstacles"]["total"] == fixture["obstacles"]["total"]
        # The AGL floors above the ground, which is what the prompt asks about
        # when no height was given: the recording has the CTR at 60 m AGL, the
        # aerodrome zone from the ground (left out) and a 60 m AMSL floor (left
        # out: not a height anybody can answer «below» to without the terrain).
        assert sky["floors_agl"] == [60.0]
        assert sky["viewer_url"] == fixture["viewer_url"]
        # The terrain WAS consulted: its line leaves `not_reached`, the other two stay.
        assert TERRAIN_NOT_REACHED not in out["not_reached"]
        assert len(out["not_reached"]) == len(NOT_REACHED) - 1

    async def test_the_weather_is_reduced_to_the_day_asked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fixture = weather_fixture()
        wire(
            monkeypatch,
            api=requirements_fixture(),
            airspace=airspace_fixture(),
            weather=fixture,
        )

        out = await call(_sky_context(), environment="URBAN", lat=LAT, lon=LON, date=TODAY)

        wx = out["weather"]
        assert wx["available"] is True
        assert wx["date"] == TODAY
        day = next(d for d in fixture["days"] if d["date"] == TODAY)
        assert wx["day"]["wind_max_ms"] == day["wind_max_ms"]
        assert wx["day"]["wind_gusts_ms"] == day["wind_gusts_ms"]
        assert wx["day"]["sunset"] == day["sunset"]
        assert wx["window"]["worst"] == fixture["window"]["worst"]
        assert [c["factor"] for c in wx["window"]["concerns"]] == [
            c["factor"] for c in fixture["window"]["concerns"]
        ]
        assert all(h["hour"] for h in wx["hours"])
        assert len(wx["hours"]) <= tools_module.MAX_SKY_HOURS
        assert wx["hourly_detail"] is True
        assert "days" not in wx, "one day travels, never the whole horizon"

    async def test_without_a_height_the_weather_asks_for_none_and_carries_no_aloft(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = wire(
            monkeypatch,
            api=requirements_fixture(),
            airspace=airspace_fixture(),
            weather=weather_fixture(),
        )

        out = await call(_sky_context(), environment="URBAN", lat=LAT, lon=LON, date=TODAY)

        sky = {r.url.path: r for r in to_sky(seen)}
        assert "height_m" not in sky[WEATHER_PATH].url.params
        assert out["weather"]["aloft"] is None, "no level → no figure aloft, never a guess"
        assert all(h["wind_aloft_ms"] is None for h in out["weather"]["hours"])

    async def test_the_wind_aloft_travels_with_its_level_and_shear(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The figure Rodando paints («A 80 m 4,5 m/s») is the one the assistant
        reads: the route's `aloft` level and each hour's `wind_aloft_ms`/`shear_ms`."""
        fixture = weather_fixture()
        fixture["aloft"] = {"asked_m": 70.0, "height_m": 80, "below_ceiling": False}
        for hour in fixture["hours"]:
            hour["wind_aloft_ms"] = 4.5
            hour["shear_ms"] = 2.1
        fixture["window"] = {**fixture["window"], "wind_aloft_max_ms": 4.5, "shear_max_ms": 2.1}
        wire(monkeypatch, api=requirements_fixture(), airspace=airspace_fixture(), weather=fixture)

        out = await call(
            _sky_context(), environment="URBAN", lat=LAT, lon=LON, date=TODAY, height_m=70
        )

        wx = out["weather"]
        assert wx["aloft"] == {"height_m": 80, "asked_m": 70.0, "below_ceiling": False}
        assert {h["wind_aloft_ms"] for h in wx["hours"]} == {4.5}
        assert {h["shear_ms"] for h in wx["hours"]} == {2.1}
        assert wx["window"]["wind_aloft_max_ms"] == 4.5
        assert wx["window"]["shear_max_ms"] == 2.1

    async def test_a_day_beyond_the_horizon_is_unavailable_with_its_reason(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """«Si se escapa, ni lo menciona»: the fixture is a FREE plan's seven
        days, so the 30th is beyond it. The tool says why; the prompt says
        nothing."""
        wire(
            monkeypatch,
            api=requirements_fixture(),
            airspace=airspace_fixture(),
            weather=weather_fixture(),
        )
        out = await call(_sky_context(), environment="URBAN", lat=LAT, lon=LON, date="2026-09-30")
        assert out["weather"] == {
            "available": False,
            "reason": "beyond_horizon",
            "horizon_days": weather_fixture()["horizon_days"],
        }

    async def test_a_capped_sky_is_rate_limited_and_an_outage_is_unreachable(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Each half fails on its own and never takes the requirements with it."""

        def capped(_request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(429, json={"detail": "espera"})

        def dead(_request: httpx2.Request) -> httpx2.Response:
            raise httpx2.ConnectError("no route to host")

        wire(monkeypatch, api=requirements_fixture(), airspace=capped, weather=dead)

        out = await call(_sky_context(), environment="URBAN", lat=LAT, lon=LON, date=TODAY)

        assert out["available"] is True and out["requirements"]
        assert out["airspace"] == {"available": False, "reason": "rate_limited"}
        assert out["weather"] == {"available": False, "reason": "api_unreachable"}
        assert TERRAIN_NOT_REACHED in out["not_reached"], "no terrain was read"

    async def test_an_enaire_outage_is_said_as_such(self, monkeypatch: pytest.MonkeyPatch) -> None:
        wire(
            monkeypatch,
            api=requirements_fixture(),
            airspace={**airspace_fixture(), "available": False, "zones": [], "notams": []},
            weather={**weather_fixture(), "available": False, "days": []},
        )
        out = await call(_sky_context(), environment="URBAN", lat=LAT, lon=LON, date=TODAY)
        assert out["airspace"] == {"available": False, "reason": "enaire_unavailable"}
        assert out["weather"] == {"available": False, "reason": "provider_unavailable"}

    async def test_the_sky_client_has_the_agreed_timeouts(self) -> None:
        assert tools_module.SKY_TIMEOUT.connect == 5.0
        assert tools_module.SKY_TIMEOUT.read == 20.0
