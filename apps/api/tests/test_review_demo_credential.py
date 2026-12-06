# SPDX-License-Identifier: AGPL-3.0-or-later
"""The App Review demo link is redeemed without being spent — migration 0148.

The link in App Review's notes is a legacy `aex_`. Before 0148 the app's first
call, `POST /v1/auth/upgrade`, rewrote that row in place, so the second reviewer
(or a resubmission) found a dead link. A row marked `review_demo` now mints a NEW
family per redemption and stays exactly as it was.

What is pinned here, through the real ASGI stack with the `aerset_app` role
(the half that matters is what PostgreSQL does — column privileges, a `CHECK`, a
trigger and the tenant policy — so a double would assert what it was told):

1. two redemptions of one demo give two distinct families and the `aex_` goes on
   working; an ordinary legacy `aex_` is still spent on its first redemption;
2. revoking the demo — from the studio or from the operator's script — stops it
   redeeming and kills every family born from it, in the same statement;
3. a phone cannot revoke the demo (its «Desenlazar» would take the link away from
   every reviewer still to come);
4. the per-demo rate cap and the ceiling of live families answer with a non-401;
5. the application role cannot mint a demo nor move `born_from`, and every other
   column is still writable — the guard that makes a column added tomorrow fail
   HERE if its migration forgets the grant;
6. the operator's script writes the link to a 0600 file and never to stdout.

It needs the local stack and SKIPS —never passes in silence— without migration 0148.
"""

from __future__ import annotations

import argparse
import os
import stat
import uuid
from types import SimpleNamespace

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from aerset_api import auth as auth_mod
from aerset_api import deps
from aerset_api.auth import hash_token
from aerset_api.main import app
from aerset_api.routes import link as link_routes
from aerset_api.scripts import review_demo
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.rate_limits import REVIEW_DEMO_UPGRADES_PER_HOUR

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)
APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

#: The two columns 0148 took away from the application role, per verb.
NOT_INSERTED = {"review_demo"}
NOT_UPDATED = {"review_demo", "born_from"}


@pytest_asyncio.fixture
async def owner_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            present = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_name = 'extension_tokens' AND column_name = 'review_demo'"
                    )
                )
            ).scalar_one()
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    if present != 1:
        await engine.dispose()
        pytest.skip("migration 0148 is not applied: run `alembic upgrade head`")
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
    """One studio, one owner, and a BROWSER session for her — the studio's door."""
    suffix = uuid.uuid4().hex[:8]
    uid, tenant = f"u-rev-{suffix}", f"t-rev-{suffix}"
    session_token = f"tok-rev-{suffix}"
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
        await conn.execute(
            text(
                'INSERT INTO "session" (id, "expiresAt", token, "userId", "activeOrganizationId") '
                "VALUES (:i, now() + interval '1 day', :tok, :u, :t)"
            ),
            {"i": f"s-{suffix}", "tok": session_token, "u": uid, "t": tenant},
        )

    yield SimpleNamespace(user_id=uid, tenant_id=tenant, session_token=session_token)

    async with owner_engine.begin() as conn:
        await conn.execute(text("DELETE FROM extension_tokens WHERE tenant_id = :t"), {"t": tenant})
        await conn.execute(text('DELETE FROM "session" WHERE "userId" = :u'), {"u": uid})
        await conn.execute(text('DELETE FROM "member" WHERE "userId" = :u'), {"u": uid})
        await conn.execute(text("DELETE FROM organization WHERE id = :t"), {"t": tenant})
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": uid})


@pytest_asyncio.fixture
async def client(factory):
    """The real stack; `deps.get_session` is the only override (see the rotation tests)."""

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


async def _mint_demo(owner_engine, studio) -> tuple[uuid.UUID, str]:
    """Through the operator's own function, as the owner — the only way to mint one."""
    engine_factory = build_session_factory(owner_engine)
    async with engine_factory() as session:
        minted = await review_demo.mint_review_demo(
            session, tenant_id=studio.tenant_id, user_id=studio.user_id
        )
        await session.commit()
    token = minted.link.split("token=", 1)[1]
    return minted.token_id, token


