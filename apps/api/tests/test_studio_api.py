# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's public REST API, end to end (#294).

Against PostgreSQL and the real ASGI stack with the API connected as `aerset_app`, so a missing
grant or a policy answering zero rows shows up here. Pinned:

- Keys are minted with scopes and an expiry, only by administration; unknown scopes, none, and a
  past expiry are 422; the edition's `api_rest` capability is asked when minting AND on every call
  (closed: 402 with a `code`).
- Each resource needs its own scope (403 without it); a studio session opens none of these routes.
- Reads are paginated by cursor without skipping or repeating, and show ONLY the key's studio
  (a second studio's rows never appear), with allow-listed fields.
- An expired or revoked key stops opening; the pace per key is a 429.
- The draft endpoint validates and never writes.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)

pytestmark = pytest.mark.asyncio

ALL_READ = "'{read:shoots,read:flights,read:fleet,read:expirations}'::text[]"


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


async def _make_studio(owner, tag: str) -> dict[str, str]:
    s = uuid.uuid4().hex[:10]
    d = {
        "org": f"org-{tag}-{s}",
        "user": f"u-{tag}-{s}",
        "member": f"m-{tag}-{s}",
        "token": f"tok-{tag}-{s}",
    }
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
            {"id": d["org"]},
        )
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        await conn.execute(
            text("INSERT INTO tenant_settings (tenant_id, plan) VALUES (:t, 'FREE')"),
            {"t": d["org"]},
        )
        await conn.execute(
            text('INSERT INTO "user" (id, name, email) VALUES (:id, :id, :email)'),
            {"id": d["user"], "email": f"{d['user']}@ejemplo.test"},
        )
        await conn.execute(
            text(
                'INSERT INTO "member" (id, "organizationId", "userId", role) '
                "VALUES (:id, :org, :user, 'owner')"
            ),
            {"id": d["member"], "org": d["org"], "user": d["user"]},
        )
        await conn.execute(
            text(
                'INSERT INTO "session" (id, "expiresAt", token, "userId", "activeOrganizationId") '
                "VALUES (:id, now() + interval '1 day', :token, :user, :org)"
            ),
            {"id": f"s-{d['user']}", "token": d["token"], "user": d["user"], "org": d["org"]},
        )
    return d


async def _drop_studio(owner, d: dict[str, str]) -> None:
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        for table in (
            "webhook_deliveries",
            "webhook_endpoints",
            "flights",
            "shoots",
            "documents",
            "equipment",
            "locations",
            "projects",
            "usage_events",
            "api_keys",
            "tenant_settings",
        ):
            await conn.execute(text(f"DELETE FROM {table} WHERE tenant_id = :o"), {"o": d["org"]})
        await conn.execute(
            text('DELETE FROM "session" WHERE "activeOrganizationId" = :o'), {"o": d["org"]}
        )
        await conn.execute(
            text('DELETE FROM "member" WHERE "organizationId" = :o'), {"o": d["org"]}
        )
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": d["user"]})
        await conn.execute(text('DELETE FROM "organization" WHERE id = :o'), {"o": d["org"]})


@pytest_asyncio.fixture
async def studio(owner):
    d = await _make_studio(owner, "a")
    yield d
    await _drop_studio(owner, d)


@pytest_asyncio.fixture
async def other(owner):
    d = await _make_studio(owner, "b")
    yield d
    await _drop_studio(owner, d)


@pytest.fixture(autouse=True)
def api_rest_open(monkeypatch):
    """The operator opens the capability (Community's switch); tests close it when they need."""
    monkeypatch.setenv("API_REST_ENABLED", "true")
    monkeypatch.setenv("STUDIO_MCP_ENABLED", "true")


def _client():
    from fastapi.testclient import TestClient

    from aerset_api import auth as auth_mod
    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    auth_mod._cache.clear()
    os.environ["ENVIRONMENT"] = "local"
    os.environ["DEV_AUTH_BYPASS"] = "false"
    return TestClient(app)


def _as(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _seed_key(
    owner, d, *, scopes: str = ALL_READ, expires: str = "NULL", revoked: str = "NULL"
) -> str:
    plaintext = f"aek_{uuid.uuid4().hex}{uuid.uuid4().hex}"
    async with owner.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO api_keys (id, tenant_id, user_id, name, key_prefix, key_hash, scopes, "
                f"expires_at, revoked_at) VALUES (:id, :t, :u, 'Prueba', :p, :h, {scopes}, "
                f"{expires}, {revoked})"
            ),
            {
                "id": uuid.uuid4(),
                "t": d["org"],
                "u": d["user"],
                "p": plaintext[:8],
                "h": hashlib.sha256(plaintext.encode()).hexdigest(),
            },
        )
    return plaintext


