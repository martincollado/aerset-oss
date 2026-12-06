# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/me`: whose the arriving credential is.

It exists for the browser extension. The web cannot resolve an `aex_` token
—nor should it: the hash and the idle expiry live here— but it DOES need the
email address of whoever is calling, because the closed beta is decided by
address and because the pilot's email falls back to the account's.

What is pinned:

1. A live `aex_` resolves to the right person and the right tenant. If this
   broke, the web would apply the closed beta to the wrong account.
2. A revoked one does NOT resolve. The studio's screen promises that revoking
   cuts off on the next request, and this is the request.
3. The route's response carries exactly what the web reads. A field renamed here
   leaves the web with no email, and with no email it fails CLOSED: nobody gets
   in. A closed failure is less bad, but it is still a failure.

Against the real database, like everything else that touches credentials:
validity is an SQL condition and a double in Python would be checking something
else. It skips if the database is unreachable.
"""

import hashlib
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.auth import _resolve_extension_token, hash_token, new_extension_token
from aerset_api.routes.account import Me, me
from aerset_domain.enums import MemberRole
from aerset_domain.errors import AuthenticationError
from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio


async def _engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        await engine.dispose()
        pytest.skip("No se llega a la base")
    return engine


@pytest_asyncio.fixture
async def granted():
    """One live credential and one revoked, from the same person."""
    engine = await _engine()
    suffix = uuid.uuid4().hex[:8]
    uid = f"u-me-{suffix}"
    tenant = f"t-me-{suffix}"
    email = f"{uid}@example.test"
    live = new_extension_token()
    muerta = new_extension_token()

    async with engine.begin() as conn:
        await conn.execute(
            text('INSERT INTO "user" (id, name, email) VALUES (:i, :i, :e)'),
            {"i": uid, "e": email},
        )
        await conn.execute(
            text(
                'INSERT INTO organization (id, name, slug, "createdAt") VALUES (:t, :t, :t, now())'
            ),
            {"t": tenant},
        )
        await conn.execute(
            text(
                'INSERT INTO member (id, "userId", "organizationId", role, "createdAt") '
                "VALUES (:m, :u, :t, 'owner', now())"
            ),
            {"m": f"m-{suffix}", "u": uid, "t": tenant},
        )
        for token, revocada in ((live, "NULL"), (muerta, "now()")):
            await conn.execute(
                text(
                    "INSERT INTO extension_tokens "
                    "(tenant_id, user_id, token_hash, name, created_at, updated_at, revoked_at) "
                    f"VALUES (:t, :u, :h, 'prueba', now(), now(), {revocada})"
                ),
                {"t": tenant, "u": uid, "h": hash_token(token)},
            )

    async with engine.connect() as conn:
        yield {
            "conn": conn,
            "uid": uid,
            "tenant": tenant,
            "email": email,
            "viva": live,
            "muerta": muerta,
        }

    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM extension_tokens WHERE tenant_id = :t"), {"t": tenant})
        await conn.execute(text('DELETE FROM member WHERE "organizationId" = :t'), {"t": tenant})
        await conn.execute(text("DELETE FROM organization WHERE id = :t"), {"t": tenant})
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": uid})
    await engine.dispose()


async def test_a_live_credential_says_whose_it_is(granted):
    principal = await _resolve_extension_token(granted["conn"], granted["viva"])

    assert principal.email == granted["email"], "the web would apply the beta to another account"
    assert principal.tenant_id == granted["tenant"]
    assert principal.user_id == granted["uid"]
    assert principal.role is MemberRole.OWNER


async def test_a_revoked_one_says_nothing(granted):
    with pytest.raises(AuthenticationError):
        await _resolve_extension_token(granted["conn"], granted["muerta"])


async def test_the_response_carries_the_email_the_web_reads(granted):
    """The contract with the web, by field name and not from memory.

    **It takes a session since wave 70**, and that is the cost of the three fields
    the phone needed: `name`, `preferred_language` and `notices_by_email` are not
    on the cached `Principal` —two of them could not be, they are exactly what
    somebody changes and then expects to see— so the route reads the row. Passing
    the same connection the credential was resolved on is what keeps this a test
    about the response and not about pooling.
    """
    principal = await _resolve_extension_token(granted["conn"], granted["viva"])
    response = await me(granted["conn"], principal)

    assert isinstance(response, Me)
    body = response.model_dump()
    assert body["email"] == granted["email"]
    assert body["tenant_id"] == granted["tenant"]
    # `session.ts` reads these two and no others.
    assert {"email", "tenant_id"} <= set(body)
    # And the phone reads these three, which is what wave 70 added. The name comes
    # off the row the fixture seeded, so this also says the read reached `"user"`
    # and did not fall back to the empty default the route carries for doubles.
    assert body["name"] == granted["uid"]
    assert body["preferred_language"] == "es"
    assert body["notices_by_email"] is True


async def test_the_prefix_is_the_one_the_web_looks_at():
    """No database. `apps/web/src/lib/session.ts` repeats this prefix to decide
    whether a request comes from the extension: if it changed here and not
    there, the web would stop recognising its own credentials."""
    token = new_extension_token()
    assert token.startswith("aex_")
    assert hash_token(token) == hashlib.sha256(token.encode()).hexdigest()
    assert token not in hash_token(token)
