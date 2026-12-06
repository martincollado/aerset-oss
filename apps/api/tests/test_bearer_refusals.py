# SPDX-License-Identifier: AGPL-3.0-or-later
"""A refused credential leaves a line, costs a count, and stops being free.

Carriles **A1** and **A2** of `docs/decisiones/acceso-movil-dossier.md`, both
landed on 2026-09-10. What §2.10 of that dossier measured is the hole this file
closes: `_limitar_el_ritmo` is the LAST thing `current_principal` does and it
needs an identity to build a bucket with, so a bearer that does not resolve
raised before ever reaching it — no bucket by identity (there is none), no bucket
by IP (this API never sees one) and no global bucket, i.e. **the API could be
hammered with rubbish credentials for free**, and with nothing written down
afterwards to tell an attacker from noise.

Five properties are pinned here and every one of them is invisible from reading
either file on its own:

1. **The line exists, carries eight characters of the hash, and never the
   token.** Including under `censor_sensitive`, because a field named
   `token_prefix` would arrive as `<censurado>` and the line would be there
   saying nothing — which is the shape of failure this repository keeps paying
   for.
2. **The count goes AFTER the lookup.** A credential that works writes nothing
   into `rate_limit`'s failure buckets. This is the sonda for «el tope va DESPUÉS
   del 404»: move the hit above the lookup and this goes red.
3. **The gate goes BEFORE the lookup.** Once the platform bucket is spent, the
   next attempt does not reach `app_use_extension_token` at all — which is the
   entire point of capping a path whose per-attempt cost is an `UPDATE`.
4. **A refusal consumes nobody's quota.** `API_PER_USER` is untouched by the
   failing path, so a flood cannot exhaust a real person's rate.
5. **A `aex_` seeded into `auth._cache` is ignored** (carril A6). The property
   «el token de dispositivo no se cachea» is what gives this product immediate
   revocation, and until this it was held by the WRITER alone.

It needs the local stack and skips —never passes in silence— when the database is
not there. The buckets it creates are cleaned up by `conftest.py`, which removes
by difference whatever the session added.
"""

from __future__ import annotations

import os
import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio
import structlog
from fastapi import Response
from sqlalchemy import text
from starlette.requests import Request

from aerset_api import auth as auth_mod
from aerset_api.auth import (
    EXTENSION_TOKEN_PREFIX,
    Principal,
    _fingerprint,
    current_principal,
    hash_token,
    new_extension_token,
)
from aerset_api.ratelimit import RateExceeded
from aerset_domain.enums import MemberRole
from aerset_domain.errors import AuthenticationError
from aerset_domain.observability import censor_sensitive
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.rate_limits import (
    API_PER_USER,
    FAILED_BEARER_GLOBAL,
    FAILED_BEARER_PER_HASH,
)

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)
APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def owner_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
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
async def a_working_credential(owner_engine):
    """A real studio, a real person, a real membership and a live `aex_`.

    Real rows and not a double, for `test_extension_token_idle.py`'s reason: what
    is being asserted is what PostgreSQL does with the definer and the two joins,
    and a double would assert what the double was told to say.
    """
    suffix = uuid.uuid4().hex[:8]
    uid = f"u-refuse-{suffix}"
    tenant = f"t-refuse-{suffix}"
    token = new_extension_token()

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
                "INSERT INTO extension_tokens "
                "(tenant_id, user_id, token_hash, name, created_at, updated_at) "
                "VALUES (:t, :u, :h, 'prueba', now(), now())"
            ),
            {"t": tenant, "u": uid, "h": hash_token(token)},
        )

    yield SimpleNamespace(token=token, user_id=uid, tenant_id=tenant)

    async with owner_engine.begin() as conn:
        await conn.execute(text("DELETE FROM extension_tokens WHERE user_id = :u"), {"u": uid})
        await conn.execute(text('DELETE FROM "member" WHERE "userId" = :u'), {"u": uid})
        await conn.execute(text("DELETE FROM organization WHERE id = :t"), {"t": tenant})
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": uid})


@pytest.fixture(autouse=True)
def a_clean_process():
    """The in-process state this door carries, reset around every test.

    Two things: the session cache —which A6 seeds on purpose— and the memo of the
    platform flood, which is per replica and would otherwise leak a refusal from
    one test into the next one's first attempt.
    """
    auth_mod._cache.clear()
    auth_mod._bearer_flood_until = 0.0
    yield
    auth_mod._cache.clear()
    auth_mod._bearer_flood_until = 0.0


