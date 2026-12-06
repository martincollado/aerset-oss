# SPDX-License-Identifier: AGPL-3.0-or-later
"""The attested key signs the ROTATION — carril C2, end to end.

Issue **#261**. `packages/shared-domain/tests/test_app_attest.py` pins the
verifier's own checks against a synthetic key; `test_device_attestation.py` pins
the mint. This file pins the five things only the STACK can answer, and every one
of them is about a ROW and not about a status code:

1. **An attested family's rotation is signed, and the counter LANDS.** Not «the
   route answered 200» — the `jsonb`: `attestation.assertion.counter` on the head,
   beside the attestation's own counter, which must still be there.
2. **A replayed assertion revokes the family.** The same signed bytes twice is the
   copy showing itself, exactly as a spent refresh token coming back is, and the
   answer is carril B3's: everything dies, the live head included. **And it has to
   survive the 401**, which is the trap B3 documents — a rollback that undid a
   revocation left the copy alive.
3. **A missing assertion on an attested family is a REPLAY SIGNAL and not a legacy
   phone**, where the environment requires one. The argument is in
   `routes/link.py::refresh`; this is the assertion of it.
4. **An UNATTESTED family rotates exactly as it did yesterday.** Every phone in
   the field is in that state, so this is the test that says carril C2 can be
   deployed at all.
5. **A bad assertion is refused whatever the flag says.** `APP_ATTEST_REQUIRED`
   decides whether a MISSING one is excused and nothing else: a signature that does
   not verify is never an honest state.

Everything runs through the **real ASGI stack** with the `aerset_app` role, for
the reason the two files next door write: half of what is asserted is what
PostgreSQL does with `SECURITY DEFINER` functions and an RLS policy — and C2's
access path is a `SELECT` and an `UPDATE` that only work because the tenant comes
out of the definer's own answer, which a double could not exercise at all. It
SKIPS — never passes in silence — when the database or migration 0122 is missing.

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

from attest_fixtures import APP_ID, Chain, assertion, attestation

from aerset_api import auth as auth_mod
from aerset_api import deps
from aerset_api.auth import hash_token, new_extension_token
from aerset_api.config import Settings, get_settings
from aerset_api.main import app
from aerset_domain import app_attest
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
                        "WHERE table_name = 'extension_tokens' "
                        "AND column_name = 'attestation'"
                    )
                )
            ).scalar_one()
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    if widened != 1:
        await engine.dispose()
        pytest.skip("migration 0122 is not applied: run `alembic upgrade head`")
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


@pytest_asyncio.fixture
async def studio(owner_engine):
    suffix = uuid.uuid4().hex[:8]
    uid = f"u-asr-{suffix}"
    tenant = f"t-asr-{suffix}"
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


@pytest.fixture(scope="module")
def chain() -> Chain:
    return Chain()


@pytest.fixture
def trust(chain, monkeypatch):
    """Our synthetic root, injected where a REQUEST cannot reach it.

    `verify_attestation(roots=…)` is not on the wire and must never be: a caller
    who could name its own trust anchor would be a caller attesting to itself. The
    only seam a route test has is the module function the route resolves through.
    """
    monkeypatch.setattr(app_attest, "_apple_roots", lambda: chain.roots)
    return chain


@pytest.fixture
def settings_of():
    """A `Settings` built from explicit values, put where the route reads it.

    The team and bundle come from the fixture's own App ID so these tests measure
    the CHECK and not whether somebody typed `studio.lowlevel.app` twice.
    """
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
# Building the two kinds of family this file needs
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


async def _an_attested_family(client, owner_engine, studio, chain) -> dict:
    """A real link WITH a real attestation, which is what makes the key real.

    Going through `POST /v1/link/challenge` and `POST /v1/link/exchange` rather
    than writing a document by hand is the point: the public key C2 verifies
    against is the one C1 actually stored, so this fixture is also the test that
    the two halves agree about the bytes.

    **Every call mints a FRESH device key (wave 78), and that is the real device's
    behaviour and not a workaround.** Apple attests a key exactly once, so
    `@expo/app-integrity`'s `generateKeyAsync` runs per link: two links never
    present the same key id. Migration 0124 puts a platform-wide unique index over
    the attested key id, so a fixture that re-used one key across links would be
    modelling a COPIED attestation object — which is precisely what that index
    refuses. The key is rotated on the `Chain` itself so `chain.key_id` and every
    `_signed(trust, …)` below keep naming the device of the current link.
    """
    chain.device_key = ec.generate_private_key(ec.SECP256R1())
    code = await _a_link_code(owner_engine, studio)
    issued = (await client.post("/v1/link/challenge", json={"code": code})).json()
    answer = await client.post(
        "/v1/link/exchange",
        json={
            "code": code,
            "key_id": base64.b64encode(chain.key_id).decode(),
            "attestation": base64.b64encode(
                attestation(chain, challenge=issued["challenge"])
            ).decode(),
        },
    )
    assert answer.status_code == 200, answer.text
    return answer.json()


async def _an_unattested_family(client, owner_engine, studio) -> dict:
    """The ordinary link of carril B: no proof, no attestation on the row.

    Every phone in the field is in this state, and so is every simulator.
    """
    code = await _a_link_code(owner_engine, studio)
    answer = await client.post("/v1/link/exchange", json={"code": code})
    assert answer.status_code == 200, answer.text
    return answer.json()


async def _legacy_credential(owner_engine, studio) -> str:
    token = new_extension_token()
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO extension_tokens "
                "(tenant_id, user_id, token_hash, name, created_at, updated_at) "
                "VALUES (:t, :u, :h, 'heredada', now(), now())"
            ),
            {"t": studio.tenant_id, "u": studio.user_id, "h": hash_token(token)},
        )
    return token


def _signed(chain: Chain, refresh_token: str, **overrides: object) -> str:
    return base64.b64encode(
        assertion(chain, client_data=refresh_token, **overrides)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    ).decode()


async def _document(owner_engine, token_id: str) -> dict | None:
    async with owner_engine.connect() as conn:
        return (
            await conn.execute(
                text("SELECT attestation FROM extension_tokens WHERE id = CAST(:i AS uuid)"),
                {"i": token_id},
            )
        ).scalar_one()


async def _family(owner_engine, token_id: str) -> list[dict]:
    """The head and every tombstone hanging off it, with their revocations."""
    async with owner_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT id, revoked_at, replaced_by FROM extension_tokens "
                    " WHERE id = CAST(:i AS uuid) OR family_id = CAST(:i AS uuid)"
                ),
                {"i": token_id},
            )
        ).mappings()
        return [dict(row) for row in rows]


# ─────────────────────────────────────────────────────────────────────────────
# The happy path, and the counter is the assertion
# ─────────────────────────────────────────────────────────────────────────────


async def test_an_attested_family_rotates_when_the_key_signs_and_the_counter_LANDS(
    client, owner_engine, studio, trust, settings_of
) -> None:
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)

    answer = await client.post(
        "/v1/auth/refresh",
        json={
            "refresh_token": pair["refresh_token"],
            "assertion": _signed(trust, pair["refresh_token"], counter=1),
        },
    )
    assert answer.status_code == 200, answer.text
    rotated = answer.json()
    assert rotated["access_token"].startswith("aea_")
    # The head keeps its id for ever, which is 0120's decision and what the push
    # registration of 0118 points at. C2 must not have changed that.
    assert rotated["token_id"] == pair["token_id"]

    document = await _document(owner_engine, pair["token_id"])
    assert document["assertion"]["counter"] == 1
    # **And the MINT's counter is still there.** `attestation.counter` is zero by
    # Apple's check 6 and it is a recorded fact; C2 writes a sibling and never over
    # it, which is what let this carril happen without a migration.
    assert document["counter"] == 0
    assert document["platform"] == "apple-app-attest"


async def test_the_counter_ADVANCES_across_rotations_and_each_signs_its_own_token(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """Three rotations, three signatures, three floors.

    This is the property that makes the client data the refresh token rather than a
    nonce of its own: what is signed is the secret being SPENT, and the server
    derives the hash from the field of the request it is already looking the row up
    by. A signature over the previous token would not verify here.
    """
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)

    held = pair["refresh_token"]
    for counter in (1, 2, 3):
        answer = await client.post(
            "/v1/auth/refresh",
            json={"refresh_token": held, "assertion": _signed(trust, held, counter=counter)},
        )
        assert answer.status_code == 200, answer.text
        held = answer.json()["refresh_token"]
        document = await _document(owner_engine, pair["token_id"])
        assert document["assertion"]["counter"] == counter


async def test_an_assertion_made_for_the_PREVIOUS_refresh_token_is_refused(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """The binding, asserted from the other side.

    A phone that signed the token it held a rotation ago and presents the new one is
    either confused or a replay of a captured body. Either way the signature is over
    the wrong bytes.
    """
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    first = await client.post(
        "/v1/auth/refresh",
        json={
            "refresh_token": pair["refresh_token"],
            "assertion": _signed(trust, pair["refresh_token"], counter=1),
        },
    )
    assert first.status_code == 200
    held = first.json()["refresh_token"]

    answer = await client.post(
        "/v1/auth/refresh",
        json={
            "refresh_token": held,
            "assertion": _signed(trust, held, counter=2, signed_client_data=pair["refresh_token"]),
        },
    )
    assert answer.status_code == 401
    assert answer.json()["code"] == "device_link.refresh_refused"


# ─────────────────────────────────────────────────────────────────────────────
# Every refusal takes the family with it, and the revocation SURVIVES the 401
# ─────────────────────────────────────────────────────────────────────────────


async def _refused_and_the_family_is_dead(client, owner_engine, pair, body) -> None:
    """The shared shape of every refusal in this carril, asserted about the ROWS.

    **The `COMMIT` before the refusal is what this checks**, and it is carril B3's
    trap one door along: `deps.get_session` rolls back when a route raises, so
    without that line the revocation would be undone by the very 401 it caused and
    the copied credential would go on working.
    """
    answer = await client.post("/v1/auth/refresh", json=body)
    assert answer.status_code == 401, answer.text
    assert answer.json()["code"] == "device_link.refresh_refused"

    family = await _family(owner_engine, pair["token_id"])
    assert family, "the family disappeared instead of being revoked"
    assert all(row["revoked_at"] is not None for row in family), family
    # And the head is dead as a bearer on the next request, which is the fact the
    # pilot's phone will meet.
    alive = await client.get(
        "/v1/tenant", headers={"Authorization": f"Bearer {pair['access_token']}"}
    )
    assert alive.status_code == 401


async def test_a_REPLAYED_assertion_revokes_the_whole_family(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """The same signed bytes twice. The counter is what sees it.

    It cannot be replayed against the same refresh token —that is carril B3's
    `reused` branch— so the replay this test builds is the honest one: a NEW
    rotation carrying a counter that does not advance, which is what a captured
    assertion would give an attacker who also holds a copy of the credential.
    """
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    first = await client.post(
        "/v1/auth/refresh",
        json={
            "refresh_token": pair["refresh_token"],
            "assertion": _signed(trust, pair["refresh_token"], counter=4),
        },
    )
    assert first.status_code == 200
    held = first.json()["refresh_token"]

    await _refused_and_the_family_is_dead(
        client,
        owner_engine,
        pair,
        {"refresh_token": held, "assertion": _signed(trust, held, counter=4)},
    )


async def test_an_assertion_from_ANOTHER_DEVICE_revokes_the_family(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """A copied refresh token on a second phone, which is §2.2 of the dossier.

    The second handset has a real Secure Enclave and a real key; what it does not
    have is the key THIS credential was minted for. Before C2 nothing on this route
    could tell the two apart.
    """
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    other = ec.generate_private_key(ec.SECP256R1())

    await _refused_and_the_family_is_dead(
        client,
        owner_engine,
        pair,
        {
            "refresh_token": pair["refresh_token"],
            "assertion": _signed(trust, pair["refresh_token"], counter=1, device_key=other),
        },
    )


async def test_NO_assertion_on_an_attested_family_revokes_it_where_it_is_REQUIRED(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """**The rule of this carril, and it is a decision rather than a mechanism.**

    «Attested» is a fact about the row: a real device proved itself with a Secure
    Enclave key, and Apple's assertions are local and unlimited. So our own app never
    sends a rotation without one (`src/auth/renew.ts` answers `network` instead), and
    the three ways a handset genuinely loses the ability to sign are Apple's own list
    — reinstallation, device migration, restoration from a backup — whose cure is a
    new key, i.e. a new link. Those are also the three ways a credential ends up on a
    device that is not the one it was minted for. So a missing signature here is a
    replay signal, not a legacy phone, and the answer is the family.
    """
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)

    await _refused_and_the_family_is_dead(
        client, owner_engine, pair, {"refresh_token": pair["refresh_token"]}
    )


async def test_a_BAD_assertion_is_refused_even_where_it_is_NOT_required(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """The asymmetry `APP_ATTEST_REQUIRED` has, said as a test.

    The flag decides whether a MISSING signature is excused. It does not get to
    excuse a WRONG one: there is no honest phone that signs the wrong bytes, and a
    flag that forgave that would turn the check off in the one environment where it
    is cheapest to exercise.
    """
    settings_of(app_attest_required=False, environment="local")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    other = ec.generate_private_key(ec.SECP256R1())

    await _refused_and_the_family_is_dead(
        client,
        owner_engine,
        pair,
        {
            "refresh_token": pair["refresh_token"],
            "assertion": _signed(trust, pair["refresh_token"], counter=1, device_key=other),
        },
    )


async def test_an_assertion_that_is_not_base64_is_a_refusal_and_not_a_500(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """`b64decode` drops unknown characters unless told not to.

    Without `validate=True` a corrupted field would reach the verifier as truncated
    CBOR and come back as «bad signature» — a refusal for the wrong reason, which is
    how a check stops meaning anything.
    """
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)

    await _refused_and_the_family_is_dead(
        client,
        owner_engine,
        pair,
        {"refresh_token": pair["refresh_token"], "assertion": "!!! not base64 !!!"},
    )


@pytest.mark.parametrize("key", ["not base64 at all", "", None])
async def test_a_document_whose_KEY_is_unreadable_refuses_and_does_not_500(
    client, owner_engine, studio, trust, settings_of, key
) -> None:
    """«This family is attested and we cannot check it» reads as a failed check.

    It cannot come out of `Attested.as_document`, so what reaches it is a row
    somebody edited or a shape from a future verifier. The important half is that it
    is a 401 and not a 500: a crash on this route would tell a live refresh token
    apart from a dead one by the shape of the failure, which is the oracle §1.2
    spends the whole file not being.
    """
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE extension_tokens "
                "   SET attestation = CASE WHEN CAST(:k AS text) IS NULL "
                "        THEN attestation - 'public_key_der' "
                "        ELSE jsonb_set(attestation, '{public_key_der}', to_jsonb(CAST(:k AS text))) "
                "       END "
                " WHERE id = CAST(:i AS uuid)"
            ),
            {"i": pair["token_id"], "k": key},
        )

    await _refused_and_the_family_is_dead(
        client,
        owner_engine,
        pair,
        {
            "refresh_token": pair["refresh_token"],
            "assertion": _signed(trust, pair["refresh_token"], counter=1),
        },
    )


# ─────────────────────────────────────────────────────────────────────────────
# What must NOT change, which is every phone that exists today
# ─────────────────────────────────────────────────────────────────────────────


async def test_an_attested_family_rotates_with_NO_assertion_where_it_is_not_required(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """The local direction, and it matters as much as the other one.

    A laptop cannot attest and cannot assert, so a development machine that could
    not rotate a credential would make this carril undevelopable — the same argument
    C1 wrote for the exchange, one route along.
    """
    settings_of(app_attest_required=False, environment="local")
    pair = await _an_attested_family(client, owner_engine, studio, trust)

    answer = await client.post("/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert answer.status_code == 200, answer.text
    family = await _family(owner_engine, pair["token_id"])
    head = next(row for row in family if row["replaced_by"] is None)
    assert head["revoked_at"] is None


async def test_an_UNATTESTED_family_rotates_exactly_as_it_did_yesterday(
    client, owner_engine, studio, settings_of
) -> None:
    """**The test that says this can be deployed.**

    Every phone linked before the first native build has `attestation IS NULL`, and
    so does every simulator and the browser extension. They rotate with nothing
    attached even where attestation is REQUIRED, because the requirement is about a
    device that has proved itself once and these never did.

    **The two `settings_of` calls are the scenario and not a workaround**: the family
    is linked with the switch OFF, which is where every credential in the field came
    from, and then the switch goes ON under it — which is exactly what the rollout
    does. A phone linked before the flip must go on rotating after it.
    """
    settings_of(app_attest_required=False, environment="local")
    pair = await _an_unattested_family(client, owner_engine, studio)
    settings_of(app_attest_required=True, environment="stg")

    answer = await client.post("/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert answer.status_code == 200, answer.text
    assert await _document(owner_engine, pair["token_id"]) is None


async def test_a_LEGACY_aex_still_opens_the_door_and_is_asked_for_nothing(
    client, owner_engine, studio, settings_of
) -> None:
    """Rule (a) of B5, re-checked under C2's flag because it is what the owner holds."""
    settings_of(app_attest_required=True, environment="stg")
    token = await _legacy_credential(owner_engine, studio)
    answer = await client.get("/v1/tenant", headers={"Authorization": f"Bearer {token}"})
    assert answer.status_code == 200, answer.text