async def _legacy(owner_engine, studio) -> tuple[uuid.UUID, str]:
    token = auth_mod.new_extension_token()
    async with owner_engine.begin() as conn:
        row_id = (
            await conn.execute(
                text(
                    "INSERT INTO extension_tokens (tenant_id, user_id, token_hash, name) "
                    "VALUES (:t, :u, :h, 'heredada') RETURNING id"
                ),
                {"t": studio.tenant_id, "u": studio.user_id, "h": hash_token(token)},
            )
        ).scalar_one()
    return row_id, token


async def _row(owner_engine, row_id) -> dict:
    async with owner_engine.connect() as conn:
        return dict(
            (
                await conn.execute(
                    text("SELECT * FROM extension_tokens WHERE id = :i"), {"i": row_id}
                )
            )
            .mappings()
            .one()
        )


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _upgrade(client, token: str) -> httpx2.Response:
    # Clear the cache between calls: a device credential is never cached, but a
    # session principal is, and the tests below alternate the two.
    auth_mod._cache.clear()
    return await client.post("/v1/auth/upgrade", headers=_bearer(token))


@pytest_asyncio.fixture(autouse=True)
async def _fresh_bucket(owner_engine):
    """The per-demo bucket is keyed by a fresh row id, so nothing leaks between tests.

    The ids are new in every test; the cleanup is for the rows the tests leave in
    `rate_limit` and goes by the exact buckets, never by prefix.
    """
    created: list[str] = []
    yield created
    if created:
        async with owner_engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM rate_limit WHERE bucket = ANY(:b)"),
                {"b": [f"{REVIEW_DEMO_UPGRADES_PER_HOUR.prefix}{i}" for i in created]},
            )


class TestTheDemoIsNotSpent:
    async def test_two_redemptions_give_two_families_and_the_link_still_works(
        self, client, owner_engine, studio, _fresh_bucket
    ) -> None:
        demo_id, token = await _mint_demo(owner_engine, studio)
        _fresh_bucket.append(str(demo_id))
        before = await _row(owner_engine, demo_id)

        first = await _upgrade(client, token)
        second = await _upgrade(client, token)
        assert first.status_code == 200, first.text
        assert second.status_code == 200, second.text
        one, two = first.json(), second.json()

        assert one["token_id"] != two["token_id"]
        assert str(demo_id) not in {one["token_id"], two["token_id"]}
        assert one["refresh_token"] != two["refresh_token"]

        # The demo row is exactly what it was, bar the `last_used_at` the bearer
        # door stamps on every use.
        after = await _row(owner_engine, demo_id)
        for column in ("token_hash", "refresh_hash", "family_id", "expires_at", "revoked_at"):
            assert after[column] == before[column], column
        assert after["review_demo"] is True

        # Both families are heads born from the demo, in the demo's studio.
        for pair in (one, two):
            family = await _row(owner_engine, uuid.UUID(pair["token_id"]))
            assert family["born_from"] == demo_id
            assert family["family_id"] == family["id"]
            assert family["tenant_id"] == studio.tenant_id
            assert family["review_demo"] is False
            me = await client.get("/v1/me", headers=_bearer(pair["access_token"]))
            assert me.status_code == 200, me.text

        # The `aex_` still opens, and still redeems.
        assert (await client.get("/v1/me", headers=_bearer(token))).status_code == 200
        assert (await _upgrade(client, token)).status_code == 200

    async def test_a_family_born_from_the_demo_rotates_like_any_other(
        self, client, owner_engine, studio, _fresh_bucket
    ) -> None:
        demo_id, token = await _mint_demo(owner_engine, studio)
        _fresh_bucket.append(str(demo_id))
        pair = (await _upgrade(client, token)).json()
        rotated = await client.post(
            "/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]}
        )
        assert rotated.status_code == 200, rotated.text
        assert rotated.json()["token_id"] == pair["token_id"]

    async def test_an_ordinary_legacy_credential_is_still_spent_on_its_first_redemption(
        self, client, owner_engine, studio
    ) -> None:
        row_id, token = await _legacy(owner_engine, studio)
        first = await _upgrade(client, token)
        assert first.status_code == 200, first.text
        assert first.json()["token_id"] == str(row_id)
        # Rewritten in place: the `aex_` no longer opens anything.
        assert (await client.get("/v1/me", headers=_bearer(token))).status_code == 401
        assert (await _upgrade(client, token)).status_code == 401
        row = await _row(owner_engine, row_id)
        assert row["refresh_hash"] is not None and row["born_from"] is None

    async def test_the_studio_list_shows_the_demo_and_where_each_family_came_from(
        self, client, owner_engine, studio, _fresh_bucket
    ) -> None:
        demo_id, token = await _mint_demo(owner_engine, studio)
        _fresh_bucket.append(str(demo_id))
        pair = (await _upgrade(client, token)).json()
        auth_mod._cache.clear()
        listed = await client.get("/v1/extension-tokens", headers=_bearer(studio.session_token))
        assert listed.status_code == 200, listed.text
        by_id = {item["id"]: item for item in listed.json()["items"]}
        assert by_id[str(demo_id)]["review_demo"] is True
        assert by_id[str(demo_id)]["born_from"] is None
        assert by_id[pair["token_id"]]["review_demo"] is False
        assert by_id[pair["token_id"]]["born_from"] == str(demo_id)


