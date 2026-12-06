# SPDX-License-Identifier: AGPL-3.0-or-later
"""THE FIXTURES OF `/studio` ARE THE ROUTE'S SHAPE, AND THIS IS WHAT HOLDS THEM THERE.

Wave 77, issue #245. The guard that was missing when the same failure happened twice
in a row, and the second time it had been in production for a whole wave before
anybody looked.

## The failure, in the form it takes both times

A screen gets built before the route exists. To build it, somebody writes a fixture
— `?fixture=1` paints it on a laptop — and a normaliser to read it. Both are written
by the SAME hand, looking at the same checklist, so **the two agree with each other
and with nothing else**:

- Nothing type-checks it. A normaliser returns its OWN interfaces, so `astro check`
  is happy: the shape it validates is the one the reader invented.
- Nothing on the API side checks it. A fixture is a JSON file in another app.
- The screen looks PERFECT in development, because the mock was measured against
  the reader. In production every figure is `null` and every list is `[]`, and the
  screen prints «no consta» — so it reads as a product with nothing to say rather
  than as a reader that cannot hear.

`components/equipment/battery-health.ts` (wave 76d): a `summary` object the route
never sends, millivolts where the API sends volts, an `as_of` that does not exist.
**Every battery of every studio printed «todavía no consta nada de esta batería»
from wave 58 to wave 76.**

`components/panel/flight-stats.ts` (this wave, the same hand, the same wave 58): ten
wrong names. Five blocks of the fleet panel empty — the monthly activity, the
battery chart, the duration chart, the locations map and both top threes — and six
figures blank, from wave 58 to wave 77.

## Why THIS test and not the two guards that already exist

- `test_wire_field_names.py` crosses field NAMES, and it **would have stayed green
  through both incidents**: the broken readers did not name the API's fields, they
  named their own. It is a good guard against a rename and blind to a guess.
- The `node --test` banks beside each reader cross BEHAVIOUR against the fixture,
  which is the guard that catches this — but only for as long as the fixture is the
  route's shape. **Its whole load-bearing property is one this repository had no way
  to check**, and the day somebody "fixes" a failing fixture by editing it to match
  a reader, both halves agree again and the bank goes green on a lie.

So this file crosses the FIXTURE against the Pydantic model FastAPI serialises. It
is the one cross that puts the mock on the API's side of the wire, and it lives in
`apps/api/tests` on purpose: this is the side that decides what the shape is.

## It asserts EQUALITY of the key sets and not containment

Containment (`fixture ⊆ route`) is what `test_replay_routes.py` asserts about
`replay-sample.json`, and it is right for that one: that fixture is a real
anonymised capture and the route is allowed to send more. Here it is the wrong
direction on its own — a fixture that is MISSING a field is a screen built against
a wire it has never seen whole, which is how `has_telemetry` came to be read for a
wave before it existed. So the two sets must be equal, and when the API adds a
field this test fails until somebody puts it in the fixture. **That failure is the
feature**: it is the only moment at which the development mock and the wire are
guaranteed to be looked at together.

It does not assert VALUES. What the numbers are is the fixture's own business — it
is a demonstration studio, not a capture — and a fixture pinned to values would be
a second set of golden numbers nobody can change.
"""

from __future__ import annotations

import json
import pathlib
import types
import typing

import pytest
from pydantic import BaseModel

from aerset_api.routes.battery_health import BatteryHealthOut
from aerset_api.routes.flight_stats import FlightStats

FIXTURES = pathlib.Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "fixtures"

#: Every fixture that stands in for a route of this API, with the model the route
#: answers with. It may only GROW — a screen that gains a `?fixture=1` mock gains a
#: row here, or it gains the freedom to drift.
#:
#: `replay-sample.json` is deliberately NOT here: it is a real anonymised capture
#: that predates the API, `test_replay_routes.py` crosses it against a live response
#: (which is stronger than crossing it against a model), and it is the only fixture
#: in this tree that was not written by the side that reads it.
PAIRED = (
    ("flight-stats-sample.json", FlightStats, "GET /v1/flights/stats"),
    ("battery-health-sample.json", BatteryHealthOut, "GET /v1/equipment/{id}/battery-health"),
)


