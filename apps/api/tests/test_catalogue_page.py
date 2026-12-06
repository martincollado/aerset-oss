# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/equipment-models/page`: the catalogue in pages, filtered in the API (#298).

Through the real ASGI stack and the `aerset_app` role, against a real
PostgreSQL — the search folds accents INSIDE the database (`normalize`,
`regexp_replace`), so a test with a fake session could not say anything about it.

Every row here belongs to a brand minted per test (`Prueba-<hex>`), and every
query is narrowed to that brand, so the seeded catalogue and another lane's rows
are invisible to the assertions — and the rows are retired by id at the end.

It needs the local Postgres; it skips — never passes in silence — without it.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.catalogue_shelves import SHELF_ORDER, fold, search_words
from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
AUTH = {"Authorization": "Bearer dev-bypass-token"}
PAGE = "/v1/equipment-models/page"


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield engine
    await engine.dispose()


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    monkeypatch.setenv("DEV_AUTH_BYPASS", "true")
    monkeypatch.setenv("ENVIRONMENT", "local")
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c
    monkeypatch.undo()
    get_settings.cache_clear()


#: (category, model) — deliberately inserted OUT of shelf order, with an accent
#: on one side of the search and a LIKE wildcard in a name.
ROWS = (
    ("ACCESSORY", "Mochila 100% estanca"),
    ("BATTERY", "Batería Mini 4 Pro"),
    ("DRONE_STAB", "Mini 4 Pro"),
    ("BATTERY", "Bateria Air 3"),
    ("DRONE_FPV", "Avata 2"),
    ("FILTER", "Filtros ND Mini 4 Pro"),
    ("DRONE_STAB", "Air 3"),
)


@pytest_asyncio.fixture
async def catalogue(owner):
    """Seven rows of a brand of their own, and a second brand of one row."""
    brand = f"Prueba-{uuid.uuid4().hex[:8]}"
    other = f"Otra-{uuid.uuid4().hex[:8]}"
    created: list[str] = []
    async with owner.begin() as conn:
        for b, (category, model) in [(brand, r) for r in ROWS] + [(other, ("DRONE_STAB", "Solo"))]:
            created.append(
                (
                    await conn.execute(
                        text(
                            "INSERT INTO equipment_models (brand, model, category, weight_g) "
                            "VALUES (:b, :m, :c, 249) RETURNING CAST(id AS text)"
                        ),
                        {"b": b, "m": model, "c": category},
                    )
                ).scalar_one()
            )
    yield {"brand": brand, "other": other}
    async with owner.begin() as conn:
        await conn.execute(
            text("DELETE FROM equipment_models WHERE id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": created},
        )


def _page(client, **params):
    res = client.get(PAGE, params=params, headers=AUTH)
    assert res.status_code == 200, res.text
    return res.json()


# --- the order, and walking it --------------------------------------------------


async def test_the_order_is_shelf_then_brand_then_model(client, catalogue):
    body = _page(client, brand=catalogue["brand"], limit=100)
    names = [(i["category"], i["model"]) for i in body["items"]]
    rank = {c.value: n for n, c in enumerate(SHELF_ORDER)}
    assert names == sorted(names, key=lambda x: (rank[x[0]], x[1]))
    assert names[0] == ("DRONE_STAB", "Air 3")
    assert names[-1] == ("ACCESSORY", "Mochila 100% estanca")
    assert body["total"] == len(ROWS)


async def test_walking_the_pages_sees_every_row_once_and_in_the_same_order(client, catalogue):
    whole = [i["id"] for i in _page(client, brand=catalogue["brand"], limit=100)["items"]]
    walked: list[str] = []
    for offset in range(0, len(ROWS) + 2, 2):
        page = _page(client, brand=catalogue["brand"], limit=2, offset=offset)
        assert page["total"] == len(ROWS)
        assert page["limit"] == 2 and page["offset"] == offset
        walked.extend(i["id"] for i in page["items"])
    assert walked == whole
    assert len(set(walked)) == len(ROWS)


def test_the_order_ends_on_the_id_tiebreak():
    """The belt of the order is written in the SQL, not only implied by an index."""
    from aerset_api.routes.catalog import EquipmentModel, catalogue_order

    order = catalogue_order()
    assert order[-1] is EquipmentModel.id
    assert order[1:3] == (EquipmentModel.brand, EquipmentModel.model)


