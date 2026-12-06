# SPDX-License-Identifier: AGPL-3.0-or-later
"""The media library's LEDGER and its two quotas, against a real Postgres (#383, 0161).

What is measured here and nowhere else:

- **the ledger moves with its rows**: a `media_items` row written by the APP role
  moves `tenant_storage` in the same transaction (the definer trigger), and its
  delete gives the bytes back;
- **the app role cannot write the ledger**: `INSERT` and `UPDATE` are refused out
  loud — the add-on's bytes are the webhook's, through a definer;
- **another studio sees nothing**, and no context sees nothing (FORCE);
- **the quota math is the function's**: a reservation counts, a file larger than
  the plan is refused with whether a plan above takes it, a full capacity is a 402
  that deletes nothing, a downgrade keeps the files and blocks the next upload;
- **the download cap**: bytes handed out this month, a 402 before the URL;
- **`/v1/tenant` paints what refuses**, and only while the switch is on;
- **the account deletion hands the media keys back**.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from aerset_api import tenancy
from aerset_api.auth import set_tenant_context
from aerset_api.config import get_settings
from aerset_api.refusals import StorageQuotaExhausted
from aerset_domain.entitlements import GB, MB
from aerset_domain.persistence.database import build_session_factory

pytestmark = pytest.mark.asyncio


async def _insert_item(session, tenant: str, *, size: int, poster: int = 0) -> str:
    item = str(uuid.uuid4())
    await session.execute(
        text(
            "INSERT INTO media_items (id, tenant_id, kind, object_key, size_bytes, content_type, "
            "original_filename, poster_key, poster_bytes) VALUES (:id, :t, 'video', :k, :s, "
            "'video/mp4', 'toma.mp4', :pk, :pb)"
        ),
        {
            "id": item,
            "t": tenant,
            "k": f"{tenant}/media/{item}.mp4",
            "s": size,
            "pk": f"{tenant}/media-poster/{item}.webp" if poster else None,
            "pb": poster,
        },
    )
    return item


@pytest_asyncio.fixture
async def as_tenant(black_box_engine):
    """`async with as_tenant(t) as s:` — the APP role, the tenant context set."""
    factory = build_session_factory(black_box_engine)

    class _Ctx:
        def __init__(self, tenant):
            self.tenant = tenant

        async def __aenter__(self):
            self.session = factory()
            s = await self.session.__aenter__()
            if self.tenant:
                await set_tenant_context(s, self.tenant)
            return s

        async def __aexit__(self, *exc):
            await self.session.__aexit__(*exc)

    return _Ctx


async def _ledger(admin_engine, tenant: str):
    async with admin_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.platform', 'on', true)"))
        return (
            await conn.execute(
                text("SELECT media_bytes, media_items FROM tenant_storage WHERE tenant_id = :t"),
                {"t": tenant},
            )
        ).first()


async def _set_plan(admin_engine, tenant: str, plan: str) -> None:
    async with admin_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await conn.execute(
            text("UPDATE tenant_settings SET plan = :p WHERE tenant_id = :t"),
            {"p": plan, "t": tenant},
        )


class TestTheLedgerMovesWithItsRows:
    async def test_a_row_written_by_the_app_role_moves_the_ledger(
        self, black_box_admin_engine, black_box_studios, as_tenant
    ):
        tenant = black_box_studios["tenants"][0]
        async with as_tenant(tenant) as s:
            first = await _insert_item(s, tenant, size=3 * MB, poster=50_000)
            await _insert_item(s, tenant, size=7 * MB)
            await s.commit()
        assert tuple(await _ledger(black_box_admin_engine, tenant)) == (10 * MB + 50_000, 2)

        async with as_tenant(tenant) as s:
            await s.execute(text("DELETE FROM media_items WHERE id = :id"), {"id": first})
            await s.commit()
        assert tuple(await _ledger(black_box_admin_engine, tenant)) == (7 * MB, 1)

    async def test_the_cascade_of_a_studio_takes_the_ledger_with_it(
        self, black_box_admin_engine, black_box_studios, as_tenant
    ):
        tenant = black_box_studios["tenants"][1]
        async with as_tenant(tenant) as s:
            await _insert_item(s, tenant, size=MB)
            await s.commit()
        async with black_box_admin_engine.begin() as conn:
            await conn.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": tenant})
        assert await _ledger(black_box_admin_engine, tenant) is None


class TestTheAppRoleCannotWriteTheLedger:
    @pytest.mark.parametrize(
        "statement",
        [
            "UPDATE tenant_storage SET extra_bytes = 999999999999 WHERE tenant_id = :t",
            "INSERT INTO tenant_storage (tenant_id, extra_bytes) VALUES (:t, 999999999999)",
        ],
    )
    async def test_out_loud(self, black_box_studios, as_tenant, statement):
        tenant = black_box_studios["tenants"][0]
        async with as_tenant(tenant) as s:
            with pytest.raises(DBAPIError, match="permission denied"):
                await s.execute(text(statement), {"t": tenant})


class TestAnotherStudioSeesNothing:
    async def test_items_ledger_and_reservations(self, black_box_studios, as_tenant):
        mine, theirs = black_box_studios["tenants"]
        async with as_tenant(mine) as s:
            await _insert_item(s, mine, size=MB)
            await s.execute(
                text(
                    "INSERT INTO media_uploads (tenant_id, kind, object_key, declared_bytes, "
                    "content_type, original_filename, expires_at) VALUES (:t, 'photo', :k, 5, "
                    "'image/jpeg', 'a.jpg', now() + interval '1 hour')"
                ),
                {"t": mine, "k": f"{mine}/media/{uuid.uuid4()}.jpg"},
            )
            await s.commit()
        for tenant in (theirs, None):
            async with as_tenant(tenant) as s:
                for table in ("media_items", "media_uploads", "tenant_storage"):
                    n = (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()
                    assert n == 0, f"{table} is visible to {tenant!r}"

    async def test_a_studio_cannot_write_a_row_of_another(self, black_box_studios, as_tenant):
        mine, theirs = black_box_studios["tenants"]
        async with as_tenant(mine) as s:
            with pytest.raises(DBAPIError, match="row-level security"):
                await _insert_item(s, theirs, size=MB)


class TestTheQuotaMath:
    async def test_a_reservation_counts_and_a_full_capacity_is_a_402(
        self, black_box_studios, as_tenant
    ):
        tenant = black_box_studios["tenants"][0]  # FREE: 1 GB
        async with as_tenant(tenant) as s:
            await _insert_item(s, tenant, size=400 * MB)
            await s.execute(
                text(
                    "INSERT INTO media_uploads (tenant_id, kind, object_key, declared_bytes, "
                    "content_type, original_filename, expires_at) VALUES (:t, 'video', :k, :b, "
                    "'video/mp4', 'b.mp4', now() + interval '1 hour')"
                ),
                {"t": tenant, "k": f"{tenant}/media/{uuid.uuid4()}.mp4", "b": 400 * MB},
            )
            found = await tenancy.media_storage_usage(s, tenant)
            assert (found.stored_bytes, found.reserved_bytes, found.capacity) == (
                400 * MB,
                400 * MB,
                GB,
            )
            await tenancy.enforce_media_upload(s, tenant, 199 * MB, "video")  # fits
            with pytest.raises(StorageQuotaExhausted) as refused:
                await tenancy.enforce_media_upload(s, tenant, 201 * MB, "video", locale="es")
            assert refused.value.code == "storage.full"
            assert refused.value.upgradable is True
            assert "No se ha borrado nada" in str(refused.value)

    async def test_an_expired_reservation_holds_nothing(
        self, black_box_admin_engine, black_box_studios, as_tenant
    ):
        tenant = black_box_studios["tenants"][0]
        # As the owner: `created_at` is not a column the app role writes (0161).
        async with black_box_admin_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            await conn.execute(
                text(
                    "INSERT INTO media_uploads (tenant_id, kind, object_key, declared_bytes, "
                    "content_type, original_filename, created_at, expires_at) VALUES (:t, "
                    "'video', :k, :b, 'video/mp4', 'c.mp4', now() - interval '2 days', "
                    "now() - interval '1 day')"
                ),
                {"t": tenant, "k": f"{tenant}/media/{uuid.uuid4()}.mp4", "b": 900 * MB},
            )
        async with as_tenant(tenant) as s:
            assert (await tenancy.media_storage_usage(s, tenant)).reserved_bytes == 0

    async def test_a_file_larger_than_the_plan_says_which_plan_takes_it(
        self, black_box_admin_engine, black_box_studios, as_tenant
    ):
        tenant = black_box_studios["tenants"][0]
        async with as_tenant(tenant) as s:
            with pytest.raises(StorageQuotaExhausted) as refused:
                await tenancy.enforce_media_upload(s, tenant, 600 * MB, "video", locale="en")
        assert refused.value.code == "storage.video_too_big"
        assert refused.value.upgradable is True  # Piloto takes 4 GB
        assert "600 MB" in str(refused.value) and "500 MB" in str(refused.value)

        await _set_plan(black_box_admin_engine, tenant, "EXPERT")
        async with as_tenant(tenant) as s:
            with pytest.raises(StorageQuotaExhausted) as refused:
                await tenancy.enforce_media_upload(s, tenant, 5 * GB, "video")
        # No plan takes a 5 GB file: the 402 offers no upgrade.
        assert refused.value.upgradable is False

    async def test_downgrading_keeps_the_files_and_blocks_the_next_upload(
        self, black_box_admin_engine, black_box_studios, as_tenant
    ):
        tenant = black_box_studios["tenants"][0]
        await _set_plan(black_box_admin_engine, tenant, "PRO")
        async with as_tenant(tenant) as s:
            for _ in range(3):
                await _insert_item(s, tenant, size=3 * GB)
            await s.commit()
        await _set_plan(black_box_admin_engine, tenant, "FREE")
        async with as_tenant(tenant) as s:
            assert (await s.execute(text("SELECT count(*) FROM media_items"))).scalar_one() == 3
            with pytest.raises(StorageQuotaExhausted) as refused:
                await tenancy.enforce_media_upload(s, tenant, MB, "photo")
            assert refused.value.code == "storage.full"

    async def test_the_extra_bytes_of_the_addon_add_capacity(
        self, black_box_admin_engine, black_box_studios, as_tenant
    ):
        tenant = black_box_studios["tenants"][0]
        async with as_tenant(tenant) as s:
            await _insert_item(s, tenant, size=MB)
            await s.commit()
        async with black_box_admin_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.platform', 'on', true)"))
            await conn.execute(
                text("UPDATE tenant_storage SET extra_bytes = :b WHERE tenant_id = :t"),
                {"b": 50 * GB, "t": tenant},
            )
        async with as_tenant(tenant) as s:
            found = await tenancy.media_storage_usage(s, tenant)
            assert found.capacity == 51 * GB


class TestTheDownloadCap:
    async def test_bytes_handed_out_this_month_and_a_402_before_the_url(
        self, black_box_studios, as_tenant
    ):
        tenant = black_box_studios["tenants"][0]  # FREE: 500 MB a month
        now = datetime.now(UTC)
        async with as_tenant(tenant) as s:
            await tenancy.record_media_download(s, tenant, uuid.uuid4(), 450 * MB)
            # Last month's do not count.
            await s.execute(
                text(
                    "INSERT INTO usage_events (id, tenant_id, kind, size_bytes, created_at) "
                    "VALUES (:id, :t, 'media_download', :b, :w)"
                ),
                {"id": uuid.uuid4(), "t": tenant, "b": 900 * MB, "w": now - timedelta(days=40)},
            )
            assert await tenancy.media_downloads_used(s, tenant, now) == 450 * MB
            await tenancy.enforce_media_download(s, tenant, 50 * MB, now)  # exactly the cap
            with pytest.raises(StorageQuotaExhausted) as refused:
                await tenancy.enforce_media_download(s, tenant, 51 * MB, now, locale="es")
        assert refused.value.code == "storage.downloads_exhausted"
        assert refused.value.upgradable is True
        assert "450 MB" in str(refused.value) and "500 MB" in str(refused.value)


class TestTheTenantPayloadPaintsWhatRefuses:
    async def test_only_while_the_switch_is_on(
        self, black_box_engine, black_box_studios, as_tenant, monkeypatch
    ):
        tenant = black_box_studios["tenants"][0]
        user = black_box_studios["users"][0]
        async with as_tenant(tenant) as s:
            await _insert_item(s, tenant, size=123 * MB, poster=1000)
            await tenancy.record_media_download(s, tenant, uuid.uuid4(), 7 * MB)
            await s.commit()

        monkeypatch.setattr(get_settings(), "media_library_enabled", False)
        async with as_(black_box_engine, tenant, user) as http:
            usage = (await http.get("/tenant")).json()["usage"]
        assert "media_storage_bytes" not in usage
        assert "media_download_bytes_per_month" not in usage

        monkeypatch.setattr(get_settings(), "media_library_enabled", True)
        async with as_(black_box_engine, tenant, user) as http:
            usage = (await http.get("/tenant")).json()["usage"]
        async with as_tenant(tenant) as s:
            found = await tenancy.media_storage_usage(s, tenant)
        assert usage["media_storage_bytes"] == {"used": found.used, "limit": found.capacity}
        assert usage["media_storage_bytes"]["used"] == 123 * MB + 1000
        assert usage["media_download_bytes_per_month"] == {"used": 7 * MB, "limit": 500 * MB}


class TestTheAccountDeletionHandsTheMediaBack:
    async def test_the_keys_come_back_with_the_rest(
        self, black_box_admin_engine, black_box_studios, as_tenant
    ):
        tenant = black_box_studios["tenants"][0]
        user = black_box_studios["users"][0]
        async with black_box_admin_engine.begin() as conn:
            await conn.execute(
                text(
                    'INSERT INTO "member" (id, "organizationId", "userId", role, "createdAt") '
                    "VALUES (:id, :t, :u, 'owner', now())"
                ),
                {"id": f"m-{uuid.uuid4().hex[:8]}", "t": tenant, "u": user},
            )
        async with as_tenant(tenant) as s:
            item = await _insert_item(s, tenant, size=MB, poster=10)
            await s.commit()
        async with black_box_admin_engine.begin() as conn:
            keys = (
                await conn.execute(
                    text("SELECT claves_de_fichero FROM app_delete_account(:u)"), {"u": user}
                )
            ).scalar_one()
        assert f"{tenant}/media/{item}.mp4" in keys
        assert f"{tenant}/media-poster/{item}.webp" in keys
