# SPDX-License-Identifier: AGPL-3.0-or-later
"""The properties of the waiting list, against the real database.

Issue #155. Everything that decides here is SQL —the four functions of migration
0067— so a double in Python would check that the string exists, not that
PostgreSQL understands it the same way. It is tested with the application role
where the product uses the application role, and with the owner where it uses the
owner.

It needs the local stack. It skips (never passes silently) when unreachable.
"""

import hashlib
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
APP_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _engine(url: str):
    engine = build_engine(url)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        await engine.dispose()
        pytest.skip("No se llega a la base")
    return engine


@pytest_asyncio.fixture
async def app_engine():
    """The application role: the one that serves the public form."""
    engine = await _engine(APP_URL)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def owner_engine():
    engine = await _engine(ADMIN_URL)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
def address():
    return f"espera-{uuid.uuid4().hex[:10]}@ejemplo.test"


async def _join(conn, email: str, *, conf: str, unsubscribe_token: str, reenvio: int = 15) -> str:
    return (
        await conn.execute(
            text("SELECT app_waitlist_join(:e, :c, :b, 72, :r, 'test', 'texto consentido')"),
            {"e": email, "c": _h(conf), "b": _h(unsubscribe_token), "r": reenvio},
        )
    ).scalar_one()


async def _confirm_status(conn, token: str) -> str:
    return (
        await conn.execute(text("SELECT app_waitlist_confirm(:t)"), {"t": _h(token)})
    ).scalar_one()


async def _unsubscribe_status(conn, token: str) -> str:
    return (
        await conn.execute(text("SELECT app_waitlist_unsubscribe(:t)"), {"t": _h(token)})
    ).scalar_one()


async def _clean(owner_engine, email: str) -> None:
    async with owner_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.platform','on',true)"))
        await conn.execute(text("DELETE FROM waitlist_signup WHERE email = :e"), {"e": email})


# --- The frontier ------------------------------------------------------------


async def test_the_application_role_cannot_read_the_table(app_engine):
    """The property that matters most about this table, and the reason for its design.

    It is a list of addresses of people who are not our customers yet, and the
    failure that ruins it is not an attack: it is a `SELECT` with no `WHERE` in a
    new route. Here there is no `WHERE` to forget because there is no possible
    `SELECT` — the role has not even read access, so the attempt blows up instead
    of returning extra rows. It is the correction 0060 made to `extension_tokens`,
    taken one step further.
    """
    async with app_engine.connect() as conn:
        with pytest.raises(Exception) as exc:
            await conn.execute(text("SELECT count(*) FROM waitlist_signup"))
    assert "permission denied" in str(exc.value).lower()


async def test_the_application_role_CAN_call_the_three_doors(app_engine, owner_engine, address):
    """And the three work: otherwise the public form would be broken."""
    try:
        async with app_engine.begin() as conn:
            assert await _join(conn, address, conf="c1", unsubscribe_token="b1") == "nueva"
            assert await _confirm_status(conn, "c1") == "ok"
            assert await _unsubscribe_status(conn, "b1") == "ok"
    finally:
        await _clean(owner_engine, address)


# --- The amplifier -----------------------------------------------------------


async def test_the_same_address_does_not_get_two_mails_in_a_row(app_engine, owner_engine, address):
    """The amplifier's brake, and the DATABASE imposes it in the same statement.

    Without this, pasting somebody else's address into the form and pressing a
    thousand times sends a thousand of our mails to somebody who asked for none.
    The caller only sends mail on `nueva` and `reenviada`.
    """
    try:
        async with app_engine.begin() as conn:
            assert await _join(conn, address, conf="c1", unsubscribe_token="b1") == "nueva"
            assert await _join(conn, address, conf="c2", unsubscribe_token="b2") == "en_espera"
    finally:
        await _clean(owner_engine, address)