async def _seed_data(owner, d, *, shoots: int = 3) -> dict[str, list[uuid.UUID]]:
    """A project, a location, an aircraft, shoots on consecutive days, flights and documents."""
    ids: dict[str, list[uuid.UUID]] = {"shoots": [], "flights": [], "docs": []}
    project, location, drone = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        await conn.execute(
            text(
                "INSERT INTO projects (id, tenant_id, title, slug, status) VALUES (:i, :t, 'P', :s, 'IDEA')"
            ),
            {"i": project, "t": d["org"], "s": f"p-{uuid.uuid4().hex[:6]}"},
        )
        await conn.execute(
            text(
                "INSERT INTO locations (id, tenant_id, name, lat, lon, environment) "
                "VALUES (:i, :t, 'Playa', 43.46, -3.80, 'RURAL')"
            ),
            {"i": location, "t": d["org"]},
        )
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, model, serial, status) "
                "VALUES (:i, :t, 'DRONE', 'Mini 4', 'SN1', 'OPERATIONAL')"
            ),
            {"i": drone, "t": d["org"]},
        )
        for n in range(shoots):
            sid = uuid.uuid4()
            ids["shoots"].append(sid)
            await conn.execute(
                text(
                    "INSERT INTO shoots (id, tenant_id, project_id, location_id, scheduled_date, "
                    "status, notes) VALUES (:i, :t, :p, :l, :day, 'PLANNED', 'nota privada')"
                ),
                {
                    "i": sid,
                    "t": d["org"],
                    "p": project,
                    "l": location,
                    "day": date.today() + timedelta(days=n),
                },
            )
            fid = uuid.uuid4()
            ids["flights"].append(fid)
            await conn.execute(
                text(
                    "INSERT INTO flights (id, tenant_id, equipment_id, shoot_id, flown_on, "
                    "duration_min, notes) VALUES (:i, :t, :e, :s, :day, 20, 'nota de vuelo')"
                ),
                {"i": fid, "t": d["org"], "e": drone, "s": sid, "day": date.today()},
            )
        for days in (10, 400):
            did = uuid.uuid4()
            ids["docs"].append(did)
            await conn.execute(
                text(
                    "INSERT INTO documents (id, tenant_id, category, kind, title, expires_on, "
                    "storage_key, filename) VALUES (:i, :t, 'PILOT', 'OTHER', 'Seguro', :exp, "
                    "'k', 'f.pdf')"
                ),
                {"i": did, "t": d["org"], "exp": date.today() + timedelta(days=days)},
            )
    return ids


class TestMintingKeys:
    async def test_scopes_and_expiry_are_stored_and_the_plaintext_is_shown_once(
        self, owner, studio
    ):
        with _client() as c:
            soon = (datetime.now(UTC) + timedelta(days=30)).isoformat()
            r = c.post(
                "/v1/api-keys",
                json={"name": "ERP", "scopes": ["read:shoots", "read:fleet"], "expires_at": soon},
                headers=_as(studio["token"]),
            )
            assert r.status_code == 201, r.text
            body = r.json()
            assert body["scopes"] == ["read:fleet", "read:shoots"]
            assert body["expires_at"] is not None and body["key"].startswith("aek_")
            listed = c.get("/v1/api-keys", headers=_as(studio["token"])).json()["items"]
            assert "key" not in listed[0] and listed[0]["expires_at"] is not None

    async def test_the_briefing_default_is_unchanged(self, studio):
        with _client() as c:
            r = c.post("/v1/api-keys", json={"name": "L"}, headers=_as(studio["token"]))
            assert r.json()["scopes"] == ["drones:read"]

    @pytest.mark.parametrize(
        ("body", "code"),
        [
            ({"name": "x", "scopes": []}, "api_key.scopes_empty"),
            ({"name": "x", "scopes": ["admin:all"]}, "api_key.scope_unknown"),
            (
                {
                    "name": "x",
                    "scopes": ["read:shoots"],
                    "expires_at": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
                },
                "api_key.expiry_past",
            ),
        ],
    )
    async def test_what_cannot_be_minted_is_a_422_with_a_code(self, studio, body, code):
        with _client() as c:
            r = c.post("/v1/api-keys", json=body, headers=_as(studio["token"]))
            assert r.status_code == 422, r.text
            assert r.json()["code"] == code

    async def test_a_closed_capability_is_a_402_when_minting(self, studio, monkeypatch):
        monkeypatch.setenv("API_REST_ENABLED", "false")
        with _client() as c:
            r = c.post(
                "/v1/api-keys",
                json={"name": "x", "scopes": ["read:shoots"]},
                headers=_as(studio["token"]),
            )
            assert r.status_code == 402, r.text
            assert r.json()["code"] == "api_key.capability_required"
            # The briefing key (no capability) still mints.
            assert (
                c.post("/v1/api-keys", json={"name": "y"}, headers=_as(studio["token"])).status_code
                == 201
            )


