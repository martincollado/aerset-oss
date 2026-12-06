# SPDX-License-Identifier: AGPL-3.0-or-later
"""The device proves itself before it is handed a credential — carril C1, end to end.

Issue **#261**, migration 0122 and `routes/link.py`. `test_app_attest.py` next
door pins Apple's seven checks against a synthetic chain; this file pins the
three things only the STACK can answer:

1. **A credential is never minted un-attested where attestation is required.**
   Not «the route returns 403» — the ROW: no `token_hash`, no `refresh_hash`, the
   link code still unspent, so the phone can try again with a build that can
   attest.
2. **The nonce is one-time, through the real routes.** Two exchanges against one
   challenge, and the second one must not open.
3. **The switch is the ENVIRONMENT and not the request.** The same body links on
   a laptop and is refused under stg-like settings, which is the whole of
   `APP_ATTEST_REQUIRED` — and the local direction matters as much as the other
   one, because a simulator that could not link would make this undevelopable.

Everything runs through the **real ASGI stack** with the `aerset_app` role, for
the reason `test_device_credential_rotation.py` writes: half of what is asserted
is what PostgreSQL does with three `SECURITY DEFINER` functions and an RLS
policy, and a double would assert what the double was told to say. It SKIPS —
never passes in silence — when the database or migration 0122 is not there.

**The chain is synthetic and `attest_fixtures.py` says what that leaves
untested.** The roots are injected by patching `app_attest._apple_roots`, which
is the one seam a route test has: `verify_attestation`'s `roots` argument is not
on the wire and must never be — a caller that could name its own trust anchor is
a caller that attests to itself.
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
from sqlalchemy import text

# `packages/shared-domain/tests` is on `sys.path` whenever the whole suite runs
# (pytest inserts each rootdir-less test directory), and NOT when this file is
# run on its own. Said explicitly rather than relied on, because the failure is a
# collection error in a file nobody changed.
sys.path.insert(
    0, str(Path(__file__).resolve().parents[3] / "packages" / "shared-domain" / "tests")
)

from attest_fixtures import APP_ID, Chain, attestation

from aerset_api import auth as auth_mod
from aerset_api import deps
from aerset_api.auth import hash_token
from aerset_api.config import Settings, get_settings
from aerset_api.main import app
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
            widened = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_name = 'extension_tokens' "
                        "AND column_name = 'attest_challenge'"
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
    """One studio, one person, one membership — real rows and not a double.

    The membership is load-bearing: all three of 0122's definers carry the
    `EXISTS` against `"member"` that issue #184 closed, so a studio built without
    it would make every one of them refuse for a reason this file is not
    measuring.
    """
    suffix = uuid.uuid4().hex[:8]
    uid = f"u-att-{suffix}"
    tenant = f"t-att-{suffix}"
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

    `verify_attestation(roots=…)` is a parameter of the verifier and not a field
    of the body, deliberately: a caller who could name the trust anchor would be
    a caller attesting to itself. The only seam a route test has is the module
    function the route path resolves through, and that is what is patched.
    """
    monkeypatch.setattr(app_attest, "_apple_roots", lambda: chain.roots)
    return chain


