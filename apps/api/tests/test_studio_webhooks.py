# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's webhook endpoints and the outbox, against PostgreSQL as `aerset_app` (#294).

Pinned: creation shows the secret ONCE and it is not readable afterwards even by a bug (column
grants); the URL guard refuses http, private/metadata addresses and names resolving to them;
ownership is the key's studio (another studio's endpoint is a 404); a change commits an event per
subscribed endpoint in the SAME transaction and a rollback leaves none; a closed capability
disables the endpoints instead of queueing; the test event is queued and a disabled endpoint
refuses it; deliveries are listed with status and no payload.
"""

# ruff: noqa: F811  (fixtures imported from test_studio_api are redefined as test arguments)

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import text
from test_studio_api import (  # noqa: F401 (fixtures)
    _as,
    _client,
    _seed_data,
    _seed_key,
    api_rest_open,
    other,
    owner,
    studio,
)

from aerset_domain import webhooks as wh
from aerset_domain.persistence.database import build_engine

pytestmark = pytest.mark.asyncio

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)
MANAGE = "'{webhooks:manage}'::text[]"
GOOD = "https://hooks.example.com/aerset"


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    async def resolver(host: str, port: int) -> list[str]:
        table = {
            "hooks.example.com": ["93.184.216.34"],
            "rebind.example.com": ["93.184.216.34", "10.0.0.7"],
            "internal.example.com": ["169.254.169.254"],
        }
        if host not in table:
            raise OSError("no such host")
        return table[host]

    monkeypatch.setattr(wh, "system_resolver", resolver)


async def _key(owner, studio) -> str:
    return await _seed_key(owner, studio, scopes=MANAGE)


class TestEndpoints:
    async def test_create_shows_the_secret_once_and_never_again(self, owner, studio):
        key = await _key(owner, studio)
        with _client() as c:
            r = c.post("/v1/studio/webhooks", json={"url": GOOD}, headers=_as(key))
            assert r.status_code == 201, r.text
            body = r.json()
            assert body["secret"].startswith("whsec_")
            assert sorted(body["events"]) == sorted(wh.SUBSCRIBABLE_EVENTS)
            assert body["enabled"] is True
            for read in (
                c.get("/v1/studio/webhooks", headers=_as(key)).json()[0],
                c.get(f"/v1/studio/webhooks/{body['id']}", headers=_as(key)).json(),
            ):
                assert "secret" not in read
        async with owner.connect() as conn:
            stored = (
                await conn.execute(
                    text("SELECT secret FROM webhook_endpoints WHERE id = :i"), {"i": body["id"]}
                )
            ).scalar()
        assert stored == body["secret"]

    async def test_the_app_role_cannot_read_the_secret_column(self, owner, studio):
        key = await _key(owner, studio)
        with _client() as c:
            c.post("/v1/studio/webhooks", json={"url": GOOD}, headers=_as(key))
        engine = build_engine(APP_URL)
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["org"]}
                )
                ok = (await conn.execute(text("SELECT count(url) FROM webhook_endpoints"))).scalar()
                assert ok == 1
            with pytest.raises(Exception, match="permission denied"):
                async with engine.begin() as conn:
                    await conn.execute(
                        text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["org"]}
                    )
                    await conn.execute(text("SELECT secret FROM webhook_endpoints"))
        finally:
            await engine.dispose()

    @pytest.mark.parametrize(
        ("url", "code"),
        [
            ("http://hooks.example.com/x", "webhook.url_not_https"),
            ("https://127.0.0.1/x", "webhook.url_private"),
            ("https://169.254.169.254/latest/meta-data", "webhook.url_private"),
            ("https://localhost/x", "webhook.url_private"),
            ("https://internal.example.com/x", "webhook.url_private"),
            ("https://rebind.example.com/x", "webhook.url_private"),
            ("https://nonexistent.example.com/x", "webhook.url_unresolvable"),
            ("not a url", "webhook.url_invalid"),
        ],
    )
    async def test_the_url_guard_refuses_with_a_code(self, owner, studio, url, code):
        key = await _key(owner, studio)
        with _client() as c:
            r = c.post("/v1/studio/webhooks", json={"url": url}, headers=_as(key))
            assert r.status_code == 422, r.text
            assert r.json()["code"] == code
            assert c.get("/v1/studio/webhooks", headers=_as(key)).json() == []

    async def test_events_must_exist_and_the_test_event_is_not_subscribable(self, owner, studio):
        key = await _key(owner, studio)
        with _client() as c:
            for events in ([], ["nope"], ["webhook.test"]):
                r = c.post(
                    "/v1/studio/webhooks", json={"url": GOOD, "events": events}, headers=_as(key)
                )
                assert r.status_code == 422 and r.json()["code"] == "webhook.events_invalid"

    async def test_the_eleventh_endpoint_is_a_409(self, owner, studio):
        key = await _key(owner, studio)
        with _client() as c:
            for _ in range(wh.MAX_ENDPOINTS):
                assert (
                    c.post("/v1/studio/webhooks", json={"url": GOOD}, headers=_as(key)).status_code
                    == 201
                )
            r = c.post("/v1/studio/webhooks", json={"url": GOOD}, headers=_as(key))
            assert r.status_code == 409 and r.json()["code"] == "webhook.too_many"

    async def test_update_rotate_and_delete(self, owner, studio):
        key = await _key(owner, studio)
        with _client() as c:
            made = c.post("/v1/studio/webhooks", json={"url": GOOD}, headers=_as(key)).json()
            url = f"/v1/studio/webhooks/{made['id']}"
            patched = c.patch(
                url, json={"events": ["flight.logged"], "description": "ERP"}, headers=_as(key)
            ).json()
            assert patched["events"] == ["flight.logged"] and patched["description"] == "ERP"
            bad = c.patch(url, json={"url": "https://10.0.0.1/x"}, headers=_as(key))
            assert bad.status_code == 422
            rotated = c.post(f"{url}/rotate-secret", headers=_as(key)).json()
            assert rotated["secret"].startswith("whsec_") and rotated["secret"] != made["secret"]
            assert c.delete(url, headers=_as(key)).status_code == 204
            assert c.get(url, headers=_as(key)).status_code == 404

    async def test_reenabling_resets_the_failure_counter(self, owner, studio):
        key = await _key(owner, studio)
        with _client() as c:
            made = c.post("/v1/studio/webhooks", json={"url": GOOD}, headers=_as(key)).json()
            async with owner.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["org"]}
                )
                await conn.execute(
                    text(
                        "UPDATE webhook_endpoints SET enabled = false, disabled_at = now(), "
                        "disabled_reason = 'consecutive_failures', consecutive_failures = 10 "
                        "WHERE id = :i"
                    ),
                    {"i": made["id"]},
                )
            r = c.patch(
                f"/v1/studio/webhooks/{made['id']}", json={"enabled": True}, headers=_as(key)
            ).json()
            assert r["enabled"] is True and r["consecutive_failures"] == 0
            assert r["disabled_reason"] is None

    async def test_another_studios_endpoint_is_a_404(self, owner, studio, other):
        mine = await _key(owner, studio)
        theirs_key = await _key(owner, other)
        with _client() as c:
            theirs = c.post(
                "/v1/studio/webhooks", json={"url": GOOD}, headers=_as(theirs_key)
            ).json()
            for method, path in (
                ("get", ""),
                ("patch", ""),
                ("delete", ""),
                ("post", "/rotate-secret"),
                ("post", "/test"),
                ("get", "/deliveries"),
            ):
                kwargs = {"json": {}} if method == "patch" else {}
                r = getattr(c, method)(
                    f"/v1/studio/webhooks/{theirs['id']}{path}", headers=_as(mine), **kwargs
                )
                assert r.status_code == 404, (method, path)
            assert c.get("/v1/studio/webhooks", headers=_as(mine)).json() == []


class TestTheOutbox:
    async def _endpoint(self, c, key, events=None):
        body = {"url": GOOD, **({"events": events} if events else {})}
        return c.post("/v1/studio/webhooks", json=body, headers=_as(key)).json()

    async def _deliveries(self, owner, studio):
        async with owner.connect() as conn:
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, false)"), {"t": studio["org"]}
            )
            return (
                await conn.execute(
                    text(
                        "SELECT endpoint_id, event_type, status, payload FROM webhook_deliveries "
                        "WHERE tenant_id = :t ORDER BY created_at"
                    ),
                    {"t": studio["org"]},
                )
            ).all()

    async def test_a_logged_flight_queues_one_event_per_subscribed_endpoint(self, owner, studio):
        key = await _key(owner, studio)
        ids = await _seed_data(owner, studio, shoots=1)
        async with owner.connect() as conn:
            drone = (
                await conn.execute(
                    text("SELECT id FROM equipment WHERE tenant_id = :t"), {"t": studio["org"]}
                )
            ).scalar()
        with _client() as c:
            wants = await self._endpoint(c, key, ["flight.logged"])
            await self._endpoint(c, key, ["shoot.updated"])
            r = c.post(
                "/v1/flights",
                json={
                    "equipment_id": str(drone),
                    "flown_on": "2026-12-01",
                    "duration_min": 12,
                    "shoot_id": str(ids["shoots"][0]),
                },
                headers=_as(studio["token"]),
            )
            assert r.status_code == 201, r.text
        rows = await self._deliveries(owner, studio)
        assert [(str(r.endpoint_id), r.event_type, r.status) for r in rows] == [
            (wants["id"], "flight.logged", "pending")
        ]
        data = rows[0].payload
        assert data["type"] == "flight.logged" and data["api_version"] == wh.WEBHOOK_SCHEMA_VERSION
        assert data["data"]["flight"]["duration_min"] == 12
        assert "notes" not in data["data"]["flight"]

    async def test_a_change_that_rolls_back_leaves_no_event(self, owner, studio):
        """The outbox is in the change's own transaction."""
        from aerset_api.webhook_events import emit

        key = await _key(owner, studio)
        with _client() as c:
            await self._endpoint(c, key)
        engine = build_engine(APP_URL)
        try:
            conn = await engine.connect()
            trans = await conn.begin()
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["org"]}
            )
            from sqlalchemy.ext.asyncio import AsyncSession

            session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint")
            queued = await emit(session, studio["org"], "flight.logged", {"x": 1})
            assert queued == 1
            await trans.rollback()
            await conn.close()
        finally:
            await engine.dispose()
        assert await self._deliveries(owner, studio) == []

    async def test_a_closed_capability_disables_endpoints_instead_of_queueing(
        self, owner, studio, monkeypatch
    ):
        from sqlalchemy.ext.asyncio import AsyncSession

        from aerset_api.webhook_events import emit

        key = await _key(owner, studio)
        with _client() as c:
            made = await self._endpoint(c, key)
        monkeypatch.setenv("API_REST_ENABLED", "false")
        engine = build_engine(APP_URL)
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["org"]}
                )
                session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint")
                assert await emit(session, studio["org"], "flight.logged", {}) == 0
        finally:
            await engine.dispose()
        assert await self._deliveries(owner, studio) == []
        monkeypatch.setenv("API_REST_ENABLED", "true")
        with _client() as c:
            got = c.get(f"/v1/studio/webhooks/{made['id']}", headers=_as(key)).json()
        assert got["enabled"] is False and got["disabled_reason"] == "capability"

    async def test_the_same_event_id_is_not_queued_twice(self, owner, studio):
        from sqlalchemy.ext.asyncio import AsyncSession

        from aerset_api.webhook_events import emit

        key = await _key(owner, studio)
        with _client() as c:
            await self._endpoint(c, key)
        eid = uuid.uuid4()
        engine = build_engine(APP_URL)
        try:
            for _ in range(2):
                async with engine.begin() as conn:
                    await conn.execute(
                        text("SELECT set_config('app.tenant_id', :t, true)"),
                        {"t": studio["org"]},
                    )
                    session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint")
                    await emit(session, studio["org"], "flight.logged", {}, event_id=eid)
        finally:
            await engine.dispose()
        assert len(await self._deliveries(owner, studio)) == 1

    async def test_the_test_event_is_queued_and_a_disabled_endpoint_refuses_it(self, owner, studio):
        key = await _key(owner, studio)
        with _client() as c:
            made = await self._endpoint(c, key, ["flight.logged"])
            queued = c.post(f"/v1/studio/webhooks/{made['id']}/test", headers=_as(key))
            assert queued.status_code == 202 and queued.json()["queued"] is True
            log = c.get(f"/v1/studio/webhooks/{made['id']}/deliveries", headers=_as(key)).json()
            assert [i["event_type"] for i in log["items"]] == ["webhook.test"]
            assert log["items"][0]["status"] == "pending"
            assert "payload" not in log["items"][0]
            c.patch(f"/v1/studio/webhooks/{made['id']}", json={"enabled": False}, headers=_as(key))
            r = c.post(f"/v1/studio/webhooks/{made['id']}/test", headers=_as(key))
            assert r.status_code == 409 and r.json()["code"] == "webhook.disabled"

    async def test_a_shoot_created_in_the_studio_queues_shoot_updated(self, owner, studio):
        key = await _key(owner, studio)
        ids = await _seed_data(owner, studio, shoots=0)
        async with owner.connect() as conn:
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
        assert ids["shoots"] == []
        with _client() as c:
            await self._endpoint(c, key, ["shoot.updated"])
            r = c.post(
                "/v1/shoots",
                json={
                    "project_id": str(project),
                    "location_id": str(location),
                    "scheduled_date": "2027-01-15",
                },
                headers=_as(studio["token"]),
            )
            assert r.status_code == 201, r.text
        rows = await self._deliveries(owner, studio)
        assert len(rows) == 1 and rows[0].payload["data"]["change"] == "created"
        assert rows[0].payload["data"]["shoot"]["id"] == r.json()["id"]
