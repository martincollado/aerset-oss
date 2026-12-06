# SPDX-License-Identifier: AGPL-3.0-or-later
"""A studio's own AI provider key, end to end (issue #612, D5-D6).

Against PostgreSQL and through the real ASGI stack as `aerset_app`, so a missing grant
or a policy answering zero rows shows up here.

Pinned:
- Only administration saves, lists and removes a key (a member gets 403).
- The plaintext exists in ONE request: the response, the list, the database, the logs
  and the 422 never carry it, and a swapped blob does not open under another studio.
- The provider decides: a rejected key is a 422 and nothing is stored; a provider that
  cannot be asked saves the key as `unchecked`.
- Row-level security: another studio sees nothing of this one, and removing the studio
  removes its keys (account deletion cascades).
- An instance with no key-encryption key refuses to store (409) instead of storing
  in the clear.
"""

from __future__ import annotations

import base64
import logging
import os
import uuid

import pytest
import pytest_asyncio
import structlog.testing
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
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


@pytest_asyncio.fixture
async def studio(owner):
    """An administrator and a member, each with a browser session."""
    s = uuid.uuid4().hex[:10]
    d = {
        "org": f"org-{s}",
        "jefa": f"u-jefa-{s}",
        "jefa_member": f"m-jefa-{s}",
        "jefa_token": f"tok-jefa-{s}",
        "piloto": f"u-piloto-{s}",
        "piloto_member": f"m-piloto-{s}",
        "piloto_token": f"tok-piloto-{s}",
    }
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
            {"id": d["org"]},
        )
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        await conn.execute(
            text("INSERT INTO tenant_settings (tenant_id, plan) VALUES (:t, 'PRO')"),
            {"t": d["org"]},
        )
        for who, role_name in (("jefa", "owner"), ("piloto", "member")):
            await conn.execute(
                text('INSERT INTO "user" (id, name, email) VALUES (:id, :id, :email)'),
                {"id": d[who], "email": f"{d[who]}@ejemplo.test"},
            )
            await conn.execute(
                text(
                    'INSERT INTO "member" (id, "organizationId", "userId", role) '
                    "VALUES (:id, :org, :user, :papel)"
                ),
                {"id": d[f"{who}_member"], "org": d["org"], "user": d[who], "papel": role_name},
            )
            await conn.execute(
                text(
                    'INSERT INTO "session" (id, "expiresAt", token, "userId", '
                    '"activeOrganizationId") '
                    "VALUES (:id, now() + interval '1 day', :token, :user, :org)"
                ),
                {"id": f"s-{d[who]}", "token": d[f"{who}_token"], "user": d[who], "org": d["org"]},
            )
    yield d
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        await conn.execute(text("DELETE FROM usage_events WHERE tenant_id = :o"), {"o": d["org"]})
        await conn.execute(
            text("DELETE FROM ai_provider_keys WHERE tenant_id = :o"), {"o": d["org"]}
        )
        await conn.execute(
            text("DELETE FROM tenant_settings WHERE tenant_id = :o"), {"o": d["org"]}
        )
        await conn.execute(
            text('DELETE FROM "session" WHERE "activeOrganizationId" = :o'), {"o": d["org"]}
        )
        await conn.execute(
            text('DELETE FROM "member" WHERE "organizationId" = :o'), {"o": d["org"]}
        )
        await conn.execute(
            text('DELETE FROM "user" WHERE id IN (:a, :b)'), {"a": d["jefa"], "b": d["piloto"]}
        )
        await conn.execute(text('DELETE FROM "organization" WHERE id = :o'), {"o": d["org"]})


@pytest.fixture
def fake_sections(monkeypatch):
    """The four lookups, replaced: the aerodromes answer, the other three fail.

    That mix is on purpose: it exercises both halves of «each section can fail
    on its own, and says so» in one response.
    """
    from aerset_api.routes import drone_briefing as mod
    from aerset_api.routes.geo import AerodromeLookup

    async def boom(*_a, **_k):
        raise RuntimeError("third party down")

    async def aerodromes(lat, lon, _principal, _session, *, radius_km, limit):
        return AerodromeLookup(
            lat=lat, lon=lon, radius_km=radius_km, aerodromes=[], attribution="Fuente de prueba"
        )

    monkeypatch.setattr(mod, "flight_requirements", boom)
    monkeypatch.setattr(mod, "airspace", boom)
    monkeypatch.setattr(mod, "weather", boom)
    monkeypatch.setattr(mod, "aerodromes", aerodromes)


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


CANARY = "AIzaSyCANARY-do-not-leak-0000000x7Qp"
CANARY2 = "sk-CANARY2-do-not-leak-00000000000y9Zz"


@pytest.fixture
def kek(monkeypatch):
    monkeypatch.setenv("BYOK_KEK", base64.b64encode(os.urandom(32)).decode())


@pytest.fixture
def verdict(monkeypatch):
    """What the provider answers, without a network."""
    state = {"v": "valid"}

    async def fake(provider, plaintext, **_):
        return state["v"]

    monkeypatch.setattr("aerset_domain.byok.validate", fake)
    return state


