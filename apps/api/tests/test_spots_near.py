# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins within a RADIUS of a point — `GET /v1/public/spots?near=…&radius_km=…`.

Wave **70**. The phone drew a box around itself and sorted the answer in
JavaScript: two approximations of a thing PostGIS answers exactly, over a column
(`spots.geog`) generated and GIST-indexed since 0029 for precisely this.

## What this file measures, and the order is the order of what breaks

  1. **The box path did not move.** That is the whole claim to being additive, and
     it is asserted by comparing the SAME request against the SAME rows before and
     after the new parameters exist — not by re-reading the route.
  2. **Distance is measured and the answer is SORTED by it**, which is the point
     of asking. The two seeded spots are at known distances and the assertion is
     on the order plus the figure, because a route that returned them nearest-first
     by luck of `created_at` would pass an order-only check.
  3. **`distance_km` is `null` on the box path**, and a client has to branch on
     that rather than read it as zero — zero is «you are standing on it», which
     this field can legitimately say.
  4. **The two doors are exclusive**, and the third case is a refusal rather than
     a guess: a request carrying both would have to be answered by picking one,
     and whichever the route picked would be a rule invisible at the call site.

It goes through the real ASGI stack with the `aerset_app` role because the RLS
context of this route is set to NOBODY explicitly — a test with a tenant in scope
would be exercising a different request from the one the public map makes.
"""

from __future__ import annotations

import pathlib
import uuid

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text

from aerset_domain.spots import MAX_RADIO_KM

pytestmark = pytest.mark.asyncio

#: Hoisted rather than built inside the test: `ruff`'s ASYNC240 refuses a
#: `pathlib.Path` call inside an `async def`, and it is right to — a blocking read
#: on the loop is a real thing, even when the file is three kilobytes of source.
ROUTE = pathlib.Path(__file__).resolve().parents[3] / "apps/api/src/aerset_api/routes/spots.py"

#: Santander's harbour, and 43,46 / -3,80 is the point every spot fixture in this
#: repository is built around.
HERE = (43.4623, -3.8099)

#: A verdict that is permissive AND proven, because since #221 a permissive row
#: with no proof is degraded to `desconocido` on the way out — and a test that let
#: that happen would be asserting the degradation rather than the distance.
PROVEN = (
    '{"reasons": [], "complete": true, "covered": true, '
    '"zones_available": true, "protected_available": true}'
)


@pytest_asyncio.fixture
async def two_spots(wave70_owner, wave70_studio):
    """Two published spots at known distances from `HERE`, and one far away.

    Community data has no tenant, so these are seeded with the owner engine and
    torn down by id — never by a `LIKE` over the name, which would take somebody
    else's row on a shared database.
    """
    mark = uuid.uuid4().hex[:8]
    ids: dict[str, uuid.UUID] = {}
    # ~1,1 km north and ~5,6 km north. Latitude only, so the figures are the
    # meridian degree and do not depend on the cosine at this latitude.
    places = {
        "near": (HERE[0] + 0.01, HERE[1]),
        "far": (HERE[0] + 0.05, HERE[1]),
        "elsewhere": (40.4168, -3.7038),  # Madrid, ~330 km away
    }
    async with wave70_owner.begin() as conn:
        for name, (lat, lon) in places.items():
            ids[name] = (
                await conn.execute(
                    text(
                        "INSERT INTO spots(slug, name, lat, lon, difficulty, verification, "
                        "status, created_by, classification) "
                        "VALUES (:s, :s, :lat, :lon, 'libre', 'pendiente', 'published', :u, "
                        "CAST(:c AS jsonb)) RETURNING id"
                    ),
                    {
                        "s": f"w70-{name}-{mark}",
                        "lat": lat,
                        "lon": lon,
                        "u": wave70_studio["ana"],
                        "c": PROVEN,
                    },
                )
            ).scalar_one()
    yield {"ids": ids, "mark": mark}
    async with wave70_owner.begin() as conn:
        await conn.execute(
            text("DELETE FROM spots WHERE id = ANY(:ids)"), {"ids": list(ids.values())}
        )


def _ours(body: list[dict], mark: str) -> list[dict]:
    """Only this run's rows. The map is public and the database is shared, so a
    seeded map from another test would otherwise decide the order."""
    return [pin for pin in body if pin["slug"].endswith(mark)]


class TestTheBoxPathDidNotMove:
    async def test_a_box_request_still_answers_the_same_rows(self, wave70_app_engine, two_spots):
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get(
                "/public/spots",
                params={"north": 43.6, "south": 43.3, "east": -3.6, "west": -3.9},
            )
        assert answer.status_code == 200
        slugs = {pin["slug"] for pin in _ours(answer.json(), two_spots["mark"])}
        assert slugs == {f"w70-near-{two_spots['mark']}", f"w70-far-{two_spots['mark']}"}

    async def test_distance_is_null_on_the_box_path(self, wave70_app_engine, two_spots):
        """A rectangle has no point to measure from, so there is no distance for
        that request to report. `null` is the honest answer and NOT zero, which
        this field can legitimately say about a pin you are standing on."""
        async with as_(wave70_app_engine, "unused", "unused") as client:
            body = (
                await client.get(
                    "/public/spots",
                    params={"north": 43.6, "south": 43.3, "east": -3.6, "west": -3.9},
                )
            ).json()
        assert [pin["distance_km"] for pin in _ours(body, two_spots["mark"])] == [None, None]

    async def test_an_upside_down_box_is_still_refused_by_its_own_key(self, wave70_app_engine):
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get(
                "/public/spots",
                params={"north": 43.3, "south": 43.6, "east": -3.6, "west": -3.9},
            )
        assert answer.status_code == 422
        assert answer.json()["code"] == "spot.bad_bbox"

    async def test_no_box_and_no_point_is_the_boxs_own_refusal(self, wave70_app_engine):
        """A listing of every spot on earth is the answer this route has never
        given, and the four parameters becoming optional must not start it."""
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get("/public/spots")
        assert answer.status_code == 422
        assert answer.json()["code"] == "spot.bad_bbox"


class TestTheRadiusDoor:
    async def test_it_answers_what_is_inside_and_leaves_out_what_is_not(
        self, wave70_app_engine, two_spots
    ):
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get(
                "/public/spots", params={"near": f"{HERE[0]},{HERE[1]}", "radius_km": 3}
            )
        assert answer.status_code == 200
        slugs = {pin["slug"] for pin in _ours(answer.json(), two_spots["mark"])}
        assert slugs == {f"w70-near-{two_spots['mark']}"}

    async def test_it_comes_back_SORTED_by_distance_with_the_figure(
        self, wave70_app_engine, two_spots
    ):
        """The order and the number together.

        Order alone would pass on a route that happened to return them
        nearest-first; the figure alone would pass on one that measured correctly
        and served them in `created_at` order, which is what the box path does and
        is the wrong question for «what is near me».
        """
        async with as_(wave70_app_engine, "unused", "unused") as client:
            body = (
                await client.get(
                    "/public/spots", params={"near": f"{HERE[0]},{HERE[1]}", "radius_km": 25}
                )
            ).json()
        ours = _ours(body, two_spots["mark"])
        assert [pin["slug"] for pin in ours] == [
            f"w70-near-{two_spots['mark']}",
            f"w70-far-{two_spots['mark']}",
        ]
        # 0,01° and 0,05° of latitude. Loose bounds on purpose: what is asserted
        # is that a real spheroid distance came back, not PostGIS's arithmetic.
        assert 1.0 < ours[0]["distance_km"] < 1.3
        assert 5.3 < ours[1]["distance_km"] < 5.8
        assert body == sorted(body, key=lambda pin: pin["distance_km"])

    async def test_the_filters_still_apply_on_this_path(self, wave70_app_engine, two_spots):
        """`difficulty` and `drone_type` are shared by both doors, so a second
        statement that dropped them would be a filter that works on one address
        and not on the other."""
        async with as_(wave70_app_engine, "unused", "unused") as client:
            body = (
                await client.get(
                    "/public/spots",
                    params={
                        "near": f"{HERE[0]},{HERE[1]}",
                        "radius_km": 25,
                        "difficulty": "restringido",
                    },
                )
            ).json()
        assert _ours(body, two_spots["mark"]) == []


class TestTheTwoDoorsAreExclusive:
    @pytest.mark.parametrize(
        "params",
        [
            pytest.param({"near": "43.46,-3.80"}, id="a point with no radius"),
            pytest.param({"radius_km": 5}, id="a radius with no point"),
            pytest.param(
                {"near": "43.46,-3.80", "radius_km": 5, "north": 43.6},
                id="a point AND half a box",
            ),
        ],
    )
    async def test_half_a_request_is_refused_and_not_guessed(self, wave70_app_engine, params):
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get("/public/spots", params=params)
        assert answer.status_code == 422
        assert answer.json()["code"] == "spot.bad_near"

    @pytest.mark.parametrize(
        "near",
        ["not a point", "43.46", "43.46,-3.80,7", "91,0", "43.46,181"],
        ids=["prose", "one number", "three numbers", "off the planet", "past the meridian"],
    )
    async def test_a_point_that_is_not_one_is_ONE_refusal(self, wave70_app_engine, near):
        """Five shapes, one key.

        «That is not a pair of numbers» and «that latitude is off the planet» are
        the same instruction to whoever is holding the phone — ask again with a
        proper point — and three keys would be three sentences saying it.
        """
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get("/public/spots", params={"near": near, "radius_km": 5})
        assert answer.status_code == 422
        assert answer.json()["code"] == "spot.bad_near"

    async def test_a_radius_past_the_products_own_ceiling_is_refused(self, wave70_app_engine):
        """`MAX_RADIO_KM`, the one `search_to_fly` has always used.

        Refused at the EDGE by `le=` and therefore with no key of its own, which
        is what that sibling route does too — a coded refusal here would be a
        second sentence for a limit the product already words in one place.
        """
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get(
                "/public/spots",
                params={"near": f"{HERE[0]},{HERE[1]}", "radius_km": MAX_RADIO_KM + 1},
            )
        assert answer.status_code == 422

    async def test_a_radius_of_zero_is_refused_by_the_edge(self, wave70_app_engine):
        """`gt=0` on the `Query`, so this never reaches a statement that would
        answer «nothing is near you» to a request that asked nothing."""
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get(
                "/public/spots", params={"near": f"{HERE[0]},{HERE[1]}", "radius_km": 0}
            )
        assert answer.status_code == 422


class TestNoNewCeiling:
    #: Reads the tree and touches no database. `async def` anyway: the module's
    #: `asyncio` mark reaches every item and cannot be undone here.
    async def test_the_route_coins_NO_radius_constant_of_its_own(self):
        """The first draft did, and that is why this test exists.

        It was called `MAX_RADIUS_KM` — one letter from `MAX_RADIO_KM`, which has
        answered «how far is near me» for this product since `search_to_fly`
        existed, and ten times its value. Two ceilings for one distance, told
        apart by a vowel, is a thing somebody reads wrong exactly once.

        Read with `ast` and not as text, for the reason `test_clients_projects.py`
        writes out one file along: the route's own comment NAMES the constant it
        used to have, so a substring sweep accuses the paragraph that records the
        correction. Comments are not in the tree, so the question is asked of the
        NAMES the module actually uses.
        """
        import ast

        tree = ast.parse(ROUTE.read_text(encoding="utf-8"))
        names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
        names |= {node.name for node in ast.walk(tree) if isinstance(node, ast.alias)}
        assert "MAX_RADIUS_KM" not in names, (
            "a second radius ceiling is back in `spots.py`. The product already "
            "has one, `aerset_domain.spots.MAX_RADIO_KM`, and the two routes "
            "that take a radius ask the same question."
        )
        assert "MAX_RADIO_KM" in names, (
            "the pin route stopped using the product's radius ceiling. If it grew "
            "one of its own, that is the thing this test exists to refuse."
        )