class TestRevokingTheDemoTakesItsFamiliesAlong:
    async def test_from_the_studio(self, client, owner_engine, studio, _fresh_bucket) -> None:
        demo_id, token = await _mint_demo(owner_engine, studio)
        _fresh_bucket.append(str(demo_id))
        pairs = [(await _upgrade(client, token)).json() for _ in range(2)]

        auth_mod._cache.clear()
        gone = await client.delete(
            f"/v1/extension-tokens/{demo_id}", headers=_bearer(studio.session_token)
        )
        assert gone.status_code == 204, gone.text

        # The demo no longer opens nor redeems…
        assert (await client.get("/v1/me", headers=_bearer(token))).status_code == 401
        assert (await _upgrade(client, token)).status_code == 401
        # …and every family born from it died in the same statement.
        demo = await _row(owner_engine, demo_id)
        for pair in pairs:
            family = await _row(owner_engine, uuid.UUID(pair["token_id"]))
            assert family["revoked_at"] == demo["revoked_at"]
            me = await client.get("/v1/me", headers=_bearer(pair["access_token"]))
            assert me.status_code == 401
            rotated = await client.post(
                "/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]}
            )
            assert rotated.status_code == 401

    async def test_from_the_operators_script(
        self, client, owner_engine, studio, _fresh_bucket
    ) -> None:
        demo_id, token = await _mint_demo(owner_engine, studio)
        _fresh_bucket.append(str(demo_id))
        pair = (await _upgrade(client, token)).json()
        async with build_session_factory(owner_engine)() as session:
            was_live, families = await review_demo.revoke_review_demo(session, token_id=demo_id)
            await session.commit()
        assert (was_live, families) == (True, 1)
        assert (await _upgrade(client, token)).status_code == 401
        family = await _row(owner_engine, uuid.UUID(pair["token_id"]))
        assert family["revoked_at"] is not None

    async def test_revoking_one_family_does_not_touch_the_demo_nor_its_siblings(
        self, client, owner_engine, studio, _fresh_bucket
    ) -> None:
        demo_id, token = await _mint_demo(owner_engine, studio)
        _fresh_bucket.append(str(demo_id))
        one, two = [(await _upgrade(client, token)).json() for _ in range(2)]
        out = await client.post("/v1/auth/revoke", json={"token": one["refresh_token"]})
        assert out.status_code == 200
        assert (await client.get("/v1/me", headers=_bearer(one["access_token"]))).status_code == 401
        assert (await client.get("/v1/me", headers=_bearer(two["access_token"]))).status_code == 200
        assert (await client.get("/v1/me", headers=_bearer(token))).status_code == 200

    async def test_a_phone_cannot_revoke_the_demo(
        self, client, owner_engine, studio, _fresh_bucket
    ) -> None:
        """Neither the demo itself nor a family born from it may delete the demo row."""
        demo_id, token = await _mint_demo(owner_engine, studio)
        _fresh_bucket.append(str(demo_id))
        pair = (await _upgrade(client, token)).json()
        for bearer in (token, pair["access_token"]):
            refused = await client.delete(
                f"/v1/extension-tokens/{demo_id}", headers=_bearer(bearer)
            )
            assert refused.status_code == 403, refused.text
        assert (await _row(owner_engine, demo_id))["revoked_at"] is None