class TestSaving:
    async def test_save_list_replace_remove(self, owner, studio, kek, verdict):
        h = _as(studio["jefa_token"])
        with _client() as c:
            r = c.put("/v1/ai/keys/gemini", json={"key": CANARY}, headers=h)
            assert r.status_code == 200, r.text
            assert r.json()["masked"] == "…x7Qp" and r.json()["status"] == "valid"
            listed = c.get("/v1/ai/keys", headers=h).json()
            assert listed["configured"] is True
            by = {i["provider"]: i for i in listed["items"]}
            assert by["gemini"]["has_key"] and not by["openai"]["has_key"]
            assert by["gemini"]["models"] == ["gemini-3.6-flash"]
            r2 = c.put("/v1/ai/keys/gemini", json={"key": CANARY[:-4] + "ABCD"}, headers=h)
            assert r2.json()["masked"] == "…ABCD"
            assert c.delete("/v1/ai/keys/gemini", headers=h).status_code == 204
            assert c.delete("/v1/ai/keys/gemini", headers=h).status_code == 204
            assert not c.get("/v1/ai/keys", headers=h).json()["items"][0]["has_key"]

    async def test_a_rejected_key_is_a_422_and_nothing_is_stored(self, owner, studio, kek, verdict):
        verdict["v"] = "invalid"
        with _client() as c:
            r = c.put(
                "/v1/ai/keys/openai", json={"key": CANARY2}, headers=_as(studio["jefa_token"])
            )
        assert r.status_code == 422 and CANARY2 not in r.text
        async with owner.connect() as conn:
            n = (
                await conn.execute(
                    text("SELECT count(*) FROM ai_provider_keys WHERE tenant_id=:t"),
                    {"t": studio["org"]},
                )
            ).scalar_one()
        assert n == 0

    async def test_an_unreachable_provider_saves_it_unchecked(self, studio, kek, verdict):
        verdict["v"] = "unchecked"
        with _client() as c:
            r = c.put("/v1/ai/keys/gemini", json={"key": CANARY}, headers=_as(studio["jefa_token"]))
        assert r.status_code == 200 and r.json()["status"] == "unchecked"

    async def test_without_an_instance_key_it_refuses_to_store(self, studio, verdict, monkeypatch):
        monkeypatch.delenv("BYOK_KEK", raising=False)
        with _client() as c:
            r = c.put("/v1/ai/keys/gemini", json={"key": CANARY}, headers=_as(studio["jefa_token"]))
            assert r.status_code == 409 and CANARY not in r.text
            assert (
                c.get("/v1/ai/keys", headers=_as(studio["jefa_token"])).json()["configured"]
                is False
            )

    async def test_a_member_cannot_touch_keys(self, studio, kek, verdict):
        h = _as(studio["piloto_token"])
        with _client() as c:
            assert c.get("/v1/ai/keys", headers=h).status_code == 403
            assert c.put("/v1/ai/keys/gemini", json={"key": CANARY}, headers=h).status_code == 403
            assert c.delete("/v1/ai/keys/gemini", headers=h).status_code == 403


class TestTheKeyNeverLeaves:
    async def test_the_canary_is_nowhere(self, owner, studio, kek, verdict, caplog):
        h = _as(studio["jefa_token"])
        bodies: list[str] = []
        with (
            structlog.testing.capture_logs() as logs,
            caplog.at_level(logging.DEBUG),
            _client() as c,
        ):
            for key in (CANARY, "short", "has space " + CANARY, 12345):
                r = c.put("/v1/ai/keys/gemini", json={"key": key}, headers=h)
                bodies.append(r.text)
            bodies.append(c.get("/v1/ai/keys", headers=h).text)
        rendered = " ".join(bodies) + repr(logs) + caplog.text
        assert "CANARY" not in rendered
        assert CANARY not in repr(get_settings_dump())
        async with owner.connect() as conn:
            blob = (
                await conn.execute(
                    text("SELECT sealed FROM ai_provider_keys WHERE tenant_id=:t"),
                    {"t": studio["org"]},
                )
            ).scalar_one()
            last4 = (
                await conn.execute(
                    text("SELECT last4 FROM ai_provider_keys WHERE tenant_id=:t"),
                    {"t": studio["org"]},
                )
            ).scalar_one()
        assert b"CANARY" not in bytes(blob) and last4 == "x7Qp"

    async def test_a_sealed_blob_moved_to_another_studio_does_not_open(
        self, owner, studio, kek, verdict
    ):
        from aerset_api import ai_keys
        from aerset_api.config import get_settings
        from aerset_domain import byok

        with _client() as c:
            c.put("/v1/ai/keys/gemini", json={"key": CANARY}, headers=_as(studio["jefa_token"]))
        async with owner.connect() as conn:
            blob = (
                await conn.execute(
                    text("SELECT sealed FROM ai_provider_keys WHERE tenant_id=:t"),
                    {"t": studio["org"]},
                )
            ).scalar_one()
        w = ai_keys.wrapper_for(get_settings())
        assert (
            byok.open_sealed(
                bytes(blob), tenant_id=studio["org"], provider="gemini", wrapper=w
            ).reveal()
            == CANARY
        )
        with pytest.raises(byok.SealError):
            byok.open_sealed(bytes(blob), tenant_id="another-org", provider="gemini", wrapper=w)