def _request(factory, token: str | None) -> Request:
    headers = [(b"authorization", f"Bearer {token}".encode())] if token is not None else []
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/v1/tenant",
            "headers": headers,
            "app": SimpleNamespace(state=SimpleNamespace(session_factory=factory)),
        }
    )


async def _bucket_count(factory, bucket: str) -> int | None:
    async with factory() as session:
        return (
            await session.execute(
                text("SELECT count FROM rate_limit WHERE bucket = :b"), {"b": bucket}
            )
        ).scalar_one_or_none()


def _per_hash_bucket(token: str) -> str:
    return f"{FAILED_BEARER_PER_HASH.prefix}{_fingerprint(token)}"


class TestTheRefusedCredentialLeavesALine:
    """Carril A1. Without it, A2's number can never stop being a guess."""

    async def test_it_writes_one_warning_with_eight_characters_of_the_hash(self, factory) -> None:
        token = new_extension_token()
        async with factory() as session:
            with structlog.testing.capture_logs() as lines, pytest.raises(AuthenticationError):
                await current_principal(_request(factory, token), Response(), session)

        refusals = [line for line in lines if line.get("event") == "bearer_refused"]
        assert len(refusals) == 1, "one line per refusal, no more and no fewer"
        line = refusals[0]
        assert line["log_level"] == "warning"
        # `device-credential` is RETIRED since migration 0120: the door now says
        # WHICH of the five, and an unknown hash is `device-invalid` — which is
        # the reason carril A1 wrote down as its own limitation and B1 paid.
        assert line["reason"] == "device-invalid"
        assert line["fingerprint"] == hash_token(token)[:8]

    async def test_the_line_carries_neither_the_token_nor_the_whole_hash(self, factory) -> None:
        """The two things it may not be, and the second one is the subtle one.

        The full sha256 IS the stored column, so a log line carrying it could be
        matched against a leaked `extension_tokens`. Eight characters name one
        string among a studio's handful and are useless for anything else — the
        same argument `flight_share._fingerprint` writes for the 404 of a shared
        replay.
        """
        token = new_extension_token()
        async with factory() as session:
            with structlog.testing.capture_logs() as lines, pytest.raises(AuthenticationError):
                await current_principal(_request(factory, token), Response(), session)

        written = str([line for line in lines if line.get("event") == "bearer_refused"])
        assert token not in written
        assert token.removeprefix(EXTENSION_TOKEN_PREFIX) not in written
        assert hash_token(token) not in written

    async def test_the_field_names_survive_the_redaction(self, factory) -> None:
        """The probe for the trap this line would fall into silently.

        `censor_sensitive` replaces the value of every field whose name contains
        `token`, `credential`, `secret`… by `<censurado>`, and it is a SUBSTRING
        match. A field called `token_prefix` or `credential_hash` would therefore
        arrive redacted and the line would be present, well-formed and empty of
        the one datum it exists to carry — a failure with no error anywhere.

        Both directions are checked, because a scan that only proves the good
        case proves nothing: the same processor is fed a field named the wrong
        way and has to redact it.
        """
        token = new_extension_token()
        async with factory() as session:
            with structlog.testing.capture_logs() as lines, pytest.raises(AuthenticationError):
                await current_principal(_request(factory, token), Response(), session)
        line = next(line for line in lines if line.get("event") == "bearer_refused")

        censored = censor_sensitive(None, "warning", dict(line))
        assert censored["fingerprint"] == hash_token(token)[:8], (
            "the fingerprint is being redacted: the field has been renamed to "
            "something that sounds like a credential"
        )
        assert censored["reason"] == "device-invalid"
        assert censor_sensitive(None, "warning", {"token_prefix": "abc"})["token_prefix"] != "abc"

    async def test_a_bearer_that_is_not_a_device_credential_gets_its_own_class(
        self, factory
    ) -> None:
        """A session that does not resolve is a different event, and says so.

        It matters for reading the log: a cookie that ran out is somebody whose
        browser has to sign in again, and a `aex_` that does not resolve is a
        credential living on a machine somewhere. Grouping them would make the
        first one bury the second.
        """
        async with factory() as session:
            with structlog.testing.capture_logs() as lines, pytest.raises(AuthenticationError):
                await current_principal(
                    _request(factory, "not-a-device-token"), Response(), session
                )
        assert [line["reason"] for line in lines if line.get("event") == "bearer_refused"] == [
            "session"
        ]

    async def test_a_request_with_no_bearer_at_all_is_its_own_class_too(self, factory) -> None:
        async with factory() as session:
            with structlog.testing.capture_logs() as lines, pytest.raises(AuthenticationError):
                await current_principal(_request(factory, None), Response(), session)
        line = next(line for line in lines if line.get("event") == "bearer_refused")
        assert line["reason"] == "missing-bearer"
        # There is nothing to fingerprint, and the constant that says so groups by
        # itself instead of pretending to name a credential nobody presented.
        assert line["fingerprint"] == _fingerprint("")


