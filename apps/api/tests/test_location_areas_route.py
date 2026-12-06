# SPDX-License-Identifier: AGPL-3.0-or-later
"""A location is an AREA OF OPERATION, over the real routes and the real database (#260).

Named `…_route` for the reason `test_flight_context_route.py` is: two test
modules with the same basename and no package around them shadow each other on
import, and the one pytest keeps is whichever it collected last —
`test_import_shadowing.py` is the guard that says so.

`packages/shared-domain/tests/test_location_areas.py` proves the arithmetic and the
vocabulary. This file proves the four things only PostGIS, two studios and a
substituted ENAIRE can show:

**1. The frontier of migration 0115 holds, and it holds in the database.** Two
studios are alive at once and the assertions are on ABSENCE: the other studio's
area must not be readable, updatable or deletable, and with no tenant context at
all nothing is — the fail-closed shape every RLS test in this repository takes.
The probe writes as the APPLICATION role, because that is the only role whose
`FORCE` behaviour is production's.

**2. `area_m2` is SQUARE METRES and not square degrees.** The one failure this
column can have is silent: `ST_Area` over `geometry(4326)` answers a number that
does not fail, can be painted on a screen and means nothing. A circle of a known
radius is the only assertion that separates the two.

**3. The COVERAGE is a real intersection.** ENAIRE is substituted with a polygon
that covers a known fraction of the area, so «half of your zone of operation is
inside this CTR» is an answer and not an artefact of a box around the world.

**4. A section that could not be consulted may NOT clear a box.** The provider is
driven into failure on purpose and what is asserted is that the stored booleans
did not move — because «no zone is on record over this place» and «the query
broke» are the two answers this feature exists to keep apart.

It skips —never silently passes— when the database or migration 0115 is not there.
"""

from __future__ import annotations

import json
import uuid
from unittest.mock import patch

import pytest
import pytest_asyncio
from black_box import as_
from miteco_sample import protected_areas_or_sample
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from aerset_api.routes import locations as route
from aerset_domain.enums import MemberRole
from aerset_domain.location_areas import ASSESSMENT_CONTRACT, AreaReason, ConditionsSource

#: Migration 0115. Its absence is a SKIP with the migration named, never a pass.
AREAS_TABLE = "location_areas"

pytestmark = pytest.mark.asyncio

#: Santander, the project's own development location.
HERE = (43.4623, -3.8099)

#: A square that covers the WEST half of a circle centred on `HERE`: it runs from
#: well west of it to exactly its centre meridian. Half the area, give or take the
#: curvature, which is what makes «0,5» an assertion instead of a coincidence.
WEST_HALF = [[[-3.90, 43.40], [-3.8099, 43.40], [-3.8099, 43.52], [-3.90, 43.52], [-3.90, 43.40]]]

#: One published zone with ENAIRE's own field names, the shape
#: `test_flight_context_route.py` already measured against the real service. Its
#: name carries `CTR`, which is what `derive_conditions` matches on.
A_CTR = {
    "attributes": {
        "identifier": "ES-Z-0001",
        "name": "CTR SANTANDER",
        "extendedProperties": "REQ_AUTHORIZATION",
        "reasons": "AIR_TRAFFIC",
        "message": "Coordinación con la torre.",
        "lower": 0.0,
        "lowerReference": "AGL",
        "upper": 60.0,
        "upperReference": "AGL",
        "uom": "m",
        "name_authority": "ENAIRE",
        "updateDateTime": "2026-06-08T10:30:47",
    },
    "geometry": {"rings": WEST_HALF},
}


@pytest_asyncio.fixture
async def areas_schema(black_box_admin_engine):
    async with black_box_admin_engine.connect() as conn:
        present = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = :t"
                ),
                {"t": AREAS_TABLE},
            )
        ).scalar_one()
    if not present:
        pytest.skip("migration 0115 is not applied: run `alembic upgrade head`")
    return black_box_admin_engine


