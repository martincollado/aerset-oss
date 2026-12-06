# SPDX-License-Identifier: AGPL-3.0-or-later
"""The device credential stops being eternal — carril B, end to end.

Issue **#261**, migration 0120 and `routes/link.py`. The six properties the
dossier (`docs/decisiones/acceso-movil-dossier.md`, §4 carril B) asked for, minus
the two carril A already pins next door in `test_bearer_refusals.py` (a `aex_`
seeded into `auth._cache` is ignored, and the failed-attempt cap cuts without
spending anybody's quota). What is left here is the four that only exist once a
credential can rotate:

1. **A reused refresh revokes the family AND kills the replacement.** The one
   thing this whole carril buys that nothing else can: `last_used_at` is one
   timestamp that is overwritten (§2.2), so a credential copied off a phone and
   used from somewhere else looks exactly like one busy phone — unless the
   refresh is single-use and coming back with a spent one is the copy showing
   itself. The answer has to take the LIVE head with it, because we cannot tell
   which of the two holders is the phone.
2. **A legacy `aex_` with `refresh_hash IS NULL` still gets in.** Rule (a) of B5,
   and the reason nothing on the owner's desk breaks the day this deploys.
3. **The access token stops working when it expires even though the row is
   ALIVE.** Which is what `expires_at` is for, and what makes the five minutes a
   bound on a secret that was COPIED.
4. **Revoking the row kills access AND refresh on the NEXT request**, before the
   access has had time to expire. This is the property §2.11 measured as the one
   thing this product does BETTER than the fifteen-minute access token an OAuth
   migration would bring, and splitting the token in two is exactly what normally
   costs it — here it survives because nothing caches a device credential.

Everything runs through the **real ASGI stack** with the `aerset_app` role,
because half of what is being asserted is what PostgreSQL does with four
`SECURITY DEFINER` functions and two RLS policies; a double would assert what the
double was told to say. It needs the local stack and SKIPS —never passes in
silence— when the database or migration 0120 is not there.

**`app.state.session_factory` is set by hand** and the reason is worth knowing:
`httpx2.ASGITransport` does not run the lifespan, so without it the failed-bearer
counters would quietly do nothing (`_count_a_refused_bearer` returns early when
there is no factory to reach the semaphore with) and the refusal tests would pass
over a path that never counted anything.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api import auth as auth_mod
from aerset_api import deps
from aerset_api.auth import hash_token, new_extension_token
from aerset_api.main import app
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.tokens import ACCESS_TOKEN_TTL_S, LINK_CODE_TTL_S

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)
APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

#: `link_buckets_start_empty` because the two GLOBAL link buckets are 60 a minute
#: for the whole platform and FOUR files link phones: in a full suite they share
#: one window, and then a file gets a 429 on an exchange it was not measuring.
#: `apps/api/tests/conftest.py` carries the measurement.
pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("link_buckets_start_empty")]


@pytest_asyncio.fixture
async def owner_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            widened = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_name = 'extension_tokens' AND column_name = 'refresh_hash'"
                    )
                )
            ).scalar_one()
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    if widened != 1:
        await engine.dispose()
        pytest.skip("migration 0120 is not applied: run `alembic upgrade head`")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def factory():
    """The APP role, which is the one the API runs as and the one RLS applies to."""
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
async def studio(owner_engine):
    """One studio, one person, one membership. Real rows and not a double.

    The membership matters more here than anywhere else: every one of the four
    definers 0120 created carries the `EXISTS` against `"member"` that issue #184
    closed, so a studio built without it would make every one of them refuse for
    a reason the test was not measuring.
    """
    suffix = uuid.uuid4().hex[:8]
    uid = f"u-rot-{suffix}"
    tenant = f"t-rot-{suffix}"

    async with owner_engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO \"user\" (id, name, email) VALUES (:i, :i, :i || '@example.test')"),
            {"i": uid},
        )
        await conn.execute(
            text(
                'INSERT INTO organization (id, name, slug, "createdAt") VALUES (:t, :t, :t, now())'
            ),
            {"t": tenant},
        )
        await conn.execute(
            text(
                'INSERT INTO "member" (id, "organizationId", "userId", role, "createdAt") '
                "VALUES (:i, :t, :u, 'owner', now())"
            ),
            {"i": f"m-{suffix}", "t": tenant, "u": uid},
        )

    yield SimpleNamespace(user_id=uid, tenant_id=tenant)

    async with owner_engine.begin() as conn:
        await conn.execute(text("DELETE FROM extension_tokens WHERE tenant_id = :t"), {"t": tenant})
        await conn.execute(text('DELETE FROM "member" WHERE "userId" = :u'), {"u": uid})
        await conn.execute(text("DELETE FROM organization WHERE id = :t"), {"t": tenant})
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": uid})


@pytest_asyncio.fixture
async def client(factory):
    """The real stack, with the real `current_principal` and the app role behind it.

    `deps.get_session` is the ONLY override: `current_principal` stays as it is,
    because half of what is measured here is that door resolving —or refusing— a
    real credential.
    """

    async def _session():
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[deps.get_session] = _session
    app.state.session_factory = factory
    auth_mod._cache.clear()
    auth_mod._bearer_flood_until = 0.0
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://test"
        ) as http:
            yield http
    finally:
        app.dependency_overrides.clear()
        auth_mod._cache.clear()
        auth_mod._bearer_flood_until = 0.0


async def _legacy_credential(owner_engine, studio, *, name: str = "heredada") -> str:
    """A row exactly as `POST /v1/extension-tokens` has always written one."""
    token = new_extension_token()
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO extension_tokens "
                "(tenant_id, user_id, token_hash, name, created_at, updated_at) "
                "VALUES (:t, :u, :h, :n, now(), now())"
            ),
            {"t": studio.tenant_id, "u": studio.user_id, "h": hash_token(token), "n": name},
        )
    return token


async def _a_link_code(owner_engine, studio) -> str:
    """What `POST /v1/link/code` mints: a pending row with NO access token at all."""
    code = f"aec_{uuid.uuid4().hex}"
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO extension_tokens "
                "(tenant_id, user_id, token_hash, name, link_code_hash, "
                " link_code_expires_at, created_at, updated_at) "
                "VALUES (:t, :u, NULL, 'App del móvil', :c, now() + make_interval(secs => :ttl), "
                "        now(), now())"
            ),
            {
                "t": studio.tenant_id,
                "u": studio.user_id,
                "c": hash_token(code),
                "ttl": LINK_CODE_TTL_S,
            },
        )
    return code


async def _exchange(client, code: str) -> dict:
    answer = await client.post("/v1/link/exchange", json={"code": code})
    assert answer.status_code == 200, answer.text
    return answer.json()


async def _row(owner_engine, token_id: str) -> dict:
    async with owner_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT id, token_hash, refresh_hash, expires_at, family_id, "
                    "       replaced_by, token_version, revoked_at "
                    "FROM extension_tokens WHERE id = CAST(:i AS uuid)"
                ),
                {"i": token_id},
            )
        ).mappings()
        return dict(row.one())


class TestTheCodeIsOneTimeAndCarriesNoBearer:
    """B2. A photograph of the QR expires, which is the whole of §2.5."""

    async def test_a_pending_row_answers_no_bearer_at_all(
        self, client, owner_engine, studio
    ) -> None:
        """The link code is not a credential, and `token_hash IS NULL` is why.

        Before carril B the QR *was* the token, so a picture of the settings
        screen went on working for as long as the credential did. Presenting the
        code as a bearer now is refused by SHAPE, without touching the database.
        """
        code = await _a_link_code(owner_engine, studio)
        answer = await client.get("/v1/tenant", headers={"Authorization": f"Bearer {code}"})
        assert answer.status_code == 401

    async def test_it_is_exchanged_once_and_the_second_scan_is_refused(
        self, client, owner_engine, studio
    ) -> None:
        code = await _a_link_code(owner_engine, studio)
        pair = await _exchange(client, code)
        assert pair["access_token"].startswith("aea_")
        assert pair["refresh_token"].startswith("aer_")
        assert pair["expires_in"] == ACCESS_TOKEN_TTL_S

        again = await client.post("/v1/link/exchange", json={"code": code})
        assert again.status_code == 401, "the same photograph of the QR linked a second phone"

    async def test_the_pair_it_hands_back_opens_the_door(
        self, client, owner_engine, studio
    ) -> None:
        pair = await _exchange(client, await _a_link_code(owner_engine, studio))
        answer = await client.get(
            "/v1/tenant", headers={"Authorization": f"Bearer {pair['access_token']}"}
        )
        assert answer.status_code == 200
        assert answer.json()["tenant_id"] == studio.tenant_id

    async def test_a_code_whose_owner_left_the_studio_is_refused(
        self, client, owner_engine, studio
    ) -> None:
        """Issue #184's door, at the redemption end.

        A credential is worth exactly the membership behind it, and a code minted
        before somebody was removed must not outlive them — the exact thing a
        `LEFT JOIN` let through until that issue changed one word.
        """
        code = await _a_link_code(owner_engine, studio)
        async with owner_engine.begin() as conn:
            await conn.execute(
                text('DELETE FROM "member" WHERE "userId" = :u'), {"u": studio.user_id}
            )
        answer = await client.post("/v1/link/exchange", json={"code": code})
        assert answer.status_code == 401


class TestAReusedRefreshRevokesTheFamily:
    """B3, and the ONE property the whole carril exists for.

    A refresh that comes back after being spent means two holders of one
    credential, and one of them is not the phone. We cannot tell which, so both
    stop working — the live head included.
    """

    async def test_the_replacement_dies_too(self, client, owner_engine, studio) -> None:
        first = await _exchange(client, await _a_link_code(owner_engine, studio))

        rotated = await client.post(
            "/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}
        )
        assert rotated.status_code == 200, rotated.text
        second = rotated.json()
        assert second["token_id"] == first["token_id"], (
            "the row changed id on rotation: the push registration of 0118 and the "
            "studio's list are now pointing at something else"
        )
        assert second["refresh_token"] != first["refresh_token"]

        reused = await client.post(
            "/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}
        )
        assert reused.status_code == 401

        # THE ASSERTION OF THIS FILE. The copy and the original both stop working.
        alive = await client.get(
            "/v1/tenant", headers={"Authorization": f"Bearer {second['access_token']}"}
        )
        assert alive.status_code == 401, (
            "the replacement survived the reuse: a copied credential goes on working, "
            "which is exactly what carril B was built to stop"
        )
        third = await client.post(
            "/v1/auth/refresh", json={"refresh_token": second["refresh_token"]}
        )
        assert third.status_code == 401

        row = await _row(owner_engine, first["token_id"])
        assert row["revoked_at"] is not None

    async def test_a_refresh_that_matches_nothing_is_refused_and_says_nothing(self, client) -> None:
        answer = await client.post(
            "/v1/auth/refresh", json={"refresh_token": f"aer_{uuid.uuid4().hex}"}
        )
        assert answer.status_code == 401
        # §1.2: the sentence may not tell «that never existed» from «that is dead».
        assert "caduc" in answer.json()["detail"] or "enlaz" in answer.json()["detail"]

    async def test_a_refresh_token_is_not_a_bearer(self, client, owner_engine, studio) -> None:
        """Presenting `aer_` at the bearer door is refused by SHAPE.

        Not a credential that happens not to match: a secret for another door. It
        costs no `app_use_extension_token`, which is an `UPDATE` against an
        indexed hash.
        """
        pair = await _exchange(client, await _a_link_code(owner_engine, studio))
        answer = await client.get(
            "/v1/tenant", headers={"Authorization": f"Bearer {pair['refresh_token']}"}
        )
        assert answer.status_code == 401


class TestTheAccessTokenIsShortAndTheRowIsNot:
    """The two clocks of a rotating credential, and they are not the same clock."""

    async def test_it_stops_working_when_it_expires_although_the_row_is_alive(
        self, client, owner_engine, studio
    ) -> None:
        pair = await _exchange(client, await _a_link_code(owner_engine, studio))
        async with owner_engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE extension_tokens SET expires_at = now() - interval '1 second' "
                    "WHERE id = CAST(:i AS uuid)"
                ),
                {"i": pair["token_id"]},
            )
        refused = await client.get(
            "/v1/tenant", headers={"Authorization": f"Bearer {pair['access_token']}"}
        )
        assert refused.status_code == 401

        row = await _row(owner_engine, pair["token_id"])
        assert row["revoked_at"] is None, "an expired access token revoked the row"

    async def test_and_the_refresh_still_rotates_past_that_expiry(
        self, client, owner_engine, studio
    ) -> None:
        """`expires_at` is the ACCESS token's clock and the rotation must ignore it.

        Refreshing after the access has run out is precisely what a refresh token
        is for; consulting it there would make the pair expire together, which is
        a phone that has to be re-linked every five minutes.
        """
        pair = await _exchange(client, await _a_link_code(owner_engine, studio))
        async with owner_engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE extension_tokens SET expires_at = now() - interval '1 hour' "
                    "WHERE id = CAST(:i AS uuid)"
                ),
                {"i": pair["token_id"]},
            )
        rotated = await client.post(
            "/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]}
        )
        assert rotated.status_code == 200, rotated.text


class TestRevokingKillsBothBeforeTheAccessExpires:
    """§2.11, the property splitting a token in two normally costs.

    An access token valid for five minutes is valid for five minutes after
    somebody revokes it — unless nothing caches it, which is this product's case
    since 0060 and which carril A6 widened to all four prefixes.
    """

    async def test_the_row_revoked_from_the_studio_kills_access_and_refresh(
        self, client, owner_engine, studio
    ) -> None:
        pair = await _exchange(client, await _a_link_code(owner_engine, studio))
        assert (
            await client.get(
                "/v1/tenant", headers={"Authorization": f"Bearer {pair['access_token']}"}
            )
        ).status_code == 200

        async with owner_engine.begin() as conn:
            await conn.execute(
                text("UPDATE extension_tokens SET revoked_at = now() WHERE id = CAST(:i AS uuid)"),
                {"i": pair["token_id"]},
            )

        row = await _row(owner_engine, pair["token_id"])
        assert row["expires_at"] > datetime.now(tz=UTC), (
            "the access token had already expired, so this measures the clock and "
            "not the revocation"
        )
        assert (
            await client.get(
                "/v1/tenant", headers={"Authorization": f"Bearer {pair['access_token']}"}
            )
        ).status_code == 401
        assert (
            await client.post("/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})
        ).status_code == 401

    async def test_the_phone_revokes_with_the_secret_it_holds_and_never_a_row_id(
        self, client, owner_engine, studio
    ) -> None:
        """B4, RFC 7009's shape. The wart §3.1 named is that the id had to travel."""
        pair = await _exchange(client, await _a_link_code(owner_engine, studio))
        answer = await client.post("/v1/auth/revoke", json={"token": pair["refresh_token"]})
        assert answer.status_code == 200
        assert (
            await client.get(
                "/v1/tenant", headers={"Authorization": f"Bearer {pair['access_token']}"}
            )
        ).status_code == 401

    async def test_revoking_something_that_matches_nothing_still_answers_200(self, client) -> None:
        """The RFC, and the right refusal: telling the two apart is an oracle."""
        answer = await client.post("/v1/auth/revoke", json={"token": f"aea_{uuid.uuid4().hex}"})
        assert answer.status_code == 200


