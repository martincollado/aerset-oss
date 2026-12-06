# SPDX-License-Identifier: AGPL-3.0-or-later
"""Team invitations, against the real database (issue #60).

Two halves and both run against PostgreSQL, not against a double:

  1. **The mail route** (`/v1/tenant/invitations/{id}/mail`). What has to be
     checked is the FRONTIER —an invitation of another studio does not exist for
     this one— and that the response says which backend it went out through,
     which is what keeps the screen from announcing a mail that in stg nobody
     sends. It goes through the real ASGI stack, with the `aerset_app` role,
     because one of the ways to fail here is a `permission denied for table
     invitation`: `invitation` was born in 0001 and its privileges came out of
     that `GRANT ON ALL TABLES`, i.e. out of a SNAPSHOT — exactly what 0026
     documents as the trap that left eleven tables with no privileges for weeks.
     A Python double would not see that.

  2. **The closed beta gate**, which decides whether whoever receives the
     invitation can even create an account. That query lives in TypeScript
     (`apps/web/src/lib/invites.ts`) because signup is resolved by the Node
     process, so here it is READ from the tree and run as is. It is not a copy:
     if somebody changes the SQL of that file, this runs the new one. Same
     discipline as `test_plan_limits_web.py` and `test_platform_hosts.py`, one
     floor down: there values are compared, here the statement is run.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
Skipped (never silently passed) when unreachable.
"""

from __future__ import annotations

import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: The tenant the development shortcut maps to, and the one `seed.py` seeds.
DEV_TENANT = "dev-tenant"
DEV_USER = "dev-user"

REPO = Path(__file__).resolve().parents[3]
INVITES_TS = REPO / "apps" / "web" / "src" / "lib" / "invites.ts"
INVITATIONS_TS = REPO / "apps" / "web" / "src" / "lib" / "invitaciones.ts"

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
async def scenario(owner):
    """Somebody else's studio, an account and four of the invitations that get
    looked at.

    It is seeded with the OWNER role because that is who writes these tables in
    production: `invitation`, `member` and `organization` belong to Better Auth,
    which connects with `AUTH_DATABASE_URL`.
    """
    suffix = uuid.uuid4().hex[:10]
    data = {
        "ajena": f"org-ajena-{suffix}",
        "fuera": f"fuera-{suffix}@ejemplo.test",
        "dentro": f"dentro-{suffix}@ejemplo.test",
        "viva": f"inv-viva-{suffix}",
        "caducada": f"inv-caducada-{suffix}",
        "ajena_id": f"inv-ajena-{suffix}",
        "aceptada": f"inv-aceptada-{suffix}",
        "usuario": f"u-{suffix}",
        "miembro": f"m-{suffix}",
        # A real session of the second member, to test the doors by ROLE with a
        # principal the API resolves through its normal path.
        "sesion": f"s-{suffix}",
        "token": f"tok-{suffix}",
    }
    now = datetime.now(tz=UTC)
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
            {"id": data["ajena"]},
        )
        # Whoever already got in: they were invited and are still a member of the
        # other studio.
        await conn.execute(
            text('INSERT INTO "user" (id, name, email) VALUES (:id, :id, :email)'),
            {"id": data["usuario"], "email": data["dentro"]},
        )
        await conn.execute(
            text(
                'INSERT INTO "member" (id, "organizationId", "userId", role) '
                "VALUES (:id, :org, :user, 'member')"
            ),
            {"id": data["miembro"], "org": data["ajena"], "user": data["usuario"]},
        )
        await conn.execute(
            text(
                'INSERT INTO "session" (id, "expiresAt", token, "userId", "activeOrganizationId") '
                "VALUES (:id, now() + interval '1 day', :token, :user, :org)"
            ),
            {
                "id": data["sesion"],
                "token": data["token"],
                "user": data["usuario"],
                "org": data["ajena"],
            },
        )
        for id_, org, email, status, vence in (
            (data["viva"], DEV_TENANT, data["fuera"], "pending", now + timedelta(days=2)),
            (data["caducada"], DEV_TENANT, data["fuera"], "pending", now - timedelta(days=1)),
            (data["ajena_id"], data["ajena"], data["fuera"], "pending", now + timedelta(2)),
            (data["aceptada"], data["ajena"], data["dentro"], "accepted", now - timedelta(9)),
        ):
            await conn.execute(
                text(
                    'INSERT INTO invitation (id, "organizationId", email, role, status, '
                    '"expiresAt", "inviterId") '
                    "VALUES (:id, :org, :email, 'member', :estado, :vence, :inviter)"
                ),
                {
                    "id": id_,
                    "org": org,
                    "email": email,
                    "estado": status,
                    "vence": vence,
                    "inviter": DEV_USER,
                },
            )
    yield data
    async with owner.begin() as conn:
        await conn.execute(
            text('DELETE FROM invitation WHERE "organizationId" IN (:a, :b)'),
            {"a": DEV_TENANT, "b": data["ajena"]},
        )
        await conn.execute(
            text('DELETE FROM "member" WHERE "organizationId" = :o'), {"o": data["ajena"]}
        )
        await conn.execute(text('DELETE FROM "session" WHERE id = :s'), {"s": data["sesion"]})
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": data["usuario"]})
        await conn.execute(text('DELETE FROM "organization" WHERE id = :o'), {"o": data["ajena"]})


