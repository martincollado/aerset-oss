# SPDX-License-Identifier: AGPL-3.0-or-later
"""The waiting list and the contact form remember the language of the page (migration 0165).

Issue #521. Neither author has an account, so the only evidence of the language to answer
in is the page they used. Against the real database, with the real roles: the new
overloads store it, the OLD signatures (still called by pods that have not rolled yet)
keep writing Spanish, the `CHECK` refuses a language we do not serve, the panel's readers
return it, and `recipients.language_of_address` answers for accounts.
"""

from __future__ import annotations

import hashlib
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from aerset_domain.persistence.database import build_engine
from aerset_domain.recipients import language_of_address

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

pytestmark = pytest.mark.asyncio


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@pytest_asyncio.fixture
async def engines():
    owner, app = build_engine(ADMIN_URL), build_engine(APP_URL)
    try:
        async with owner.connect() as conn:
            has = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM information_schema.columns WHERE "
                        "table_name = 'waitlist_signup' AND column_name = 'locale'"
                    )
                )
            ).scalar_one()
    except Exception:
        await owner.dispose()
        await app.dispose()
        pytest.skip("database not reachable")
    if not has:
        await owner.dispose()
        await app.dispose()
        pytest.skip("database is not migrated to 0165")
    yield owner, app
    await owner.dispose()
    await app.dispose()


async def _stored(owner, table_fn: str, email: str) -> list[str]:
    async with owner.connect() as conn:
        await conn.execute(text("SELECT set_config('app.platform', 'on', false)"))
        rows = (
            await conn.execute(
                text(f"SELECT locale FROM {table_fn}() WHERE email = :e"), {"e": email}
            )
        ).all()
        return [r[0] for r in rows]


async def _forget(owner, email: str) -> None:
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.platform', 'on', true)"))
        await conn.execute(text("DELETE FROM waitlist_signup WHERE email = :e"), {"e": email})
        await conn.execute(text("DELETE FROM contact_message WHERE email = :e"), {"e": email})


async def test_the_waiting_list_stores_the_language_of_the_page(engines) -> None:
    owner, app = engines
    email = f"wl-{uuid.uuid4().hex[:8]}@example.test"
    try:
        async with app.begin() as conn:
            verdict = (
                await conn.execute(
                    text("SELECT app_waitlist_join(:e, :c, :b, 72, 15, 'test', 'consent', 'en')"),
                    {"e": email, "c": _h(email), "b": _h(email + "b")},
                )
            ).scalar_one()
        assert verdict == "nueva"
        assert await _stored(owner, "app_platform_waitlist", email) == ["en"]
    finally:
        await _forget(owner, email)


async def test_the_old_signatures_still_work_and_write_spanish(engines) -> None:
    """A pod that has not rolled yet calls the 7- and 8-argument forms: no 500 in the window."""
    owner, app = engines
    email = f"old-{uuid.uuid4().hex[:8]}@example.test"
    try:
        async with app.begin() as conn:
            await conn.execute(
                text("SELECT app_waitlist_join(:e, :c, :b, 72, 15, 'test', 'consent')"),
                {"e": email, "c": _h(email), "b": _h(email + "b")},
            )
            await conn.execute(
                text("SELECT app_contact_submit('Ana', :e, 'hola', :t, 72, 15, 'test', 'consent')"),
                {"e": email, "t": _h(email + "c")},
            )
        assert await _stored(owner, "app_platform_waitlist", email) == ["es"]
        assert await _stored(owner, "app_platform_contact_messages", email) == ["es"]
    finally:
        await _forget(owner, email)


async def test_the_contact_form_stores_it_and_a_resend_takes_the_latest(engines) -> None:
    owner, app = engines
    email = f"ct-{uuid.uuid4().hex[:8]}@example.test"
    try:
        async with app.begin() as conn:
            await conn.execute(
                text(
                    "SELECT app_contact_submit('Ana', :e, 'hello', :t, 72, 15, 'test', 'consent', 'en')"
                ),
                {"e": email, "t": _h(email + "c")},
            )
            await conn.execute(
                text("SELECT app_waitlist_join(:e, :c, :b, 72, 0, 'test', 'consent', 'en')"),
                {"e": email, "c": _h(email), "b": _h(email + "b")},
            )
            # Pending and past the cooldown (0 minutes): a re-send in Spanish this time.
            await conn.execute(
                text("SELECT app_waitlist_join(:e, :c2, :b, 72, -1, 'test', 'consent', 'es')"),
                {"e": email, "c2": _h(email + "2"), "b": _h(email + "b")},
            )
        assert await _stored(owner, "app_platform_contact_messages", email) == ["en"]
        assert await _stored(owner, "app_platform_waitlist", email) == ["es"]
    finally:
        await _forget(owner, email)


async def test_a_language_we_do_not_serve_is_refused_by_the_database(engines) -> None:
    owner, app = engines
    email = f"fr-{uuid.uuid4().hex[:8]}@example.test"
    try:
        with pytest.raises(DBAPIError):
            async with app.begin() as conn:
                await conn.execute(
                    text("SELECT app_waitlist_join(:e, :c, :b, 72, 15, 'test', 'consent', 'fr')"),
                    {"e": email, "c": _h(email), "b": _h(email + "b")},
                )
    finally:
        await _forget(owner, email)


class _Row:
    def __init__(self, language):
        self._language = language

    def mappings(self):
        return self

    def one_or_none(self):
        return None if self._language is False else {"language": self._language}


class _Session:
    """Answers like the `"user"` lookup: no row, a row with no preference, or a language.

    A stub and not rows in the real table on purpose: the column belongs to Better Auth and
    to Node, and `test_account_language_web.py` keeps the list of Python that may even NAME
    it (it may only shrink). The query itself is `recipients.py`'s and is exercised end to
    end by the panel's handlers in the verification of the PR.
    """

    def __init__(self, language):
        self.language = language

    async def execute(self, statement, params=None):
        return _Row(self.language)


async def test_the_language_of_an_address_is_its_accounts() -> None:
    assert await language_of_address(_Session("en"), "A@Example.test") == "en"  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    assert await language_of_address(_Session("es"), "a@example.test") == "es"  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    # An account with no stated preference, an address with no account, and no address:
    assert await language_of_address(_Session(None), "a@example.test") is None  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    assert await language_of_address(_Session(False), "a@example.test") is None  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    assert await language_of_address(_Session("en"), None) is None  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    # A value we do not serve folds to Spanish rather than reaching a builder with no copy.
    assert await language_of_address(_Session("fr"), "a@example.test") == "es"  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