async def test_the_access_token_of_an_attested_family_still_works_as_a_bearer(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """Signing rotations must not change what the credential IS on every other route."""
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    rotated = (
        await client.post(
            "/v1/auth/refresh",
            json={
                "refresh_token": pair["refresh_token"],
                "assertion": _signed(trust, pair["refresh_token"], counter=1),
            },
        )
    ).json()
    answer = await client.get(
        "/v1/tenant", headers={"Authorization": f"Bearer {rotated['access_token']}"}
    )
    assert answer.status_code == 200, answer.text
    assert rotated["expires_in"] == ACCESS_TOKEN_TTL_S


# ─────────────────────────────────────────────────────────────────────────────
# What a refusal says, and what it does not (§1.2)
# ─────────────────────────────────────────────────────────────────────────────


async def test_every_way_an_assertion_can_fail_reads_IDENTICALLY_on_the_wire(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """One sentence for six causes, and the same one an unknown refresh token gets.

    Which of them it was —no signature, somebody else's key, a counter that did not
    advance, a body that is not base64— is exactly the taxonomy §1.2 spends this
    whole file not handing to a caller. It lives on `AttestationRefused.reason`,
    reaches the log prefixed `assertion-…`, and stops there.
    """
    settings_of(app_attest_required=True, environment="stg")
    other = ec.generate_private_key(ec.SECP256R1())
    sentences: set[str] = set()

    unknown = await client.post(
        "/v1/auth/refresh", json={"refresh_token": f"aer_{uuid.uuid4().hex}"}
    )
    assert unknown.status_code == 401
    sentences.add(unknown.json()["detail"])

    for body_of in (
        lambda pair: {"refresh_token": pair["refresh_token"]},
        lambda pair: {"refresh_token": pair["refresh_token"], "assertion": "!!!"},
        lambda pair: {
            "refresh_token": pair["refresh_token"],
            "assertion": _signed(trust, pair["refresh_token"], counter=1, device_key=other),
        },
        lambda pair: {
            "refresh_token": pair["refresh_token"],
            "assertion": _signed(trust, pair["refresh_token"], counter=0),
        },
        lambda pair: {
            "refresh_token": pair["refresh_token"],
            "assertion": _signed(
                trust, pair["refresh_token"], counter=1, app_id="ZZZZZZZZZZ.com.example.other"
            ),
        },
    ):
        pair = await _an_attested_family(client, owner_engine, studio, trust)
        answer = await client.post("/v1/auth/refresh", json=body_of(pair))
        assert answer.status_code == 401, answer.text
        sentences.add(answer.json()["detail"])

    assert len(sentences) == 1, sentences


async def test_the_refusal_is_served_in_the_language_the_phone_asked_for(
    client, owner_engine, studio, trust, settings_of
) -> None:
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    answer = await client.post(
        "/v1/auth/refresh", json={"refresh_token": pair["refresh_token"], "locale": "en"}
    )
    assert answer.status_code == 401
    assert "no longer linked" in answer.json()["detail"]


async def test_the_assertion_is_never_served_back_and_neither_is_the_counter(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """The response carries the pair and nothing about the device that signed it."""
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    answer = await client.post(
        "/v1/auth/refresh",
        json={
            "refresh_token": pair["refresh_token"],
            "assertion": _signed(trust, pair["refresh_token"], counter=1),
        },
    )
    assert set(answer.json()) == {
        "token_id",
        "access_token",
        "refresh_token",
        "expires_in",
        "token_type",
    }


async def test_a_refresh_token_is_still_not_a_bearer_under_C2(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """Refused by SHAPE, before any lookup. C2 added a field, not a door."""
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    answer = await client.get(
        "/v1/tenant", headers={"Authorization": f"Bearer {pair['refresh_token']}"}
    )
    assert answer.status_code == 401


# ─────────────────────────────────────────────────────────────────────────────
# Wave 78 · the honest order: PEEK → VERIFY → ROTATE → COMMIT
# ─────────────────────────────────────────────────────────────────────────────


async def _head(owner_engine, token_id: str) -> dict:
    """The head's own bookkeeping, which is what a rotation moves."""
    async with owner_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT token_hash, refresh_hash, token_version, last_used_at, revoked_at "
                    "  FROM extension_tokens WHERE id = CAST(:i AS uuid)"
                ),
                {"i": token_id},
            )
        ).one()
    return dict(row._mapping)


async def _tombstones(owner_engine, token_id: str) -> int:
    async with owner_engine.connect() as conn:
        return (
            await conn.execute(
                text("SELECT count(*) FROM extension_tokens WHERE replaced_by = CAST(:i AS uuid)"),
                {"i": token_id},
            )
        ).scalar_one()


async def _peek(owner_engine, refresh_token: str) -> dict | None:
    """`app_peek_extension_token_family` itself, called by name.

    Through the definer and not through a `SELECT` of our own: what is being asserted
    is the door's `WHERE`, which is the thing `routes/link.py` now trusts to name the
    row the rotation will rotate.
    """
    async with owner_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT id, tenant_id, attestation "
                    "  FROM app_peek_extension_token_family(:hash)"
                ),
                {"hash": hash_token(refresh_token)},
            )
        ).one_or_none()
    return None if row is None else dict(row._mapping)


