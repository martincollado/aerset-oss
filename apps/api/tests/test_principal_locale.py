# SPDX-License-Identifier: AGPL-3.0-or-later
"""The language cable: from the account's column to the 402 it gets answered.

Issue **#226**, appendix F5 of `docs/decisiones/i18n-dossier.md`. The previous
phase internationalised what LEAVES — the mail — and nothing at all reached what
the API **answers**: `Principal` carried no language, no endpoint read one, and
the only Python module that touched `user."preferredLanguage"` was
`recipients.py`. So somebody who had chosen English and hit a plan limit inside
an English studio got a Spanish refusal, with nothing going red.

`packages/shared-domain/tests/test_quota_messages.py` checks the COPY — that the
Spanish did not move a byte, that every locale has its eight sentences, and that
no route falls back to the default. This file checks the two halves a static
sweep cannot see, against a real PostgreSQL and through the real ASGI stack with
the `aerset_app` role:

1. **That the column really reaches `Principal`**, by both credentials — the
   browser session and the extension's `aex_` — and that having chosen nothing,
   which is the state of every account the day 0096 landed, is Spanish and not an
   error.
2. **That the 402 comes out in that language**, driven end to end: two people of
   the SAME studio, one who chose English and one who chose nothing, hitting the
   same cap on the same plan and getting two different sentences. That is the
   only assertion in the repository that proves the cable is continuous, and it
   is deliberately not made with a fabricated principal — the whole point is
   where the language comes from.

**The extension credential reads the column too, and that corrects F5.** The
dossier assumed that token «has no user with a preference»; measured here, the
`"user"` row is already joined to get the address, so the language costs no query
and no second door. It is also the right answer: an `aex_` belongs to a person,
not to a machine.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
Skipped — never silently passed — when unreachable.
"""

from __future__ import annotations

import hashlib
import importlib.util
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

# The 402 these assert is the PLAN's (Cloud, #611 F1b): Community has no plan to refuse with.
needs_cloud = pytest.mark.skipif(
    importlib.util.find_spec("aerset_cloud") is None, reason="plan limits are Cloud (ADR-065)"
)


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
    """One FREE studio and three people, seeded with the OWNER role.

    - **Ada** chose English.
    - **Bruno** chose nothing, which is the state of every account the day 0096
      landed and therefore the case that must not change.
    - **Cleo** also chose English, and she is here to drive the same cap a second
      time without disturbing the pair above.

    **There is no fourth person carrying a language we do not serve, and that is a
    measurement rather than an omission**: the `CHECK` of migration 0096 refuses
    the write outright (`ck_user_preferred_language`, measured here by firing it
    on purpose), so that row is not reachable at all until a locale is RETIRED
    from `LOCALES` — which is exactly the case `language.resolve` exists for and
    the reason a constraint does not make it redundant. The fold itself is pinned
    one floor up, without a database.

    They are all `owner` of their own membership row so that no role gate gets in
    the way of the cap being the thing that refuses.

    The plan is FREE, whose `projects` limit is 1: two POSTs and the second one
    is the 402 this file exists to read.
    """
    s = uuid.uuid4().hex[:10]
    d: dict[str, str] = {"org": f"org-loc-{s}"}
    for who in ("ada", "bruno", "cleo"):
        d[who] = f"u-{who}-{s}"
        d[f"{who}_token"] = f"tok-{who}-{s}"
        d[f"{who}_llx"] = f"aex_{who}{s}{uuid.uuid4().hex}"
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
            {"id": d["org"]},
        )
        # `tenant_settings` carries FORCE RLS and this is the owner connection,
        # so the context is set even though the local owner is a superuser and
        # would not notice. Same reason as every other file in this family.
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        await conn.execute(
            text("INSERT INTO tenant_settings (tenant_id, plan) VALUES (:t, 'FREE')"),
            {"t": d["org"]},
        )
        for who, language in (("ada", "en"), ("bruno", None), ("cleo", "en")):
            await conn.execute(
                text(
                    'INSERT INTO "user" (id, name, email, "preferredLanguage") '
                    "VALUES (:id, :id, :email, :lang)"
                ),
                {"id": d[who], "email": f"{d[who]}@ejemplo.test", "lang": language},
            )
            await conn.execute(
                text(
                    'INSERT INTO "member" (id, "organizationId", "userId", role) '
                    "VALUES (:id, :org, :user, 'owner')"
                ),
                {"id": f"m-{who}-{s}", "org": d["org"], "user": d[who]},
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
            await conn.execute(
                text(
                    "INSERT INTO extension_tokens (tenant_id, user_id, token_hash, name) "
                    "VALUES (:t, :u, :h, 'Portátil')"
                ),
                {
                    "t": d["org"],
                    "u": d[who],
                    "h": hashlib.sha256(d[f"{who}_llx"].encode()).hexdigest(),
                },
            )
    yield d
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        await conn.execute(text("DELETE FROM projects WHERE tenant_id = :o"), {"o": d["org"]})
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
            text('DELETE FROM "user" WHERE id IN (:a, :b, :c)'),
            {"a": d["ada"], "b": d["bruno"], "c": d["cleo"]},
        )
        await conn.execute(text('DELETE FROM "organization" WHERE id = :o'), {"o": d["org"]})