class TestTheCountGoesAfterTheLookup:
    """«El tope va DESPUÉS del 404», and here it is the whole design.

    The limiter is a write. Charging the branch that SUCCEEDS would put the work
    the cap exists to remove on the path of every working phone, and it would
    also make the number meaningless: a bucket that counts successes cannot be
    read as «how much is being guessed».
    """

    async def test_a_credential_that_works_writes_nothing_into_the_failure_buckets(
        self, factory, a_working_credential
    ) -> None:
        """THE SONDA of this file. Move the hit above the lookup and it goes red."""
        before = await _bucket_count(factory, FAILED_BEARER_GLOBAL.prefix)

        async with factory() as session:
            principal = await current_principal(
                _request(factory, a_working_credential.token), Response(), session
            )
        assert principal.tenant_id == a_working_credential.tenant_id

        assert await _bucket_count(factory, _per_hash_bucket(a_working_credential.token)) is None, (
            "a working credential has been charged for working"
        )
        assert await _bucket_count(factory, FAILED_BEARER_GLOBAL.prefix) == before, (
            "the platform's failure budget moved on a request that did not fail"
        )

    async def test_a_refusal_counts_exactly_once_in_each_bucket(self, factory) -> None:
        token = new_extension_token()
        before = await _bucket_count(factory, FAILED_BEARER_GLOBAL.prefix) or 0

        async with factory() as session:
            with pytest.raises(AuthenticationError):
                await current_principal(_request(factory, token), Response(), session)

        assert await _bucket_count(factory, _per_hash_bucket(token)) == 1
        assert await _bucket_count(factory, FAILED_BEARER_GLOBAL.prefix) == before + 1

    async def test_the_bucket_is_named_by_the_same_eight_characters_as_the_line(
        self, factory
    ) -> None:
        """One string names the refusal in the log and the bucket in the table.

        It is what makes a 429 traceable to the lines that caused it without ever
        writing the credential anywhere, and it is why the bucket is not the whole
        hash: `note_excess` already writes a bucket's prefix, and the day somebody
        widens that, a bucket that was the hash would be the stored column in a
        log line.
        """
        token = new_extension_token()
        async with factory() as session:
            with structlog.testing.capture_logs() as lines, pytest.raises(AuthenticationError):
                await current_principal(_request(factory, token), Response(), session)
        line = next(line for line in lines if line.get("event") == "bearer_refused")
        assert _per_hash_bucket(token).endswith(line["fingerprint"])
        assert await _bucket_count(factory, _per_hash_bucket(token)) == 1

    async def test_a_refusal_does_not_spend_anybody_s_general_quota(self, factory) -> None:
        """`API_PER_USER` is untouched by the failing path.

        It has to be: the general cap is per USER, and a refused credential has no
        user — the only bucket it could land in is somebody else's. A flood that
        could exhaust a real person's rate would be a denial of service delivered
        through the rate limiter.
        """
        token = new_extension_token()
        async with factory() as session:
            with pytest.raises(AuthenticationError):
                await current_principal(_request(factory, token), Response(), session)

        async with factory() as session:
            spent = (
                await session.execute(
                    text("SELECT count(*) FROM rate_limit WHERE bucket LIKE :p"),
                    {"p": f"{API_PER_USER.prefix}%{_fingerprint(token)}%"},
                )
            ).scalar_one()
        assert spent == 0