def _client():
    """The real ASGI stack with the development shortcut switched on.

    `dev_auth_bypass_active` ALSO requires `environment == "local"`, so both are
    set: reading only the flag is exactly what `test_dev_auth_bypass.py`
    forbids, and here it would serve to make this test pass in an environment
    where the route does not behave the same.
    """
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    os.environ["DEV_AUTH_BYPASS"] = "true"
    os.environ["ENVIRONMENT"] = "local"
    os.environ["MAIL_BACKEND"] = "console"
    return TestClient(app), get_settings


class TestTheMailRoute:
    async def test_an_invitation_of_ANOTHER_studio_does_not_exist(self, scenario):
        """404 and not 403: telling «it does not exist» apart from «it is not
        yours» turns this route into an oracle for enumerating other people's
        invitations. It is the same criterion as the 409 of the custom domain
        (issue #156)."""
        client, cache = _client()
        try:
            with client as c:
                r = c.post(
                    f"/v1/tenant/invitations/{scenario['ajena_id']}/mail",
                    headers={"Authorization": "Bearer dev-bypass-token"},
                )
            assert r.status_code == 404
        finally:
            cache.cache_clear()

    async def test_an_expired_one_is_not_resent(self, scenario):
        """Sending the mail of a dead invitation is promising a door Better Auth
        no longer opens: `acceptInvitation` answers 400 to an expired one."""
        client, cache = _client()
        try:
            with client as c:
                r = c.post(
                    f"/v1/tenant/invitations/{scenario['caducada']}/mail",
                    headers={"Authorization": "Bearer dev-bypass-token"},
                )
            assert r.status_code == 409
            assert "caducado" in r.json()["detail"]
        finally:
            cache.cache_clear()

    async def test_the_live_one_goes_out_and_says_which_way(self, scenario):
        """And this is the half that avoids the staging lie.

        With `MAIL_BACKEND=console` the mailer answers `True` having written a
        line in the log, so `sent` on its own would say «sent». The name of the
        backend travels so the screen can tell the truth and show the link,
        which is the only thing that helps when there is no mail.

        And along the way it checks that the APPLICATION role can read
        `invitation`: that table was born in 0001 and its privileges came out of
        a `GRANT ON ALL TABLES`, which is a snapshot — the trap 0026 documents.
        """
        client, cache = _client()
        try:
            with client as c:
                r = c.post(
                    f"/v1/tenant/invitations/{scenario['viva']}/mail",
                    headers={"Authorization": "Bearer dev-bypass-token"},
                )
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["backend"] == "console"
            assert body["to"] == scenario["fuera"]
            assert body["url"].endswith(f"/invitacion/{scenario['viva']}")
        finally:
            cache.cache_clear()

    async def test_the_route_writes_nothing_in_invitation(self, scenario, owner):
        """`invitation` is written by Better Auth and only by Better Auth. This
        route reads.

        It is checked by looking at the row before and after: a «resend» that
        touched the expiry would be extending it behind the plugin's back, and
        the plan cap counts the pending ones by their `expiresAt`.
        """

        async def photo() -> tuple:
            async with owner.connect() as conn:
                row = (
                    await conn.execute(
                        text(
                            'SELECT status, "expiresAt", email, role FROM invitation WHERE id = :id'
                        ),
                        {"id": scenario["viva"]},
                    )
                ).first()
            return tuple(row)

        before = await photo()
        client, cache = _client()
        try:
            with client as c:
                c.post(
                    f"/v1/tenant/invitations/{scenario['viva']}/mail",
                    headers={"Authorization": "Bearer dev-bypass-token"},
                )
        finally:
            cache.cache_clear()
        assert await photo() == before