class TestTheCaps:
    async def test_the_hourly_cap_on_redemptions_answers_429(
        self, client, owner_engine, studio, _fresh_bucket
    ) -> None:
        demo_id, token = await _mint_demo(owner_engine, studio)
        _fresh_bucket.append(str(demo_id))
        for _ in range(REVIEW_DEMO_UPGRADES_PER_HOUR.limit):
            assert (await _upgrade(client, token)).status_code == 200
        over = await _upgrade(client, token)
        assert over.status_code == 429, over.text
        assert over.headers.get("retry-after")
        # A 429 is NOT a 401: the app keeps the `aex_` and the reviewer stays in.
        assert (await client.get("/v1/me", headers=_bearer(token))).status_code == 200

    async def test_the_ceiling_of_live_families_answers_409_and_frees_up(
        self, client, owner_engine, studio, _fresh_bucket, monkeypatch
    ) -> None:
        monkeypatch.setattr(link_routes, "REVIEW_DEMO_LIVE_FAMILIES", 2)
        demo_id, token = await _mint_demo(owner_engine, studio)
        _fresh_bucket.append(str(demo_id))
        one = (await _upgrade(client, token)).json()
        assert (await _upgrade(client, token)).status_code == 200
        full = await _upgrade(client, token)
        assert full.status_code == 409, full.text
        assert full.json()["code"] == "device_link.demo_full"
        # A phone that unlinks frees its place.
        await client.post("/v1/auth/revoke", json={"token": one["refresh_token"]})
        assert (await _upgrade(client, token)).status_code == 200


