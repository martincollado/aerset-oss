# SPDX-License-Identifier: AGPL-3.0-or-later
"""Meta's data deletion callback, and what it can claim (issue #228).

Tested **through the real ASGI stack and with the `aerset_app` role**, which is
the one that serves in production, and against a real PostgreSQL: half of what
has to be asserted here is which rows are left afterwards, and a database double
would answer whatever we had taught it to answer.

## What it pins, and why each thing would raise no error at all if undone

1. **With no secret the endpoint DOES NOT EXIST.** It is the only thing that
   separates this endpoint from a delete-accounts button published on the
   internet, and its absence does not fail on its own: a deployment without
   `META_CLIENT_SECRET` would go on answering.
2. **The signature is checked over the payload EXACTLY AS IT TRAVELS.** Base64 is
   not canonical, so verifying over the decoded form opens a gap between what was
   signed and what is read — and that gap has no symptom.
3. **A Meta identifier we do not know is NOT an error**, it is the normal case.
   Answering 4xx there would confirm to whoever asks that that identifier is not
   here.
4. **Meta as the only credential → the whole account is deleted**, through the
   same `app_delete_account()` that `DELETE /v1/account` presses. It is what makes
   the sentence on the status page true.
5. **With another live credential → ONLY the `account` row is deleted.** The
   account stays. This is what stops a webhook from destroying somebody's studio
   —with more people's work inside— over a checkbox ticked on Facebook.
6. **The confirmation code is DETERMINISTIC.** Without it, a retry from Meta would
   look like a second request and nobody could recompute it while handling a
   complaint.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
Skips (never silently passes) when it cannot reach it.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.routes.meta import PROVIDER_ID, confirmation_code_for
from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

SECRET = "un-app-secret-de-prueba"

pytestmark = pytest.mark.asyncio


def signed(payload: dict[str, object], secret: str = SECRET) -> str:
    """A `signed_request` with the EXACT shape Meta sends.

    Base64url **without padding** in both halves, and the HMAC computed over the
    payload's base64url string and not over the JSON: it is what Meta documents
    and it is what makes this test count as proof of the verification.
    """
    raw = json.dumps(payload).encode()
    payload_b64 = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    signature = hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).digest()
    return f"{base64.urlsafe_b64encode(signature).decode().rstrip('=')}.{payload_b64}"


def envelope(meta_user_id: str) -> dict[str, object]:
    return {
        "algorithm": "HMAC-SHA256",
        "issued_at": 1791836800,
        "user_id": meta_user_id,
    }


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
async def scenario(owner):
    """Two people, and the difference between them is what decides the outcome.

    - **Sola** signed in with Meta only: one row in `account`, Meta's `providerId`.
      Her account is Meta-born from top to bottom.
    - **Doble** signed in with Google first and linked Meta afterwards: two rows.
      Her account existed before Meta.

    Each with her own sole-member organization, because that is what `app_delete_
    account()` takes away and what makes the difference observable.
    """
    s = uuid.uuid4().hex[:10]
    ids = {
        "org_sola": f"org-sola-{s}",
        "org_doble": f"org-doble-{s}",
        "sola": f"u-sola-{s}",
        "doble": f"u-doble-{s}",
        "meta_sola": f"metaid-sola-{s}",
        "meta_doble": f"metaid-doble-{s}",
        "meta_desconocido": f"metaid-nadie-{s}",
    }
    async with owner.begin() as conn:
        for org, who in (("org_sola", "sola"), ("org_doble", "doble")):
            await conn.execute(
                text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
                {"id": ids[org]},
            )
            # `tenant_settings` carries FORCE RLS and this connection is the
            # owner's: locally it does not show (superuser), it is set so that
            # this file runs against a database built like production's.
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": ids[org]}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings (tenant_id, plan) VALUES (:t, 'FREE')"),
                {"t": ids[org]},
            )
            await conn.execute(
                text(
                    'INSERT INTO "user" (id, name, email, "emailVerified") '
                    "VALUES (:id, :id, :email, true)"
                ),
                {"id": ids[who], "email": f"{ids[who]}@ejemplo.test"},
            )
            await conn.execute(
                text(
                    'INSERT INTO "member" (id, "organizationId", "userId", role) '
                    "VALUES (:id, :org, :user, 'owner')"
                ),
                {"id": f"m-{who}-{s}", "org": ids[org], "user": ids[who]},
            )
        await conn.execute(
            text(
                'INSERT INTO account (id, "accountId", "providerId", "userId") '
                "VALUES (:id, :aid, :p, :u)"
            ),
            {"id": f"acc-sola-{s}", "aid": ids["meta_sola"], "p": PROVIDER_ID, "u": ids["sola"]},
        )
        for suffix, provider, account_id in (
            ("google", "google", f"googleid-{s}"),
            ("meta", PROVIDER_ID, ids["meta_doble"]),
        ):
            await conn.execute(
                text(
                    'INSERT INTO account (id, "accountId", "providerId", "userId") '
                    "VALUES (:id, :aid, :p, :u)"
                ),
                {
                    "id": f"acc-doble-{suffix}-{s}",
                    "aid": account_id,
                    "p": provider,
                    "u": ids["doble"],
                },
            )
    yield ids
    async with owner.begin() as conn:
        for org in ("org_sola", "org_doble"):
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": ids[org]}
            )
            await conn.execute(
                text("DELETE FROM tenant_settings WHERE tenant_id = :o"), {"o": ids[org]}
            )
        await conn.execute(
            text('DELETE FROM "user" WHERE id IN (:a, :b)'), {"a": ids["sola"], "b": ids["doble"]}
        )
        await conn.execute(
            text('DELETE FROM "organization" WHERE id IN (:a, :b)'),
            {"a": ids["org_sola"], "b": ids["org_doble"]},
        )


def _client(secret: str = SECRET):
    """The real ASGI stack, with Meta's secret set.

    `DEV_AUTH_BYPASS` is not turned on: this route carries no principal and
    turning it on would test the shortcut instead of the endpoint.
    """
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    os.environ["META_CLIENT_SECRET"] = secret
    os.environ["ENVIRONMENT"] = "local"
    return TestClient(app), get_settings


async def _account_exists(owner, user_id: str) -> bool:
    async with owner.connect() as conn:
        row = await conn.execute(text('SELECT 1 FROM "user" WHERE id = :u'), {"u": user_id})
        return row.first() is not None


async def _credentials(owner, user_id: str) -> list[str]:
    async with owner.connect() as conn:
        rows = await conn.execute(
            text('SELECT "providerId" FROM account WHERE "userId" = :u ORDER BY 1'),
            {"u": user_id},
        )
        return [f[0] for f in rows]


class TestTheDoor:
    async def test_with_no_secret_the_endpoint_does_not_exist(self, scenario):
        """404 and not 503: with no secret there is no signature to check, so this
        is not «come back later», it is that it is not published."""
        client, cache = _client(secret="")
        try:
            with client as c:
                r = c.post(
                    "/v1/meta/data-deletion",
                    data={"signed_request": signed(envelope(scenario["meta_sola"]))},
                )
            assert r.status_code == 404
        finally:
            cache.cache_clear()

    async def test_a_signature_that_does_not_match_is_refused(self, scenario):
        client, cache = _client()
        try:
            with client as c:
                r = c.post(
                    "/v1/meta/data-deletion",
                    data={
                        "signed_request": signed(
                            envelope(scenario["meta_sola"]), secret="otro-secreto"
                        )
                    },
                )
            assert r.status_code == 400
        finally:
            cache.cache_clear()

    async def test_a_tampered_payload_does_not_get_through(self, scenario, owner):
        """A good signature with ANOTHER payload is not valid.

        This is the whole attack: without it, anybody who has seen a legitimate
        `signed_request` could ask for anybody's deletion. What this test does
        NOT demonstrate —and that is why it is said— is canonicity: that the
        signature be checked over the base64url string exactly as it travels, and
        not over the re-serialised JSON, rests on reading
        `signed_request_payload`, where it is written down and argued.
        """
        good = signed(envelope("otro-cualquiera"))
        signature = good.split(".")[0]
        other_payload = (
            base64.urlsafe_b64encode(json.dumps(envelope(scenario["meta_sola"])).encode())
            .decode()
            .rstrip("=")
        )
        client, cache = _client()
        try:
            with client as c:
                r = c.post(
                    "/v1/meta/data-deletion",
                    data={"signed_request": f"{signature}.{other_payload}"},
                )
            assert r.status_code == 400
        finally:
            cache.cache_clear()
        assert await _account_exists(owner, scenario["sola"])

    async def test_the_algorithm_is_chosen_by_the_sender_so_it_is_checked(self, scenario):
        """`algorithm` is a field of the PAYLOAD, so whoever sends it writes it.

        Accepting any value would let the message itself say what it is validated
        with. This one's signature is correct; what is not is the field.
        """
        payload = envelope(scenario["meta_sola"])
        payload["algorithm"] = "NONE"
        client, cache = _client()
        try:
            with client as c:
                r = c.post("/v1/meta/data-deletion", data={"signed_request": signed(payload)})
            assert r.status_code == 400
        finally:
            cache.cache_clear()


class TestWhatItCanClaim:
    async def test_an_identifier_we_do_not_know_is_acknowledged_without_error(self, scenario):
        """It is the most normal case and it is NOT a failure.

        A 404 here would also be an oracle: it would confirm to whoever asks that
        that Meta identifier has no account with us.
        """
        client, cache = _client()
        try:
            with client as c:
                r = c.post(
                    "/v1/meta/data-deletion",
                    data={"signed_request": signed(envelope(scenario["meta_desconocido"]))},
                )
            assert r.status_code == 200
            body = r.json()
            assert set(body) == {"url", "confirmation_code"}
            assert body["confirmation_code"] == confirmation_code_for(
                scenario["meta_desconocido"], SECRET
            )
            assert body["confirmation_code"] in body["url"]
        finally:
            cache.cache_clear()

    async def test_the_code_is_the_same_when_meta_retries(self, scenario):
        """Deterministic on purpose: a retry cannot look like a second request,
        and whoever handles a complaint has to be able to recompute it without a
        table storing the identifier of the person who asked to leave."""
        first = confirmation_code_for(scenario["meta_desconocido"], SECRET)
        second = confirmation_code_for(scenario["meta_desconocido"], SECRET)
        assert first == second
        assert first != confirmation_code_for(scenario["meta_sola"], SECRET)
        # And it depends on the secret: without that anybody could guess it.
        assert first != confirmation_code_for(scenario["meta_desconocido"], "otro")


class TestWhatGetsDeleted:
    async def test_meta_as_the_only_credential_takes_the_whole_account(self, scenario, owner):
        """The account was born of Meta, so it is Meta data from top to bottom.

        And it goes through `app_delete_account()`, the real deletion: there is no
        second implementation that could disagree with the one a person presses
        from their settings.
        """
        client, cache = _client()
        try:
            with client as c:
                r = c.post(
                    "/v1/meta/data-deletion",
                    data={"signed_request": signed(envelope(scenario["meta_sola"]))},
                )
            assert r.status_code == 200
        finally:
            cache.cache_clear()
        assert not await _account_exists(owner, scenario["sola"])

    async def test_with_another_credential_it_only_unlinks(self, scenario, owner):
        """What is Meta's is the `account` row and nothing else.

        The account existed before Meta and inside it there may be work by more
        people from the studio: destroying it from a webhook over a checkbox
        ticked on Facebook would be deleting other people's things. It is checked
        from both sides —the person is still there, and the Meta row is gone—,
        because with the first alone the test would pass having deleted nothing.
        """
        client, cache = _client()
        try:
            with client as c:
                r = c.post(
                    "/v1/meta/data-deletion",
                    data={"signed_request": signed(envelope(scenario["meta_doble"]))},
                )
            assert r.status_code == 200
        finally:
            cache.cache_clear()
        assert await _account_exists(owner, scenario["doble"])
        assert await _credentials(owner, scenario["doble"]) == ["google"]

    async def test_a_refused_deletion_still_answers_200(self, scenario, owner):
        """When `app_delete_account()` refuses, Meta still gets its 200.

        The brake most likely to fire on this path is `sole_owner_with_members`:
        the Meta-born account is the SOLE owner of a studio that has more people
        in it, and deleting it from a webhook would take away work that is not
        hers. That brake is NOT fixed by retrying —it needs a person to name
        another owner— so a 5xx would only turn Meta's retry into an eternal
        queue with no warning. The route swallows the refusal, logs it at ERROR,
        and answers 200 with the confirmation code; the status page carries the
        justification, which is exactly what Meta asks for on a refusal.

        `sola` is Meta-only and owns `org_sola`; adding a second member is what
        makes her a sole owner of a SHARED org, the same setup
        `test_account_deletion.py::test_refuses_when_sole_owner_of_a_shared_org`
        uses to trip the brake. Both sides are asserted —the 200, and that
        NOTHING was deleted— because the 200 alone would also pass if the account
        had in fact been destroyed.
        """
        socio = f"{scenario['sola']}-socio"
        async with owner.begin() as conn:
            await conn.execute(
                text(
                    'INSERT INTO "user" (id, name, email, "emailVerified") '
                    "VALUES (:id, :id, :email, true)"
                ),
                {"id": socio, "email": f"{socio}@ejemplo.test"},
            )
            await conn.execute(
                text(
                    'INSERT INTO "member" (id, "organizationId", "userId", role) '
                    "VALUES (:id, :org, :user, 'member')"
                ),
                {"id": f"m-{socio}", "org": scenario["org_sola"], "user": socio},
            )
        try:
            client, cache = _client()
            try:
                with client as c:
                    r = c.post(
                        "/v1/meta/data-deletion",
                        data={"signed_request": signed(envelope(scenario["meta_sola"]))},
                    )
                assert r.status_code == 200
                body = r.json()
                assert set(body) == {"url", "confirmation_code"}
                assert body["confirmation_code"] == confirmation_code_for(
                    scenario["meta_sola"], SECRET
                )
            finally:
                cache.cache_clear()
            # The refusal deleted NOTHING: the account and its Meta credential
            # both survive.
            assert await _account_exists(owner, scenario["sola"])
            assert await _credentials(owner, scenario["sola"]) == [PROVIDER_ID]
        finally:
            # Clean our own additions before the scenario teardown removes the
            # org: the extra member would otherwise block deleting it.
            async with owner.begin() as conn:
                await conn.execute(text('DELETE FROM "member" WHERE id = :m'), {"m": f"m-{socio}"})
                await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": socio})


class TestThePublishedRouteCarriesACap:
    """The wave-50 finding: public, and until #237 unlimited.

    It is NOT exploitable — the signature is what nobody without the App Secret
    can forge — and it was unlimited all the same. What is pinned here is the
    property, not the number: the number lives in `rate_limits.WEBHOOK_META`
    with what it was chosen against, and this file reads it from there so that
    lowering it does not need two edits.

    Both halves are asserted, and the second is the one that would rot quietly:

    1. past the cap it CUTS with a 429 that is not a 402 (there is nothing to
       buy, one has to wait);
    2. and the cap sits AFTER the 404, so an environment with no
       `META_CLIENT_SECRET` spends no counter — the limiter is a database write
       of its own, so capping the branch that costs nothing would add the very
       work it exists to avoid.
    """

    @pytest_asyncio.fixture
    async def clean_bucket(self, owner):
        """As the OWNER, because migration 0098 took `DELETE` off the app role.

        Before and after: a bucket left over from another test in the same window
        would make this one either pass or fail for the wrong reason.
        """
        from aerset_domain.rate_limits import WEBHOOK_META

        async def wipe():
            async with owner.begin() as conn:
                await conn.execute(
                    text("DELETE FROM rate_limit WHERE bucket = :b"), {"b": WEBHOOK_META.prefix}
                )

        await wipe()
        yield
        await wipe()

    async def _hits(self, owner) -> int:
        from aerset_domain.rate_limits import WEBHOOK_META

        async with owner.connect() as conn:
            row = await conn.execute(
                text("SELECT count FROM rate_limit WHERE bucket = :b"),
                {"b": WEBHOOK_META.prefix},
            )
            first = row.first()
        return int(first[0]) if first else 0

    async def test_it_cuts_past_the_cap_and_the_429_is_not_a_402(
        self, scenario, owner, clean_bucket
    ):
        from aerset_domain.rate_limits import WEBHOOK_META

        client, cache = _client()
        try:
            with client as c:
                # An identifier nobody knows, which is the NORMAL case (200) and
                # the cheapest one: what is being counted is deliveries, not
                # deletions, so nothing of the scenario is destroyed here.
                body = {"signed_request": signed(envelope(scenario["meta_desconocido"]))}
                last = None
                for _ in range(WEBHOOK_META.limit):
                    last = c.post("/v1/meta/data-deletion", data=body)
                assert last is not None and last.status_code == 200, last.text
                over = c.post("/v1/meta/data-deletion", data=body)
            assert over.status_code == 429, over.text
            assert over.headers.get("retry-after"), "a 429 with no Retry-After is a dead end"
            # A cap is not a quota: nothing to buy, nowhere to upgrade.
            assert "upgradable" not in over.text
            assert "/precios" not in over.text
        finally:
            cache.cache_clear()

    async def test_an_unconfigured_endpoint_spends_no_counter(self, scenario, owner, clean_bucket):
        """The order of the two checks, asserted rather than described.

        With the cap placed before the 404, this count would be 3 and a flood at
        an endpoint that does not exist would pay for the write it is supposed to
        save.
        """
        client, cache = _client(secret="")
        try:
            with client as c:
                for _ in range(3):
                    r = c.post(
                        "/v1/meta/data-deletion",
                        data={"signed_request": signed(envelope(scenario["meta_sola"]))},
                    )
                    assert r.status_code == 404
        finally:
            cache.cache_clear()
        assert await self._hits(owner) == 0, (
            "the cap ran before the 404: an endpoint that does not exist in this "
            "environment is now paying a database write per request"
        )