class TestTheDoor:
    async def test_no_key_a_session_and_a_wrong_shape_are_401(self, studio):
        with _client() as c:
            assert c.get("/v1/studio/shoots").status_code == 401
            assert c.get("/v1/studio/shoots", headers=_as(studio["token"])).status_code == 401
            assert c.get("/v1/studio/shoots", headers=_as("aek_nope")).status_code == 401

    async def test_each_resource_needs_its_own_scope(self, owner, studio):
        key = await _seed_key(owner, studio, scopes="'{read:fleet}'::text[]")
        with _client() as c:
            assert c.get("/v1/studio/fleet", headers=_as(key)).status_code == 200
            for path in ("shoots", "flights", "expirations"):
                r = c.get(f"/v1/studio/{path}", headers=_as(key))
                assert r.status_code == 403, path
                assert r.json()["code"] == "api_key.scope_missing"
            # Webhooks too, and the MCP door.
            assert c.get("/v1/studio/webhooks", headers=_as(key)).status_code == 403
            assert c.get("/v1/studio-mcp/fleet", headers=_as(key)).status_code == 403

    async def test_a_closed_capability_is_a_402_on_every_call(self, owner, studio, monkeypatch):
        key = await _seed_key(owner, studio)
        with _client() as c:
            assert c.get("/v1/studio/shoots", headers=_as(key)).status_code == 200
            monkeypatch.setenv("API_REST_ENABLED", "false")
            r = c.get("/v1/studio/shoots", headers=_as(key))
            assert r.status_code == 402
            assert r.json()["code"] == "api_key.capability_required"

    async def test_expired_and_revoked_keys_do_not_open(self, owner, studio):
        expired = await _seed_key(owner, studio, expires="now() - interval '1 minute'")
        revoked = await _seed_key(owner, studio, revoked="now()")
        with _client() as c:
            for key in (expired, revoked):
                r = c.get("/v1/studio/shoots", headers=_as(key))
                assert r.status_code == 401 and r.json()["code"] == "api_key.invalid"

    async def test_the_pace_per_key_is_a_429(self, owner, studio):
        from aerset_domain import rate_limits

        key = await _seed_key(owner, studio)
        limit = rate_limits.STUDIO_API_PER_MINUTE.limit
        with _client() as c:
            codes = [
                c.get("/v1/studio/fleet", headers=_as(key)).status_code for _ in range(limit + 2)
            ]
        assert codes[0] == 200 and codes[-1] == 429
        assert codes.count(429) >= 1


class TestReads:
    async def test_the_pages_walk_the_whole_set_once_and_use_allow_listed_fields(
        self, owner, studio
    ):
        ids = await _seed_data(owner, studio, shoots=5)
        key = await _seed_key(owner, studio)
        with _client() as c:
            seen, cursor = [], None
            for _ in range(10):
                url = "/v1/studio/shoots?limit=2" + (f"&cursor={cursor}" if cursor else "")
                body = c.get(url, headers=_as(key)).json()
                seen += [i["id"] for i in body["items"]]
                cursor = body["next_cursor"]
                if cursor is None:
                    break
            assert sorted(seen) == sorted(str(i) for i in ids["shoots"])
            assert len(seen) == len(set(seen)) == 5
            one = c.get(f"/v1/studio/shoots/{ids['shoots'][0]}", headers=_as(key)).json()
            assert "notes" not in one and one["location_name"] == "Playa"
            flights = c.get("/v1/studio/flights", headers=_as(key)).json()["items"]
            assert len(flights) == 5 and "notes" not in flights[0]
            assert "track_polyline" not in flights[0]

    async def test_a_bad_cursor_is_a_422_not_a_first_page(self, owner, studio):
        key = await _seed_key(owner, studio)
        with _client() as c:
            r = c.get("/v1/studio/shoots?cursor=!!!", headers=_as(key))
            assert r.status_code == 422 and r.json()["code"] == "api_key.cursor_invalid"
            assert c.get("/v1/studio/shoots?limit=101", headers=_as(key)).status_code == 422

    async def test_expirations_show_the_window_and_only_metadata(self, owner, studio):
        ids = await _seed_data(owner, studio, shoots=1)
        key = await _seed_key(owner, studio)
        with _client() as c:
            items = c.get("/v1/studio/expirations", headers=_as(key)).json()["items"]
            assert [i["document_id"] for i in items] == [str(ids["docs"][0])]
            assert items[0]["days_left"] == 10
            assert "storage_key" not in items[0] and "filename" not in items[0]
            wide = c.get("/v1/studio/expirations?within_days=365", headers=_as(key)).json()
            assert len(wide["items"]) == 1  # the 400-day one is still outside
            assert (
                c.get("/v1/studio/expirations?within_days=366", headers=_as(key)).status_code == 422
            )

    async def test_one_studios_key_never_reads_another_studios_rows(self, owner, studio, other):
        mine = await _seed_data(owner, studio, shoots=2)
        theirs = await _seed_data(owner, other, shoots=3)
        key = await _seed_key(owner, studio)
        with _client() as c:
            for path, expected in (("shoots", 2), ("flights", 2), ("fleet", 1)):
                got = c.get(f"/v1/studio/{path}", headers=_as(key)).json()["items"]
                assert len(got) == expected, path
            foreign = c.get(f"/v1/studio/shoots/{theirs['shoots'][0]}", headers=_as(key))
            assert foreign.status_code == 404
            assert (
                c.get(f"/v1/studio/shoots/{mine['shoots'][0]}", headers=_as(key)).status_code == 200
            )


