# SPDX-License-Identifier: AGPL-3.0-or-later
"""The MEDIA half of the nightly sweep, and the reconciliation of the LEDGER (#383).

What is pinned here, against a real Postgres and a store on disk:

1. a squared studio is CLEAN and its reading of the bucket is written beside the
   ledger (`bucket_bytes`, `bucket_objects`, `reconciled_at`);
2. an orphan is denounced and LEFT where it is; a ghost goes red with the same
   words as the other two halves;
3. an expired reservation frees its bytes and its half-uploaded object is deleted —
   the one ephemeral of that bucket;
4. a ledger that disagrees with its own rows is `media_ledger_drift` at ERROR and
   turns `report_storage` red: the 402 of an upload is decided with that number.
   **It is reported, never corrected.**

It connects as the OWNER, like the worker. The studio is this test's own and the
media directory is a temporary one squared with whatever media the database
already holds, so the counts measure this case and not the laptop.
"""

import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from aerset_worker.jobs import storage_sweep
from aerset_worker.settings import Settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from structlog.testing import capture_logs

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1 FROM tenant_storage LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos no disponible o sin la 0161: {exc}")
    yield async_sessionmaker(bind=engine, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def studio(factory):
    tenant = f"media-{uuid.uuid4().hex[:8]}"
    async with factory() as session:
        await session.execute(
            text('INSERT INTO "organization"(id, name, slug) VALUES (:t, :t, :t)'), {"t": tenant}
        )
        await session.commit()
    yield tenant
    async with factory() as session:
        await session.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": tenant})
        await session.commit()


def _write(root: Path, key: str, size: int, *, age: timedelta = timedelta(days=2)) -> None:
    target = root / key
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"\0" * size)
    when = (datetime.now(UTC) - age).timestamp()
    os.utime(target, (when, when))


@pytest_asyncio.fixture
async def media_dir(tmp_path, monkeypatch, factory):
    root = tmp_path / "media"
    root.mkdir()
    async with factory() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT object_key, size_bytes FROM app_platform_media_objects() "
                    "WHERE kind <> 'media_upload'"
                )
            )
        ).all()
    for key, size in rows:
        _write(root, key, int(size))
    settings = Settings(
        storage_backend="local",
        storage_local_dir=str(tmp_path / "docs"),
        catalog_local_dir=str(tmp_path / "catalog"),
        media_local_dir=str(root),
    )
    monkeypatch.setattr(storage_sweep, "get_settings", lambda: settings)
    return root


async def _item(factory, tenant: str, size: int) -> str:
    """A media row written as the TENANT, so the trigger moves the ledger."""
    item = str(uuid.uuid4())
    key = f"{tenant}/media/{item}.mp4"
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await session.execute(
            text(
                "INSERT INTO media_items (id, tenant_id, kind, object_key, size_bytes, "
                "content_type, original_filename) VALUES (:id, :t, 'video', :k, :s, "
                "'video/mp4', 'toma.mp4')"
            ),
            {"id": item, "t": tenant, "k": key, "s": size},
        )
        await session.commit()
    return key


async def _ledger(factory, tenant: str):
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform', 'on', true)"))
        return (
            (
                await session.execute(
                    text("SELECT * FROM tenant_storage WHERE tenant_id = :t"), {"t": tenant}
                )
            )
            .mappings()
            .one()
        )


def _only(lines, event):
    return [x for x in lines if x["event"] == event and x.get("store") == storage_sweep.MEDIA]


class TestTheSquaredStudio:
    async def test_it_is_clean_and_its_reading_is_written(self, factory, studio, media_dir):
        key = await _item(factory, studio, 1234)
        _write(media_dir, key, 1234)

        with capture_logs() as lines:
            result = await storage_sweep._sweep_media(factory)

        assert result["fantasmas"] == 0 and result["libro_descuadrado"] == 0
        assert not [x for x in _only(lines, "media_ledger_drift") if x["tenant"] == studio]
        ledger = await _ledger(factory, studio)
        assert ledger["media_bytes"] == 1234
        assert ledger["bucket_bytes"] == 1234 and ledger["bucket_objects"] == 1
        assert ledger["drift_bytes"] == 0 and ledger["reconciled_at"] is not None


class TestOrphansAndGhosts:
    async def test_an_orphan_is_denounced_and_left(self, factory, studio, media_dir):
        key = await _item(factory, studio, 10)
        _write(media_dir, key, 10)
        loose = f"{studio}/media/{uuid.uuid4()}.mp4"
        _write(media_dir, loose, 99)

        with capture_logs() as lines:
            result = await storage_sweep._sweep_media(factory)

        orphans = _only(lines, "storage_orphans_found")
        assert orphans and loose in orphans[0]["keys"]
        assert result["huerfanos"] >= 1
        assert (media_dir / loose).exists(), "the sweep deleted an orphan: it must only report"

    async def test_a_ghost_goes_red(self, factory, studio, media_dir):
        key = await _item(factory, studio, 10)  # no object written

        with capture_logs() as lines:
            result = await storage_sweep._sweep_media(factory)

        ghosts = _only(lines, "storage_ghosts_found")
        assert ghosts and key in ghosts[0]["keys"]
        assert result["fantasmas"] >= 1
        with pytest.raises(storage_sweep.GhostsFound):
            # The whole report goes red with it.
            await storage_sweep.report_storage(factory)


class TestTheExpiredReservation:
    async def test_it_frees_its_bytes_and_its_object_is_deleted(self, factory, studio, media_dir):
        key = f"{studio}/media/{uuid.uuid4()}.mp4"
        _write(media_dir, key, 500)
        async with factory() as session:
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio}
            )
            await session.execute(
                text(
                    "INSERT INTO media_uploads (tenant_id, kind, object_key, declared_bytes, "
                    "content_type, original_filename, created_at, expires_at) VALUES (:t, "
                    "'video', :k, 500, 'video/mp4', 'x.mp4', now() - interval '2 days', "
                    "now() - interval '1 hour')"
                ),
                {"t": studio, "k": key},
            )
            await session.commit()

        result = await storage_sweep._sweep_media(factory)

        assert result["reservas_caducadas"] >= 1
        assert not (media_dir / key).exists()
        async with factory() as session:
            await session.execute(text("SELECT set_config('app.platform', 'on', true)"))
            left = (
                await session.execute(
                    text("SELECT count(*) FROM media_uploads WHERE object_key = :k"), {"k": key}
                )
            ).scalar_one()
        assert left == 0


class TestTheDriftedLedger:
    async def test_it_is_reported_at_error_and_never_corrected(self, factory, studio, media_dir):
        key = await _item(factory, studio, 1000)
        _write(media_dir, key, 1000)
        async with factory() as session:
            await session.execute(text("SELECT set_config('app.platform', 'on', true)"))
            await session.execute(
                text("UPDATE tenant_storage SET media_bytes = 5 WHERE tenant_id = :t"),
                {"t": studio},
            )
            await session.commit()

        with capture_logs() as lines:
            result = await storage_sweep._sweep_media(factory)

        drift = [x for x in _only(lines, "media_ledger_drift") if x["tenant"] == studio]
        assert drift and drift[0]["ledger_bytes"] == 5 and drift[0]["rows_bytes"] == 1000
        assert drift[0]["log_level"] == "error"
        assert result["libro_descuadrado"] >= 1
        ledger = await _ledger(factory, studio)
        assert ledger["media_bytes"] == 5, "the reconciliation corrected the ledger"
        assert ledger["drift_bytes"] == 5 - 1000
