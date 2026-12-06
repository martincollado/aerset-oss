# SPDX-License-Identifier: AGPL-3.0-or-later
"""A studio's read-only API key for a third party, end to end (issue #585).

Against PostgreSQL and through the real ASGI stack, with the API connected as
`aerset_app` — the role production runs as, so a missing grant or a policy that
answers zero rows shows up here and not in front of Lightwake.

What is pinned:

- The plaintext exists in ONE response; the row holds its SHA-256 and a prefix.
- Only administration mints, lists and revokes (#186): a member gets 403.
- An `aek_` key opens no studio route (refused BY SHAPE at `current_principal`).
- The briefing answers with its contract shape, counts one unit of the monthly
  cap, and stamps `last_used_at`.
- Revoking closes the very next request (the door has no cache), and so does
  the minter leaving the studio (#184).
- A key without the scope is a 403; the pace per key is a 429; the monthly cap
  is a 402.

The four sections are replaced by fakes: what is under test is the door, the
cap and the shape, not ENAIRE's or Open-Meteo's uptime. Each section has its own
tests where it lives.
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
        await conn.execute(text("DELETE FROM api_keys WHERE tenant_id = :o"), {"o": d["org"]})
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


def _briefing_url(day: date | None = None) -> str:
    when = (day or datetime.now(UTC).date()).isoformat()
    return f"/v1/drones/briefing?lat=43.46&lon=-3.80&date={when}"


async def _seed_key(owner, d, *, scopes: str = "'{drones:read}'::text[]") -> str:
    """A key written straight into the table, for the cases the route cannot make."""
    plaintext = f"aek_{uuid.uuid4().hex}{uuid.uuid4().hex}"
    async with owner.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO api_keys (id, tenant_id, user_id, name, key_prefix, key_hash, scopes) "
                f"VALUES (:id, :t, :u, 'Prueba', :p, :h, {scopes})"
            ),
            {
                "id": uuid.uuid4(),
                "t": d["org"],
                "u": d["jefa"],
                "p": plaintext[:8],
                "h": hashlib.sha256(plaintext.encode()).hexdigest(),
            },
        )
    return plaintext


class TestTheKeyLifecycle:
    async def test_the_plaintext_is_shown_once_and_only_its_hash_is_kept(self, owner, studio):
        with _client() as c:
            r = c.post(
                "/v1/api-keys", json={"name": "Lightwake"}, headers=_as(studio["jefa_token"])
            )
            assert r.status_code == 201, r.text
            body = r.json()
            key = body["key"]
            assert key.startswith("aek_") and len(key) > 40
            assert body["key_prefix"] == key[:8]
            assert body["scopes"] == ["drones:read"]

            listed = c.get("/v1/api-keys", headers=_as(studio["jefa_token"])).json()
            assert listed["max_active"] == 5
            assert [i["id"] for i in listed["items"]] == [body["id"]]
            assert "key" not in listed["items"][0]

        async with owner.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT key_hash, key_prefix FROM api_keys WHERE id = :id"),
                    {"id": body["id"]},
                )
            ).one()
        assert row.key_hash == hashlib.sha256(key.encode()).hexdigest()
        assert key not in (row.key_hash, row.key_prefix)

    async def test_a_member_can_neither_mint_nor_list(self, studio):
        with _client() as c:
            headers = _as(studio["piloto_token"])
            assert c.post("/v1/api-keys", json={"name": "x"}, headers=headers).status_code == 403
            assert c.get("/v1/api-keys", headers=headers).status_code == 403

    async def test_the_sixth_live_key_is_refused(self, studio):
        with _client() as c:
            headers = _as(studio["jefa_token"])
            for n in range(5):
                assert (
                    c.post("/v1/api-keys", json={"name": f"k{n}"}, headers=headers).status_code
                    == 201
                )
            r = c.post("/v1/api-keys", json={"name": "k6"}, headers=headers)
            assert r.status_code == 409
            assert r.json()["code"] == "api_key.too_many"

    async def test_revoking_closes_the_very_next_request(self, studio, fake_sections):
        with _client() as c:
            admin = _as(studio["jefa_token"])
            created = c.post("/v1/api-keys", json={"name": "Lightwake"}, headers=admin).json()
            assert c.get(_briefing_url(), headers=_as(created["key"])).status_code == 200

            assert c.delete(f"/v1/api-keys/{created['id']}", headers=admin).status_code == 204
            r = c.get(_briefing_url(), headers=_as(created["key"]))
            assert r.status_code == 401
            assert r.json()["code"] == "api_key.invalid"
            # Twice is not an error and the list says it was revoked.
            assert c.delete(f"/v1/api-keys/{created['id']}", headers=admin).status_code == 204
            listed = c.get("/v1/api-keys", headers=admin).json()["items"]
            assert listed[0]["revoked_at"] is not None


class TestTheDoor:
    async def test_a_key_opens_no_studio_route(self, owner, studio):
        key = await _seed_key(owner, studio)
        with _client() as c:
            assert c.get("/v1/tenant", headers=_as(key)).status_code == 401
            assert c.get("/v1/api-keys", headers=_as(key)).status_code == 401

    async def test_a_studio_session_does_not_open_the_briefing(self, studio):
        with _client() as c:
            assert c.get(_briefing_url(), headers=_as(studio["jefa_token"])).status_code == 401

    async def test_an_unknown_key_is_the_same_401(self, studio):
        with _client() as c:
            r = c.get(_briefing_url(), headers=_as("aek_" + "x" * 43))
            assert r.status_code == 401
            assert r.json()["code"] == "api_key.invalid"

    async def test_the_key_outlives_nobody(self, owner, studio, fake_sections):
        key = await _seed_key(owner, studio)
        with _client() as c:
            assert c.get(_briefing_url(), headers=_as(key)).status_code == 200
            async with owner.begin() as conn:
                await conn.execute(
                    text('DELETE FROM "member" WHERE id = :id'), {"id": studio["jefa_member"]}
                )
            assert c.get(_briefing_url(), headers=_as(key)).status_code == 401

    async def test_a_key_without_the_scope_is_forbidden(self, owner, studio, fake_sections):
        key = await _seed_key(owner, studio, scopes="'{read:shoots}'::text[]")
        with _client() as c:
            r = c.get(_briefing_url(), headers=_as(key))
            assert r.status_code == 403
            assert r.json()["code"] == "api_key.scope_missing"

    async def test_the_pace_per_key_is_a_429(self, owner, studio, fake_sections):
        from aerset_domain.rate_limits import API_KEY_BRIEFING_PER_MINUTE

        key = await _seed_key(owner, studio)
        with _client() as c:
            for _ in range(API_KEY_BRIEFING_PER_MINUTE.limit):
                assert c.get(_briefing_url(), headers=_as(key)).status_code == 200
            r = c.get(_briefing_url(), headers=_as(key))
            assert r.status_code == 429
            assert r.json()["code"] == "rate.api_key_briefing"
            assert "retry-after" in {h.lower() for h in r.headers}

    async def test_the_monthly_cap_is_a_402(self, owner, studio, fake_sections):
        from aerset_domain.entitlements import PLAN_LIMITS, Plan

        cap = PLAN_LIMITS[Plan.FREE].drone_briefings_per_month
        assert cap
        async with owner.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["org"]}
            )
            await conn.execute(
                text("UPDATE tenant_settings SET plan = 'FREE' WHERE tenant_id = :t"),
                {"t": studio["org"]},
            )
            await conn.execute(
                text(
                    "INSERT INTO usage_events (tenant_id, kind) "
                    "SELECT :t, 'drone_briefing' FROM generate_series(1, :n)"
                ),
                {"t": studio["org"], "n": cap},
            )
        key = await _seed_key(owner, studio)
        with _client() as c:
            r = c.get(_briefing_url(), headers=_as(key))
            assert r.status_code == 402
            assert r.json()["code"] == "api_key.briefings_exhausted"


class TestTheBriefing:
    async def test_its_shape_its_count_and_its_trace(self, owner, studio, fake_sections):
        key = await _seed_key(owner, studio)
        with _client() as c:
            r = c.get(_briefing_url(), headers=_as(key))
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["schema_version"] == "2026-12-02"
        assert b["date"] == datetime.now(UTC).date().isoformat()
        assert b["height_m"] == 120
        assert b["environment"] == "URBAN" and b["environment_assumed"] is True
        assert b["sections"]["aerodromes"] == {"available": True, "reason": None}
        for failed in ("requirements", "airspace", "weather"):
            assert b["sections"][failed] == {"available": False, "reason": "unavailable"}
            assert b[failed] is None
        assert b["aerodromes"]["radius_km"] == 30.0
        assert b["sources"] == ["Fuente de prueba"]
        assert b["quota"] == {"used": 1, "limit": 2000}
        assert b.get("disclaimer")

        async with owner.connect() as conn:
            used = (
                await conn.execute(
                    text("SELECT last_used_at FROM api_keys WHERE key_hash = :h"),
                    {"h": hashlib.sha256(key.encode()).hexdigest()},
                )
            ).scalar_one()
        assert used is not None

    async def test_a_date_outside_the_window_is_refused_before_it_costs(self, owner, studio):
        key = await _seed_key(owner, studio)
        far = datetime.now(UTC).date() + timedelta(days=400)
        with _client() as c:
            r = c.get(_briefing_url(far), headers=_as(key))
        assert r.status_code == 422
        assert r.json()["code"] == "briefing.date_out_of_range"


class TestTheSectionsComposeUnderOneTenant:
    """The real run of 2026-12-02 answered 500: `flight_requirements` clears
    `app.tenant_id` on purpose (it judges against the GLOBAL catalogue) and a
    released SAVEPOINT keeps that `set_config`, so the weather's `get_plan` and
    the usage row were refused by RLS. The fakes above never touched the context,
    so they could not see it."""

    async def test_a_section_that_clears_the_context_does_not_leak_it(
        self, owner, studio, monkeypatch
    ):
        from aerset_api.auth import set_tenant_context
        from aerset_api.routes import drone_briefing as mod

        async def clears_the_context(session, **_k):
            await set_tenant_context(session, "")
            return None

        async def answers_nothing(*_a, **_k):
            return None

        # No section may FAIL here: the failure path restores the context on its
        # own, and would hide the leak this test is about.
        monkeypatch.setattr(mod, "flight_requirements", clears_the_context)
        monkeypatch.setattr(mod, "airspace", answers_nothing)
        monkeypatch.setattr(mod, "weather", answers_nothing)
        # `aerodromes` stays REAL: reference data read from the database, no
        # third party, so it has to answer whatever the table holds.
        key = await _seed_key(owner, studio)
        with _client() as c:
            r = c.get(_briefing_url(), headers=_as(key))
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["sections"]["aerodromes"] == {"available": True, "reason": None}
        assert b["aerodromes"]["radius_km"] == 30.0
        assert b["quota"]["used"] == 1


def test_only_that_day_keeps_the_day_and_its_hours():
    from aerset_api.routes.drone_briefing import _only_that_day
    from aerset_api.routes.geo import ForecastDay, ForecastHour, WeatherForecast

    def day(d):
        return ForecastDay(
            date=d,
            weather_code=0,
            temp_min=1.0,
            temp_max=9.0,
            precipitation_mm=0.0,
            precipitation_probability=0,
            wind_max_ms=3.0,
            wind_gusts_ms=5.0,
        )

    forecast = WeatherForecast(
        available=True,
        lat=43.46,
        lon=-3.8,
        days=[day("2026-12-02"), day("2026-12-03")],
        hours=[
            ForecastHour(time="2026-12-02T10:00", date="2026-12-02", hour="10:00"),
            ForecastHour(time="2026-12-03T10:00", date="2026-12-03", hour="10:00"),
        ],
    )
    only = _only_that_day(forecast, "2026-12-03")
    assert [d.date for d in only.days] == ["2026-12-03"]
    assert [h.date for h in only.hours] == ["2026-12-03"]
    assert _only_that_day(forecast, "2027-01-30").days == []


async def test_a_briefing_where_nothing_answered_is_not_charged(owner, studio, monkeypatch):
    from aerset_api.routes import drone_briefing as mod

    async def boom(*_a, **_k):
        raise RuntimeError("third party down")

    for name in ("flight_requirements", "airspace", "weather", "aerodromes"):
        monkeypatch.setattr(mod, name, boom)
    key = await _seed_key(owner, studio)
    with _client() as c:
        r = c.get(_briefing_url(), headers=_as(key))
    assert r.status_code == 200, r.text
    b = r.json()
    assert not any(v["available"] for v in b["sections"].values())
    assert b["quota"]["used"] == 0


async def test_a_weather_outage_is_not_read_as_beyond_the_horizon(owner, studio, monkeypatch):
    from aerset_api.routes import drone_briefing as mod
    from aerset_api.routes.geo import WeatherForecast

    async def answers_nothing(*_a, **_k):
        return None

    async def outage(lat, lon, *_a, **_k):
        # The shape `geo.weather` returns when Open-Meteo fails.
        return WeatherForecast(available=False, lat=lat, lon=lon, days=[])

    for name in ("flight_requirements", "airspace", "aerodromes"):
        monkeypatch.setattr(mod, name, answers_nothing)
    monkeypatch.setattr(mod, "weather", outage)
    key = await _seed_key(owner, studio)
    with _client() as c:
        r = c.get(_briefing_url(), headers=_as(key))
    assert r.status_code == 200, r.text
    assert r.json()["sections"]["weather"] == {
        "available": False,
        "reason": "provider_unavailable",
    }