@pytest_asyncio.fixture
async def two_places(areas_schema, black_box_studios):
    """One location in each studio, so a crossing has somewhere to go wrong."""
    mine, theirs = black_box_studios["tenants"]
    ids = {}
    async with areas_schema.begin() as conn:
        for tenant in (mine, theirs):
            ids[tenant] = (
                await conn.execute(
                    text(
                        "INSERT INTO locations(id, tenant_id, name, environment, lat, lon) "
                        "VALUES (gen_random_uuid(), :t, 'La Magdalena', 'RURAL', :lat, :lon) "
                        "RETURNING id"
                    ),
                    {"t": tenant, "lat": HERE[0], "lon": HERE[1]},
                )
            ).scalar_one()
    return ids


def _answers(features: list[dict] | None):
    """A stand-in for the ONE ArcGIS query this router makes.

    `None` is how `arcgis_query` reports a service that went dark — a 200 with an
    error body, which is how a missing ArcGIS service really answers. Substituting
    at that seam and not at `httpx2` keeps the polygon query, the coverage SQL and
    the merging under test.
    """

    async def _query(client, url, params):
        _answers.last_params = params
        return None if features is None else {"features": features}

    return _query


# ---------------------------------------------------------------------------
# 1 · A circle is stored as a polygon, and its surface is SQUARE METRES
# ---------------------------------------------------------------------------


async def test_a_circle_keeps_its_centre_and_its_radius(
    black_box_engine, black_box_studios, two_places
):
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    async with as_(black_box_engine, mine, user, role=MemberRole.OWNER) as http:
        created = await http.post(
            f"/locations/{two_places[mine]}/areas",
            json={
                "name": "El aparcamiento",
                "kind": "circle",
                "centre_lat": HERE[0],
                "centre_lon": HERE[1],
                "radius_m": 300,
            },
        )
    assert created.status_code == 201, created.text
    area = created.json()

    assert area["kind"] == "circle"
    assert area["centre_lat"] == pytest.approx(HERE[0])
    assert area["radius_m"] == 300
    # 65 vertices: 64 sides plus the repeated first one that closes the ring.
    assert len(area["ring"]) == 65
    assert area["ring"][0] == area["ring"][-1]