def _wire_names(model: type[BaseModel]) -> dict[str, object]:
    """Field name on the WIRE → its annotation.

    `serialization_alias` first, because that is what FastAPI writes: `Window.from_`
    goes out as `from`, and a test that read the attribute name would demand a key
    the route has never sent.
    """
    return {
        (field.serialization_alias or field.alias or name): field.annotation
        for name, field in model.model_fields.items()
    }


def _models_in(annotation: object) -> list[type[BaseModel]]:
    """The `BaseModel`s reachable through one annotation, unwrapped.

    `list[TopFlight]`, `BatteryHealthOut | None`, `list[Note]` — the shapes this API
    actually uses. Anything else contributes nothing and is not an error: a `str` or
    a `datetime` is a leaf, and this test has no opinion about leaves.
    """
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
    """One object of the fixture against one model, then down into its members.

    A `None` or an empty list stops the descent rather than failing: a nullable field
    left null in a demonstration studio is a legitimate mock, and an empty list is
    the state the screen has to be able to draw. What is NOT allowed is a non-empty
    object whose keys are not the model's.
    """
    names = _wire_names(model)
    if isinstance(value, dict):
        missing = sorted(set(names) - set(value))
        invented = sorted(set(value) - set(names))
        if missing:
            failures.append(
                f"{where}: the fixture does NOT carry {missing}, which "
                f"{model.__name__} sends. A screen built against it has never seen the whole "
                "wire — which is how a reader comes to read a field that does not exist yet."
            )
        if invented:
            failures.append(
                f"{where}: the fixture carries {invented}, which {model.__name__} does NOT "
                "send. A mock written looking at the reader instead of at the route is a "
                "second wrong side that agrees with the first."
            )
        for key, annotation in names.items():
            for nested in _models_in(annotation):
                _cross(f"{where}.{key}", nested, value.get(key), failures)
        return
    if isinstance(value, list):
        for index, item in enumerate(value[:1]):
            # The FIRST element only. Every element of a JSON list of one model has
            # the same keys unless somebody hand-edited one, and crossing ninety
            # location cells would turn one failure into ninety lines.
            _cross(f"{where}[{index}]", model, item, failures)


@pytest.mark.parametrize(("filename", "model", "served"), PAIRED, ids=[p[0] for p in PAIRED])
def test_the_fixture_has_the_shape_the_ROUTE_sends(
    filename: str, model: type[BaseModel], served: str
) -> None:
    """The keys of the development mock are exactly the keys of the response model.

    It skips rather than passing if the fixture is gone: a cross with one side
    missing is not a cross, and this file's whole argument is that a guard which
    cannot go red is worse than no guard, because it gets trusted.
    """
    path = FIXTURES / filename
    if not path.is_file():
        pytest.skip(f"the screen's fixture is not at {path}")

    failures: list[str] = []
    _cross(filename, model, json.loads(path.read_text(encoding="utf-8")), failures)
    assert not failures, (
        f"{filename} and {model.__name__} ({served}) do not describe the same wire:\n  - "
        + "\n  - ".join(failures)
    )


def test_every_paired_fixture_is_STILL_a_fixture_somebody_paints() -> None:
    """A pair whose fixture nobody loads is a pair comparing dead code.

    The ratchet `test_wire_field_names.py` applies to its own registry, applied here:
    the point of these files is that `?fixture=1` paints them, so a fixture no page
    reads would be a document this test keeps in step with a wire nobody sees.
    """
    pages = (FIXTURES.parents[1] / "src" / "pages").rglob("*.astro")
    loaded = "\n".join(page.read_text(encoding="utf-8") for page in pages)
    orphans = [name for name, _, _ in PAIRED if name not in loaded]
    assert not orphans, (
        f"no page under `apps/web/src/pages` reads {orphans}. A fixture nobody paints is not a "
        "preview of anything, and crossing it against a model keeps a dead document honest."
    )
