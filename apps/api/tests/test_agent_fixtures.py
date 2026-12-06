# SPDX-License-Identifier: AGPL-3.0-or-later
"""THE AGENT'S FIXTURE OF `/v1/public/regulation/requirements` IS THE ROUTE'S SHAPE.

Wave 91, lane B. `apps/agent`'s `flight_requirements` tool calls this route over
HTTP and reads the JSON whole (dossier §5.1, §10.1). Its tests drive that reader
against `apps/agent/tests/fixtures/flight_requirements.json`, and a fixture is
only worth what it is measured against — `test_panel_fixtures.py` wrote down the
incident twice (`battery-health.ts`, `flight-stats.ts`): a mock written by the
hand that writes the reader agrees with the reader and with nothing else, so the
screen is perfect on a laptop and empty in production.

So this file puts the fixture on the API's side of the wire and crosses it against
the Pydantic model FastAPI serialises — the same cross, the same EQUALITY:

* the top-level keys of the fixture are exactly `FlightRequirements`'s wire names.
  A fixture MISSING a key is a reader built against a wire it never saw whole;
  a fixture with an INVENTED key is a second wrong side that agrees with the first;
* every `requirements[i]` is exactly `Requirement`'s — every element and not the
  first, because the four rows of the recorded answer carry different shapes of
  the same model (a verified absence, a verified deadline, two unverified ones)
  and a hand-edited one would hide in position three;
* and the nested models the route also sends (`regime`, `zones[]`,
  `protected_areas[]`), descended into as `_cross` over there does.

**How the fixture was recorded, so it can be re-recorded the same way.** The REAL
route through the ASGI stack against the local Postgres (the seeded global
catalogue, the aerodromes table — LEXJ at 4,0 km is a real row —, PostGIS) for
Santander (`43.4623, -3.8100`, `environment=URBAN`, `night=false`,
`drone_weight_g=249`, `class_marking=C0`, `date=2026-09-26`), with ONE double:
the network to ENAIRE, an `httpx2.MockTransport` answering the servAIS query with
a plausible two-zone list. No test calls ENAIRE. The response was written
verbatim (2026-09-17). It does not assert VALUES: what the numbers are is the
fixture's own business.
"""

from __future__ import annotations

import json
import pathlib
import types
import typing

from pydantic import BaseModel

from aerset_api.routes.geo import AirspaceLookup, WeatherForecast
from aerset_api.routes.public_regulation import FlightRequirements, Requirement

ROOT = pathlib.Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "apps" / "agent" / "tests" / "fixtures" / "flight_requirements.json"
#: The SKY half (2026-09-18): `flight_requirements` reads `/v1/geo/airspace` and
#: `/v1/geo/weather` with a turn token, and its tests drive that reader against
#: these two. Recorded from the REAL routes through the local compose with the
#: development bypass (Santander, `43.4623, -3.81`, `height_m=80`, the day of
#: recording), ENAIRE and Open-Meteo answering for real — the values are theirs.
#:
#: **Amended 2026-09-23 (#287), and NOT re-recorded on purpose**: `weather.json`
#: gained the keys #287 added to `WeatherForecast` (`model`, `models`,
#: `unpublished`, `elevation_m`, `aloft`, `nowcast`, and per hour/window the wind
#: aloft, shear, density altitude and `unjudged`), written with the values the
#: route sends when their inputs are absent — the agent asks with no `height_m`
#: and the 2026-09-18 recording carries no dew point or surface pressure — and
#: `nowcast` as `not_configured`. Re-recording would move the dates that
#: `test_solar.py` pins its sunrise references to.
SKY_FIXTURES = {
    "airspace.json": AirspaceLookup,
    "weather.json": WeatherForecast,
}


def _wire_names(model: type[BaseModel]) -> dict[str, object]:
    """Field name on the WIRE → its annotation (`serialization_alias` first,
    because that is what FastAPI writes)."""
    return {
        (field.serialization_alias or field.alias or name): field.annotation
        for name, field in model.model_fields.items()
    }