class TestTheGateGoesBeforeTheLookup:
    """The other half, and the asymmetry that makes this cap worth having.

    Every other limit in the registry is consulted after the cheap refusal. Here
    the branch being protected is one `app_use_extension_token`, i.e. an `UPDATE
    … WHERE token_hash = …`, so a cap that only counted afterwards would notice a
    flood and go on paying for it.
    """

    async def test_once_the_platform_budget_is_spent_the_database_is_not_touched(
        self, factory, monkeypatch
    ) -> None:
        exploded: list[str] = []

        async def _must_not_run(*args, **kwargs):  # pragma: no cover - the assertion is the list
            exploded.append("the lookup ran past the gate")
            raise AssertionError("the lookup ran past the gate")

        monkeypatch.setattr(auth_mod, "_resolve_extension_token", _must_not_run)
        # The memo is what the semaphore leaves behind when the platform bucket
        # goes over; it is armed here by hand rather than by sending 121 refusals,
        # because what is under test is the ORDER and not the arithmetic — the
        # arithmetic is `test_rate_limit_api.py`'s.
        auth_mod._bearer_flood_until = auth_mod.time.monotonic() + 30

        async with factory() as session:
            with pytest.raises(RateExceeded) as refused:
                await current_principal(
                    _request(factory, new_extension_token()), Response(), session
                )

        assert not exploded
        assert refused.value.status_code == 429
        assert 1 <= refused.value.retry_after <= FAILED_BEARER_GLOBAL.window_s

    async def test_the_429_says_it_is_neither_a_fault_of_yours_nor_a_plan(self, factory) -> None:
        """A cap communicated as a fault reads as a broken product — the fifth
        time in this repository — and this one has a second way of lying: told as
        «tu credencial no vale» it would say to a phone caught in a flood exactly
        what §1.2 spends the whole door not saying.
        """
        auth_mod._bearer_flood_until = auth_mod.time.monotonic() + 5
        async with factory() as session:
            with pytest.raises(RateExceeded) as refused:
                await current_principal(
                    _request(factory, new_extension_token()), Response(), session
                )

        message = str(refused.value).lower()
        assert "no es un fallo de la tuya" in message
        assert "tope de tu plan" in message
        assert refused.value.headers["Retry-After"] == str(refused.value.retry_after)
        assert not hasattr(refused.value, "upgradable")

    async def test_a_good_credential_still_gets_through_when_the_budget_is_not_spent(
        self, factory, a_working_credential
    ) -> None:
        """The gate is not a switch somebody left on.

        It exists in the same file as the memo, and a memo that never expires
        would lock the phones out for good with nothing on screen to say why.
        """
        auth_mod._bearer_flood_until = 0.0
        async with factory() as session:
            principal = await current_principal(
                _request(factory, a_working_credential.token), Response(), session
            )
        assert principal.role is MemberRole.OWNER


class TestTheCacheNeverServesADeviceCredential:
    """Carril A6. The property is «el `aex_` no se cachea» and it is what buys
    immediate revocation — the one thing this design does BETTER than the
    fifteen-minute access token a migration to OAuth would bring.

    Until 2026-09-10 it was held by the writer alone: only the Better Auth branch
    writes to `_cache`, and a `aex_` cannot reach it because the branch above
    matches the prefix first. True, and in the wrong place — the read happens
    BEFORE the branch that discriminates, so an `elif` reordered would serve a
    device credential out of memory and revocation would quietly start taking up
    to five minutes, with no error anywhere.
    """

    async def test_a_seeded_device_credential_is_ignored_and_the_door_still_refuses(
        self, factory
    ) -> None:
        token = new_extension_token()
        planted = Principal(
            user_id="u-plantado",
            email="plantado@example.test",
            tenant_id="t-plantado",
            role=MemberRole.OWNER,
        )
        auth_mod._cache[token] = (planted, auth_mod.time.monotonic() + 300)

        async with factory() as session:
            with pytest.raises(AuthenticationError):
                await current_principal(_request(factory, token), Response(), session)

        assert auth_mod._cache_get(token) is None

    async def test_the_writer_refuses_it_too(self) -> None:
        """Both halves, so neither is the only one.

        The dossier asked for the reader, because that is where the property was
        missing. The writer is asserted beside it so that «a `aex_` never enters
        this dictionary» stops depending on the order of two branches.
        """
        token = new_extension_token()
        auth_mod._cache_put(token, Principal("u", "u@example.test", "t", MemberRole.MEMBER), 300)
        assert token not in auth_mod._cache

    async def test_a_session_token_is_still_cached(self) -> None:
        """The other direction, which is what stops the guard being a deletion.

        Without this, removing the cache altogether would pass every test above —
        and put the two-table join back on the hot path of every studio request.
        """
        principal = Principal("u", "u@example.test", "t", MemberRole.MEMBER)
        auth_mod._cache_put("una-sesion-de-better-auth", principal, 300)
        assert auth_mod._cache_get("una-sesion-de-better-auth") is principal