class TestTheLegacyCredentialKeepsWorking:
    """B5. Rule (a) is why nothing on the owner's desk breaks the day this deploys."""

    async def test_a_row_with_no_refresh_hash_still_gets_in(
        self, client, owner_engine, studio
    ) -> None:
        token = await _legacy_credential(owner_engine, studio)
        answer = await client.get("/v1/tenant", headers={"Authorization": f"Bearer {token}"})
        assert answer.status_code == 200
        assert answer.json()["tenant_id"] == studio.tenant_id

    async def test_it_has_no_absolute_expiry_and_that_is_the_rule(
        self, client, owner_engine, studio
    ) -> None:
        token = await _legacy_credential(owner_engine, studio)
        await client.get("/v1/tenant", headers={"Authorization": f"Bearer {token}"})
        async with owner_engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT expires_at, refresh_hash FROM extension_tokens "
                        "WHERE token_hash = :h"
                    ),
                    {"h": hash_token(token)},
                )
            ).one()
        assert row.expires_at is None and row.refresh_hash is None

    async def test_it_is_exchanged_ONCE_for_a_pair_in_place(
        self, client, owner_engine, studio
    ) -> None:
        """Rule (b), and the row keeps its id: `POST /v1/auth/upgrade`."""
        token = await _legacy_credential(owner_engine, studio)
        answer = await client.post("/v1/auth/upgrade", headers={"Authorization": f"Bearer {token}"})
        assert answer.status_code == 200, answer.text
        pair = answer.json()
        assert pair["access_token"].startswith("aea_")

        # The legacy token is gone: the row now holds the access token's hash.
        assert (
            await client.get("/v1/tenant", headers={"Authorization": f"Bearer {token}"})
        ).status_code == 401
        assert (
            await client.get(
                "/v1/tenant", headers={"Authorization": f"Bearer {pair['access_token']}"}
            )
        ).status_code == 200

        row = await _row(owner_engine, pair["token_id"])
        assert str(row["family_id"]) == pair["token_id"]

    async def test_asking_to_upgrade_twice_is_a_409_and_NEVER_a_401(
        self, client, owner_engine, studio
    ) -> None:
        """A 401 here would make the app wipe a working phone over a bad question.

        §2.13: only a 401 or a 403 erases this handset, so the status code of a
        request the app should not have made is load-bearing.
        """
        token = await _legacy_credential(owner_engine, studio)
        pair = (
            await client.post("/v1/auth/upgrade", headers={"Authorization": f"Bearer {token}"})
        ).json()
        again = await client.post(
            "/v1/auth/upgrade", headers={"Authorization": f"Bearer {pair['access_token']}"}
        )
        assert again.status_code == 409