@pytest.fixture
def settings_of():
    """Build a `Settings` from explicit values and put it where the route reads it.

    The route resolves `get_settings` out of its own module namespace, so that is
    what gets swapped — an environment variable would be read once by an
    `lru_cache` that the whole session shares. It is restored on the way out and
    the cache is cleared with it, or the next test inherits an environment that
    never existed.

    The team and bundle come from the fixture's own App ID rather than from the
    product's, so these tests measure the CHECK and not whether somebody typed
    `studio.lowlevel.app` correctly twice.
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


async def _pending(owner_engine, code: str) -> dict | None:
    async with owner_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT token_hash, refresh_hash, attestation, attest_challenge "
                    "FROM extension_tokens WHERE link_code_hash = :c"
                ),
                {"c": hash_token(code)},
            )
        ).one_or_none()
    return None if row is None else dict(row._mapping)


def _body(chain: Chain, code: str, challenge: str, **overrides: object) -> dict:
    return {
        "code": code,
        "key_id": base64.b64encode(chain.key_id).decode(),
        "attestation": base64.b64encode(
            attestation(chain, challenge=challenge, **overrides)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        ).decode(),
    }


async def _challenge(client, code: str) -> dict:
    answer = await client.post("/v1/link/challenge", json={"code": code})
    assert answer.status_code == 200, answer.text
    return answer.json()


# ─────────────────────────────────────────────────────────────────────────────
# The happy path, where attestation is required
# ─────────────────────────────────────────────────────────────────────────────


async def test_an_attested_phone_links_and_the_row_keeps_the_receipt(
    client, owner_engine, studio, trust, settings_of
) -> None:
    settings_of(app_attest_required=True, environment="stg")
    code = await _a_link_code(owner_engine, studio)

    issued = await _challenge(client, code)
    assert issued["required"] is True
    assert issued["challenge"].startswith("aeq_")

    answer = await client.post("/v1/link/exchange", json=_body(trust, code, issued["challenge"]))
    assert answer.status_code == 200, answer.text
    pair = answer.json()
    assert pair["access_token"].startswith("aea_")

    async with owner_engine.connect() as conn:
        document = (
            await conn.execute(
                text("SELECT attestation FROM extension_tokens WHERE id = CAST(:i AS uuid)"),
                {"i": pair["token_id"]},
            )
        ).scalar_one()
    # The receipt survives redemption, which is the whole reason it is written on
    # the PENDING row: 0120 redeems in place, so it stays with the family for
    # every rotation it will ever do.
    assert document["platform"] == "apple-app-attest"
    assert document["environment"] == "production"
    assert document["app_id"] == APP_ID
    assert document["key_id"] == base64.b64encode(trust.key_id).decode()


async def test_the_credential_still_works_as_a_bearer_afterwards(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """Attesting must not change anything about the credential it produces."""
    settings_of(app_attest_required=True, environment="stg")
    code = await _a_link_code(owner_engine, studio)
    issued = await _challenge(client, code)
    pair = (
        await client.post("/v1/link/exchange", json=_body(trust, code, issued["challenge"]))
    ).json()

    answer = await client.get(
        "/v1/tenant", headers={"Authorization": f"Bearer {pair['access_token']}"}
    )
    assert answer.status_code == 200, answer.text


# ─────────────────────────────────────────────────────────────────────────────
# The switch is the ENVIRONMENT
# ─────────────────────────────────────────────────────────────────────────────


async def test_a_simulator_links_where_attestation_is_not_required(
    client, owner_engine, studio, settings_of
) -> None:
    """The property that makes this developable at all.

    App Attest does not exist on the iOS Simulator, on the web build or —while
    Play Integrity is out of C1— on any Android handset. A laptop that could not
    link a phone would make the whole feature impossible to work on, so the local
    default is off and a body with no attestation is not an error.
    """
    settings_of(app_attest_required=False, environment="local")
    code = await _a_link_code(owner_engine, studio)
    answer = await client.post("/v1/link/exchange", json={"code": code})
    assert answer.status_code == 200, answer.text
    assert answer.json()["access_token"].startswith("aea_")


async def test_the_challenge_route_publishes_whether_it_is_required(
    client, owner_engine, studio, settings_of
) -> None:
    settings_of(app_attest_required=False, environment="local")
    code = await _a_link_code(owner_engine, studio)
    assert (await _challenge(client, code))["required"] is False


async def test_no_attestation_where_it_is_required_is_403_and_mints_NOTHING(
    client, owner_engine, studio, settings_of
) -> None:
    """The property, and it is about the ROW rather than the status code.

    403 and not 401: the code is good and the DEVICE is what is refused, so the
    way out is a different BUILD and not a different QR — a 401 there is what the
    phone's middleware reads as «link again», which would loop for ever.
    """
    settings_of(app_attest_required=True, environment="stg")
    code = await _a_link_code(owner_engine, studio)

    answer = await client.post("/v1/link/exchange", json={"code": code})
    assert answer.status_code == 403, answer.text
    assert answer.json()["code"] == "device_attest.required"

    row = await _pending(owner_engine, code)
    assert row is not None, "the link code was spent by a refusal"
    assert row["token_hash"] is None and row["refresh_hash"] is None


# ─────────────────────────────────────────────────────────────────────────────
# A credential is never minted un-attested
# ─────────────────────────────────────────────────────────────────────────────


async def test_a_refused_attestation_leaves_the_code_UNSPENT(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """The rollback is the mechanism and this is what it has to buy.

    The verification happens BEFORE the redemption, so a refusal raises, the
    transaction rolls back, the nonce comes back and the code is still there. The
    direction matters: what a rollback un-does here is a grant that never
    happened — the opposite of carril B3's trap, where a rollback un-did a
    revocation and kept a copied credential alive.
    """
    settings_of(app_attest_required=True, environment="stg")
    code = await _a_link_code(owner_engine, studio)
    issued = await _challenge(client, code)

    answer = await client.post(
        "/v1/link/exchange",
        json=_body(trust, code, issued["challenge"], app_id="ZZZZZZZZZZ.com.example.other"),
    )
    assert answer.status_code == 403, answer.text
    assert answer.json()["code"] == "device_attest.refused"

    row = await _pending(owner_engine, code)
    assert row is not None
    assert row["token_hash"] is None and row["refresh_hash"] is None
    assert row["attestation"] is None
    # And the nonce came back with it, which is what lets the phone retry with a
    # build that can attest instead of needing a new QR.
    assert row["attest_challenge"] == issued["challenge"]


async def test_an_attestation_for_ANOTHER_challenge_is_refused(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """A replay of somebody else's attestation, through the real stack.

    The object is internally perfect; what it is not is made for the nonce WE
    issued for THIS code. That is the one thing tying an attestation to this act.
    """
    settings_of(app_attest_required=True, environment="stg")
    code = await _a_link_code(owner_engine, studio)
    issued = await _challenge(client, code)

    answer = await client.post(
        "/v1/link/exchange",
        json=_body(
            trust, code, issued["challenge"], nonce_challenge="llq_somebody-elses-challenge"
        ),
    )
    assert answer.status_code == 403
    assert answer.json()["code"] == "device_attest.refused"


async def test_the_challenge_is_ONE_TIME_through_the_real_routes(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """Two exchanges, one challenge. The second must not open.

    Migration 0122 spends the nonce in the same statement that reads it, so this
    holds by construction; it is asserted here because the property only exists
    end to end — a verifier cannot know whether its caller re-used the value.
    """
    settings_of(app_attest_required=True, environment="stg")
    code = await _a_link_code(owner_engine, studio)
    issued = await _challenge(client, code)
    body = _body(trust, code, issued["challenge"])

    first = await client.post("/v1/link/exchange", json=body)
    assert first.status_code == 200, first.text

    second = await client.post("/v1/link/exchange", json=body)
    assert second.status_code in {401, 403}
    assert second.json()["code"] in {"device_attest.refused", "device_link.code_refused"}


async def test_an_exchange_with_no_challenge_issued_is_refused(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """An attestation made for a nonce we never wrote down opens nothing.

    This is what stops a caller from choosing its own challenge: there is nothing
    to verify against until the server has issued one.
    """
    settings_of(app_attest_required=True, environment="stg")
    code = await _a_link_code(owner_engine, studio)

    answer = await client.post(
        "/v1/link/exchange", json=_body(trust, code, "llq_never-issued-by-us")
    )
    assert answer.status_code == 403
    assert answer.json()["code"] == "device_attest.refused"


async def test_a_development_build_is_refused_under_production_settings(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """`environment == "pro"` is the ONE place that refuses `appattestdevelop`.

    Everywhere else it is accepted on purpose: a dev client on a real phone is
    how this gets exercised, and what it fails to prove —that the binary came
    from the store— is only worth refusing where it matters.
    """
    settings_of(app_attest_required=True, environment="pro")
    code = await _a_link_code(owner_engine, studio)
    issued = await _challenge(client, code)

    answer = await client.post(
        "/v1/link/exchange",
        json=_body(trust, code, issued["challenge"], aaguid=app_attest.AAGUID_DEVELOPMENT),
    )
    assert answer.status_code == 403
    assert answer.json()["code"] == "device_attest.refused"


async def test_the_same_development_build_links_in_stg(
    client, owner_engine, studio, trust, settings_of
) -> None:
    settings_of(app_attest_required=True, environment="stg")
    code = await _a_link_code(owner_engine, studio)
    issued = await _challenge(client, code)

    answer = await client.post(
        "/v1/link/exchange",
        json=_body(trust, code, issued["challenge"], aaguid=app_attest.AAGUID_DEVELOPMENT),
    )
    assert answer.status_code == 200, answer.text


# ─────────────────────────────────────────────────────────────────────────────
# What a refusal says, and what it does not
# ─────────────────────────────────────────────────────────────────────────────


async def test_an_unknown_code_gets_the_EXCHANGES_sentence_from_the_challenge_route(
    client, settings_of
) -> None:
    """§1.2 does not stop applying because a route is new.

    Whoever tries codes at random must not learn which ones ever existed, so the
    challenge route refuses with `device_link.code_refused` — the same key, the
    same sentence — and the reason class goes to the log.
    """
    settings_of(app_attest_required=True, environment="stg")
    answer = await client.post("/v1/link/challenge", json={"code": f"aec_{uuid.uuid4().hex}"})
    assert answer.status_code == 401, answer.text
    assert answer.json()["code"] == "device_link.code_refused"


async def test_a_refusal_never_names_which_of_apples_checks_failed(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """One sentence for every way an attestation can fail.

    Which check failed —an untrusted chain, a nonce for somebody else, a
    development build in production— is exactly the taxonomy §1.2 spends this
    whole family not handing to a caller. It lives on `AttestationRefused.reason`
    and lands in the log.
    """
    settings_of(app_attest_required=True, environment="stg")
    sentences = set()
    for overrides in (
        {"app_id": "ZZZZZZZZZZ.com.example.other"},
        {"counter": 1},
        {"nonce_challenge": "llq_elsewhere"},
    ):
        code = await _a_link_code(owner_engine, studio)
        issued = await _challenge(client, code)
        answer = await client.post(
            "/v1/link/exchange",
            json=_body(trust, code, issued["challenge"], **overrides),
        )
        assert answer.status_code == 403
        sentences.add(answer.json()["detail"])
    assert len(sentences) == 1, sentences


async def test_the_refusal_is_served_in_the_language_the_phone_asked_for(
    client, owner_engine, studio, settings_of
) -> None:
    settings_of(app_attest_required=True, environment="stg")
    code = await _a_link_code(owner_engine, studio)
    answer = await client.post("/v1/link/exchange", json={"code": code, "locale": "en"})
    assert answer.status_code == 403
    assert "App Store" in answer.json()["detail"]
    assert "Instálala" not in answer.json()["detail"]


async def test_a_body_that_is_not_base64_is_a_refusal_and_not_a_500(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """`b64decode` drops unknown characters unless asked not to.

    Without `validate=True` a corrupted body would reach the verifier as a
    silently truncated object and come back reported as a broken chain — a
    refusal for the wrong reason, which is how a check stops meaning anything.
    """
    settings_of(app_attest_required=True, environment="stg")
    code = await _a_link_code(owner_engine, studio)
    await _challenge(client, code)
    answer = await client.post(
        "/v1/link/exchange",
        json={"code": code, "key_id": "!!!not base64!!!", "attestation": "!!!"},
    )
    assert answer.status_code == 403, answer.text
    assert answer.json()["code"] == "device_attest.refused"


async def test_the_attestation_is_stored_and_never_served_back(
    client, owner_engine, studio, trust, settings_of
) -> None:
    """No route in `/v1` returns the receipt, and none should: it names a device."""
    settings_of(app_attest_required=True, environment="stg")
    code = await _a_link_code(owner_engine, studio)
    issued = await _challenge(client, code)
    pair = (
        await client.post("/v1/link/exchange", json=_body(trust, code, issued["challenge"]))
    ).json()
    assert "attestation" not in pair

    listed = await client.get(
        "/v1/extension-tokens", headers={"Authorization": f"Bearer {pair['access_token']}"}
    )
    assert listed.status_code == 200, listed.text
    assert "attestation" not in listed.text
    assert "public_key_der" not in listed.text