class TestTheLanguageIsTheINVITERS:
    """The owner's decision of 2026-08-21, driven end to end.

    It is the only mail in the product whose language is not the recipient's,
    and the reason is mechanical: whoever receives a team invitation **has no
    account**, so there is no `user."preferredLanguage"` row (migration 0096) to
    read. Appendix I5 measured that and left it as a decision; the owner made it.

    What is checked here is the CABLE and not the copy — that the inviter's
    stored preference travels through the real query, through the real ASGI
    stack and into the real builder. The builder's own bilingual contract is
    `test_mail_builders.py`'s and is not restated.
    """

    async def _write_language(self, owner, value):
        async with owner.begin() as conn:
            await conn.execute(
                text('UPDATE "user" SET "preferredLanguage" = :v WHERE id = :u'),
                {"v": value, "u": DEV_USER},
            )

    async def _mail_of(self, scenario, monkeypatch):
        """Drive the route and hand back the `Message` it really built.

        The builder is WRAPPED and not replaced: a double would prove the route
        passes an argument and nothing about what comes out of it, and what has
        to be true is that the mail itself changes language.
        """
        from aerset_api.routes import invitations as module

        built: list = []
        real = module.build_team_invite_email

        def spy(**kwargs):
            message = real(**kwargs)
            built.append((kwargs.get("locale"), message))
            return message

        monkeypatch.setattr(module, "build_team_invite_email", spy)
        client, cache = _client()
        try:
            with client as c:
                r = c.post(
                    f"/v1/tenant/invitations/{scenario['viva']}/mail",
                    headers={"Authorization": "Bearer dev-bypass-token"},
                )
            assert r.status_code == 200, r.text
        finally:
            cache.cache_clear()
        assert built, "the route did not build a mail"
        return built[0]

    async def test_an_english_inviter_sends_an_english_invitation(
        self, scenario, owner, monkeypatch
    ):
        """The whole point, and the thing that was NOT true yesterday.

        `dev-user` is the inviter of every invitation this fixture seeds, so
        writing that column is writing the preference of whoever invites.
        """
        await self._write_language(owner, "en")
        try:
            locale, message = await self._mail_of(scenario, monkeypatch)
            assert locale == "en"
            from aerset_domain.messages import mail_messages

            english = mail_messages("en").team_invite
            spanish = mail_messages("es").team_invite
            # Asserted on the RENDERED mail and not on the argument: the argument
            # only proves the route passed something. The button is the shortest
            # string that is different in the two catalogues and cannot be a
            # proper noun, a plan name or anything else the builder leaves alone.
            assert english.button in (message.html or "")
            assert spanish.button not in (message.html or ""), (
                "the mail still carries the Spanish button: the locale reached the "
                "builder and the builder ignored it"
            )
        finally:
            await self._write_language(owner, None)

    async def test_with_no_preference_it_is_the_language_it_always_was(
        self, scenario, owner, monkeypatch
    ):
        """`NULL` is «nobody has chosen», which is the normal state of an account.

        It is the probe of the test above: without it, an assertion that the mail
        comes out in English could be passing because everything does.
        """
        await self._write_language(owner, None)
        locale, message = await self._mail_of(scenario, monkeypatch)
        assert locale == "es"
        from aerset_domain.messages import mail_messages

        assert mail_messages("es").team_invite.button in (message.html or "")

    async def test_the_fallback_is_the_CALLER_and_not_the_default(self):
        """The two cases where the join brings nothing back.

        An invitation whose `inviterId` is null, and one whose inviter has since
        deleted their account (`app_delete_account`, 0039). Falling back to
        whoever is standing in front of the screen beats falling back to the
        default: they are at least a person who chose a language.
        """
        from aerset_api.routes.invitations import _language_of_whoever_invites

        assert _language_of_whoever_invites(None, "en") == "en"
        assert _language_of_whoever_invites(None, "es") == "es"
        # And a stored value we do not serve folds to Spanish rather than
        # costing somebody their mail — `resolve`'s direction, said out loud.
        assert _language_of_whoever_invites("kl", "en") == "es"
        assert _language_of_whoever_invites("en", "es") == "en"