class TestTheOldSpellingIsRefusedAtTheDoor:
    """The prefixes were renamed on 2026-10-02 (`llx_` → `aex_`, …) and the old
    spellings stopped being accepted on 2026-11-02, by the owner's decision (build
    8 of the app, the App Review demo link and the pre-rename extension tokens go
    with them). A row that still holds the hash of an old spelling is not looked
    up at all: the door does not route the string to the device credentials."""

    async def _seeded(self, owner_engine, studio, token: str) -> str:
        async with owner_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO extension_tokens "
                    "(tenant_id, user_id, token_hash, name, created_at, updated_at) "
                    "VALUES (:t, :u, :h, 'vieja', now(), now())"
                ),
                {"t": studio.tenant_id, "u": studio.user_id, "h": hash_token(token)},
            )
        return token

    @pytest.mark.parametrize("old", ["llx_", "lla_"])
    async def test_an_old_spelling_no_longer_opens_the_door(
        self, client, owner_engine, studio, old
    ) -> None:
        token = await self._seeded(owner_engine, studio, f"{old}{uuid.uuid4().hex}")
        answer = await client.get("/v1/tenant", headers={"Authorization": f"Bearer {token}"})
        assert answer.status_code == 401, answer.text

    async def test_an_old_llx_is_not_traded_for_a_pair(self, client, owner_engine, studio) -> None:
        token = await self._seeded(owner_engine, studio, f"llx_{uuid.uuid4().hex}")
        answer = await client.post("/v1/auth/upgrade", headers={"Authorization": f"Bearer {token}"})
        assert answer.status_code == 401, answer.text

    @pytest.mark.parametrize("old", ["llr_", "llc_"])
    async def test_an_old_refresh_or_code_is_refused_as_a_bearer(self, client, old) -> None:
        answer = await client.get(
            "/v1/tenant", headers={"Authorization": f"Bearer {old}{uuid.uuid4().hex}"}
        )
        assert answer.status_code == 401

    async def _a_live_old_code(self, owner_engine, studio) -> str:
        """A pending link code minted BEFORE the rename: live row, hash of `llc_…`."""
        code = f"llc_{uuid.uuid4().hex}"
        async with owner_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO extension_tokens "
                    "(tenant_id, user_id, token_hash, name, link_code_hash, "
                    " link_code_expires_at, created_at, updated_at) "
                    "VALUES (:t, :u, NULL, 'vieja', :c, now() + make_interval(secs => 600), "
                    "        now(), now())"
                ),
                {"t": studio.tenant_id, "u": studio.user_id, "c": hash_token(code)},
            )
        return code

    async def test_a_live_old_code_is_not_exchanged(self, client, owner_engine, studio) -> None:
        code = await self._a_live_old_code(owner_engine, studio)
        refused = await client.post("/v1/link/exchange", json={"code": code})
        unknown = await client.post("/v1/link/exchange", json={"code": f"aec_{uuid.uuid4().hex}"})
        assert refused.status_code != 200, refused.text
        # The same wire as any other refused code (§1.2): nothing tells it apart.
        assert (refused.status_code, refused.json()) == (unknown.status_code, unknown.json())
        # And the row is still pending, untouched: nothing was minted from it.
        async with owner_engine.connect() as conn:
            left = (
                await conn.execute(
                    text("SELECT link_code_hash FROM extension_tokens WHERE link_code_hash = :c"),
                    {"c": hash_token(code)},
                )
            ).scalar_one_or_none()
        assert left == hash_token(code)

    async def test_a_live_old_code_gets_no_challenge(self, client, owner_engine, studio) -> None:
        code = await self._a_live_old_code(owner_engine, studio)
        refused = await client.post("/v1/link/challenge", json={"code": code})
        unknown = await client.post("/v1/link/challenge", json={"code": f"aec_{uuid.uuid4().hex}"})
        assert refused.status_code != 200, refused.text
        assert (refused.status_code, refused.json()) == (unknown.status_code, unknown.json())

    async def test_an_old_refresh_token_does_not_rotate(self, client, owner_engine, studio) -> None:
        pair = await _exchange(client, await _a_link_code(owner_engine, studio))
        old = f"llr_{uuid.uuid4().hex}"
        # The head of a family whose refresh secret was minted before the rename.
        async with owner_engine.begin() as conn:
            await conn.execute(
                text("UPDATE extension_tokens SET refresh_hash = :h WHERE id = CAST(:i AS uuid)"),
                {"h": hash_token(old), "i": pair["token_id"]},
            )
        refused = await client.post("/v1/auth/refresh", json={"refresh_token": old})
        assert refused.status_code == 401, refused.text
        row = await _row(owner_engine, pair["token_id"])
        assert row["refresh_hash"] == hash_token(old)
        assert row["revoked_at"] is None
        assert row["replaced_by"] is None