class TestTheDatabaseGuardsTheFlag:
    async def test_the_app_role_cannot_mint_a_demo(self, factory, studio) -> None:
        async with factory() as session:
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio.tenant_id}
            )
            with pytest.raises(DBAPIError, match="permission denied"):
                await session.execute(
                    text(
                        "INSERT INTO extension_tokens (tenant_id, user_id, token_hash, review_demo) "
                        "VALUES (:t, :u, :h, true)"
                    ),
                    {"t": studio.tenant_id, "u": studio.user_id, "h": uuid.uuid4().hex},
                )
            await session.rollback()

    async def test_the_app_role_cannot_flip_a_row_into_a_demo_nor_move_its_origin(
        self, factory, owner_engine, studio
    ) -> None:
        row_id, _ = await _legacy(owner_engine, studio)
        for statement in (
            "UPDATE extension_tokens SET review_demo = true WHERE id = :i",
            "UPDATE extension_tokens SET born_from = NULL WHERE id = :i",
        ):
            async with factory() as session:
                await session.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio.tenant_id}
                )
                with pytest.raises(DBAPIError, match="permission denied"):
                    await session.execute(text(statement), {"i": row_id})
                await session.rollback()

    async def test_every_other_column_is_still_writable_by_the_app_role(self, owner_engine) -> None:
        """The price of column privileges, turned into a red test.

        A column added to `extension_tokens` after 0148 arrives with NO privilege
        for the application role; its migration has to grant it. This lists which
        one was forgotten instead of letting a route discover it as a 500.
        """
        async with owner_engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT column_name, "
                        "  has_column_privilege('aerset_app', 'public.extension_tokens', "
                        "                       column_name, 'INSERT') AS ins, "
                        "  has_column_privilege('aerset_app', 'public.extension_tokens', "
                        "                       column_name, 'UPDATE') AS upd "
                        "FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'extension_tokens'"
                    )
                )
            ).all()
        wrong = [
            (r.column_name, r.ins, r.upd)
            for r in rows
            if r.ins == (r.column_name in NOT_INSERTED) or r.upd == (r.column_name in NOT_UPDATED)
        ]
        assert not wrong, f"extension_tokens column privileges for aerset_app: {wrong}"

    async def test_a_demo_can_never_be_rewritten_into_a_rotating_pair(
        self, owner_engine, studio
    ) -> None:
        demo_id, _ = await _mint_demo(owner_engine, studio)
        with pytest.raises(IntegrityError, match="ck_extension_tokens_review_demo_is_legacy"):
            async with owner_engine.begin() as conn:
                await conn.execute(
                    text(
                        "UPDATE extension_tokens SET refresh_hash = :h, family_id = id "
                        "WHERE id = :i"
                    ),
                    {"h": uuid.uuid4().hex, "i": demo_id},
                )

    async def test_the_workers_idle_revocation_cascades_too(
        self, client, owner_engine, studio, _fresh_bucket
    ) -> None:
        """The trigger fires under the OWNER as well: the worker's sweep is one of the four paths."""
        demo_id, token = await _mint_demo(owner_engine, studio)
        _fresh_bucket.append(str(demo_id))
        pair = (await _upgrade(client, token)).json()
        async with owner_engine.begin() as conn:
            await conn.execute(
                text("UPDATE extension_tokens SET revoked_at = now() WHERE id = :i"),
                {"i": demo_id},
            )
        assert (await _row(owner_engine, uuid.UUID(pair["token_id"])))["revoked_at"] is not None


class TestTheOperatorsScript:
    async def test_it_refuses_the_application_role(self, factory, studio) -> None:
        async with factory() as session:
            with pytest.raises(review_demo.NotTheOwner):
                await review_demo.mint_review_demo(
                    session, tenant_id=studio.tenant_id, user_id=studio.user_id
                )

    async def test_it_refuses_somebody_who_is_not_a_member(self, owner_engine, studio) -> None:
        async with build_session_factory(owner_engine)() as session:
            with pytest.raises(review_demo.NotAMember):
                await review_demo.mint_review_demo(
                    session, tenant_id=studio.tenant_id, user_id="u-nobody"
                )

    async def test_it_writes_the_link_to_a_0600_file_and_never_to_stdout(
        self, owner_engine, studio, tmp_path, monkeypatch, capsys
    ) -> None:
        monkeypatch.setattr(
            review_demo, "get_settings", lambda: SimpleNamespace(admin_database_url=ADMIN_URL)
        )
        out = tmp_path / "review-link.txt"
        args = argparse.Namespace(
            command="mint",
            tenant=studio.tenant_id,
            user=studio.user_id,
            out=out,
            name=review_demo.DEFAULT_NAME,
        )
        assert await review_demo._run(args) == 0
        link = out.read_text().strip()
        assert link.startswith("aerset://link?token=aex_")
        token = link.split("token=", 1)[1]
        assert "id=" not in link
        assert stat.S_IMODE(out.stat().st_mode) == 0o600
        printed = capsys.readouterr()
        assert token not in printed.out and token not in printed.err
        # A second mint never overwrites the file somebody already pasted from.
        assert await review_demo._run(args) == 2
        assert out.read_text().strip() == link
