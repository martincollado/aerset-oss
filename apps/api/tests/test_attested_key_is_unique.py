# SPDX-License-Identifier: AGPL-3.0-or-later
"""One attested key, one credential — Apple's replay rule, end to end.

Issue **#261**, wave 78, migration **0124**. `test_device_attestation.py` pins the
mint and `test_device_assertion.py` pins the rotation; this file pins the one thing
neither could say: **a public key that is already bound to a credential cannot be
bound to a second one.** Apple's own sentence, from *Validating apps that connect to
your server*: «As an added protection against replay attacks, make sure that the
public key doesn't already have an association with another user.»

What is asserted is about ROWS and about the platform, never about a status code:

1. **A second link carrying an already-bound key id is refused** with
   `device_attest.key_bound`, and it mints NOTHING — the pending row keeps
   `token_hash IS NULL` and no attestation, so the code is still there and the first
   credential goes on working.
2. **The same handset RE-LINKS perfectly**, because a link mints a fresh Secure
   Enclave key. That is the test that says this can be deployed: the honest device
   never meets the index.
3. **Another STUDIO is not a way round it.** «Another user» is Apple's word, so the
   index is on the PLATFORM and not per tenant — a copied attestation replayed into
   a second studio is the case the rule is for.
4. **A REVOKED family still holds its key.** Unlinking the original must not free the
   binding, or a copy could be re-bound the moment somebody pressed «desenlazar».
5. **An unattested link is untouched**, which is every phone in the field, every
   simulator and the browser extension: the index is PARTIAL on «there is a key id».

Everything runs through the **real ASGI stack** with the `aerset_app` role, for the
reason the two files next door write: half of what is asserted is what PostgreSQL
does with a partial unique index underneath a `SECURITY DEFINER` write, which a
double could not exercise at all. It SKIPS — never passes in silence — when the
database or migration 0124 is missing.

**The device key is `ec.generate_private_key` and not a Secure Enclave**, which is
the one fact no test on any machine can assert. Said here rather than discovered.
"""

from __future__ import annotations

import base64
import os
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import text

sys.path.insert(
    0, str(Path(__file__).resolve().parents[3] / "packages" / "shared-domain" / "tests")
)

from attest_fixtures import APP_ID, Chain, attestation, key_identifier_of

from aerset_api import auth as auth_mod
from aerset_api import deps
from aerset_api.auth import hash_token
from aerset_api.config import Settings, get_settings
from aerset_api.main import app
from aerset_api.routes.link import ATTEST_KEY_INDEX
from aerset_domain import app_attest
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.tokens import LINK_CODE_TTL_S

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
            indexed = (
                await conn.execute(
                    text("SELECT count(*) FROM pg_indexes WHERE indexname = :n"),
                    {"n": ATTEST_KEY_INDEX},
                )
            ).scalar_one()
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    if indexed != 1:
        await engine.dispose()
        pytest.skip("migration 0124 is not applied: run `alembic upgrade head`")
    yield engine
    await engine.dispose()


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


async def _a_studio(owner_engine, mark: str) -> SimpleNamespace:
    uid = f"u-key-{mark}"
    tenant = f"t-key-{mark}"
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
            {"i": f"m-{mark}", "t": tenant, "u": uid},
        )
    return SimpleNamespace(user_id=uid, tenant_id=tenant)


async def _forget(owner_engine, studio) -> None:
    async with owner_engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM extension_tokens WHERE tenant_id = :t"), {"t": studio.tenant_id}
        )
        await conn.execute(text('DELETE FROM "member" WHERE "userId" = :u'), {"u": studio.user_id})
        await conn.execute(text("DELETE FROM organization WHERE id = :t"), {"t": studio.tenant_id})
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": studio.user_id})


@pytest_asyncio.fixture
async def studio(owner_engine):
    it = await _a_studio(owner_engine, uuid.uuid4().hex[:8])
    yield it
    await _forget(owner_engine, it)


@pytest_asyncio.fixture
async def other_studio(owner_engine):
    """A SECOND studio, with its own owner. «Another user» is Apple's word."""
    it = await _a_studio(owner_engine, uuid.uuid4().hex[:8])
    yield it
    await _forget(owner_engine, it)


@pytest.fixture(scope="module")
def chain() -> Chain:
    return Chain()


@pytest.fixture
def trust(chain, monkeypatch):
    """Our synthetic root, injected where a REQUEST cannot reach it.

    `verify_attestation(roots=…)` is not on the wire and must never be: a caller who
    could name its own trust anchor would be a caller attesting to itself.
    """
    monkeypatch.setattr(app_attest, "_apple_roots", lambda: chain.roots)
    return chain