class TestTheStudioStillSeesOneCredentialAndNotFourHundred:
    """`replaced_by IS NULL` is «this row is current», and the list filters on it."""

    async def test_a_family_that_has_rotated_shows_as_one_row(
        self, client, owner_engine, studio
    ) -> None:
        pair = await _exchange(client, await _a_link_code(owner_engine, studio))
        for _ in range(3):
            rotated = await client.post(
                "/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]}
            )
            assert rotated.status_code == 200, rotated.text
            pair = rotated.json()

        async with owner_engine.connect() as conn:
            current = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM extension_tokens "
                        "WHERE tenant_id = :t AND replaced_by IS NULL"
                    ),
                    {"t": studio.tenant_id},
                )
            ).scalar_one()
            tombstones = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM extension_tokens "
                        "WHERE tenant_id = :t AND replaced_by IS NOT NULL"
                    ),
                    {"t": studio.tenant_id},
                )
            ).scalar_one()
        assert current == 1
        assert tombstones == 3

        row = await _row(owner_engine, pair["token_id"])
        assert row["token_version"] == 4, "the generation counter did not follow the rotation"

    async def test_the_studio_s_own_list_does_not_show_the_tombstones(
        self, client, owner_engine, studio
    ) -> None:
        """The other half, and the one a person sees.

        The filter lives in `routes/extension.py`, so a rotation that left four
        hundred receipts in the list would make the one credential that can be
        revoked impossible to pick out. The PENDING row is still listed on
        purpose: it is a grant in flight, and a code nobody scanned has to be
        revocable.
        """
        pair = await _exchange(client, await _a_link_code(owner_engine, studio))
        for _ in range(2):
            pair = (
                await client.post("/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})
            ).json()
        pending = await _a_link_code(owner_engine, studio)
        assert pending  # minted, never redeemed

        listed = await client.get(
            "/v1/extension-tokens", headers={"Authorization": f"Bearer {pair['access_token']}"}
        )
        assert listed.status_code == 200, listed.text
        items = listed.json()["items"]
        assert len(items) == 2, (
            "the studio's list is showing the tombstones: a phone that has "
            f"refreshed twice appears {len(items)} times"
        )
        assert str(pair["token_id"]) in {item["id"] for item in items}

    async def test_every_tombstone_is_revoked_from_birth_and_carries_no_access_token(
        self, client, owner_engine, studio
    ) -> None:
        """Which is what lets the worker's existing sweep purge them, unchanged."""
        pair = await _exchange(client, await _a_link_code(owner_engine, studio))
        await client.post("/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})

        async with owner_engine.connect() as conn:
            bad = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM extension_tokens "
                        "WHERE tenant_id = :t AND replaced_by IS NOT NULL "
                        "  AND (revoked_at IS NULL OR token_hash IS NOT NULL)"
                    ),
                    {"t": studio.tenant_id},
                )
            ).scalar_one()
        assert bad == 0


