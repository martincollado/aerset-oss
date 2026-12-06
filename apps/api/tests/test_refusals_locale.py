# SPDX-License-Identifier: AGPL-3.0-or-later
"""A refusal comes out in the language of whoever is being refused.

Issue **#226**. `packages/shared-domain/tests/test_refusal_catalogue.py` and
`test_not_found_nouns.py` check the COPY — that the Spanish did not move, that
every key has words in every language, that no route leans on a default. This
file checks the half a static sweep cannot see: that the language actually
reaches the answer, driven end to end against a real PostgreSQL through the real
ASGI stack. It is the shape `test_principal_locale.py` set for the eight 402s,
and it is deliberately not asserted with a fabricated principal — what is being
proved is where the language comes from.

**The two sources of language are both exercised, because they are not the same
cable and only one of them existed before this wave reached these families:**

  - **The SESSION**, for the studio and the 404 — `Principal.locale`, from
    `user."preferredLanguage"` (migration 0096). Two people of one studio, one
    who chose English and one who has never been asked.
  - **The ROUTE**, for the public contact form — `language.route_locale` over a
    field of a public body, which is what `/en/contacto` sends. There is no
    session there to ask, and `Accept-Language` is what somebody's browser was
    configured with years ago in another country (appendix A6).

Needs the local stack: `docker compose up -d postgres` and
`alembic upgrade head`. Skipped — never silently passed — when unreachable.
"""

from __future__ import annotations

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
    """One studio, two people: English chosen, and nothing chosen.

    `bruno` having chosen nothing is the state of every account the day 0096
    landed, so he is the case that must not change — his sentences are the
    baseline the catalogue was cut from.
    """
    s = uuid.uuid4().hex[:10]
    d: dict[str, str] = {"org": f"org-ref-{s}"}
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
            {"id": d["org"]},
        )
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        await conn.execute(
            text("INSERT INTO tenant_settings (tenant_id, plan) VALUES (:t, 'FREE')"),
            {"t": d["org"]},
        )
        for who, language in (("ada", "en"), ("bruno", None)):
            d[who] = f"u-{who}-{s}"
            d[f"{who}_token"] = f"tok-{who}-{s}"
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
    yield d
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        # `support_tickets` is COMMUNITY-shaped: it hangs off `user_id` and not
        # off a tenant, so it is cleaned by the two people and not by the studio.
        # Nothing here should create one —every ticket in this file is refused—
        # but a refusal that stopped refusing would otherwise leave a row behind
        # and the next run would not say so.
        await conn.execute(
            text("DELETE FROM support_tickets WHERE user_id IN (:a, :b)"),
            {"a": d["ada"], "b": d["bruno"]},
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
            text('DELETE FROM "user" WHERE id IN (:a, :b)'), {"a": d["ada"], "b": d["bruno"]}
        )
        await conn.execute(text('DELETE FROM "organization" WHERE id = :o'), {"o": d["org"]})


def _client():
    """The real ASGI stack, with the principal cache emptied — see
    `test_principal_locale.py`: that cache holds the resolved language for
    `session_cache_ttl`, and this file drives two people through one process."""
    from fastapi.testclient import TestClient

    from aerset_api import auth as auth_mod
    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    auth_mod._cache.clear()
    os.environ["ENVIRONMENT"] = "local"
    os.environ["DEV_AUTH_BYPASS"] = "false"
    return TestClient(app)


def _detail(response) -> str:
    assert response.headers["content-type"].startswith("application/problem+json"), response.text
    return response.json()["detail"]


# ---------------------------------------------------------------------------
# 1 · The 404, whose Spanish is NEW because the previous state was the bug
# ---------------------------------------------------------------------------


class TestTheFourOhFourNamesTheThingAndNotItsClass:
    def test_two_people_of_one_studio_read_two_sentences(self, studio) -> None:
        missing = str(uuid.uuid4())
        with _client() as c:
            english = c.get(
                f"/v1/shoots/{missing}",
                headers={"Authorization": f"Bearer {studio['ada_token']}"},
            )
            spanish = c.get(
                f"/v1/shoots/{missing}",
                headers={"Authorization": f"Bearer {studio['bruno_token']}"},
            )
        assert english.status_code == spanish.status_code == 404
        assert _detail(english) == f"We could not find the shoot: {missing}"
        assert _detail(spanish) == f"No encontramos el rodaje: {missing}"

    def test_the_spanish_reader_stopped_getting_a_class_name(self, studio) -> None:
        """The copy fix, in the direction that was actually hurting somebody.

        Until today this answered `Shoot not found: <uuid>` to everybody — an
        English log line with an English class name inside it, served to a
        Spanish customer. That is what F5 found beside the translation and
        called «a copy fix waiting there, independent of the language».
        """
        missing = str(uuid.uuid4())
        with _client() as c:
            spanish = c.get(
                f"/v1/shoots/{missing}",
                headers={"Authorization": f"Bearer {studio['bruno_token']}"},
            )
        assert "Shoot" not in _detail(spanish)
        assert "not found" not in _detail(spanish)

    def test_the_generic_fetch_is_translated_too(self, studio) -> None:
        """The sixteen models handed to `get_tenant_owned_or_404`, which is where
        most of the forty-three sites really come from."""
        missing = str(uuid.uuid4())
        with _client() as c:
            english = c.get(
                f"/v1/projects/{missing}",
                headers={"Authorization": f"Bearer {studio['ada_token']}"},
            )
            spanish = c.get(
                f"/v1/projects/{missing}",
                headers={"Authorization": f"Bearer {studio['bruno_token']}"},
            )
        assert _detail(english) == f"We could not find the project: {missing}"
        assert _detail(spanish) == f"No encontramos el proyecto: {missing}"


