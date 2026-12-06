# SPDX-License-Identifier: AGPL-3.0-or-later
"""The consent chain, end to end and against the database that freezes it.

Issue **#226**, appendix I3/I4. The chain is: **English route → the API answers
the policy in English → the row FREEZES the English sentence → the mail goes out
in English → its link comes back to an English page**. Every other file in this
family checks one seam of it by reading source; this one drives the real ASGI
stack against a real PostgreSQL and reads `consent_text` back out of the row,
because that column is the only place the whole chain can be observed at once.

## Why it has to be the row and not the response

`app_waitlist_join` and `app_contact_submit` take the consent TEXT as a
parameter, and the answer of both endpoints is deliberately the same whatever
happens — that is what stops the public form being an oracle (#155, #216). So
the API's reply cannot tell a stored English sentence from a stored Spanish one:
**the assertion has to be the column**. Reading it needs the OWNER role, because
`aerset_app` holds not one privilege on either table, which is the whole shape
of the fourth data class.

## What is asserted, and why each half would be silent on its own

  - **Spanish did not move.** The byte the row froze before this cable existed
    is the byte it freezes now — the constants and the catalogue are the same
    string for the default locale, and this is that fact observed from the far
    end of the pipe rather than from the two files.
  - **English is really frozen.** Without it, «the page paints English and the
    row stores Spanish» passes every source-level check in the repository: the
    endpoint answers 200, the sentence is signed, and the only witness is a
    column nobody reads until somebody has to prove a consent.
  - **A language we do not serve folds, in both halves at once.** The policy
    answers the default locale AND says so, so the page paints no form; a `curl`
    that posts anyway stores the sentence that would have been served, never a
    label with somebody else's text under it.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
Skipped — never silently passed — when unreachable.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.messages import CONSENT
from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: Marked per test and not on the module: half of this bank drives the ASGI
#: stack synchronously (the policy endpoints touch no database), and a module
#: mark over those produces a `PytestWarning` per test — noise on the file whose
#: whole job is to be read when somebody has to prove a consent.
_asyncio = pytest.mark.asyncio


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


def _client():
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    os.environ["ENVIRONMENT"] = "local"
    # The console backend is what local and stg run, and it is what keeps this
    # bank from sending anything: the mail is built either way, which is the half
    # that matters here.
    os.environ["MAIL_BACKEND"] = "console"
    return TestClient(app)


async def _stored_consent(owner, table: str, column: str, value: str) -> str | None:
    """Read the frozen sentence back with the OWNER role and the switch on.

    Both tables are `FORCE`d and their policies are the owner's behind
    `app_platform_read()`, so without the switch this returns **zero rows and no
    error** — the trap this file would otherwise walk into while asserting
    something about consent.
    """
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.platform', 'on', true)"))
        row = (
            await conn.execute(
                text(f"SELECT consent_text FROM {table} WHERE {column} = :v"),
                {"v": value},
            )
        ).first()
    return None if row is None else row[0]


@pytest.fixture
def waitlist_open(monkeypatch):
    """The list ships closed; this file is about what it freezes while open."""
    from aerset_api.config import get_settings

    monkeypatch.setenv("WAITLIST_OPEN", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.usefixtures("waitlist_open")
class TestTheWaitingList:
    @_asyncio
    async def test_spanish_freezes_the_spanish_sentence(self, owner):
        address = f"chain-es-{uuid.uuid4().hex[:10]}@ejemplo.test"
        with _client() as c:
            answer = c.post(
                "/v1/public/waitlist",
                json={"email": address, "consent": True, "source": "test", "locale": "es"},
            )
        assert answer.status_code == 200, answer.text
        assert await _stored_consent(owner, "waitlist_signup", "email", address) == (
            CONSENT["es"].waitlist
        )

    @_asyncio
    async def test_english_freezes_the_english_sentence(self, owner):
        """The assertion the whole appendix exists for."""
        address = f"chain-en-{uuid.uuid4().hex[:10]}@ejemplo.test"
        with _client() as c:
            answer = c.post(
                "/v1/public/waitlist",
                json={"email": address, "consent": True, "source": "test", "locale": "en"},
            )
        assert answer.status_code == 200, answer.text
        stored = await _stored_consent(owner, "waitlist_signup", "email", address)
        assert stored == CONSENT["en"].waitlist
        assert stored != CONSENT["es"].waitlist

    @_asyncio
    async def test_a_language_we_do_not_serve_freezes_the_one_it_would_have_served(self, owner):
        address = f"chain-de-{uuid.uuid4().hex[:10]}@ejemplo.test"
        with _client() as c:
            answer = c.post(
                "/v1/public/waitlist",
                json={"email": address, "consent": True, "source": "test", "locale": "de"},
            )
        assert answer.status_code == 200, answer.text
        assert await _stored_consent(owner, "waitlist_signup", "email", address) == (
            CONSENT["es"].waitlist
        )

    def test_the_policy_answers_in_the_language_it_was_asked_for(self):
        with _client() as c:
            spanish = c.get("/v1/public/waitlist").json()
            english = c.get("/v1/public/waitlist?locale=en").json()
            unserved = c.get("/v1/public/waitlist?locale=de").json()

        assert spanish["locale"] == "es"
        assert spanish["consentimiento"] == CONSENT["es"].waitlist
        assert spanish["proposito"] == CONSENT["es"].waitlist_purpose

        assert english["locale"] == "en"
        assert english["consentimiento"] == CONSENT["en"].waitlist
        assert english["proposito"] == CONSENT["en"].waitlist_purpose

        # The fold is silent on the server and LOUD in the answer: the echo is
        # what lets `policyFor` refuse to paint a form it cannot vouch for.
        assert unserved["locale"] == "es"
        assert unserved["consentimiento"] == CONSENT["es"].waitlist

    def test_the_purpose_is_a_fragment_of_the_sentence_that_was_served(self):
        """The finding of I2: the small print repeats the purpose, so a purpose
        that is not INSIDE the frozen sentence describes a use nobody agreed to."""
        with _client() as c:
            for locale in ("es", "en"):
                served = c.get(f"/v1/public/waitlist?locale={locale}").json()
                assert served["proposito"] in served["consentimiento"]


class TestTheContactForm:
    @_asyncio
    async def test_english_freezes_the_english_sentence(self, owner):
        name = f"Chain {uuid.uuid4().hex[:8]}"
        with _client() as c:
            answer = c.post(
                "/v1/public/contacto",
                json={
                    "name": name,
                    "email": f"chain-{uuid.uuid4().hex[:10]}@ejemplo.test",
                    "message": "Hello, this is the chain test.",
                    "source": "test",
                    "locale": "en",
                },
            )
        assert answer.status_code == 200, answer.text
        stored = await _stored_consent(owner, "contact_message", "name", name)
        assert stored == CONSENT["en"].contact_form
        assert stored != CONSENT["es"].contact_form

    @_asyncio
    async def test_spanish_freezes_the_spanish_sentence(self, owner):
        name = f"Cadena {uuid.uuid4().hex[:8]}"
        with _client() as c:
            answer = c.post(
                "/v1/public/contacto",
                json={
                    "name": name,
                    "email": f"cadena-{uuid.uuid4().hex[:10]}@ejemplo.test",
                    "message": "Hola, esto es la prueba de la cadena.",
                    "source": "test",
                    "locale": "es",
                },
            )
        assert answer.status_code == 200, answer.text
        assert await _stored_consent(owner, "contact_message", "name", name) == (
            CONSENT["es"].contact_form
        )

    def test_the_policy_answers_in_the_language_it_was_asked_for(self):
        with _client() as c:
            spanish = c.get("/v1/public/contacto").json()
            english = c.get("/v1/public/contacto?locale=en").json()

        assert spanish["locale"] == "es"
        assert spanish["consentimiento"] == CONSENT["es"].contact_form
        assert english["locale"] == "en"
        assert english["consentimiento"] == CONSENT["en"].contact_form
        assert english["proposito"] in english["consentimiento"]

    def test_the_per_ip_cap_it_serves_did_not_move(self):
        """The number the page APPLIES rides on this same answer (#216), so the
        locale must not have disturbed it."""
        from aerset_domain.rate_limits import CONTACT_PER_IP

        with _client() as c:
            served = c.get("/v1/public/contacto?locale=en").json()
        assert served["limite_ip_hora"] == CONTACT_PER_IP.limit
        assert served["ventana_ip_s"] == CONTACT_PER_IP.window_s


class TestTheMailComesBackToTheSamePage:
    """The last arrow, checked through the real builders."""

    def test_the_waiting_list_links_follow_the_registry(self):
        from aerset_api.routes.waitlist import _links

        confirm_es, unsubscribe_es = _links("C", "U")
        confirm_en, unsubscribe_en = _links("C", "U", locale="en")

        assert "/lista-de-espera/baja" in unsubscribe_es
        assert "/en/lista-de-espera/baja" in unsubscribe_en
        # This assertion USED to pin the opposite, and its inversion is the
        # measurement: the confirmation page was deliberately untranslated —it
        # paints #176's research instrument— so an English reader was handed the
        # Spanish address on purpose, a page that exists rather than a prefix
        # nobody wrote. The owner ruled on 2026-08-21 that the page IS served in
        # English with the instrument left Spanish and labelled, so the registry
        # gained the entry and the last arrow of the chain now lands in the
        # reader's own language. Not a line of `_links` moved for it, which is
        # what the registry was built to have.
        assert "/lista-de-espera/confirmar" in confirm_es
        assert "/en/lista-de-espera/confirmar" in confirm_en
        assert confirm_es != confirm_en

    def test_the_unsubscribe_header_carries_the_localised_address(self):
        """It is `unsubscribe_url` that goes in `List-Unsubscribe`, measured — a
        mail client reads that header, so its locale is not cosmetic."""
        from aerset_api.routes.waitlist import build_waitlist_confirm_email

        message = build_waitlist_confirm_email(
            to="alguien@ejemplo.test",
            confirm_url="https://x.test/lista-de-espera/confirmar?t=C",
            unsubscribe_url="https://x.test/en/lista-de-espera/baja?t=U",
            locale="en",
        )
        assert message.list_unsubscribe == "https://x.test/en/lista-de-espera/baja?t=U"

    def test_the_contact_link_follows_the_registry(self):
        from aerset_api.routes.contacto import _link

        assert "/contacto/validar" in _link("T")
        assert "/en/contacto/validar" in _link("T", locale="en")