class TestTheDraftNeverWrites:
    async def test_it_validates_echoes_and_persists_nothing(self, owner, studio):
        await _seed_data(owner, studio, shoots=1)
        key = await _seed_key(owner, studio)
        async with owner.connect() as conn:
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, false)"), {"t": studio["org"]}
            )
            before = (
                await conn.execute(
                    text("SELECT count(*) FROM shoots WHERE tenant_id = :t"), {"t": studio["org"]}
                )
            ).scalar()
            project = (
                await conn.execute(
                    text("SELECT id FROM projects WHERE tenant_id = :t"), {"t": studio["org"]}
                )
            ).scalar()
            location = (
                await conn.execute(
                    text("SELECT id FROM locations WHERE tenant_id = :t"), {"t": studio["org"]}
                )
            ).scalar()
        with _client() as c:
            good = c.post(
                "/v1/studio/shoots/draft",
                json={
                    "project_id": str(project),
                    "location_id": str(location),
                    "scheduled_date": (date.today() + timedelta(days=3)).isoformat(),
                },
                headers=_as(key),
            ).json()
            assert good["persisted"] is False and good["valid"] is True
            bad = c.post(
                "/v1/studio/shoots/draft",
                json={
                    "project_id": str(uuid.uuid4()),
                    "location_id": str(location),
                    "scheduled_date": "2020-01-01",
                },
                headers=_as(key),
            ).json()
            assert bad["valid"] is False
            assert {(i["field"], i["code"]) for i in bad["issues"]} == {
                ("project_id", "not_found"),
                ("scheduled_date", "in_the_past"),
            }
        async with owner.connect() as conn:
            after = (
                await conn.execute(
                    text("SELECT count(*) FROM shoots WHERE tenant_id = :t"), {"t": studio["org"]}
                )
            ).scalar()
        assert after == before


class TestTheMcpDoor:
    async def test_the_mcp_scope_reads_through_its_own_routes_only(self, owner, studio):
        ids = await _seed_data(owner, studio, shoots=2)
        key = await _seed_key(owner, studio, scopes="'{mcp:studio}'::text[]")
        with _client() as c:
            assert len(c.get("/v1/studio-mcp/shoots", headers=_as(key)).json()["items"]) == 2
            assert (
                c.get(f"/v1/studio-mcp/shoots/{ids['shoots'][0]}", headers=_as(key)).status_code
                == 200
            )
            assert len(c.get("/v1/studio-mcp/fleet", headers=_as(key)).json()["items"]) == 1
            # `mcp:studio` is not `read:shoots`.
            assert c.get("/v1/studio/shoots", headers=_as(key)).status_code == 403

    async def test_a_closed_mcp_capability_is_a_402(self, owner, studio, monkeypatch):
        key = await _seed_key(owner, studio, scopes="'{mcp:studio}'::text[]")
        monkeypatch.setenv("STUDIO_MCP_ENABLED", "false")
        with _client() as c:
            r = c.get("/v1/studio-mcp/shoots", headers=_as(key))
            assert r.status_code == 402 and r.json()["code"] == "api_key.capability_required"