async def test_a_REFUSED_assertion_does_not_rotate_ANYTHING(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """**The ordering property of wave 78, and it is about the ROW.**

    C2 had to rotate first and revoke afterwards, because the only door that could
    name the row also rotated it; migration 0124's peek names it without writing, so
    a rotation is never performed without a verified signature — structurally, the
    way the link never mints un-attested. What that buys, measured here: the head
    keeps its access token, its refresh token, its `token_version` and its
    `last_used_at`, and no tombstone is written at all.

    The family still dies, which is carril B3's answer and has not moved.
    """
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    before = await _head(owner_engine, pair["token_id"])

    answer = await client.post("/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert answer.status_code == 401, answer.text

    after = await _head(owner_engine, pair["token_id"])
    assert after["token_hash"] == before["token_hash"], "the access token rotated on a REFUSAL"
    assert after["refresh_hash"] == before["refresh_hash"], "the refresh rotated on a REFUSAL"
    assert after["token_version"] == before["token_version"]
    assert after["last_used_at"] == before["last_used_at"]
    assert await _tombstones(owner_engine, pair["token_id"]) == 0, (
        "a refused rotation left a receipt behind: it rotated and then undid it"
    )
    # And the family is dead anyway, which is the half that must NOT change.
    assert after["revoked_at"] is not None


async def test_a_VERIFIED_assertion_advances_the_floor_even_when_the_rotation_is_refused(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """The counter is a fact about the SIGNATURE, not about the rotation.

    The phone signs, the signature verifies, and the rotation is then refused for a
    reason that has nothing to do with the device — here its owner has been removed
    from the studio (#184). The floor advances anyway, and that is the safe
    direction: Apple's counter is the handset's own, so it is already at least this
    high, and leaving ours where it was would make that captured assertion replayable
    exactly once if the membership came back.

    The family is NOT revoked: `no-longer-member` is an ordinary death and the
    assertion said nothing wrong.
    """
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    async with owner_engine.begin() as conn:
        await conn.execute(text('DELETE FROM "member" WHERE "userId" = :u'), {"u": studio.user_id})

    answer = await client.post(
        "/v1/auth/refresh",
        json={
            "refresh_token": pair["refresh_token"],
            "assertion": _signed(trust, pair["refresh_token"], counter=7),
        },
    )
    assert answer.status_code == 401, answer.text

    document = await _document(owner_engine, pair["token_id"])
    assert document["assertion"]["counter"] == 7, (
        "a verified assertion left no floor behind, so the same bytes work again"
    )
    head = await _head(owner_engine, pair["token_id"])
    assert head["revoked_at"] is None, "an ordinary death revoked the family"
    assert head["token_version"] == 1, "the rotation stood on a refused credential"


async def test_the_peek_NAMES_the_live_head_and_nothing_else(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """Three answers, and two of them are nothing.

    The live head comes back with its tenant and its document — which is what the
    route verifies against. A TOMBSTONE comes back with nothing: a spent refresh
    token is the replay showing itself, and that branch belongs to
    `app_rotate_extension_token`, the only thing in this product that says `reused`
    and revokes the family for it. A REVOKED family comes back with nothing either,
    or the door would be an oracle saying «this credential existed» about one
    somebody killed.
    """
    settings_of(app_attest_required=True, environment="stg")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    spent = pair["refresh_token"]
    rotated = (
        await client.post(
            "/v1/auth/refresh",
            json={"refresh_token": spent, "assertion": _signed(trust, spent, counter=1)},
        )
    ).json()

    live = await _peek(owner_engine, rotated["refresh_token"])
    assert live is not None
    assert str(live["id"]) == pair["token_id"]
    assert live["tenant_id"] == studio.tenant_id
    assert live["attestation"]["platform"] == "apple-app-attest"

    assert await _peek(owner_engine, spent) is None, "the peek answered for a SPENT refresh token"
    assert await _peek(owner_engine, f"aer_{uuid.uuid4().hex}") is None

    async with owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE extension_tokens SET revoked_at = now() WHERE id = CAST(:i AS uuid)"),
            {"i": pair["token_id"]},
        )
    assert await _peek(owner_engine, rotated["refresh_token"]) is None, (
        "the peek answered for a REVOKED family"
    )


async def test_the_peek_WRITES_nothing(client, owner_engine, studio, trust, settings_of) -> None:
    """`STABLE` is the catalogue's claim; this is the row's.

    A door that identifies a credential must not be a second way to spend one — no
    `last_used_at`, no `token_version`, no rotation. If it ever gains a write, the
    call raises («INSERT is not allowed in a non-volatile function») instead of the
    refresh path quietly gaining a second writer, and this is what says so.
    """
    settings_of(app_attest_required=False, environment="local")
    pair = await _an_attested_family(client, owner_engine, studio, trust)
    before = await _head(owner_engine, pair["token_id"])

    for _ in range(3):
        assert await _peek(owner_engine, pair["refresh_token"]) is not None

    assert await _head(owner_engine, pair["token_id"]) == before