async def test_the_surface_is_square_METRES_and_not_square_degrees(
    black_box_engine, black_box_studios, two_places
):
    """The one failure this column can have is a number that means nothing.

    A 300 m circle is 282.743 m². Read as `geometry`, `ST_Area` would answer about
    7e-6 — a figure that does not fail and that a screen would print. The 64-sided
    polygon loses a measured 0,16 % of the circle, so the tolerance is 1 %.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    async with as_(black_box_engine, mine, user) as http:
        created = await http.post(
            f"/locations/{two_places[mine]}/areas",
            json={
                "name": "Círculo",
                "kind": "circle",
                "centre_lat": HERE[0],
                "centre_lon": HERE[1],
                "radius_m": 300,
            },
        )
    assert created.json()["area_m2"] == pytest.approx(3.141592653589793 * 300**2, rel=0.01)


async def test_an_outline_that_crosses_itself_is_refused_with_its_KEY(
    black_box_engine, black_box_studios, two_places
):
    """A bow tie: PostGIS stores it and then `ST_Area` answers the difference.

    The 422 carries the KEY and never a sentence — the words are composed at the
    edge, in the language of whoever is drawing (#226).
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    async with as_(black_box_engine, mine, user) as http:
        refused = await http.post(
            f"/locations/{two_places[mine]}/areas",
            json={
                "name": "Pajarita",
                "kind": "polygon",
                "ring": [[-3.81, 43.46], [-3.80, 43.47], [-3.80, 43.46], [-3.81, 43.47]],
            },
        )
    assert refused.status_code == 422
    assert refused.json()["detail"] == AreaReason.RING_SELF_INTERSECTS.value


async def test_a_radius_outside_an_operation_is_refused(
    black_box_engine, black_box_studios, two_places
):
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    async with as_(black_box_engine, mine, user) as http:
        refused = await http.post(
            f"/locations/{two_places[mine]}/areas",
            json={
                "name": "Media España",
                "kind": "circle",
                "centre_lat": HERE[0],
                "centre_lon": HERE[1],
                "radius_m": 90_000,
            },
        )
    assert refused.status_code == 422
    assert refused.json()["detail"] == AreaReason.RADIUS_OUT_OF_RANGE.value


# ---------------------------------------------------------------------------
# 2 · The frontier, from the two directions that can go wrong
# ---------------------------------------------------------------------------


async def test_nothing_crosses_a_studio(black_box_engine, black_box_studios, two_places):
    """The other studio's area is not readable, not editable and not deletable.

    404 and never 403: under RLS a row of another studio and a row that never
    existed are the same absence, and saying which would be the leak.
    """
    mine, theirs = black_box_studios["tenants"]
    me, them = black_box_studios["users"][0], black_box_studios["users"][2]

    async with as_(black_box_engine, theirs, them) as http:
        created = await http.post(
            f"/locations/{two_places[theirs]}/areas",
            json={
                "name": "Suya",
                "kind": "circle",
                "centre_lat": HERE[0],
                "centre_lon": HERE[1],
                "radius_m": 200,
            },
        )
    assert created.status_code == 201
    theirs_area = created.json()["id"]

    async with as_(black_box_engine, mine, me) as http:
        # Their LOCATION is already a 404, so the area under it cannot be named.
        listed = await http.get(f"/locations/{two_places[theirs]}/areas")
        assert listed.status_code == 404
        # And naming their area under MY location does not reach it either.
        moved = await http.patch(
            f"/locations/{two_places[mine]}/areas/{theirs_area}",
            json={
                "name": "Mía ahora",
                "kind": "circle",
                "centre_lat": HERE[0],
                "centre_lon": HERE[1],
                "radius_m": 200,
            },
        )
        assert moved.status_code == 404
        gone = await http.delete(f"/locations/{two_places[mine]}/areas/{theirs_area}")
        assert gone.status_code == 204  # idempotent, and it deleted nothing

        mine_list = await http.get(f"/locations/{two_places[mine]}/areas")
        assert mine_list.json() == []

    async with as_(black_box_engine, theirs, them) as http:
        still = await http.get(f"/locations/{two_places[theirs]}/areas")
    assert [a["id"] for a in still.json()] == [theirs_area]


async def test_with_no_tenant_context_the_read_fails_CLOSED(black_box_engine, two_places):
    """Unset context is zero rows, and a write is refused out loud.

    Measured against the APPLICATION role, which is the only one whose `FORCE`
    behaviour is production's: the local owner is a superuser and steps aside.
    """
    (a_location,) = list(two_places.values())[:1]
    async with black_box_engine.connect() as conn:
        seen = (await conn.execute(text(f"SELECT count(*) FROM {AREAS_TABLE}"))).scalar_one()
        assert seen == 0
        with pytest.raises(DBAPIError):
            await conn.execute(
                text(
                    f"INSERT INTO {AREAS_TABLE}"
                    "(tenant_id, location_id, name, kind, geom) VALUES "
                    "('nobody', :l, 'x', 'polygon', ST_GeogFromText("
                    "'POLYGON((-3.81 43.46, -3.80 43.46, -3.80 43.47, -3.81 43.46))'))"
                ),
                {"l": a_location},
            )
            await conn.commit()


# ---------------------------------------------------------------------------
# 3 · The assessment: coverage, worst case, and the three boxes
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def a_circle(black_box_engine, black_box_studios, two_places):
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    with patch.object(route, "arcgis_query", _answers([])):
        async with as_(black_box_engine, mine, user) as http:
            created = await http.post(
                f"/locations/{two_places[mine]}/areas",
                json={
                    "name": "La campa",
                    "kind": "circle",
                    "centre_lat": HERE[0],
                    "centre_lon": HERE[1],
                    "radius_m": 500,
                },
            )
    assert created.status_code == 201, created.text
    return {"tenant": mine, "user": user, "location": two_places[mine], "area": created.json()}


async def test_the_coverage_is_a_REAL_intersection(black_box_engine, a_circle):
    """Half the circle is inside the zone, so the fraction has to say a half.

    A box around the world would answer 1,0 and look just as convincing, which is
    why the fixture zone covers a KNOWN half.
    """
    with patch.object(route, "arcgis_query", _answers([A_CTR])):
        async with as_(black_box_engine, a_circle["tenant"], a_circle["user"]) as http:
            got = await http.get(f"/locations/{a_circle['location']}/assessment")
    assert got.status_code == 200, got.text
    document = got.json()

    assert document["contract"] == ASSESSMENT_CONTRACT
    assert document["available"] is True
    assert document["reason_key"] == AreaReason.ZONES_PUBLISHED_TODAY.value

    (zone,) = document["zones"]
    assert zone["name"] == "CTR SANTANDER"
    assert zone["coverage"] == pytest.approx(0.5, abs=0.02)
    assert zone["band"] == "partial"
    # The three loose fields ENAIRE publishes, assembled ONCE.
    assert zone["upper_limit"] == "60 m AGL"

    # The polygon really travelled as a polygon.
    assert _answers.last_params["geometryType"] == "esriGeometryPolygon"
    assert json.loads(_answers.last_params["geometry"])["rings"]

    worst = document["worst_case"]
    assert worst["limit_m"] == 60.0
    assert worst["limit_basis"] == "ZONE"
    assert worst["limit_zone"] == "CTR SANTANDER"
    assert worst["zones"] == 1

    # Per area as well as overall, which is what the owner asked for.
    (area,) = document["areas"]
    assert area["name"] == "La campa"
    assert [z["name"] for z in area["zones"]] == ["CTR SANTANDER"]


async def test_the_three_boxes_are_DERIVED_from_what_the_areas_cross(black_box_engine, a_circle):
    """`in_ctr` is answered, and the location says the answer is a MEASUREMENT."""
    with patch.object(route, "arcgis_query", _answers([A_CTR])):
        async with as_(black_box_engine, a_circle["tenant"], a_circle["user"]) as http:
            # A write on an area is what re-derives; the GET only reports.
            await http.patch(
                f"/locations/{a_circle['location']}/areas/{a_circle['area']['id']}",
                json={
                    "name": "La campa",
                    "kind": "circle",
                    "centre_lat": HERE[0],
                    "centre_lon": HERE[1],
                    "radius_m": 500,
                },
            )
            after = await http.get(f"/locations/{a_circle['location']}")
    location = after.json()
    assert location["in_ctr"] is True
    assert location["near_aerodrome"] is False
    assert location["conditions_source"] == ConditionsSource.MEASURED.value
    assert location["override_reason"] is None
    # The floor travels with the box: without it the engine fails closed.
    assert location["ctr_floor_m"] == 0


async def test_the_floor_of_a_TMA_is_stored_so_a_low_flight_is_not_told_to_coordinate(
    black_box_engine, a_circle
):
    """Ucieda, 2026-09-28: a TMA from 305 m AGL over the area ticked `in_ctr` with
    NO floor, and a 60 m flight was told to coordinate with the CTR. Published
    in FEET here on purpose (1.000 ft = 304,8 m), because 119 zones are."""
    a_tma = {
        "attributes": {
            **A_CTR["attributes"],
            "identifier": "LEXJ_TMA",
            "name": "TMA SANTANDER",
            "lower": 1000.0,
            "upper": 3000.0,
            "uom": "FT",
        },
        "geometry": A_CTR["geometry"],
    }
    with patch.object(route, "arcgis_query", _answers([a_tma])):
        async with as_(black_box_engine, a_circle["tenant"], a_circle["user"]) as http:
            await http.patch(
                f"/locations/{a_circle['location']}/areas/{a_circle['area']['id']}",
                json={
                    "name": "La campa",
                    "kind": "circle",
                    "centre_lat": HERE[0],
                    "centre_lon": HERE[1],
                    "radius_m": 500,
                },
            )
            after = await http.get(f"/locations/{a_circle['location']}")
    location = after.json()
    assert location["in_ctr"] is True
    assert location["ctr_floor_m"] == 304


async def test_an_unreachable_provider_may_NOT_clear_a_box(black_box_engine, a_circle):
    """The one answer this must never give is «no zone is on record here».

    The boxes are left exactly as they were and the document says `unreachable`
    with an EMPTY list beside it, which is the whole of what separates the two.
    """
    async with as_(black_box_engine, a_circle["tenant"], a_circle["user"]) as http:
        # Tick the box by hand first, so «did not move» is observable.
        await http.put(
            f"/locations/{a_circle['location']}/conditions",
            json={
                "in_ctr": True,
                "near_aerodrome": False,
                "in_protected_area": False,
                "override_reason": "Lo dice la torre por teléfono",
            },
        )

    with patch.object(route, "arcgis_query", _answers(None)):
        async with as_(black_box_engine, a_circle["tenant"], a_circle["user"]) as http:
            got = await http.get(f"/locations/{a_circle['location']}/assessment")
            after = await http.get(f"/locations/{a_circle['location']}")

    document = got.json()
    assert document["available"] is False
    assert document["reason_key"] == AreaReason.ZONES_UNREACHABLE.value
    assert document["zones"] == []
    assert document["conditions"]["measured"] is None
    assert document["conditions"]["differs"] is False

    assert after.json()["in_ctr"] is True
    assert after.json()["conditions_source"] == ConditionsSource.OVERRIDE.value


async def test_an_override_survives_a_re_derivation_and_carries_its_reason(
    black_box_engine, a_circle
):
    """Contradicting the measurement is allowed, in writing, and it STICKS."""
    async with as_(black_box_engine, a_circle["tenant"], a_circle["user"]) as http:
        put = await http.put(
            f"/locations/{a_circle['location']}/conditions",
            json={
                "in_ctr": False,
                "near_aerodrome": False,
                "in_protected_area": False,
                "override_reason": "AESA confirma por escrito que aquí no aplica",
            },
        )
    assert put.status_code == 200
    assert put.json()["conditions_source"] == ConditionsSource.OVERRIDE.value

    with patch.object(route, "arcgis_query", _answers([A_CTR])):
        async with as_(black_box_engine, a_circle["tenant"], a_circle["user"]) as http:
            await http.patch(
                f"/locations/{a_circle['location']}/areas/{a_circle['area']['id']}",
                json={
                    "name": "La campa otra vez",
                    "kind": "circle",
                    "centre_lat": HERE[0],
                    "centre_lon": HERE[1],
                    "radius_m": 500,
                },
            )
            got = await http.get(f"/locations/{a_circle['location']}/assessment")

    document = got.json()
    assert document["conditions"]["source"] == ConditionsSource.OVERRIDE.value
    assert document["conditions"]["stored"]["in_ctr"] is False
    assert document["conditions"]["measured"]["in_ctr"] is True
    # The disagreement stays ON SCREEN instead of being applied in silence.
    assert document["conditions"]["differs"] is True


async def test_an_override_without_a_reason_is_refused_by_the_DATABASE(black_box_engine, a_circle):
    """Migration 0115 holds it, so no route can forget to ask.

    Sending no reason is not an error: it WITHDRAWS the override and puts the
    location back on whatever the measurement says. The two acts are the same
    field, which is why this is one endpoint and not two.
    """
    async with as_(black_box_engine, a_circle["tenant"], a_circle["user"]) as http:
        await http.put(
            f"/locations/{a_circle['location']}/conditions",
            json={
                "in_ctr": True,
                "near_aerodrome": False,
                "in_protected_area": False,
                "override_reason": "porque sí",
            },
        )
        with patch.object(route, "arcgis_query", _answers([])):
            withdrawn = await http.put(
                f"/locations/{a_circle['location']}/conditions",
                json={
                    "in_ctr": True,
                    "near_aerodrome": False,
                    "in_protected_area": False,
                    "override_reason": "",
                },
            )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["override_reason"] is None
    assert withdrawn.json()["conditions_source"] == ConditionsSource.MEASURED.value


async def test_a_location_with_no_areas_is_still_assessed_by_its_POINT(
    black_box_engine, black_box_studios, two_places
):
    """The ordinary state of every location that existed before #260.

    NOT a failure: the key says which of the two it is, and the boxes are left
    where the operator ticked them.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    async with as_(black_box_engine, mine, user) as http:
        got = await http.get(f"/locations/{two_places[mine]}/assessment")
    document = got.json()
    assert document["available"] is True
    assert document["reason_key"] == AreaReason.NO_AREAS.value
    assert document["areas"] == []
    assert document["conditions"]["measured"] is None
    assert document["conditions"]["source"] == ConditionsSource.MANUAL.value


async def test_the_cap_on_areas_is_a_cap_on_OUR_round_trips(
    black_box_engine, black_box_studios, two_places
):
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    body = {
        "name": "Una más",
        "kind": "circle",
        "centre_lat": HERE[0],
        "centre_lon": HERE[1],
        "radius_m": 50,
    }
    with patch.object(route, "arcgis_query", _answers([])):
        async with as_(black_box_engine, mine, user) as http:
            for _ in range(route.MAX_AREAS_PER_LOCATION):
                assert (
                    await http.post(f"/locations/{two_places[mine]}/areas", json=body)
                ).status_code == 201
            too_many = await http.post(f"/locations/{two_places[mine]}/areas", json=body)
    assert too_many.status_code == 409
    assert too_many.json()["detail"] == "location_areas.too_many"


async def test_deleting_the_location_takes_its_areas_with_it(
    black_box_engine, areas_schema, black_box_studios, two_places
):
    """The composite foreign key, from the direction that matters.

    A cascade does NOT go through the RLS (measured in migration 0039), which is
    exactly why the key is composite: with a simple one, deleting another
    studio's location could take this studio's area with it.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    with patch.object(route, "arcgis_query", _answers([])):
        async with as_(black_box_engine, mine, user) as http:
            await http.post(
                f"/locations/{two_places[mine]}/areas",
                json={
                    "name": "Se va con ella",
                    "kind": "circle",
                    "centre_lat": HERE[0],
                    "centre_lon": HERE[1],
                    "radius_m": 100,
                },
            )
            assert (await http.delete(f"/locations/{two_places[mine]}")).status_code == 204

    async with areas_schema.connect() as conn:
        left = (
            await conn.execute(
                text(f"SELECT count(*) FROM {AREAS_TABLE} WHERE location_id = :l"),
                {"l": two_places[mine]},
            )
        ).scalar_one()
    assert left == 0


async def test_a_protected_space_over_the_area_ticks_its_own_box(
    black_box_engine, areas_schema, black_box_studios, two_places
):
    """MITECO's half, against the real table and a real intersection.

    Against the full import when it has been run, and otherwise against the
    RECORDED sample of `miteco_sample.py` (#285), whose file states that this 500 m
    circle hits the same five spaces there as against the full geometry. It used to
    skip on a fresh database, which is the CI's.
    """
    async with protected_areas_or_sample(areas_schema):
        await _the_marshes_tick_the_box(black_box_engine, black_box_studios, two_places)


async def _the_marshes_tick_the_box(black_box_engine, black_box_studios, two_places):
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    # Marismas de Santoña: the case `test_protected_areas.py` already pins.
    with patch.object(route, "arcgis_query", _answers([])):
        async with as_(black_box_engine, mine, user) as http:
            await http.post(
                f"/locations/{two_places[mine]}/areas",
                json={
                    "name": "Las marismas",
                    "kind": "circle",
                    "centre_lat": 43.42,
                    "centre_lon": -3.46,
                    "radius_m": 500,
                },
            )
            got = await http.get(f"/locations/{two_places[mine]}/assessment")
            after = await http.get(f"/locations/{two_places[mine]}")

    document = got.json()
    assert document["protected_areas"], "Santoña has to resolve to at least one space"
    # WHO TO ASK is the answer this section exists for.
    assert all(space["authority"] for space in document["protected_areas"])
    assert after.json()["in_protected_area"] is True
    assert after.json()["conditions_source"] == ConditionsSource.MEASURED.value


async def test_an_unknown_area_is_a_404_and_never_a_500(
    black_box_engine, black_box_studios, two_places
):
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    async with as_(black_box_engine, mine, user) as http:
        missing = await http.patch(
            f"/locations/{two_places[mine]}/areas/{uuid.uuid4()}",
            json={
                "name": "No existe",
                "kind": "circle",
                "centre_lat": HERE[0],
                "centre_lon": HERE[1],
                "radius_m": 100,
            },
        )
    assert missing.status_code == 404
