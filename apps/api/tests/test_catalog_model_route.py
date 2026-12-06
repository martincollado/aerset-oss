# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/equipment-models/{id}/model` serves the DERIVATIVE, and only for a
`ready` row (issue #273). Same three 404s as the photo, and the same store.

It needs the local Postgres; it skips — never passes in silence — without it.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
AUTH = {"Authorization": "Bearer dev-bypass-token"}
GLB = b"glTF" + bytes(12)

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
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("CATALOG_LOCAL_DIR", str(catalog))
    monkeypatch.setenv("STORAGE_LOCAL_DIR", str(tmp_path / "documents"))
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
    suffix = uuid.uuid4().hex[:8]
    created: list[str] = []
    credit = "'alguien', 'CC BY 4.0', 'https://example.test/obra'"
    async with owner.begin() as conn:
        ids = {}
        # label, status, source, derivative, credited, chosen yaw, detected yaw
        for label, status, src, web, credited, chosen, auto in (
            (
                "listo",
                "ready",
                f"catalog/{suffix}/source.glb",
                f"catalog/{suffix}/web.glb",
                True,
                270,
                90,
            ),
            ("en-cola", "queued", f"catalog/{suffix}/source2.glb", None, True, None, None),
            (
                "fantasma",
                "ready",
                f"catalog/{suffix}/source3.glb",
                f"catalog/{suffix}/no-esta.glb",
                True,
                None,
                None,
            ),
            ("sin-modelo", None, None, None, False, None, None),
            (
                "propio",
                "ready",
                f"catalog/{suffix}/own.glb",
                f"catalog/{suffix}/own-web.glb",
                False,
                None,
                90,
            ),
        ):
            row = (
                await conn.execute(
                    text(
                        "INSERT INTO equipment_models (brand, model, category, weight_g, "
                        "model_source_path, model_path, model_status, model_author, "
                        "model_licence, model_source_url, model_yaw_deg, model_yaw_auto_deg) "
                        "VALUES (:b, :m, 'DRONE_STAB', 249, "
                        f":s, :w, :st, {credit if credited else 'NULL, NULL, NULL'}, :y, :a) "
                        "RETURNING CAST(id AS text)"
                    ),
                    {
                        "b": f"Prueba {suffix}",
                        "m": label,
                        "s": src,
                        "w": web,
                        "st": status,
                        "y": chosen,
                        "a": auto,
                    },
                )
            ).scalar_one()
            ids[label] = row
            created.append(row)
    yield ids | {"clave_real": f"catalog/{suffix}/web.glb"}
    async with owner.begin() as conn:
        await conn.execute(
            text("DELETE FROM equipment_models WHERE id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": created},
        )


async def test_a_ready_row_serves_its_derivative_immutably(client, models, catalog_on_disk):
    path = catalog_on_disk / models["clave_real"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(GLB)
    res = client.get(f"/v1/equipment-models/{models['listo']}/model", headers=AUTH)
    assert res.status_code == 200
    assert res.content == GLB
    assert res.headers["content-type"].startswith("model/gltf-binary")
    assert "immutable" in res.headers["cache-control"]


async def test_the_list_publishes_has_model_and_the_credit_only_when_ready(client, models):
    rows = {r["id"]: r for r in client.get("/v1/equipment-models", headers=AUTH).json()}
    ready, queued, none = rows[models["listo"]], rows[models["en-cola"]], rows[models["sin-modelo"]]
    assert ready["has_model"] is True and ready["model_author"] == "alguien"
    assert ready["model_licence"] == "CC BY 4.0"
    assert queued["has_model"] is False and queued["model_author"] is None
    assert none["has_model"] is False
    # The derivative's VERSION rides beside `has_model` (2026-09-21): the token
    # of the served key and never the key itself, for the model's URL — the
    # web's proxy serves the file `immutable`, so a rebuilt model needs a new
    # address or every browser keeps the old bytes. Measured in stg.
    version = ready["model_version"]
    assert isinstance(version, str) and version and "/" not in version
    assert not version.endswith(".glb") and not version.startswith("web-")
    assert queued["model_version"] is None and none["model_version"] is None


async def test_own_work_has_a_model_and_no_credit_and_the_yaw_is_resolved(client, models):
    """Amended 2026-09-19: no credit is own work, not «no model»; and the yaw a
    client reads is ONE number — the person's choice over the worker's
    measurement over nothing — so no screen learns there are two columns."""
    rows = {r["id"]: r for r in client.get("/v1/equipment-models", headers=AUTH).json()}
    own, chosen = rows[models["propio"]], rows[models["listo"]]
    assert own["has_model"] is True
    assert (own["model_author"], own["model_licence"], own["model_source_url"]) == (
        None,
        None,
        None,
    )
    assert own["model_yaw_deg"] == 90  # nobody chose: the detection serves
    assert chosen["model_yaw_deg"] == 270  # a choice beats the detection
    assert rows[models["fantasma"]]["model_yaw_deg"] == 0  # neither: nothing


async def test_queued_missing_and_ghost_are_three_different_404s(client, models, caplog):
    res_queued = client.get(f"/v1/equipment-models/{models['en-cola']}/model", headers=AUTH)
    res_none = client.get(f"/v1/equipment-models/{models['sin-modelo']}/model", headers=AUTH)
    res_ghost = client.get(f"/v1/equipment-models/{models['fantasma']}/model", headers=AUTH)
    res_404 = client.get(f"/v1/equipment-models/{uuid.uuid4()}/model", headers=AUTH)
    assert (res_queued.status_code, res_none.status_code, res_ghost.status_code) == (404, 404, 404)
    assert res_404.status_code == 404
    assert "no tiene modelo 3D" in res_queued.json()["detail"]
    assert "no está en el almacén" in res_ghost.json()["detail"]
    assert res_ghost.json()["detail"] != res_none.json()["detail"]
