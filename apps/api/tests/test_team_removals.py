# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removing somebody from the studio: what has to stop working (issue #184).

The removal is written by Better Auth from `apps/web/src/lib/miembros.ts` —
`member` is written by the plugin and only by the plugin. What is checked here is
what the Python API does **once that row is gone**, which is the half that
decides whether «quien se fue sigue dentro»:

  1. **The browser session stops resolving a tenant.** `_resolve_from_db` crosses
     `session` with `member`, so with no row there is no principal. It already
     worked like that before this issue and that is why it is pinned: it is what
     the whole decision rests on.
  2. **The EXTENSION credential too.** This one did not: the JOIN with `member`
     was a `LEFT JOIN` and a NULL `role` fell into `MemberRole.MEMBER`, so the
     `aex_` that lives on the laptop of whoever is leaving **still got in**. It
     is literally the credential one takes away when leaving.
  3. **Revoking somebody else's token is an act of administration** (issue #186),
     and revoking your own is not. While a tenant had a single person inside,
     «mi token» and «un token de este estudio» were the same set.

All of it against PostgreSQL and through the real ASGI stack with the
`aerset_app` role, never with a fabricated principal: what is being tested is
where the role comes from, and a double would test the guard without testing the
resolution. It is how #60 was done.

The closed beta gate —the other consequence of the removal— is already pinned in
`test_team_invitations.py::TestTheClosedBetaGate`, which runs the SQL of
`invites.ts` read from the tree. It is not repeated here.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
Skipped (never silently passed) when unreachable.
"""

from __future__ import annotations

import hashlib
import os
import uuid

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
    """A studio with TWO people inside, which is the whole situation.

    Before #60 this could not be seeded without inventing a state the product did
    not produce; now it is the normal case. It is seeded with the OWNER role
    because `organization`, `user`, `member` and `session` belong to Better Auth.
    """
    s = uuid.uuid4().hex[:10]
    d = {
        "org": f"org-{s}",
        "jefa": f"u-jefa-{s}",
        "jefa_member": f"m-jefa-{s}",
        "jefa_token": f"tok-jefa-{s}",
        "piloto": f"u-piloto-{s}",
        "piloto_member": f"m-piloto-{s}",
        "piloto_token": f"tok-piloto-{s}",
        # The extension token that lives on the pilot's laptop.
        "llx": f"aex_{s}{uuid.uuid4().hex}",
        "aex_jefa": f"aex_jefa{s}{uuid.uuid4().hex}",
    }
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
            {"id": d["org"]},
        )
        # `tenant_settings` carries FORCE RLS and this connection is the owner's,
        # so the context is not optional even to seed. It does not show locally
        # (the owner is a superuser); it is set anyway so this file can be run
        # against a database built like production's.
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
                {
                    "id": d[f"{who}_member"],
                    "org": d["org"],
                    "user": d[who],
                    "papel": role_name,
                },
            )
            await conn.execute(
                text(
                    'INSERT INTO "session" (id, "expiresAt", token, "userId", '
                    '"activeOrganizationId") '
                    "VALUES (:id, now() + interval '1 day', :token, :user, :org)"
                ),
                {
                    "id": f"s-{d[who]}",
                    "token": d[f"{who}_token"],
                    "user": d[who],
                    "org": d["org"],
                },
            )
        for who, key in (("piloto", "llx"), ("jefa", "aex_jefa")):
            await conn.execute(
                text(
                    "INSERT INTO extension_tokens (tenant_id, user_id, token_hash, name) "
                    "VALUES (:t, :u, :h, 'Portátil')"
                ),
                {
                    "t": d["org"],
                    "u": d[who],
                    "h": hashlib.sha256(d[key].encode()).hexdigest(),
                },
            )
    yield d
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        await conn.execute(
            text("DELETE FROM extension_tokens WHERE tenant_id = :o"), {"o": d["org"]}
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


def _client():
    """The real ASGI stack. Same wiring as `test_team_invitations.py`.

    The principal cache of `auth.py` is also emptied: it keeps the resolution of
    every session token for `session_cache_ttl` (300 s), and this file deletes
    `member` rows between one request and the next. Without this, the test would
    be measuring the cache instead of the removal.
    """
    from fastapi.testclient import TestClient

    from aerset_api import auth as auth_mod
    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    auth_mod._cache.clear()
    os.environ["ENVIRONMENT"] = "local"
    os.environ["DEV_AUTH_BYPASS"] = "false"
    return TestClient(app), get_settings


async def _sacar(owner, member_id: str) -> None:
    """What `auth.api.removeMember` leaves behind: the row, deleted.

    Better Auth is not called from here —it lives in Node— and it is not needed:
    what this API sees of a removal is exactly the absence of that row, and that
    is what has to be enough to close every door.
    """
    async with owner.begin() as conn:
        await conn.execute(text('DELETE FROM "member" WHERE id = :id'), {"id": member_id})


class TestTheBrowserSession:
    async def test_before_the_removal_the_pilot_gets_in(self, studio):
        client, cache = _client()
        try:
            with client as c:
                r = c.get("/v1/me", headers={"Authorization": f"Bearer {studio['piloto_token']}"})
            assert r.status_code == 200, r.text
            assert r.json()["tenant_id"] == studio["org"]
            assert r.json()["role"] == "member"
        finally:
            cache.cache_clear()

    async def test_after_the_removal_their_session_resolves_no_studio(self, studio, owner):
        """The 409 of `NoTenantError` and not a 200 with the tenant set.

        It is the property everything else hangs from: the cookie is still valid
        —nobody has invalidated it— and what no longer exists is the membership.
        The browser studio turns that into the redirect to `/invitacion`.
        """
        await _sacar(owner, studio["piloto_member"])
        client, cache = _client()
        try:
            with client as c:
                r = c.get("/v1/me", headers={"Authorization": f"Bearer {studio['piloto_token']}"})
            assert r.status_code == 409, r.text
        finally:
            cache.cache_clear()


class TestTheExtensionCredential:
    """The door #184 opened by accident and nobody was looking at.

    `EXTENSION_PATHS` is short —reading shoots and reading one— but that is
    access to the studio's data from a machine that is no longer in the company,
    and on top of that through a credential that does not expire until ninety
    days after its last use.
    """

    async def test_before_the_removal_the_extension_gets_in(self, studio):
        client, cache = _client()
        try:
            with client as c:
                r = c.get("/v1/me", headers={"Authorization": f"Bearer {studio['llx']}"})
            assert r.status_code == 200, r.text
            assert r.json()["tenant_id"] == studio["org"]
        finally:
            cache.cache_clear()

    async def test_after_the_removal_the_extension_does_NOT_get_in(self, studio, owner):
        """Falls if the `LEFT JOIN` of `_resolve_extension_token` comes back.

        Checked by hand: with `LEFT JOIN`, this very request answers 200 with the
        tenant set and role `member`.
        """
        await _sacar(owner, studio["piloto_member"])
        client, cache = _client()
        try:
            with client as c:
                r = c.get("/v1/me", headers={"Authorization": f"Bearer {studio['llx']}"})
            assert r.status_code == 401, r.text
        finally:
            cache.cache_clear()

    async def test_the_token_of_WHOEVER_STAYS_still_works(self, studio, owner):
        """The other direction: a 401 for everyone would also pass the test above."""
        await _sacar(owner, studio["piloto_member"])
        client, cache = _client()
        try:
            with client as c:
                r = c.get("/v1/me", headers={"Authorization": f"Bearer {studio['aex_jefa']}"})
            assert r.status_code == 200, r.text
        finally:
            cache.cache_clear()


class TestRevokingSomebodyElsesCredentials:
    """Issue #186: your own always, somebody else's only administration."""

    async def test_a_member_cannot_revoke_somebody_elses_credential(self, studio):
        client, cache = _client()
        try:
            with client as c:
                # The list belongs to the STUDIO, so a member also sees their
                # colleagues': it is the studio's credential inventory and it
                # carries no secret. What they cannot do is touch them.
                listing = c.get(
                    "/v1/extension-tokens",
                    headers={"Authorization": f"Bearer {studio['piloto_token']}"},
                ).json()["items"]
                assert len(listing) == 2, listing
                # Deletion is requested for BOTH and only one can go out: theirs.
                results = {
                    t["id"]: c.delete(
                        f"/v1/extension-tokens/{t['id']}",
                        headers={"Authorization": f"Bearer {studio['piloto_token']}"},
                    ).status_code
                    for t in listing
                }
            assert sorted(results.values()) == [204, 403], results
        finally:
            cache.cache_clear()

    async def test_whoever_administers_can_revoke_anybodys(self, studio):
        client, cache = _client()
        try:
            with client as c:
                listing = c.get(
                    "/v1/extension-tokens",
                    headers={"Authorization": f"Bearer {studio['jefa_token']}"},
                ).json()["items"]
                codes = [
                    c.delete(
                        f"/v1/extension-tokens/{t['id']}",
                        headers={"Authorization": f"Bearer {studio['jefa_token']}"},
                    ).status_code
                    for t in listing
                ]
            assert codes == [204, 204], codes
        finally:
            cache.cache_clear()