async def test_past_the_cooldown_it_is_resent_with_a_new_token(app_engine, owner_engine, address):
    """And the UNSUBSCRIBE token is not rotated: the earlier mail is still in an inbox."""
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
            # `reenvio = 0` crosses the window without waiting fifteen minutes.
            assert (
                await _join(conn, address, conf="c2", unsubscribe_token="b2", reenvio=0)
                == "reenviada"
            )
            # The new confirmation one works...
            assert await _confirm_status(conn, "c2") == "ok"
        async with app_engine.begin() as conn:
            # ...and the unsubscribe link of the FIRST mail still works.
            assert await _unsubscribe_status(conn, "b1") == "ok"
    finally:
        await _clean(owner_engine, address)


async def test_an_unsubscribed_address_cannot_sign_up_again(app_engine, owner_engine, address):
    """The suppression list, which is what makes the unsubscribe be honoured.

    It writes nothing and sends nothing: `suprimida` is not among the verdicts that
    trigger mail. Without this, anybody could type into the form the address of
    somebody who has just asked to be left out.
    """
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
            assert await _unsubscribe_status(conn, "b1") == "ok"
            assert (
                await _join(conn, address, conf="c2", unsubscribe_token="b2", reenvio=0)
                == "suprimida"
            )
            # And the new token does not exist, because nothing was written.
            assert await _confirm_status(conn, "c2") == "invalido"
    finally:
        await _clean(owner_engine, address)


# --- Pressing twice ----------------------------------------------------------


async def test_confirming_twice_says_it_was_already_done(app_engine, owner_engine, address):
    """Frequent and not an error: plenty of people press twice just in case.

    And `confirmed_at` does not move — it is the date of the consent, not that of
    the last click.
    """
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
            assert await _confirm_status(conn, "c1") == "ok"
        async with owner_engine.connect() as conn:
            first_one = (
                await conn.execute(
                    text("SELECT confirmed_at FROM app_platform_waitlist() WHERE email = :e"),
                    {"e": address},
                )
            ).scalar_one()
        async with app_engine.begin() as conn:
            assert await _confirm_status(conn, "c1") == "ya_estaba"
        async with owner_engine.connect() as conn:
            second_one = (
                await conn.execute(
                    text("SELECT confirmed_at FROM app_platform_waitlist() WHERE email = :e"),
                    {"e": address},
                )
            ).scalar_one()
        assert first_one == second_one
    finally:
        await _clean(owner_engine, address)


async def test_unsubscribing_twice_says_it_was_already_done(app_engine, owner_engine, address):
    """The unsubscribe token is NEVER deleted, and that is why this is idempotent.

    An unsubscribe link that stops working after being used answers «this does not
    ring a bell» to somebody who has just asked to be left out, which is the worst
    possible moment for a product to look broken.
    """
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
            assert await _unsubscribe_status(conn, "b1") == "ok"
            assert await _unsubscribe_status(conn, "b1") == "ya_estaba"
    finally:
        await _clean(owner_engine, address)


async def test_unsubscribing_a_token_that_does_not_exist_tells_nothing_about_anybody(app_engine):
    """`invalido` and full stop: neither «that address is not here» nor anything like it.

    These three functions are entered through a hash, so there is no way to
    enumerate; what is left to look after is that the RESPONSE tells nothing
    either.
    """
    async with app_engine.begin() as conn:
        assert await _unsubscribe_status(conn, "no-existe") == "invalido"
        assert await _confirm_status(conn, "no-existe") == "invalido"


async def test_confirming_after_unsubscribing_says_so_in_those_words(
    app_engine, owner_engine, address
):
    """Both links live in the SAME mail, so this case is normal.

    Whoever unsubscribed and then presses the other button has to read «pediste no
    recibir nada», not «this link does not ring a bell» — the door is closed by
    `unsubscribed_at`, checked before anything else.
    """
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
            assert await _unsubscribe_status(conn, "b1") == "ok"
            assert await _confirm_status(conn, "c1") == "de_baja"
    finally:
        await _clean(owner_engine, address)