def _client():
    """The real ASGI stack, with the principal cache emptied.

    That cache holds a resolved principal —**the language included, which is the
    accepted 300 s window written up in `auth.py`**— for `session_cache_ttl`, and
    this file drives several people through the same process. Without clearing
    it the test would be measuring the cache.
    """
    from fastapi.testclient import TestClient

    from aerset_api import auth as auth_mod
    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    auth_mod._cache.clear()
    os.environ["ENVIRONMENT"] = "local"
    os.environ["DEV_AUTH_BYPASS"] = "false"
    return TestClient(app)


async def _principal_of(token: str):
    """`_resolve_from_db` against the app role, which is where the SQL has to work."""
    from aerset_api.auth import _resolve_from_db
    from aerset_api.config import get_settings

    get_settings.cache_clear()
    engine = build_engine(get_settings().database_url)
    try:
        async with engine.connect() as conn:
            from sqlalchemy.ext.asyncio import AsyncSession

            session = AsyncSession(bind=conn)
            return await _resolve_from_db(session, token)
    finally:
        await engine.dispose()


async def _principal_of_extension(token: str):
    from aerset_api.auth import _resolve_extension_token
    from aerset_api.config import get_settings

    get_settings.cache_clear()
    engine = build_engine(get_settings().database_url)
    try:
        async with engine.connect() as conn:
            from sqlalchemy.ext.asyncio import AsyncSession

            session = AsyncSession(bind=conn)
            return await _resolve_extension_token(session, token)
    finally:
        await engine.dispose()


class TestTheColumnReachesThePrincipal:
    async def test_a_chosen_language_travels(self, studio):
        principal = await _principal_of(studio["ada_token"])
        assert principal.locale == "en"

    async def test_choosing_nothing_is_not_an_error_and_is_spanish(self, studio):
        """`NULL` is the normal state of an account nobody has asked. It says
        nothing and resolves to the default — see `language.resolve`."""
        principal = await _principal_of(studio["bruno_token"])
        assert principal.locale == "es"

    async def test_the_database_refuses_a_language_we_do_not_serve(self, owner, studio):
        """The first line, and it is what makes the second one only reachable after
        a retirement.

        `language.resolve` folds an unknown value to Spanish and says so at ERROR;
        this is why that is not belt-and-braces over the `CHECK`. The constraint
        stops one being WRITTEN; it cannot un-write one, so the day a locale
        leaves `LOCALES` its rows stay behind and the resolver is all there is.
        """
        from sqlalchemy.exc import IntegrityError

        with pytest.raises(IntegrityError) as refused:
            async with owner.begin() as conn:
                await conn.execute(
                    text('UPDATE "user" SET "preferredLanguage" = :l WHERE id = :id'),
                    {"l": "de", "id": studio["cleo"]},
                )
        assert "ck_user_preferred_language" in str(refused.value)

    async def test_the_extension_credential_reads_it_too(self, studio):
        """Corrects F5, which assumed this token had no preference to read."""
        principal = await _principal_of_extension(studio["ada_llx"])
        assert principal.locale == "en"
        unasked = await _principal_of_extension(studio["bruno_llx"])
        assert unasked.locale == "es"


@needs_cloud
class TestTheRefusalComesOutInThatLanguage:
    """Two people, one studio, one cap: the end-to-end measure of the cable."""

    def _fill_the_plan(self, client, token: str) -> None:
        first = client.post(
            "/v1/projects",
            json={"title": f"Primero {uuid.uuid4().hex[:6]}"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert first.status_code == 201, first.text

    async def test_english_and_spanish_from_the_same_cap(self, studio):
        client = _client()
        with client as c:
            self._fill_the_plan(c, studio["bruno_token"])

            spanish = c.post(
                "/v1/projects",
                json={"title": "Segundo"},
                headers={"Authorization": f"Bearer {studio['bruno_token']}"},
            )
            english = c.post(
                "/v1/projects",
                json={"title": "Second"},
                headers={"Authorization": f"Bearer {studio['ada_token']}"},
            )

        assert spanish.status_code == 402, spanish.text
        assert english.status_code == 402, english.text
        assert spanish.json()["detail"] == (
            "El plan Gratis permite 1 proyecto. Mejora de plan para añadir más."
        )
        assert english.json()["detail"] == (
            "The Gratis plan allows 1 project. Upgrade your plan to add more."
        )
        # The STRUCTURE does not move with the language, which is the property
        # that let the 402 be the first slice: two React islands read this field
        # to decide whether to paint the link to `/precios` (#118).
        assert spanish.json()["upgradable"] is True
        assert english.json()["upgradable"] is True

    async def test_the_extension_credential_gets_the_same_sentence(self, studio):
        """The `aex_` is a person's credential, so its 402 is written to a person.

        It is the half F5 assumed could not exist. Driven through the same cap so
        that a divergence between the two doors shows up as two different
        sentences for the same limit.
        """
        client = _client()
        with client as c:
            self._fill_the_plan(c, studio["cleo_token"])
            refused = c.post(
                "/v1/projects",
                json={"title": "Second"},
                headers={"Authorization": f"Bearer {studio['ada_llx']}"},
            )
        assert refused.status_code == 402, refused.text
        assert refused.json()["detail"] == (
            "The Gratis plan allows 1 project. Upgrade your plan to add more."
        )
