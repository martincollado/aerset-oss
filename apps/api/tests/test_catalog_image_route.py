# SPDX-License-Identifier: AGPL-3.0-or-later
"""The catalog photo: the right store, and three 404s instead of a bare 500.

Review **#166**, finding B1. Two bugs in one route, and only one of them was
local:

1. **It asked for the CATALOG's bucket and the DOCUMENTS' directory.** With
   `STORAGE_BACKEND=local` that means looking for the photos in
   `/tmp/aerset-documents/catalog/…` while the back office writes them to
   `/tmp/aerset-catalog` — six broken images at once in `/studio/catalog` on
   any laptop, with the five files sitting in the repository. Not a missing
   datum: a missing path. `apps/api/config.py` had no `catalog_local_dir` at all,
   and the `api` container did not even mount `./.catalog-local`.
2. **A row pointing at an absent object answered 500**, `text/plain`, 21 bytes,
   with no `x-request-id`. That is issue #129's decision, which lived only in the
   back office: a 500 says «I am broken» and this is not broken — the record
   exists and the photo does not. And the one 404 that did exist carried the
   message of the WRONG case: a non-existent id answered «Ese modelo no tiene
   foto», which is the normal state of 38 of the 69 records.

What is NOT changed, and is checked here as well: an outage of the store is still
a 500. An `except Exception` there would turn a bucket falling over into a
reassuring «no photo» — the same shape of bug as a protected-area lookup that
fails open.

It goes through the real ASGI stack with the `aerset_app` role and needs the
local database; it SKIPS —never passes silently— when unreachable.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

AUTH = {"Authorization": "Bearer dev-bypass-token"}

#: A one-pixel PNG, so what travels is a real image and not a text file with a
#: `.png` on the end.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)

pytestmark = pytest.mark.asyncio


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
def catalog_on_disk(tmp_path, monkeypatch):
    """A catalog store of its own, separate from the documents one.

    Two directories and not one, deliberately: with a single one the test would
    pass even with the bug, which is precisely a route reading the wrong store.
    """
    catalog = tmp_path / "catalog"
    documents = tmp_path / "documents"
    catalog.mkdir()
    documents.mkdir()
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("CATALOG_LOCAL_DIR", str(catalog))
    monkeypatch.setenv("STORAGE_LOCAL_DIR", str(documents))
    return catalog


@pytest.fixture
def client(monkeypatch, catalog_on_disk):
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


@pytest_asyncio.fixture
async def models(owner):
    """Three records: one with a real photo, one with none, and one GHOST.

    The third is the one that used to 500, and it is not hypothetical: issue #124
    measured that the ids of `equipment_models` differ between environments, so
    any half-finished copy of photos leaves records exactly like this one.
    """
    suffix = uuid.uuid4().hex[:8]
    created: list[str] = []
    async with owner.begin() as conn:
        ids = {}
        for label, key in (
            ("con-foto", f"catalog/{suffix}/real.png"),
            ("sin-foto", None),
            ("fantasma", f"catalog/{suffix}/no-esta.png"),
        ):
            row = (
                await conn.execute(
                    text(
                        "INSERT INTO equipment_models "
                        "(brand, model, category, weight_g, image_path) "
                        "VALUES (:b, :m, 'DRONE_STAB', 249, :k) RETURNING CAST(id AS text)"
                    ),
                    {"b": f"Prueba {suffix}", "m": label, "k": key},
                )
            ).scalar_one()
            ids[label] = row
            created.append(row)
    yield ids | {"clave_real": f"catalog/{suffix}/real.png"}
    async with owner.begin() as conn:
        await conn.execute(
            text("DELETE FROM equipment_models WHERE id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": created},
        )


async def test_the_photo_is_read_from_the_catalog_store(client, models, catalog_on_disk):
    """The bug itself. The bytes are written ONLY into the catalog store, so with
    the documents' directory —which is what the route asked for— this is a 404
    and the studio paints a broken image."""
    file = catalog_on_disk / models["clave_real"]
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(PNG)

    r = client.get(f"/v1/equipment-models/{models['con-foto']}/image", headers=AUTH)
    assert r.status_code == 200, r.text
    assert r.content == PNG
    assert r.headers["content-type"] == "image/png"


async def test_a_model_that_does_not_exist_says_exactly_that(owner, client):
    """It used to answer «Ese modelo no tiene foto», which is the sentence of the
    normal state of most of the catalog: a wrong address read as an empty record.

    It takes `owner` even though it seeds nothing: the request does reach the
    database to learn the row is absent, and without the guard it explodes with
    `ConnectionRefusedError` on a machine with no Postgres where every sibling
    skips — the `test_team_invitations.py` correction, same shape.
    """
    r = client.get(f"/v1/equipment-models/{uuid.uuid4()}/image", headers=AUTH)
    assert r.status_code == 404
    assert "No existe ese modelo" in r.json()["detail"]


async def test_a_model_with_no_photo_is_the_normal_state(client, models):
    r = client.get(f"/v1/equipment-models/{models['sin-foto']}/image", headers=AUTH)
    assert r.status_code == 404
    assert "no tiene foto" in r.json()["detail"]


async def test_a_ghost_is_a_404_and_not_a_500(client, models):
    """The one that answered 500. The record exists and the photo does not, which
    is what a 404 means."""
    r = client.get(f"/v1/equipment-models/{models['fantasma']}/image", headers=AUTH)
    assert r.status_code == 404
    # And its own message: neither of the other two cases.
    assert "no está en el almacén" in r.json()["detail"]


async def test_a_ghost_is_reported_with_the_word_the_rest_of_the_system_uses(client, models):
    """`catalog_image_ghost`, the same one the back office and the worker's sweep
    write, so both halves of the system can be searched with one term. And only
    this case logs: an alert that fires on 38 records is one nobody reads."""
    import structlog

    with structlog.testing.capture_logs() as lines:
        client.get(f"/v1/equipment-models/{models['fantasma']}/image", headers=AUTH)
        client.get(f"/v1/equipment-models/{models['sin-foto']}/image", headers=AUTH)
    ghosts = [line for line in lines if line["event"] == "catalog_image_ghost"]
    assert len(ghosts) == 1
    assert ghosts[0]["log_level"] == "error"
    assert ghosts[0]["model"] == models["fantasma"]


def test_an_outage_of_the_store_is_still_a_500():
    """What separates the reply from a real failure is the TYPE.

    A 403, a timeout or a bucket falling over are not «that key is not there», and
    answering them with a reassuring 404 would hide an incident behind the normal
    state of most of the catalog.
    """
    from aerset_api.routes.catalog import _is_missing_object

    assert _is_missing_object(FileNotFoundError("no such file")) is True
    assert _is_missing_object(PermissionError("403")) is False
    assert _is_missing_object(TimeoutError()) is False
    assert _is_missing_object(RuntimeError("el bucket no contesta")) is False