async def test_an_expired_link_is_told_apart_from_one_that_does_not_exist(
    app_engine, owner_engine, address
):
    """The row is aged, which is the only way to cross the deadline without waiting.

    And `caducado` is checked AFTER `ya_estaba`: whoever confirmed a month ago and
    presses the link of the old mail again has to read that it was already done.
    """
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
        async with owner_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.platform','on',true)"))
            await conn.execute(
                text(
                    "UPDATE waitlist_signup SET token_expires_at = now() - INTERVAL '1 day' "
                    "WHERE email = :e"
                ),
                {"e": address},
            )
        async with app_engine.begin() as conn:
            assert await _confirm_status(conn, "c1") == "caducado"
            assert await _confirm_status(conn, "no-existe") == "invalido"
    finally:
        await _clean(owner_engine, address)


# --- Retention ---------------------------------------------------------------


async def test_the_sweep_NEVER_deletes_an_unsubscribe(app_engine, owner_engine, address):
    """The property that holds up the whole unsubscribe policy.

    If the sweep took the unsubscribes away, that address could receive mail again
    once the deadline passed — the suppression list would be a suppression list
    with an expiry date, i.e. none at all. The row is aged far beyond any deadline
    so that it can only survive for this reason.
    """
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
            await _unsubscribe_status(conn, "b1")
        async with owner_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.platform','on',true)"))
            await conn.execute(
                text(
                    "UPDATE waitlist_signup SET created_at = now() - INTERVAL '10 years', "
                    "unsubscribed_at = now() - INTERVAL '10 years' WHERE email = :e"
                ),
                {"e": address},
            )
            await conn.execute(text("SELECT app_platform_waitlist_purge(1, 1, 1)"))
            vive = (
                await conn.execute(
                    text("SELECT count(*) FROM app_platform_waitlist() WHERE email = :e"),
                    {"e": address},
                )
            ).scalar_one()
        assert vive == 1
    finally:
        await _clean(owner_engine, address)


async def test_the_sweep_DOES_delete_what_nobody_confirmed(app_engine, owner_engine, address):
    """Nobody consented to anything, so once the link's deadline passes there is no
    legal basis to keep it — and half of them could belong to somebody signed up by
    a third party.
    """
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
        async with owner_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.platform','on',true)"))
            await conn.execute(
                text(
                    "UPDATE waitlist_signup SET created_at = now() - INTERVAL '99 days' "
                    "WHERE email = :e"
                ),
                {"e": address},
            )
            await conn.execute(text("SELECT app_platform_waitlist_purge(30, 365, 90)"))
            vive = (
                await conn.execute(
                    text("SELECT count(*) FROM app_platform_waitlist() WHERE email = :e"),
                    {"e": address},
                )
            ).scalar_one()
        assert vive == 0
    finally:
        await _clean(owner_engine, address)


# --- Granting access ---------------------------------------------------------


async def test_only_somebody_who_confirmed_can_be_invited(app_engine, owner_engine, address):
    """The panel's button is not what protects this: the `WHERE` protects it.

    Inviting an unconfirmed address would mean sending the access mail to somebody
    who never said that address was theirs — the failure the double opt-in exists
    to prevent, committed from our side.
    """
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
        async with owner_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.platform','on',true)"))
            row = (
                await conn.execute(
                    text("SELECT id FROM app_platform_waitlist() WHERE email = :e"),
                    {"e": address},
                )
            ).scalar_one()
            unconfirmed = (
                await conn.execute(
                    text("SELECT app_platform_waitlist_invite(:i, 'yo@test')"), {"i": row}
                )
            ).scalar_one()
        assert unconfirmed is None

        async with app_engine.begin() as conn:
            assert await _confirm_status(conn, "c1") == "ok"
        async with owner_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.platform','on',true)"))
            first_one = (
                await conn.execute(
                    text("SELECT app_platform_waitlist_invite(:i, 'yo@test')"), {"i": row}
                )
            ).scalar_one()
            # And not twice: the second one finds no row to mark.
            second_one = (
                await conn.execute(
                    text("SELECT app_platform_waitlist_invite(:i, 'yo@test')"), {"i": row}
                )
            ).scalar_one()
        assert first_one == address
        assert second_one is None
    finally:
        await _clean(owner_engine, address)