@pytest.fixture
def settings_of():
    import aerset_api.routes.link as link_module

    def _apply(**overrides: object) -> None:
        team, bundle = APP_ID.split(".", 1)
        replacement = Settings(
            app_attest_team_id=team,
            app_attest_bundle_id=bundle,
            **overrides,  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        )
        link_module.get_settings = lambda: replacement  # ty: ignore[invalid-assignment]

    yield _apply

    link_module.get_settings = get_settings
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def client(factory):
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


# ─────────────────────────────────────────────────────────────────────────────
# Building a link, one device key at a time
# ─────────────────────────────────────────────────────────────────────────────


async def _a_link_code(owner_engine, studio) -> str:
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


async def _link_with(client, owner_engine, studio, chain, device_key) -> httpx2.Response:
    """A whole link — challenge, then exchange — with THIS device's key.

    The key travels explicitly rather than through `chain.device_key`, because the
    whole subject of this file is two links that do and do not share one.
    """
    code = await _a_link_code(owner_engine, studio)
    issued = (await client.post("/v1/link/challenge", json={"code": code})).json()
    return await client.post(
        "/v1/link/exchange",
        json={
            "code": code,
            "key_id": base64.b64encode(key_identifier_of(device_key.public_key())).decode(),
            "attestation": base64.b64encode(
                attestation(chain, challenge=issued["challenge"], device_key=device_key)
            ).decode(),
        },
    )


def _a_device() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


async def _pending(owner_engine, code: str) -> dict | None:
    async with owner_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT token_hash, refresh_hash, attestation, attest_challenge "
                    "  FROM extension_tokens WHERE link_code_hash = :c"
                ),
                {"c": hash_token(code)},
            )
        ).one_or_none()
    return None if row is None else dict(row._mapping)


async def _keys_of(owner_engine, tenant: str) -> list[str]:
    async with owner_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT attestation->>'key_id' FROM extension_tokens "
                    " WHERE tenant_id = :t AND attestation->>'key_id' IS NOT NULL"
                ),
                {"t": tenant},
            )
        ).scalars()
        return list(rows)


# ─────────────────────────────────────────────────────────────────────────────
# One key, one credential
# ─────────────────────────────────────────────────────────────────────────────