# ---------------------------------------------------------------------------
# 2 · The 422 of the studio: the FIELD LABEL, which is what F5 was waiting on
# ---------------------------------------------------------------------------


class TestTheFieldLabelTravelsWithTheSentence:
    def test_an_over_long_subject_names_the_field_in_each_language(self, studio) -> None:
        """`ticket.single_line_too_long` — the template AND its label.

        This is the pair appendix F5 said could not be split: a translated
        template with `El asunto` interpolated into it is a sentence half in each
        language, which the dossier called worse than no catalogue at all.
        """
        body = {"subject": "x" * 200, "kind": "problema", "body": "Hola"}
        with _client() as c:
            english = c.post(
                "/v1/support/tickets",
                json=body,
                headers={"Authorization": f"Bearer {studio['ada_token']}"},
            )
            spanish = c.post(
                "/v1/support/tickets",
                json=body,
                headers={"Authorization": f"Bearer {studio['bruno_token']}"},
            )
        assert english.status_code == spanish.status_code == 422
        assert english.json()["detail"] == "The subject cannot be longer than 120 characters"
        assert spanish.json()["detail"] == "El asunto no puede pasar de 120 caracteres"

    def test_a_refusal_with_no_placeholders_travels_too(self, studio) -> None:
        body = {"subject": "Algo", "kind": "no-existe", "body": "Hola"}
        with _client() as c:
            english = c.post(
                "/v1/support/tickets",
                json=body,
                headers={"Authorization": f"Bearer {studio['ada_token']}"},
            )
            spanish = c.post(
                "/v1/support/tickets",
                json=body,
                headers={"Authorization": f"Bearer {studio['bruno_token']}"},
            )
        assert english.json()["detail"] == (
            "Pick what this is about: a problem, an improvement or a question"
        )
        assert spanish.json()["detail"] == "Elige de qué va: un problema, una mejora o una duda"


# ---------------------------------------------------------------------------
# 3 · The public form, whose language comes from the ROUTE and not from a session
# ---------------------------------------------------------------------------


class TestThePublicFormAnswersInTheLanguageOfThePage:
    """`/en/contacto` has been served since 2026-08-21 and its refusals were
    Spanish until today — a page in one language answering in another, with
    nothing going red anywhere. That is the failure this class exists to keep
    closed."""

    def _refuse(self, client, locale: str):
        return client.post(
            "/v1/public/contacto",
            json={"name": "", "email": "alguien@ejemplo.test", "message": "Hola", "locale": locale},
        )

    def test_the_english_page_is_refused_in_english(self, owner) -> None:
        with _client() as c:
            response = self._refuse(c, "en")
        assert response.status_code == 422, response.text
        assert _detail(response) == "Tell us your name so we can write back."

    def test_the_spanish_page_reads_what_it_always_read(self, owner) -> None:
        with _client() as c:
            response = self._refuse(c, "es")
        assert _detail(response) == "Dinos cómo te llamas para poder contestarte."

    def test_a_language_we_do_not_serve_folds_in_silence(self, owner) -> None:
        """`route_locale` folds and does NOT log at ERROR, and the silence is the
        decision: this field comes out of a public body, so a line per request
        would be a switch anybody could use to fill the error log (appendix H3).
        The person still gets a sentence they can read — the default one."""
        with _client() as c:
            response = self._refuse(c, "de")
        assert _detail(response) == "Dinos cómo te llamas para poder contestarte."

    def test_no_language_at_all_is_the_default(self, owner) -> None:
        """The body an older client sends. It behaves as it always did."""
        with _client() as c:
            response = c.post(
                "/v1/public/contacto",
                json={"name": "", "email": "alguien@ejemplo.test", "message": "Hola"},
            )
        assert _detail(response) == "Dinos cómo te llamas para poder contestarte."