class TestWhatAMemberCannotDo:
    """The consequence of #60 that has to be closed THE SAME DAY.

    `POST /v1/billing/checkout` and `/v1/billing/portal` were open to any
    member. It was **inert** while a tenant had a single person inside —there
    was no `member` that was not the `owner`—, and it stops being inert the
    moment a second member exists, i.e. with this issue. On the other side there
    is taking out a plan in the studio's name and, in the portal, cancelling its
    subscription and reading its invoices. #60 itself writes it: «un `member` no
    debería poder borrar la cuenta ni cambiar el plan».

    The studio already hid them (`isAdmin` in Settings), and hiding a button is
    not closing a door — the rule was already written in `checkout` itself for
    the private preview.

    It is tested with a real SESSION and not with a double: the role is resolved
    by `_resolve_from_db` crossing `session` with `member`, and a hand-made
    principal would test the guard without testing where the role comes from.
    """

    async def test_a_member_cannot_take_out_a_plan(self, scenario):
        pytest.importorskip("aerset_cloud")  # billing routes are Cloud (ADR-065)
        client, cache = _client()
        try:
            with client as c:
                r = c.post(
                    "/v1/billing/checkout",
                    headers={"Authorization": f"Bearer {scenario['token']}"},
                    json={"plan": "BASIC", "interval": "month"},
                )
            assert r.status_code == 403, r.text
        finally:
            cache.cache_clear()

    async def test_a_member_cannot_open_the_stripe_portal(self, scenario):
        pytest.importorskip("aerset_cloud")  # billing routes are Cloud (ADR-065)
        client, cache = _client()
        try:
            with client as c:
                r = c.post(
                    "/v1/billing/portal",
                    headers={"Authorization": f"Bearer {scenario['token']}"},
                )
            assert r.status_code == 403, r.text
        finally:
            cache.cache_clear()

    async def test_the_owner_DOES_get_past_the_guard(self, owner):
        """The other direction, because a 403 for everyone would also pass the
        test above. Whatever comes after —a 409 from the preview, a 503 with no
        Stripe key— is not this issue's business; what matters is that it is not
        a 403.

        It takes `owner` even though it seeds nothing, and that is the
        correction: it comes in through the development shortcut, so it does not
        need the scenario, but the request **does** reach the database and
        without it explodes with `ConnectionRefusedError` where its two siblings
        skip. A test of this family that fails instead of skipping is a red CI
        over a machine with no Postgres, which is exactly what the #190 decision
        says is not checked here.
        """
        client, cache = _client()
        try:
            with client as c:
                r = c.post(
                    "/v1/billing/portal",
                    headers={"Authorization": "Bearer dev-bypass-token"},
                )
            assert r.status_code != 403, r.text
        finally:
            cache.cache_clear()