async def test_a_second_link_with_an_ALREADY_BOUND_key_is_REFUSED(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """Apple's rule, through the real doors, and it mints NOTHING.

    The second body is not a corrupted one: it is a perfect attestation, made for a
    nonce WE issued, for a key the leaf really carries — and made with the key of a
    credential that already exists. That is a COPIED attestation object, and it is
    the only way an honest product reaches this branch.
    """
    settings_of(app_attest_required=True, environment="stg")
    device = _a_device()

    first = await _link_with(client, owner_engine, studio, trust, device)
    assert first.status_code == 200, first.text

    code = await _a_link_code(owner_engine, studio)
    issued = (await client.post("/v1/link/challenge", json={"code": code})).json()
    answer = await client.post(
        "/v1/link/exchange",
        json={
            "code": code,
            "key_id": base64.b64encode(key_identifier_of(device.public_key())).decode(),
            "attestation": base64.b64encode(
                attestation(trust, challenge=issued["challenge"], device_key=device)
            ).decode(),
        },
    )
    assert answer.status_code == 403, answer.text
    assert answer.json()["code"] == "device_attest.key_bound"

    # NOTHING was minted, which is the direction a refusal has to fail in: the
    # rollback un-does a grant that never happened. The code is still pending, the
    # nonce came back with it, and no attestation landed on that row.
    row = await _pending(owner_engine, code)
    assert row is not None
    assert row["token_hash"] is None and row["refresh_hash"] is None
    assert row["attestation"] is None
    assert row["attest_challenge"] == issued["challenge"]

    # And exactly ONE row of this studio carries that key.
    assert await _keys_of(owner_engine, studio.tenant_id) == [
        base64.b64encode(key_identifier_of(device.public_key())).decode()
    ]

    # The first credential is untouched by somebody else's refused attempt.
    alive = await client.get(
        "/v1/tenant", headers={"Authorization": f"Bearer {first.json()['access_token']}"}
    )
    assert alive.status_code == 200, alive.text


async def test_the_SAME_handset_re_links_with_a_FRESH_key(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """**The test that says this can be deployed.**

    Apple attests a key exactly once, so `generateKeyAsync` runs per link: a phone
    that re-links — after a reinstall, a restore, `clearCredential` — presents a key
    id that has never existed. The honest device never meets the index.
    """
    settings_of(app_attest_required=True, environment="stg")

    first = await _link_with(client, owner_engine, studio, trust, _a_device())
    assert first.status_code == 200, first.text
    second = await _link_with(client, owner_engine, studio, trust, _a_device())
    assert second.status_code == 200, second.text

    assert len(await _keys_of(owner_engine, studio.tenant_id)) == 2


async def test_ANOTHER_STUDIO_cannot_take_a_key_that_is_already_bound(
    client, owner_engine, studio, other_studio, trust, settings_of
) -> None:
    """«another user» is Apple's word, so the index is on the PLATFORM.

    A copied attestation replayed into a second studio is precisely the case the
    recommendation is for — and a per-tenant index would let it through while
    looking like it had closed something.
    """
    settings_of(app_attest_required=True, environment="stg")
    device = _a_device()

    first = await _link_with(client, owner_engine, studio, trust, device)
    assert first.status_code == 200, first.text

    answer = await _link_with(client, owner_engine, other_studio, trust, device)
    assert answer.status_code == 403, answer.text
    assert answer.json()["code"] == "device_attest.key_bound"
    assert await _keys_of(owner_engine, other_studio.tenant_id) == []


async def test_a_REVOKED_family_still_holds_its_attested_key(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """Unlinking must not FREE the binding, and that is the deliberate half.

    The index covers revoked rows too, so a copied attestation cannot be re-bound the
    moment somebody presses «desenlazar». It costs nothing honest: a real re-link
    presents a new key. What it does cost is written down — the binding lasts as long
    as the ROW, and the worker's purge takes revoked rows away eventually.
    """
    settings_of(app_attest_required=True, environment="stg")
    device = _a_device()

    first = await _link_with(client, owner_engine, studio, trust, device)
    assert first.status_code == 200, first.text
    given_back = await client.post("/v1/auth/revoke", json={"token": first.json()["refresh_token"]})
    assert given_back.status_code == 200, given_back.text

    answer = await _link_with(client, owner_engine, studio, trust, device)
    assert answer.status_code == 403, answer.text
    assert answer.json()["code"] == "device_attest.key_bound"


async def test_UNATTESTED_links_are_untouched_by_the_index(
    client, owner_engine, studio, settings_of
) -> None:
    """The PARTIAL half, and it is every credential in the field.

    A legacy `aex_`, the browser extension, a simulator and every tombstone 0120
    writes carry `attestation IS NULL`, so none of them is in the index and none can
    collide with another. An index that folded them would refuse the second phone
    ever to link.
    """
    settings_of(app_attest_required=False, environment="local")

    for _ in range(2):
        code = await _a_link_code(owner_engine, studio)
        answer = await client.post("/v1/link/exchange", json={"code": code})
        assert answer.status_code == 200, answer.text

    assert await _keys_of(owner_engine, studio.tenant_id) == []


async def test_the_refusal_is_served_in_the_language_the_phone_asked_for(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """A locale we do not serve must cost a Spanish sentence and never somebody's link."""
    settings_of(app_attest_required=True, environment="stg")
    device = _a_device()
    assert (await _link_with(client, owner_engine, studio, trust, device)).status_code == 200

    code = await _a_link_code(owner_engine, studio)
    issued = (await client.post("/v1/link/challenge", json={"code": code, "locale": "en"})).json()
    answer = await client.post(
        "/v1/link/exchange",
        json={
            "code": code,
            "locale": "en",
            "key_id": base64.b64encode(key_identifier_of(device.public_key())).decode(),
            "attestation": base64.b64encode(
                attestation(trust, challenge=issued["challenge"], device_key=device)
            ).decode(),
        },
    )
    assert answer.status_code == 403
    assert "already associated" in answer.json()["detail"]


async def test_an_attested_family_still_ROTATES_with_the_index_in_place(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """The one way this index could have broken every phone that ever attests.

    0120's tombstone does NOT copy `attestation`, so it takes no key id with it. If
    somebody ever makes the receipt travel to the receipt, this is the line that goes
    red instead of production — five minutes after the deploy, for every attested
    handset in the field.
    """
    settings_of(app_attest_required=False, environment="local")
    pair = (await _link_with(client, owner_engine, studio, trust, _a_device())).json()

    rotated = await client.post("/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert rotated.status_code == 200, rotated.text

    async with owner_engine.connect() as conn:
        ghosts = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM extension_tokens "
                    " WHERE tenant_id = :t AND replaced_by IS NOT NULL "
                    "   AND attestation IS NOT NULL"
                ),
                {"t": studio.tenant_id},
            )
        ).scalar_one()
    assert ghosts == 0, "a tombstone came out carrying an attestation: the receipt exists twice"