async def test_a_page_past_the_end_is_empty_with_the_real_total(client, catalogue):
    body = _page(client, brand=catalogue["brand"], limit=24, offset=240)
    assert body["items"] == []
    assert body["total"] == len(ROWS)


# --- the filters ----------------------------------------------------------------


async def test_the_shelf_narrows_the_page_and_the_total_but_not_the_chips(client, catalogue):
    body = _page(client, brand=catalogue["brand"], category="BATTERY")
    assert {i["model"] for i in body["items"]} == {"Batería Mini 4 Pro", "Bateria Air 3"}
    assert body["total"] == 2
    # The chips count the brand's rows on EVERY shelf: the shelf filter is ignored.
    assert body["shelf_counts"] == {
        "DRONE_STAB": 2,
        "DRONE_FPV": 1,
        "BATTERY": 2,
        "FILTER": 1,
        "ACCESSORY": 1,
    }


async def test_the_chips_honour_the_search_and_the_brand(client, catalogue):
    body = _page(client, brand=catalogue["brand"], q="mini 4")
    assert body["shelf_counts"] == {"DRONE_STAB": 1, "BATTERY": 1, "FILTER": 1}
    assert body["total"] == 3


async def test_the_search_folds_accents_on_both_sides(client, catalogue):
    typed_plain = _page(client, brand=catalogue["brand"], q="bateria")
    typed_accent = _page(client, brand=catalogue["brand"], q="  BATERÍA  ")
    expected = {"Batería Mini 4 Pro", "Bateria Air 3"}
    assert {i["model"] for i in typed_plain["items"]} == expected
    assert {i["model"] for i in typed_accent["items"]} == expected


async def test_every_word_must_appear_in_any_order(client, catalogue):
    body = _page(client, brand=catalogue["brand"], q="pro mini bateria")
    assert [i["model"] for i in body["items"]] == ["Batería Mini 4 Pro"]


async def test_the_search_reads_the_brand_too(client, catalogue):
    body = _page(client, q=f"{catalogue['other']} solo")
    assert [i["model"] for i in body["items"]] == ["Solo"]


async def test_a_wildcard_in_the_search_is_a_character_not_a_pattern(client, catalogue):
    """`%` and `_` are escaped: «100%» finds the one name that carries it."""
    assert [i["model"] for i in _page(client, brand=catalogue["brand"], q="100%")["items"]] == [
        "Mochila 100% estanca"
    ]
    assert _page(client, brand=catalogue["brand"], q="%")["total"] == 1
    assert _page(client, brand=catalogue["brand"], q="_")["total"] == 0


async def test_the_brands_are_the_whole_catalogues_whatever_the_filter(client, catalogue):
    body = _page(client, brand=catalogue["brand"], q="avata")
    assert catalogue["brand"] in body["brands"]
    assert catalogue["other"] in body["brands"]
    assert len(body["brands"]) == len(set(body["brands"]))


async def test_an_unknown_brand_is_an_empty_result_not_an_error(client):
    body = _page(client, brand="Nadie-" + uuid.uuid4().hex)
    assert body["items"] == [] and body["total"] == 0 and body["shelf_counts"] == {}


# --- the frontiers --------------------------------------------------------------


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"category": "SUBMARINE"}, {"q": "x" * 201}],
)
async def test_what_the_page_refuses(client, params):
    assert client.get(PAGE, params=params, headers=AUTH).status_code == 422


async def test_the_page_needs_a_session(client):
    assert client.get(PAGE).status_code == 401


async def test_the_whole_list_is_still_the_whole_list(client, catalogue):
    """The four readers of `GET /v1/equipment-models` still get every row."""
    res = client.get("/v1/equipment-models", headers=AUTH)
    assert res.status_code == 200
    body = res.json()
    assert isinstance(body, list)
    mine = [m for m in body if m["brand"] == catalogue["brand"]]
    assert len(mine) == len(ROWS)


# --- the pure half --------------------------------------------------------------


def test_fold_and_words():
    assert fold("  DJI   Batería  Mini ") == "dji bateria mini"
    assert fold("Ñandú") == "nandu"
    assert search_words("  Mini   4 ") == ["mini", "4"]
    assert search_words(None) == []
    assert search_words("   ") == []