class TestTheExchangeHasCapsOfItsOwn:
    """The route is unauthenticated by construction, so it is the one that needs them."""

    async def test_every_attempt_counts_and_not_only_the_failures(
        self, client, owner_engine, studio, factory
    ) -> None:
        """A code is redeemed ONCE in its life, so there is no legitimate volume.

        The opposite of the bearer buckets on purpose: there, counting a success
        would charge a working phone for working; here a second attempt on the
        same code is either a retry of a lost answer or a photograph of the QR.
        """
        from aerset_api.auth import _fingerprint
        from aerset_domain.rate_limits import LINK_EXCHANGE_PER_CODE

        code = await _a_link_code(owner_engine, studio)
        bucket = f"{LINK_EXCHANGE_PER_CODE.prefix}{_fingerprint(code)}"

        await _exchange(client, code)

        async with factory() as session:
            spent = (
                await session.execute(
                    text("SELECT count FROM rate_limit WHERE bucket = :b"), {"b": bucket}
                )
            ).scalar_one_or_none()
        assert spent == 1, "a successful redemption was not counted"


class TestTheRefusalSentenceIsTheSameForEveryReason:
    """§1.2 is not negotiable, and it is the property a log line must not undo."""

    async def test_invalid_and_expired_read_identically_on_the_wire(
        self, client, owner_engine, studio
    ) -> None:
        expired = f"aec_{uuid.uuid4().hex}"
        async with owner_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO extension_tokens "
                    "(tenant_id, user_id, token_hash, name, link_code_hash, "
                    " link_code_expires_at, created_at, updated_at) "
                    "VALUES (:t, :u, NULL, 'probe', :c, now() - interval '1 minute', "
                    "        now(), now())"
                ),
                {"t": studio.tenant_id, "u": studio.user_id, "c": hash_token(expired)},
            )

        never_existed = await client.post(
            "/v1/link/exchange", json={"code": f"aec_{uuid.uuid4().hex}"}
        )
        ran_out = await client.post("/v1/link/exchange", json={"code": expired})

        assert never_existed.status_code == ran_out.status_code == 401
        assert never_existed.json()["detail"] == ran_out.json()["detail"]
        assert never_existed.json()["code"] == ran_out.json()["code"] == "device_link.code_refused"

    async def test_the_LOG_does_tell_them_apart_and_never_carries_the_code(
        self, client, owner_engine, studio
    ) -> None:
        """Carril A1's split, applied here: the operator is allowed to know.

        Eight characters of the hash and never the code — the full sha256 IS the
        stored column, so a line carrying it could be matched against a leaked
        `extension_tokens`.
        """
        import structlog

        from aerset_api.auth import _fingerprint

        code = await _a_link_code(owner_engine, studio)
        async with owner_engine.begin() as conn:
            await conn.execute(
                text("UPDATE extension_tokens SET revoked_at = now() WHERE link_code_hash = :c"),
                {"c": hash_token(code)},
            )

        with structlog.testing.capture_logs() as lines:
            await client.post("/v1/link/exchange", json={"code": code})

        refusals = [line for line in lines if line.get("event") == "link_exchange_refused"]
        assert len(refusals) == 1
        assert refusals[0]["reason"] == "revoked"
        assert refusals[0]["fingerprint"] == _fingerprint(code)
        written = str(refusals)
        assert code not in written and hash_token(code) not in written


class TestTheTimestampsAreNotInventedHere:
    """A belt on the one number a phone reads to decide when to renew."""

    async def test_expires_in_matches_what_the_row_says(self, client, owner_engine, studio) -> None:
        pair = await _exchange(client, await _a_link_code(owner_engine, studio))
        row = await _row(owner_engine, pair["token_id"])
        left = row["expires_at"] - datetime.now(tz=UTC)
        assert timedelta(seconds=0) < left <= timedelta(seconds=ACCESS_TOKEN_TTL_S + 5)
        assert pair["expires_in"] == ACCESS_TOKEN_TTL_S
