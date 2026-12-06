# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rate traffic light, against the real database (issue #88).

Here the five properties that cannot be checked by reading the code are pinned,
and one of them is a failure the naive design has guaranteed:

1. **The counter survives a `rollback`.** `deps.get_session` undoes the
   transaction on any exception, so a counter written in THAT session would be
   deleted with it — and with it, two things: the trace of a loop hammering a
   route that errors, and the 429 itself, which on being raised undoes the
   increment that caused it. A limit that self-destructs is not a limit.
2. **The countdown is the real one**, not the whole window. It is what migration
   0080 bought and the half of the issue that says «cuándo se puede volver».
3. **Normal use does NOT reach it.** The real peak measured in production —150
   requests in one minute from a single tenant— is reproduced and has to pass in
   full.
4. **The weather 429 cannot be mistaken either for a provider outage or for a
   plan cap.** It carries no `upgradable`, it names neither plans nor prices, and
   it brings `Retry-After`.
5. **The application role cannot DELETE from `rate_limit`** (migration 0098). A
   traffic light that whoever counts it can reset to zero is not a traffic light,
   and until that migration this was a sentence in three headers rather than a
   property of the database — 0026's `ALTER DEFAULT PRIVILEGES` had granted the
   `DELETE` that 0036 deliberately did not. It is asserted here and not in
   `test_tenant_isolation.py` because `rate_limit` is platform data with no
   `tenant_id` and no RLS: what closes it is a `GRANT`, not a policy.