def _gate_sql() -> str:
    """The SQL of `invites.ts`, read from the tree and ready to run.

    The two templates are extracted —the «live» condition lives in
    `invitaciones.ts` so that the Settings list and the plan cap share it— and
    the interpolation is substituted. The only thing that is changed is the
    shape of the parameter (`$1` → `:email`), because the Node driver and the
    Python one do not write it the same way.
    """
    pending = re.search(
        r"export const PENDING_SQL = `([^`]+)`", INVITATIONS_TS.read_text(encoding="utf-8")
    )
    query = re.search(
        r"const INVITED_BY_A_STUDIO_SQL = `(.+?)`;",
        INVITES_TS.read_text(encoding="utf-8"),
        re.S,
    )
    assert pending, "PENDING_SQL has changed shape in invitaciones.ts"
    assert query, "INVITED_BY_A_STUDIO_SQL has changed shape in invites.ts"
    sql = query.group(1).replace("${PENDING_SQL}", pending.group(1))
    assert "${" not in sql, f"an interpolation is left unresolved: {sql}"
    return sql.replace("$1", ":email")


class TestTheClosedBetaGate:
    """What decides whether whoever receives an invitation can create an account.

    **Without this the member cap is decoration**: the plan sells 2, 5 and 15
    seats and the signup hook rejects anybody not in `studio_invite`, so the
    invitee ends up in `/acceso-limitado` and the seat that is charged for can
    be taken by nobody.
    """

    async def test_a_live_invitation_opens_the_gate(self, owner, scenario):
        async with owner.connect() as conn:
            rows = (await conn.execute(text(_gate_sql()), {"email": scenario["fuera"]})).all()
        assert rows, "a pending invitation has to let the account be created"

    async def test_still_being_a_member_keeps_it_open(self, owner, scenario):
        """On acceptance, the row goes to `accepted` in the same transaction that
        creates the `member`. With only the first condition, access would fall
        at the exact instant the person gets in."""
        async with owner.connect() as conn:
            rows = (await conn.execute(text(_gate_sql()), {"email": scenario["dentro"]})).all()
        assert rows, "whoever is already in has to be able to keep getting in"

    async def test_removing_them_from_the_studio_closes_it_again(self, owner, scenario):
        """And this is what makes it REVOCABLE, which is the property for which
        the beta is checked on every request and not only at signup."""
        async with owner.begin() as conn:
            await conn.execute(
                text('DELETE FROM "member" WHERE id = :id'), {"id": scenario["miembro"]}
            )
        async with owner.connect() as conn:
            rows = (await conn.execute(text(_gate_sql()), {"email": scenario["dentro"]})).all()
        assert not rows, "an invitation that was already accepted cannot be a permanent pass"

    async def test_any_other_address_stays_out(self, owner):
        async with owner.connect() as conn:
            rows = (
                await conn.execute(text(_gate_sql()), {"email": "nadie-de-nadie@ejemplo.test"})
            ).all()
        assert not rows

    async def test_an_expired_one_opens_nothing(self, owner, scenario):
        """Expiry is what keeps an invitation forgotten in a mailbox from being
        a creatable account months later."""
        async with owner.begin() as conn:
            await conn.execute(
                text("DELETE FROM invitation WHERE id IN (:a, :b)"),
                {"a": scenario["viva"], "b": scenario["ajena_id"]},
            )
        async with owner.connect() as conn:
            rows = (await conn.execute(text(_gate_sql()), {"email": scenario["fuera"]})).all()
        assert not rows
