# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: F811  (pytest fixtures imported from test_equipment_create)
"""A location is a pin and a name; the rest is ANSWERED (#309), over the real stack.

The owner, adding Ucieda on 2026-09-28, typed two coordinates and ticked three
boxes the product already knew how to answer. `GET /v1/locations/probe` reads the
point before it is saved and a save measures it: ENAIRE and CartoCiudad are
substituted in ONE name each (`_zones_over`, `_reverse`) with the shapes they
really answer (measured on 2026-09-29: Ucieda is under TMA SANTANDER from
1000 ft AGL, and CartoCiudad answers `DISEMINADOS` «UCIEDA ARRIBA-D», Ruente).
"""

from __future__ import annotations

import pytest
from test_equipment_create import admin, client, tenant  # noqa: F401

from aerset_api.routes import locations as route

pytestmark = pytest.mark.asyncio

UCIEDA = (43.235489, -4.219477)

TMA = {
    "attributes": {
        "identifier": "LEXJ_TMA",
        "name": "TMA SANTANDER",
        "extendedProperties": "REQ_AUTHORIZATION",
        "lower": 1000.0,
        "lowerReference": "AGL",
        "upper": 145.0,
        "upperReference": "FL",
        "uom": "FT",
        "updateDateTime": "2026-06-08T10:30:47",
    },
    "geometry": {"rings": []},
}

CARTOCIUDAD = {
    "province": "Cantabria",
    "comunidadAutonoma": "Cantabria",
    "comunidadAutonomaCode": "06",
    "muni": "Ruente",
    "type": "portal",
    "address": "UCIEDA ARRIBA-D",
    "poblacion": None,
    "tip_via": "DISEMINADOS",
    "lat": 43.234393707632364,
    "lng": -4.217019276611917,
}


@pytest.fixture
def ucieda(monkeypatch):
    async def zones(_ring):
        return [TMA]

    async def reverse(_lat, _lon):
        return CARTOCIUDAD

    monkeypatch.setattr(route, "_zones_over", zones)
    monkeypatch.setattr(route, "_reverse", reverse)


async def test_the_probe_names_the_place_and_measures_the_point(client, ucieda):
    answer = await client.get("/locations/probe", params={"lat": UCIEDA[0], "lon": UCIEDA[1]})
    assert answer.status_code == 200, answer.text
    probe = answer.json()
    assert probe["place"]["name"] == "Ucieda Arriba (Ruente)"
    assert probe["place"]["region_code"] == "06"
    assert probe["environment_hint"] == "RURAL"
    assert probe["available"] is True
    # A TMA is controlled airspace, and its floor travels with the box.
    assert probe["measured"]["in_ctr"] is True
    assert probe["ctr_floor_m"] == 304
    assert [z["name"] for z in probe["zones"]] == ["TMA SANTANDER"]


async def test_a_street_a_few_metres_away_suggests_urban():
    place, environment = route.place_of(
        {
            "muni": "Santander",
            "tip_via": "CALLE",
            "address": "HERNÁN CORTÉS",
            "lat": 43.4623,
            "lng": -3.8099,
            "comunidadAutonomaCode": "06",
        },
        43.4624,
        -3.8099,
    )
    assert environment.value == "URBAN" and place.name == "Santander"


async def test_dark_sources_are_not_an_empty_sky(client):
    # The conftest leaves ENAIRE dark: «could not ask» is not «nothing there».
    probe = (await client.get("/locations/probe", params={"lat": 43.2, "lon": -4.2})).json()
    assert probe["available"] is False and probe["measured"] is None
    assert probe["place"] is None


async def test_a_new_location_is_measured_and_its_floors_survive_an_edit(client, ucieda):
    created = await client.post(
        "/locations",
        json={"name": "Ucieda", "lat": UCIEDA[0], "lon": UCIEDA[1], "environment": "RURAL"},
    )
    assert created.status_code == 201, created.text
    loc = created.json()
    assert loc["conditions_source"] == "MEASURED"
    assert loc["in_ctr"] is True and loc["ctr_floor_m"] == 304
    # The studio's form no longer sends boxes or floors: an edit keeps them.
    edited = await client.patch(
        f"/locations/{loc['id']}",
        json={"name": "Ucieda (río)", "lat": UCIEDA[0], "lon": UCIEDA[1], "environment": "RURAL"},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["ctr_floor_m"] == 304 and edited.json()["in_ctr"] is True


async def test_probe_is_not_read_as_a_location_id(client, ucieda):
    assert (await client.get("/locations/probe?lat=91&lon=0")).status_code == 422