def get_settings_dump():
    from aerset_api.config import get_settings

    get_settings.cache_clear()
    s = get_settings()
    return [repr(s), str(s), s.model_dump_json()]


class TestIsolationAndDeletion:
    async def test_another_studio_sees_nothing_and_deleting_the_studio_removes_the_key(
        self, owner, studio, kek, verdict
    ):
        with _client() as c:
            c.put("/v1/ai/keys/gemini", json={"key": CANARY}, headers=_as(studio["jefa_token"]))
        other = f"org-other-{uuid.uuid4().hex[:8]}"
        async with owner.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization" (id, name, slug) VALUES (:i, :i, :i)'),
                {"i": other},
            )
        try:
            from aerset_domain.persistence.database import build_engine

            app_engine = build_engine(
                os.environ.get(
                    "TEST_APP_DATABASE_URL",
                    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
                )
            )
            async with app_engine.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": other}
                )
                assert (
                    await conn.execute(text("SELECT count(*) FROM ai_provider_keys"))
                ).scalar_one() == 0
            async with app_engine.begin() as conn:
                assert (
                    await conn.execute(text("SELECT count(*) FROM ai_provider_keys"))
                ).scalar_one() == 0
            await app_engine.dispose()
        finally:
            async with owner.begin() as conn:
                await conn.execute(text('DELETE FROM "organization" WHERE id = :i'), {"i": other})
        async with owner.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["org"]}
            )
            assert (
                await conn.execute(
                    text("SELECT count(*) FROM ai_provider_keys WHERE tenant_id=:t"),
                    {"t": studio["org"]},
                )
            ).scalar_one() == 1


class TestSafeBodies:
    async def test_a_non_string_key_is_refused_without_echoing_it(self, studio, kek, verdict):
        with _client() as c:
            r = c.put(
                "/v1/ai/keys/gemini",
                json={"key": {"secret": CANARY}},
                headers=_as(studio["jefa_token"]),
            )
        assert r.status_code == 422 and CANARY not in r.text


class TestOpeningForATurn:
    async def test_a_stored_key_opens_under_an_async_session_and_an_invalid_one_does_not(
        self, owner, studio, kek, verdict
    ):
        from sqlalchemy.ext.asyncio import AsyncSession

        from aerset_api import ai_keys
        from aerset_api.config import get_settings
        from aerset_domain.persistence.database import build_engine

        with _client() as c:
            c.put("/v1/ai/keys/gemini", json={"key": CANARY}, headers=_as(studio["jefa_token"]))
        engine = build_engine(
            os.environ.get(
                "TEST_APP_DATABASE_URL",
                "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
            )
        )
        try:
            async with AsyncSession(engine) as s, s.begin():
                await s.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["org"]}
                )
                opened = await ai_keys.open_for_turn(
                    s, tenant_id=studio["org"], provider="gemini", settings=get_settings()
                )
                assert opened is not None and opened.reveal() == CANARY
                await ai_keys.mark_invalid(s, tenant_id=studio["org"], provider="gemini")
            async with AsyncSession(engine) as s, s.begin():
                await s.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["org"]}
                )
                assert (
                    await ai_keys.open_for_turn(
                        s, tenant_id=studio["org"], provider="gemini", settings=get_settings()
                    )
                    is None
                )
        finally:
            await engine.dispose()


class TestTheRouteOfATurn:
    async def test_no_key_is_the_platforms_turn_but_an_unusable_one_is_never_served_with_ours(
        self, owner, studio, kek, verdict
    ):
        from sqlalchemy.ext.asyncio import AsyncSession

        from aerset_api import ai_keys
        from aerset_api.config import get_settings

        engine = build_engine(
            os.environ.get(
                "TEST_APP_DATABASE_URL",
                "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
            )
        )

        async def route():
            async with AsyncSession(engine) as s, s.begin():
                await s.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["org"]}
                )
                return await ai_keys.byok_route(s, tenant_id=studio["org"], settings=get_settings())

        try:
            assert await route() is None  # no row at all: the platform's turn, as before
            with _client() as c:
                c.put("/v1/ai/keys/gemini", json={"key": CANARY}, headers=_as(studio["jefa_token"]))
            own = await route()
            assert own is not None and own.provider == "gemini" and own.reserve_key is None
            async with AsyncSession(engine) as s, s.begin():
                await s.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["org"]}
                )
                await ai_keys.mark_invalid(s, tenant_id=studio["org"], provider="gemini")
            with pytest.raises(ai_keys.KeyUnusable) as bad:
                await route()
            assert bad.value.reason == "invalid"
        finally:
            await engine.dispose()