def _models_in(annotation: object) -> list[type[BaseModel]]:
    """The `BaseModel`s reachable through one annotation, unwrapped."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    origin = typing.get_origin(annotation)
    if origin in (list, tuple, set, types.UnionType, typing.Union):
        found: list[type[BaseModel]] = []
        for argument in typing.get_args(annotation):
            found.extend(_models_in(argument))
        return found
    return []


def _cross(where: str, model: type[BaseModel], value: object, failures: list[str]) -> None:
    """One object against one model — EQUALITY of key sets — then down into its
    members. Every element of a list, not the first: see the module docstring."""
    names = _wire_names(model)
    if isinstance(value, dict):
        missing = sorted(set(names) - set(value))
        invented = sorted(set(value) - set(names))
        if missing:
            failures.append(
                f"{where}: the fixture does NOT carry {missing}, which {model.__name__} "
                "sends. A reader built against it has never seen the whole wire."
            )
        if invented:
            failures.append(
                f"{where}: the fixture carries {invented}, which {model.__name__} does NOT "
                "send. A mock written looking at the reader is a second wrong side."
            )
        for key, annotation in names.items():
            for nested in _models_in(annotation):
                _cross(f"{where}.{key}", nested, value.get(key), failures)
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _cross(f"{where}[{index}]", model, item, failures)


def _fixture() -> dict:
    assert FIXTURE.is_file(), (
        f"the agent's fixture is not at {FIXTURE}. It is what `flight_requirements`'s "
        "tests read, and a cross with one side missing is not a cross."
    )
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_the_top_level_keys_are_exactly_the_routes() -> None:
    """`FlightRequirements` on the wire, key for key — not a subset in either
    direction."""
    fixture = _fixture()
    assert set(fixture) == set(_wire_names(FlightRequirements)), (
        f"missing={sorted(set(_wire_names(FlightRequirements)) - set(fixture))} "
        f"invented={sorted(set(fixture) - set(_wire_names(FlightRequirements)))}"
    )


def test_every_requirement_is_exactly_a_Requirement() -> None:
    """Each `requirements[i]` against `Requirement`, every element."""
    fixture = _fixture()
    assert fixture["requirements"], (
        "the recorded answer carries no requirement: for URBAN in Santander the catalogue "
        "demands at least the MIR notice, so an empty list is a recording that went wrong"
    )
    failures: list[str] = []
    for index, item in enumerate(fixture["requirements"]):
        assert isinstance(item, dict), f"requirements[{index}] is not an object"
        _cross(f"requirements[{index}]", Requirement, item, failures)
    assert not failures, "\n  - ".join(["", *failures])


def test_the_whole_fixture_has_the_shape_the_ROUTE_sends() -> None:
    """The full descent, `regime`, `zones[]` and `protected_areas[]` included."""
    failures: list[str] = []
    _cross("flight_requirements.json", FlightRequirements, _fixture(), failures)
    assert not failures, (
        "flight_requirements.json and FlightRequirements (GET "
        "/v1/public/regulation/requirements) do not describe the same wire:\n  - "
        + "\n  - ".join(failures)
    )


def test_the_fixture_parses_as_the_routes_model() -> None:
    """Belt: the values are of the types the model declares (`lower` is a float,
    `deadline` a date), which is how ADR-056 found the first `str | None` 500."""
    FlightRequirements.model_validate(_fixture())


def test_the_sky_fixtures_have_the_shape_the_ROUTES_send() -> None:
    """`airspace.json` against `AirspaceLookup` and `weather.json` against
    `WeatherForecast`, the full descent — zones, NOTAMs, obstacles, days, hours,
    the window and its concerns. Same cross, same EQUALITY, same reason: the
    trimming in `tools._airspace_of`/`_weather_of` was written reading these
    two, so a key they do not carry is a key the model never sees."""
    failures: list[str] = []
    for name, model in SKY_FIXTURES.items():
        path = FIXTURE.with_name(name)
        assert path.is_file(), f"the agent's sky fixture is not at {path}"
        _cross(name, model, json.loads(path.read_text(encoding="utf-8")), failures)
    assert not failures, "\n  - ".join(["", *failures])
