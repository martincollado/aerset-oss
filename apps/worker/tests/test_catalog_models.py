# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker turns an uploaded 3D source into the derivative the product
serves (issue #273) — and what it does when it cannot.

The optimiser is INJECTED, so the whole pass runs without Node: what is pinned
is the claim, the store, the row and the failure, which is where a queue lies
in silence. Reference data, no RLS: the rows are the test's own and are
retired by id (`test_tests_own_their_rows.py`).

It needs the local Postgres; it skips — never passes in silence — without it.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
import pytest_asyncio
from aerset_worker.glb_nose import NoseReading
from aerset_worker.jobs.catalog_models import optimize_catalog_models
from sqlalchemy import text

from aerset_domain.catalog_models3d import source_key
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
pytestmark = pytest.mark.asyncio

GLB = b"glTF" + bytes(28)


@pytest_asyncio.fixture
async def factory():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


@pytest.fixture
def store(tmp_path, monkeypatch):
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("CATALOG_LOCAL_DIR", str(catalog))
    from aerset_worker.settings import get_settings

    get_settings.cache_clear()
    yield catalog
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def queued(factory, store):
    """One queued row whose source is in the store, retired afterwards."""
    suffix = uuid.uuid4().hex[:8]
    key = source_key("pending", suffix)
    (store / key).parent.mkdir(parents=True)
    (store / key).write_bytes(GLB)
    async with factory() as session:
        model_id = (
            await session.execute(
                text(
                    "INSERT INTO equipment_models (brand, model, category, weight_g, "
                    "model_source_path, model_status, model_author, model_licence, model_source_url) "
                    "VALUES (:b, 'Prueba 3D', 'DRONE_STAB', 249, :k, 'queued', 'alguien', "
                    "'CC BY 4.0', 'https://example.test/obra') RETURNING CAST(id AS text)"
                ),
                {"b": f"T273 {suffix}", "k": key},
            )
        ).scalar_one()
        await session.commit()
    yield {"id": model_id, "key": key}
    async with factory() as session:
        await session.execute(
            text("DELETE FROM equipment_models WHERE id = CAST(:id AS uuid)"), {"id": model_id}
        )
        await session.commit()


async def _row(factory, model_id: str):
    async with factory() as session:
        return (
            await session.execute(
                text(
                    "SELECT model_status, model_path, model_error, model_yaw_deg, "
                    "model_yaw_auto_deg FROM equipment_models WHERE id = CAST(:id AS uuid)"
                ),
                {"id": model_id},
            )
        ).first()


async def test_a_queued_row_becomes_ready_with_its_derivative_in_the_store(factory, store, queued):
    async def fake_optimize(src: Path, dst: Path) -> None:
        assert src.read_bytes() == GLB  # noqa: ASYNC240 — a test double writing to a temp dir
        dst.write_bytes(b"glTF" + b"small")  # noqa: ASYNC240 — a test double writing to a temp dir

    def nose(data: bytes) -> NoseReading:
        assert data == GLB
        return NoseReading(0.3, 0.5, 0.8, -90.0, 90)

    report = await optimize_catalog_models(factory=factory, optimize=fake_optimize, detect=nose)
    assert report == {"ready": 1, "failed": 0}
    row = await _row(factory, queued["id"])
    assert row.model_status == "ready"
    assert row.model_path.startswith(f"catalog/{queued['id']}/model/web-")
    assert (store / row.model_path).read_bytes() == b"glTFsmall"
    # The proposal lands beside the derivative and the CHOICE stays untouched:
    # nobody chose, so the API will serve the detected 90.
    assert (row.model_yaw_deg, row.model_yaw_auto_deg) == (None, 90)


async def test_a_nose_the_detector_cannot_read_still_leaves_the_row_ready(factory, store, queued):
    async def fake_optimize(src: Path, dst: Path) -> None:
        dst.write_bytes(b"glTF" + b"small")  # noqa: ASYNC240 — a test double writing to a temp dir

    def blind(data: bytes) -> NoseReading | None:
        return None

    def broken(data: bytes) -> NoseReading | None:
        raise ValueError("malformed accessor")

    assert await optimize_catalog_models(factory=factory, optimize=fake_optimize, detect=blind) == {
        "ready": 1,
        "failed": 0,
    }
    row = await _row(factory, queued["id"])
    assert (row.model_status, row.model_yaw_auto_deg) == ("ready", None)
    # Requeue and let the detector BLOW UP: the derivative is the product and
    # the proposal is a convenience, so the row is ready all the same.
    async with factory() as session:
        await session.execute(
            text(
                "UPDATE equipment_models SET model_status = 'queued', model_path = NULL "
                "WHERE id = CAST(:id AS uuid)"
            ),
            {"id": queued["id"]},
        )
        await session.commit()
    assert await optimize_catalog_models(
        factory=factory, optimize=fake_optimize, detect=broken
    ) == {
        "ready": 1,
        "failed": 0,
    }
    assert (await _row(factory, queued["id"])).model_status == "ready"


async def test_an_optimiser_that_fails_leaves_failed_with_its_words_and_never_queued(
    factory, store, queued
):
    async def broken(src: Path, dst: Path) -> None:
        raise RuntimeError("gltf-transform salió con 1: bad texture")

    report = await optimize_catalog_models(factory=factory, optimize=broken)
    assert report == {"ready": 0, "failed": 1}
    row = await _row(factory, queued["id"])
    assert row.model_status == "failed"
    assert row.model_path is None
    assert "bad texture" in row.model_error
    # A second pass does not touch it: a failure is a fact for a person, not a
    # retry loop that costs a subprocess a minute for ever.
    assert await optimize_catalog_models(factory=factory, optimize=broken) == {
        "ready": 0,
        "failed": 0,
    }


async def test_a_source_replaced_under_a_running_pass_is_not_marked_ready(factory, store, queued):
    async def swap_then_optimize(src: Path, dst: Path) -> None:
        async with factory() as session:
            await session.execute(
                text(
                    "UPDATE equipment_models SET model_source_path = :k "
                    "WHERE id = CAST(:id AS uuid)"
                ),
                {"k": source_key(queued["id"], "newer"), "id": queued["id"]},
            )
            await session.commit()
        dst.write_bytes(b"glTF" + b"old")  # noqa: ASYNC240 — a test double writing to a temp dir

    report = await optimize_catalog_models(factory=factory, optimize=swap_then_optimize)
    assert report["ready"] == 0
    row = await _row(factory, queued["id"])
    assert row.model_status == "queued"
    assert row.model_path is None


async def test_a_requeued_row_gets_a_NEW_derivative_key_and_never_overwrites(
    factory, store, queued
):
    """Measured in stg (2026-09-20): the derivative used to share the source's
    token, so re-queuing a row to rebuild it wrote over the object already
    there — an overwrite, which in GCS needs `storage.objects.delete`, a verb
    the worker's catalogue role does not hold on purpose. 403, row `failed`.
    A laptop's store is a directory and overwrote in silence. Each pass now
    mints its own key; the old derivative stays as an orphan for the sweep."""
    from sqlalchemy import text

    calls = 0

    async def fake_optimize(src: Path, dst: Path) -> None:
        nonlocal calls
        calls += 1
        dst.write_bytes(b"glTF" + f"pass{calls}".encode())  # noqa: ASYNC240 — a test double writing to a temp dir

    await optimize_catalog_models(factory=factory, optimize=fake_optimize, detect=lambda _d: None)
    first = (await _row(factory, queued["id"])).model_path
    async with factory() as session:
        await session.execute(
            text("UPDATE equipment_models SET model_status = 'queued' WHERE id = :id"),
            {"id": queued["id"]},
        )
        await session.commit()
    await optimize_catalog_models(factory=factory, optimize=fake_optimize, detect=lambda _d: None)
    second = (await _row(factory, queued["id"])).model_path

    assert first != second, "the second pass wrote over the first derivative"
    token = queued["key"].rsplit("source-", 1)[-1].removesuffix(".glb")
    assert first.startswith(f"catalog/{queued['id']}/model/web-{token}-")
    assert second.startswith(f"catalog/{queued['id']}/model/web-{token}-")
    assert (store / second).read_bytes() == b"glTFpass2"
    assert (store / first).read_bytes() == b"glTFpass1", "the old one is an orphan, not gone"