It needs the local stack (database). It skips —never passes in silence— if it is
not there. Each test cleans up its own buckets: `rate_limit_sweep` (#206) only
throws away windows that have already EXPIRED, so the live rows a suite leaves
behind survive it, and a suite that leaves rubbish there is a suite that dirties
the traffic light of whoever tests next.
"""

from __future__ import annotations

import asyncio
import os
import uuid

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.ratelimit import RateExceeded, hit_limit
from aerset_domain.enums import MemberRole
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.rate_limits import API_PER_USER, WEATHER_PER_MINUTE, Limit

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

#: The real production peak, 2026-08-11 21:51 UTC: 150 requests in one minute
#: from a single tenant, one person navigating the studio. It is the sample that
#: has to pass in full.
MEASURED_PEAK = 150

_RealClient = httpx2.AsyncClient


@pytest_asyncio.fixture
async def factory():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


@pytest_asyncio.fixture
async def tenant():
    """A real tenant, deleted at the end.

    It is needed because `/v1/geo/weather` resolves the plan —to know how much
    horizon to show— BEFORE calling the provider, and that read goes through RLS.
    """
    tid = f"t-ritmo-{uuid.uuid4().hex[:8]}"
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tid}
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield tid
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
    await engine.dispose()


@pytest_asyncio.fixture
async def clean_up(factory):
    """The buckets each test creates, deleted at the end.

    With the application role it cannot be done — and until 2026-08-21 the reason
    written here was wrong, which is worth keeping because it is why this fixture
    was right by accident. It said «0036 gave it SELECT/INSERT/UPDATE and no
    DELETE, deliberately»: 0036 did grant exactly that and the role could delete
    anyway, because 0026's `ALTER DEFAULT PRIVILEGES` had already handed
    `DELETE` to every table the owner creates. **Migration 0098 revokes it**, so
    the sentence is finally a property of the database and
    `TestTheTrafficLightIsNotResettableByWhoeverCountsIt` below is what holds it
    there. Cleaned up as the OWNER, which is also who sweeps this table —
    `rate_limit_sweep`, since #206, though it only takes EXPIRED windows and
    these are live.
    """
    buckets: list[str] = []
    yield buckets
    engine = build_engine(ADMIN_URL)
    async with engine.begin() as conn:
        for bucket in buckets:
            await conn.execute(text("DELETE FROM rate_limit WHERE bucket = :b"), {"b": bucket})
    await engine.dispose()


def _bucket(limit: Limit, suffix: str) -> str:
    return f"{limit.prefix}{suffix}"


class TestTheCounterSurvivesTheRollback:
    """The property that makes this a limit and not an ornament."""

    async def test_what_was_counted_is_still_there_after_undoing_the_request(
        self, factory, clean_up
    ) -> None:
        """It is counted INSIDE a transaction that is afterwards undone entirely.

        It is exactly what happens in production when a request ends in an error:
        `get_session` does a `rollback`. If the hit lived in that session, the
        counter would go back to zero and **the traffic it is most interesting to
        count would be exactly the traffic that is not counted**.
        """
        suffix = f"rollback-{uuid.uuid4().hex[:8]}"
        clean_up.append(_bucket(API_PER_USER, suffix))

        async with factory() as request:
            # Something written by the request, so the rollback has work to do.
            await request.execute(text("SELECT 1"))
            await hit_limit(factory, API_PER_USER, suffix)
            await hit_limit(factory, API_PER_USER, suffix)
            await request.rollback()

        async with factory() as lectura:
            contador = (
                await lectura.execute(
                    text("SELECT count FROM rate_limit WHERE bucket = :b"),
                    {"b": _bucket(API_PER_USER, suffix)},
                )
            ).scalar_one()
        assert contador == 2, "the counter went away with the request rollback"


class TestTheCountdownIsTheRealOne:
    async def test_it_returns_neither_the_whole_window_nor_zero(self, factory, clean_up) -> None:
        """With a two-second window, at a second and a bit fewer than two are left.

        Always answering the whole window is the easy way out and it lies in the
        safe direction: with a one-hour window it would say «vuelve dentro de una
        hora» to somebody who has to wait thirty seconds. And zero is never
        acceptable: whoever comes back «ya» gets another 429.
        """
        corto = Limit(
            prefix="prueba:reset:",
            limit=1000,
            window_s=2,
            key="plataforma",
            where="este test",
            al_llegar="corta",
            reason="una ventana corta para poder mirar la cuenta atrás sin esperar",
        )
        suffix = uuid.uuid4().hex[:8]
        clean_up.append(_bucket(corto, suffix))

        first_one = await hit_limit(factory, corto, suffix)
        assert first_one.reset_seconds == 2
        await asyncio.sleep(1.2)
        second_one = await hit_limit(factory, corto, suffix)
        assert second_one.hits == 2, "the window has not expired yet"
        assert 1 <= second_one.reset_seconds < 2, "the countdown has not gone down"

        # And once the window is past, it starts again: a rate limit forgives
        # itself, unlike a monthly quota.
        await asyncio.sleep(1.2)
        third = await hit_limit(factory, corto, suffix)
        assert third.hits == 1


class TestNormalUseDoesNotReachIt:
    async def test_the_real_production_peak_passes_in_full(self, factory, clean_up) -> None:
        """150 requests in one minute —the worst minute measured— and not one rejected.

        It is the check that stops the number being tightened without measuring
        again. If somebody lowers `API_PER_USER` below the real peak, this
        goes red before a customer runs into it.
        """
        suffix = f"pico-{uuid.uuid4().hex[:8]}"
        clean_up.append(_bucket(API_PER_USER, suffix))

        for _ in range(MEASURED_PEAK):
            mark = await hit_limit(factory, API_PER_USER, suffix)
            assert not mark.exceeded
        assert mark.remaining == API_PER_USER.limit - MEASURED_PEAK

    async def test_it_rejects_on_the_one_after_the_cap_and_not_before(
        self, factory, clean_up
    ) -> None:
        """The cap is inclusive: number `limit` passes, `limit + 1` does not.

        The counter is seeded instead of going round 600 times: what is being
        checked is the edge, and lap 599 says nothing lap 1 does not say.
        """
        suffix = f"borde-{uuid.uuid4().hex[:8]}"
        bucket = _bucket(API_PER_USER, suffix)
        clean_up.append(bucket)

        engine = build_engine(ADMIN_URL)
        async with engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO rate_limit (bucket, count, window_start) VALUES (:b, :c, now())"),
                {"b": bucket, "c": API_PER_USER.limit - 1},
            )
        await engine.dispose()

        at_the_cap = await hit_limit(factory, API_PER_USER, suffix)
        assert at_the_cap.hits == API_PER_USER.limit
        assert not at_the_cap.exceeded
        assert at_the_cap.remaining == 0

        pasada = await hit_limit(factory, API_PER_USER, suffix)
        assert pasada.exceeded
        assert 1 <= pasada.reset_seconds <= API_PER_USER.window_s


class TestTheAuthenticatedSurfaceIsLIMITEDByConstruction:
    """The general limit lives inside `current_principal`, not in a list.

    It is what makes «ninguna ruta se puede llamar sin límite» true without
    anybody having to remember: a new route that asks for `CurrentPrincipal` is
    already limited. Here the function that does it is exercised, with the real
    `Response`, because the headers are the half the issue asks to be seen BEFORE
    running out.
    """

    @staticmethod
    def _request(factory):
        from types import SimpleNamespace

        return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(session_factory=factory)))

    async def test_it_sets_the_headers_on_a_normal_request(self, factory, clean_up) -> None:
        from fastapi import Response

        from aerset_api.auth import Principal, _limitar_el_ritmo

        user = f"u-{uuid.uuid4().hex[:8]}"
        clean_up.append(_bucket(API_PER_USER, user))
        response = Response()

        await _limitar_el_ritmo(
            self._request(factory),
            response,
            Principal(user, "u@example.com", "t", MemberRole.OWNER),
        )

        assert response.headers["X-RateLimit-Limit"] == str(API_PER_USER.limit)
        assert response.headers["X-RateLimit-Remaining"] == str(API_PER_USER.limit - 1)

    async def test_it_cuts_past_the_cap_and_says_it_is_not_the_plan(
        self, factory, clean_up
    ) -> None:
        from fastapi import Response

        from aerset_api.auth import Principal, _limitar_el_ritmo

        user = f"u-{uuid.uuid4().hex[:8]}"
        bucket = _bucket(API_PER_USER, user)
        clean_up.append(bucket)

        engine = build_engine(ADMIN_URL)
        async with engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO rate_limit (bucket, count, window_start) VALUES (:b, :c, now())"),
                {"b": bucket, "c": API_PER_USER.limit},
            )
        await engine.dispose()

        with pytest.raises(RateExceeded) as down:
            await _limitar_el_ritmo(
                self._request(factory),
                Response(),
                Principal(user, "u@example.com", "t", MemberRole.OWNER),
            )
        assert down.value.status_code == 429
        assert "no es un tope de tu plan" in str(down.value).lower()
        assert 1 <= down.value.retry_after <= API_PER_USER.window_s


class TestTheRejectionReadsAsNeitherAnOutageNorAQuota:
    def test_the_429_carries_the_headers_and_does_not_carry_upgradable(self) -> None:
        """`Retry-After` yes; `upgradable` no, and that absence is the decision.

        `upgradable` belongs to the 402: it says whether above this plan there is
        another that lifts the cap. Putting it on a 429 would make the client
        paint «ver planes» next to a thirty-second wait — selling a plan to fix
        something that is fixed by waiting.
        """
        exc = RateExceeded("espera", retry_after=37, limit=API_PER_USER.limit)
        assert exc.status_code == 429
        assert exc.headers["Retry-After"] == "37"
        assert exc.headers["X-RateLimit-Limit"] == str(API_PER_USER.limit)
        assert exc.headers["X-RateLimit-Remaining"] == "0"
        assert not hasattr(exc, "upgradable")

    async def test_the_weather_answers_429_with_its_wait_and_without_talking_about_plans(
        self, factory, clean_up, tenant
    ) -> None:
        """End to end through the real ASGI stack, with the bucket already at the cap.

        What is looked at is the TREATMENT, which is half of this issue: the
        message has to rule out both wrong readings at once —«el servicio
        meteorológico está caído» and «me he quedado sin cupo»—, because the first
        sends somebody to look at the weather elsewhere and the second to a
        pricing page, and the only thing to do is wait a few seconds.
        """
        bucket = _bucket(WEATHER_PER_MINUTE, tenant)
        clean_up.append(bucket)

        engine = build_engine(ADMIN_URL)
        async with engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO rate_limit (bucket, count, window_start) VALUES (:b, :c, now())"),
                {"b": bucket, "c": WEATHER_PER_MINUTE.limit},
            )
        await engine.dispose()

        from aerset_api import deps
        from aerset_api.auth import Principal, current_principal
        from aerset_api.main import app

        async with factory() as session:
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant}
            )

            async def _session():
                yield session

            async def _principal():
                return Principal("u-ritmo", "u@example.com", tenant, MemberRole.OWNER)

            app.dependency_overrides[deps.get_session] = _session
            app.dependency_overrides[current_principal] = _principal
            try:
                async with _RealClient(
                    transport=httpx2.ASGITransport(app=app), base_url="http://pruebas"
                ) as client:
                    r = await client.get("/v1/geo/weather?lat=43.47&lon=-3.79")
            finally:
                app.dependency_overrides.clear()

        assert r.status_code == 429
        assert r.headers["retry-after"].isdigit()
        assert 1 <= int(r.headers["retry-after"]) <= WEATHER_PER_MINUTE.window_s
        body = r.json()
        assert body["retry_after_seconds"] == int(r.headers["retry-after"])
        assert "upgradable" not in body
        detail = body["detail"].lower()
        # It rules out the outage reading…
        assert "no es un fallo" in detail
        # …and the quota one, which is the one that would send somebody to a
        # pricing page.
        assert "tope de tu plan" in detail
        assert "precios" not in detail
        # And it says the seconds, which is the other half of «cuándo se puede
        # volver».
        assert str(body["retry_after_seconds"]) in detail

    async def test_the_same_cap_DEGRADES_in_the_airspace(self, factory, clean_up, tenant) -> None:
        """Same traffic light, same provider, different answer — and deliberately.

        `/v1/geo/airspace` asks the same Open-Meteo for the elevation, so with the
        bucket full that call does not go out. But the zones, the NOTAMs and the
        obstacles come from ENAIRE and from our own database: **there is a useful
        answer without the provider**, and returning a 429 would throw it away
        whole. The elevation goes to `None`, which is already a first-class state
        that the screen paints as «comprobar» and never as «libre».

        This is the half that proves the cut/degrade criterion is not «lo que
        había a mano», but what there is on the other side of each one.
        """
        bucket = _bucket(WEATHER_PER_MINUTE, tenant)
        clean_up.append(bucket)

        engine = build_engine(ADMIN_URL)
        async with engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO rate_limit (bucket, count, window_start) VALUES (:b, :c, now())"),
                {"b": bucket, "c": WEATHER_PER_MINUTE.limit},
            )
        await engine.dispose()

        from aerset_api import deps
        from aerset_api.auth import Principal, current_principal
        from aerset_api.main import app
        from aerset_api.routes import geo

        class _Response:
            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict:
                return {"features": []}

        class _NoNetwork:
            """ENAIRE answers; the weather provider is never reached, and that is
            the proof: if the traffic light let it through, this would return an
            elevation."""

            def __init__(self, *a, **k) -> None:
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url, params=None):
                assert "open-meteo" not in str(url), "the limiter should have stopped it"
                return _Response()

        async with factory() as session:
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant}
            )

            async def _session():
                yield session

            async def _principal():
                return Principal("u-ritmo", "u@example.com", tenant, MemberRole.OWNER)

            app.dependency_overrides[deps.get_session] = _session
            app.dependency_overrides[current_principal] = _principal
            previous = geo.httpx2.AsyncClient
            geo.httpx2.AsyncClient = _NoNetwork
            try:
                async with _RealClient(
                    transport=httpx2.ASGITransport(app=app), base_url="http://pruebas"
                ) as client:
                    r = await client.get("/v1/geo/airspace?lat=43.47&lon=-3.79&height_m=100")
            finally:
                geo.httpx2.AsyncClient = previous
                app.dependency_overrides.clear()

        assert r.status_code == 200, "a weather cap cannot bring down the airspace answer"
        body = r.json()
        assert body["available"] is True
        assert body["terrain_elevation_m"] is None


class TestTheTrafficLightIsNotResettableByWhoeverCountsIt:
    """Property 5, migration **0098**, against the real roles.

    A privilege can only be asserted against a role built like production's, and
    `aerset_app` is that role: the trap this repository documents is that the
    LOCAL database grants MORE than production does, and here that extra grant is
    exactly what is being taken away — 0026's `ALTER DEFAULT PRIVILEGES` runs in
    both, so the `DELETE` was real in production too. Asserting it against the
    ambient owner would prove nothing: the local owner is a superuser.

    The two halves have to be read together. Closing the application role while
    also closing the owner would leave `rate_limit_sweep` (#206) taking nothing
    away for ever with its job closing green, which is the failure that sweep was
    written to make impossible.
    """

    async def test_the_application_role_cannot_delete_a_bucket(self, factory, clean_up):
        """`permission denied`, and it is a `GRANT` rather than RLS.

        `rate_limit` carries no RLS at all (`relrowsecurity = f`, zero policies),
        so there is no policy that could answer «zero rows» in silence: what
        answers is the privilege system, out loud. That is the good direction and
        it is why this table needed a `REVOKE` and not a policy.
        """
        suffix = f"revoke-{uuid.uuid4().hex[:8]}"
        bucket = _bucket(API_PER_USER, suffix)
        clean_up.append(bucket)
        await hit_limit(factory, API_PER_USER, suffix)

        with pytest.raises(Exception, match="permission denied"):
            async with factory() as session:
                await session.execute(
                    text("DELETE FROM rate_limit WHERE bucket = :b"), {"b": bucket}
                )
                await session.commit()

        # And the row is still there, which is the half that matters: a refusal
        # that also lost the count would be a different bug wearing the same
        # error message.
        engine = build_engine(ADMIN_URL)
        async with engine.begin() as conn:
            still = (
                await conn.execute(
                    text("SELECT count FROM rate_limit WHERE bucket = :b"), {"b": bucket}
                )
            ).scalar_one()
        await engine.dispose()
        assert still == 1

    async def test_the_privilege_is_gone_and_the_other_three_are_not(self, factory):
        """Read from the catalog, because that is what 0098 asserts on the way out.

        `has_table_privilege` resolves the direct grant, the one through `PUBLIC`
        and the one through a role membership at once — a `REVOKE … FROM
        aerset_app` only removes the first, so this is the only question whose
        answer means anything.
        """
        async with factory() as session:
            can = dict(
                zip(
                    ("SELECT", "INSERT", "UPDATE", "DELETE"),
                    (
                        await session.execute(
                            text(
                                "SELECT has_table_privilege('aerset_app','rate_limit','SELECT'),"
                                "       has_table_privilege('aerset_app','rate_limit','INSERT'),"
                                "       has_table_privilege('aerset_app','rate_limit','UPDATE'),"
                                "       has_table_privilege('aerset_app','rate_limit','DELETE')"
                            )
                        )
                    ).one(),
                    strict=True,
                )
            )
        assert can["DELETE"] is False, (
            "migration 0098 is not applied, or the DELETE is arriving by another route "
            "(granted to PUBLIC, or through a role membership)"
        )
        assert all(can[p] for p in ("SELECT", "INSERT", "UPDATE")), (
            "the counting path needs these three: `app_rate_hit` is an "
            "INSERT ... ON CONFLICT DO UPDATE and the limiter reads the count back"
        )

    async def test_the_owner_still_sweeps(self):
        """The other half. `rate_limit_sweep` runs in the worker, as the OWNER.

        Without this, a `REVOKE` written one word too wide would leave the table
        growing for ever with the job closing green — the exact shape #206 built
        three counted numbers to make impossible.
        """
        engine = build_engine(ADMIN_URL)
        try:
            async with engine.begin() as conn:
                allowed = (
                    await conn.execute(
                        text("SELECT has_table_privilege(current_user, 'rate_limit', 'DELETE')")
                    )
                ).scalar_one()
        except Exception as exc:  # pragma: no cover - environment guard
            await engine.dispose()
            pytest.skip(f"owner role not reachable: {exc}")
        await engine.dispose()
        assert allowed is True

    async def test_counting_still_works_after_the_revoke(self, factory, clean_up):
        """The traffic light itself, end to end, with the narrowed role.

        The point of the whole migration is that nothing of the product changes.
        If `app_rate_hit_window` needed the `DELETE` for anything, this is where
        it would say so.
        """
        suffix = f"cuenta-{uuid.uuid4().hex[:8]}"
        clean_up.append(_bucket(API_PER_USER, suffix))
        first = await hit_limit(factory, API_PER_USER, suffix)
        second = await hit_limit(factory, API_PER_USER, suffix)
        assert (first.hits, second.hits) == (1, 2)
        assert second.reset_seconds >= 1
