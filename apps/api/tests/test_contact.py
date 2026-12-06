# SPDX-License-Identifier: AGPL-3.0-or-later
"""The properties of the public contact form, against the real database.

Issue #216. Everything that decides here is SQL —the six functions of migration
0085— so a double in Python would check that the string exists, not that
PostgreSQL understands it the same way. It is tested with the application role
where the product uses the application role, and with the owner where it uses
the owner.

And there is a probe that **manufactures the failure on purpose**: clones of the
two public functions without their `set_config('app.platform', …)`, with a
`NOSUPERUSER NOBYPASSRLS` owner. Without it, everything below would pass just
the same with the switch taken out, because the local owner is a superuser and
skips RLS — which is exactly how the tests of 0021, 0048 and 0039 sat green for
months with the failure right in front of them.

**And that probe corrected what this repository takes as read**: the `FORCE`
trap does not always answer «zero rows and no error». It depends on the
operation — the `INSERT` blows up and the `SELECT` lies in silence. See
`test_without_the_switch_the_insert_BLOWS_UP_and_the_validation_LIES`.

Needs the local stack. Skipped (never silently passed) when it is unreachable.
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

#: As in `test_platform_cross_tenant.py` and `test_definer_under_force.py`: the
#: role lives as long as the test session and only listens on the development
#: database.
PROBE_PASSWORD = "probe"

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
    return f"contacto-{uuid.uuid4().hex[:10]}@ejemplo.test"


async def _write(
    conn, email: str, *, token: str, message: str = "Hola, una duda.", reenvio: int = 15
) -> str:
    return (
        await conn.execute(
            text(
                "SELECT app_contact_submit('Ana', :e, :m, :t, 72, :r, 'test', 'texto consentido')"
            ),
            {"e": email, "m": message, "t": _h(token), "r": reenvio},
        )
    ).scalar_one()


async def _validate(conn, token: str) -> str:
    return (
        await conn.execute(text("SELECT app_contact_validate(:t)"), {"t": _h(token)})
    ).scalar_one()


async def _rows(owner_engine, email: str) -> list:
    async with owner_engine.connect() as conn:
        return (
            (
                await conn.execute(
                    text(
                        "SELECT id, message, validated_at, replied_at, replied_by, reply_body "
                        # `, id` breaks the tie: both rows of the cooldown test are
                        # written in one transaction, so they share `now()` to the
                        # microsecond — the `agent_messages` trap, in a test.
                        "FROM app_platform_contact_messages() WHERE email = :e ORDER BY created_at, id"
                    ),
                    {"e": email},
                )
            )
            .mappings()
            .all()
        )


async def _envejecer(owner_engine, email: str, column: str, days: int) -> None:
    """Moves a date backwards. It is the only way to cross a deadline without waiting.

    With `make_interval` and not with `INTERVAL :i`: the interval literal is
    resolved when the statement is parsed, so a parameter there is a syntax
    error in the driver (seen by running it). The column IS interpolated, and it
    can only come out of this file.
    """
    async with owner_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.platform','on',true)"))
        await conn.execute(
            text(
                f"UPDATE contact_message SET {column} = now() - make_interval(days => :d) "
                "WHERE email = :e"
            ),
            {"d": days, "e": email},
        )


async def _clean(owner_engine, email: str) -> None:
    async with owner_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.platform','on',true)"))
        await conn.execute(text("DELETE FROM contact_message WHERE email = :e"), {"e": email})


# --- The frontier ------------------------------------------------------------


async def test_the_application_role_cannot_read_the_table(app_engine):
    """The property that matters most about this table, and the reason for its design.

    It is a list of addresses and of texts written in private by people who are
    not customers yet, and the failure that ruins it is not an attack: it is a
    `SELECT` with no `WHERE` in a new route. Here there is no `WHERE` to forget
    because there is no `SELECT` possible — the role does not even have read, so
    the attempt blows up instead of returning extra rows. It is 0067 applied.
    """
    async with app_engine.connect() as conn:
        with pytest.raises(Exception) as exc:
            await conn.execute(text("SELECT count(*) FROM contact_message"))
    assert "permission denied" in str(exc.value).lower()


async def test_the_application_role_cannot_open_the_panels_door(app_engine):
    """The platform functions are granted to nobody.

    A `SECURITY DEFINER` over this table opened up to the application role would
    be the whole inbox served from any public route that got it wrong.
    """
    # One connection PER function: the first rejection aborts the transaction,
    # and the following statements would answer `InFailedSQLTransactionError` —
    # that is, the second `raises` would pass for the wrong reason.
    for function in (
        "app_platform_contact_messages()",
        "app_platform_contact_purge(1, 1, 1)",
        "app_platform_contact_forget('00000000-0000-0000-0000-000000000000'::uuid)",
    ):
        async with app_engine.connect() as conn:
            with pytest.raises(Exception) as exc:
                await conn.execute(text(f"SELECT * FROM {function}"))
        assert "permission denied" in str(exc.value).lower(), function


async def test_the_application_role_CAN_call_both_doors(app_engine, owner_engine, address):
    """And both work: otherwise the public form would be broken."""
    try:
        async with app_engine.begin() as conn:
            assert await _write(conn, address, token="t1") == "nueva"
            assert await _validate(conn, "t1") == "ok"
    finally:
        await _clean(owner_engine, address)


# --- The amplifier -----------------------------------------------------------


async def test_the_same_address_does_not_get_two_mails_in_a_row(app_engine, owner_engine, address):
    """The amplifier's brake, and the DATABASE imposes it in the same statement.

    Without this, pasting a third party's address into the form and clicking a
    thousand times sends a thousand of our mails to somebody who asked for none.
    The caller only sends mail on `nueva`.

    **And inside the window NOTHING is written**, which is the other half:
    storing without sending would leave the attacker filling the table for free
    with rows the panel is never going to see.
    """
    try:
        async with app_engine.begin() as conn:
            assert await _write(conn, address, token="t1") == "nueva"
            assert await _write(conn, address, token="t2", message="otro") == "en_espera"
        assert len(await _rows(owner_engine, address)) == 1
        # And the second attempt's token does not exist, because nothing was written.
        async with app_engine.begin() as conn:
            assert await _validate(conn, "t2") == "invalido"
    finally:
        await _clean(owner_engine, address)


async def test_past_the_cooldown_a_NEW_message_is_written(app_engine, owner_engine, address):
    """And here is the difference with the waiting list: these are TWO rows.

    There an address IS a row (`UNIQUE`) and the second attempt rotates that
    row's token. Here a person can write to us about two different things, so
    the second message is a message, and the first one's link still works.
    """
    try:
        async with app_engine.begin() as conn:
            await _write(conn, address, token="t1", message="primero")
            # `reenvio = 0` crosses the window without waiting fifteen minutes.
            assert await _write(conn, address, token="t2", message="segundo", reenvio=0) == "nueva"
        rows = await _rows(owner_engine, address)
        assert [f["message"] for f in rows] == ["primero", "segundo"]
        async with app_engine.begin() as conn:
            assert await _validate(conn, "t1") == "ok"
            assert await _validate(conn, "t2") == "ok"
    finally:
        await _clean(owner_engine, address)


# --- Clicking twice ----------------------------------------------------------


async def test_validating_twice_says_it_was_already_done(app_engine, owner_engine, address):
    """Common and not an error: plenty of people click twice just in case.

    And `validated_at` does not move — it is the date on which that person said
    yes, not the date of the last click.
    """
    try:
        async with app_engine.begin() as conn:
            await _write(conn, address, token="t1")
            assert await _validate(conn, "t1") == "ok"
        first_one = (await _rows(owner_engine, address))[0]["validated_at"]
        async with app_engine.begin() as conn:
            assert await _validate(conn, "t1") == "ya_estaba"
        second_one = (await _rows(owner_engine, address))[0]["validated_at"]
        assert first_one == second_one
    finally:
        await _clean(owner_engine, address)


async def test_an_expired_link_is_told_apart_from_one_that_does_not_exist(
    app_engine, owner_engine, address
):
    """And `caducado` is checked AFTER `ya_estaba`.

    Somebody who validated a month ago and clicks the old mail's link again has
    to read that it was already done, which is precisely when the link has
    already expired — that is, the moment in which that ordering decides the
    sentence.
    """
    try:
        async with app_engine.begin() as conn:
            await _write(conn, address, token="t1")
        await _envejecer(owner_engine, address, "token_expires_at", 1)
        async with app_engine.begin() as conn:
            assert await _validate(conn, "t1") == "caducado"
            assert await _validate(conn, "no-existe") == "invalido"

        # And the same expired link, over an already validated row, says «ya
        # estaba»: the order of the branches is what decides.
        async with owner_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.platform','on',true)"))
            await conn.execute(
                text("UPDATE contact_message SET validated_at = now() WHERE email = :e"),
                {"e": address},
            )
        async with app_engine.begin() as conn:
            assert await _validate(conn, "t1") == "ya_estaba"
    finally:
        await _clean(owner_engine, address)


async def test_a_token_that_does_not_exist_says_nothing_about_anybody(app_engine):
    """`invalido` and that is all: no «that address is not here», nothing like it.

    Both public functions are entered through a hash, so there is no way to
    enumerate; what is left to take care of is that the ANSWER does not tell
    anything either.
    """
    async with app_engine.begin() as conn:
        assert await _validate(conn, "no-existe") == "invalido"


# --- Answering ---------------------------------------------------------------


async def test_only_what_is_VALIDATED_can_be_answered(app_engine, owner_engine, address):
    """The panel is not what protects this: the `WHERE` protects it.

    Answering an unvalidated message would be sending our reply to an address
    nobody has proved belongs to whoever wrote it — the failure validation
    exists to prevent, committed from our own side.
    """
    try:
        async with app_engine.begin() as conn:
            await _write(conn, address, token="t1")
        row = (await _rows(owner_engine, address))[0]

        async with owner_engine.begin() as conn:
            unvalidated = (
                await conn.execute(
                    text("SELECT app_platform_contact_reply(:i, 'respuesta', 'yo@test')"),
                    {"i": row["id"]},
                )
            ).scalar_one()
        assert unvalidated is None

        async with app_engine.begin() as conn:
            assert await _validate(conn, "t1") == "ok"
        async with owner_engine.begin() as conn:
            first_one = (
                await conn.execute(
                    text("SELECT app_platform_contact_reply(:i, 'respuesta', 'yo@test')"),
                    {"i": row["id"]},
                )
            ).scalar_one()
            # And NOT twice: this is not a thread, and a second mail saying
            # «te hemos contestado» would arrive with nothing to place it.
            second_one = (
                await conn.execute(
                    text("SELECT app_platform_contact_reply(:i, 'otra', 'yo@test')"),
                    {"i": row["id"]},
                )
            ).scalar_one()
        assert first_one == address
        assert second_one is None

        # What was answered stays stored with the row: it is the trace of what
        # we said to whom, and without it, three months later, you know THAT it
        # was answered and not WHAT was answered.
        guardada = (await _rows(owner_engine, address))[0]
        assert guardada["reply_body"] == "respuesta"
        assert guardada["replied_by"] == "yo@test"
        assert guardada["replied_at"] is not None
    finally:
        await _clean(owner_engine, address)


# --- Retention ---------------------------------------------------------------


async def _purgar(owner_engine, *, unvalidated: int, unanswered: int, contestados: int) -> None:
    async with owner_engine.begin() as conn:
        await conn.execute(
            text("SELECT app_platform_contact_purge(:a, :b, :c)"),
            {"a": unvalidated, "b": unanswered, "c": contestados},
        )


async def test_the_sweep_takes_what_nobody_validated(app_engine, owner_engine, address):
    """Nobody has proved that address is theirs, so once the link's deadline has
    passed the only thing that justified keeping it was the link working — and
    half of these rows could belong to somebody another person wrote in for."""
    try:
        async with app_engine.begin() as conn:
            await _write(conn, address, token="t1")
        await _envejecer(owner_engine, address, "created_at", 99)
        await _purgar(owner_engine, unvalidated=30, unanswered=180, contestados=365)
        assert await _rows(owner_engine, address) == []
    finally:
        await _clean(owner_engine, address)


async def test_the_sweep_takes_what_was_validated_and_never_answered(
    app_engine, owner_engine, address
):
    """The deadline the issue left to be decided. It counts from the VALIDATION."""
    try:
        async with app_engine.begin() as conn:
            await _write(conn, address, token="t1")
            await _validate(conn, "t1")
        await _envejecer(owner_engine, address, "validated_at", 200)
        # Within the deadline it is not touched: the sweep applies the number,
        # not an eyeballed age.
        await _purgar(owner_engine, unvalidated=30, unanswered=365, contestados=365)
        assert len(await _rows(owner_engine, address)) == 1
        await _purgar(owner_engine, unvalidated=30, unanswered=180, contestados=365)
        assert await _rows(owner_engine, address) == []
    finally:
        await _clean(owner_engine, address)


async def test_NO_row_is_immortal(app_engine, owner_engine, address):
    """The difference with the waiting list, and it is deliberate.

    There an unsubscription is NEVER deleted, because the row IS the suppression
    list. Here there is no unsubscription to honour, so the three branches cover
    the three states and what was answered expires too: a state with no branch
    would be a message stored for ever, which is the opposite of a retention
    policy.
    """
    try:
        async with app_engine.begin() as conn:
            await _write(conn, address, token="t1")
            await _validate(conn, "t1")
        row = (await _rows(owner_engine, address))[0]
        async with owner_engine.begin() as conn:
            await conn.execute(
                text("SELECT app_platform_contact_reply(:i, 'ya está', 'yo@test')"),
                {"i": row["id"]},
            )
        await _envejecer(owner_engine, address, "replied_at", 400)
        await _purgar(owner_engine, unvalidated=30, unanswered=180, contestados=365)
        assert await _rows(owner_engine, address) == []
    finally:
        await _clean(owner_engine, address)


async def test_deletion_on_request_also_reaches_what_is_NOT_validated(
    app_engine, owner_engine, address
):
    """It is exactly what has to be deletable when the person complaining is
    somebody who was impersonated: their address is in a row the panel does not
    show and that would delete itself in thirty days, and «wait a month» is not
    an answer."""
    try:
        async with app_engine.begin() as conn:
            await _write(conn, address, token="t1")
        row = (await _rows(owner_engine, address))[0]
        async with owner_engine.begin() as conn:
            deleted = (
                await conn.execute(text("SELECT app_platform_contact_forget(:i)"), {"i": row["id"]})
            ).scalar_one()
        assert deleted == 1
        assert await _rows(owner_engine, address) == []
    finally:
        await _clean(owner_engine, address)


# --- The probe: the `app.platform` switch is what holds all of this up --------


#: The two public functions, cloned WITHOUT their switch. Both are measured
#: because **they fail in different ways**, and that is half the finding.
_A_CLONAR = {
    # The 9-argument form: the one the API calls since migration 0165 (the 8-argument
    # one stays for the pods that have not rolled yet, and is covered by
    # `test_public_forms_remember_their_language.py`).
    "app_contact_submit": "text, text, text, text, integer, integer, text, text, text",
    "app_contact_validate": "text",
}


@pytest_asyncio.fixture
async def clones_without_the_switch(owner_engine):
    """Copies of the two public functions WITHOUT their `set_config`, under an ordinary owner.

    This is production's shape —`NOSUPERUSER NOBYPASSRLS`, member of the owner—
    and the only one under which this switch does anything: the local owner is a
    superuser and skips RLS, so a test calling the real function cannot assert
    anything about the switch. It is `test_definer_under_force.py`'s probe, set to
    manufacture the failure on purpose.

    The body is NOT transcribed: it comes out of `pg_get_functiondef()`, i.e. out
    of what is deployed, and the line that turns the switch on is removed from
    it. A hand-written copy would be a second truth that drifts from the first
    the day somebody edits the migration.
    """
    mark = uuid.uuid4().hex[:8]
    role = f"rls_contacto_{mark}"
    names = {original: f"clon_{mark}_{original}" for original in _A_CLONAR}

    async with owner_engine.begin() as conn:
        owner_role = (await conn.execute(text("SELECT current_user"))).scalar_one()
        await conn.execute(
            text(
                f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{PROBE_PASSWORD}' "
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT"
            )
        )
        await conn.execute(text(f'GRANT "{owner_role}" TO "{role}"'))

        for original, kinds in _A_CLONAR.items():
            definition = (
                await conn.execute(
                    text(
                        "SELECT pg_get_functiondef(p.oid) FROM pg_proc p "
                        "JOIN pg_namespace n ON n.oid = p.pronamespace "
                        "WHERE n.nspname = 'public' AND p.proname = :n "
                        # Overloads exist since 0165: pick the form the API calls.
                        "AND (SELECT string_agg(format_type(t, NULL), ', ') "
                        "     FROM unnest(p.proargtypes::oid[]) AS t) = :kinds"
                    ),
                    {"n": original, "kinds": kinds},
                )
            ).scalar_one()
            clon = definition.replace(
                f"FUNCTION public.{original}(", f"FUNCTION public.{names[original]}(", 1
            )
            # EXACTLY what turns the switch on is removed. If the migration
            # stops carrying that line, this `assert` falls and the probe cannot
            # pass vacuously — which is the failure mode of any textual probe
            # and what made the 0021 tests useless.
            encendido = "PERFORM set_config('app.platform', 'on', true);"
            assert encendido in clon, f"{original} no longer flips the switch"
            await conn.execute(text(clon.replace(encendido, "")))
            await conn.execute(
                text(f'ALTER FUNCTION public.{names[original]}({kinds}) OWNER TO "{role}"')
            )

    yield names

    async with owner_engine.begin() as conn:
        for name in names.values():
            await conn.execute(text(f"DROP FUNCTION IF EXISTS public.{name} CASCADE"))
        await conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))


async def test_without_the_switch_the_insert_BLOWS_UP_and_the_validation_LIES(
    owner_engine, clones_without_the_switch, address
):
    """The probe that bites, and it brings a correction to what this repository
    takes as read: **the `FORCE` trap is not always silent, it depends on the
    OPERATION.**

    Measured here, with an ordinary owner and with `app.platform` off:

    - **The `INSERT` fails loudly**: `new row violates row-level security policy
      for table "contact_message"`. A `WITH CHECK` that does not match is an
      error, not one row fewer — so a deployment with this function written
      wrong would be seen on day one, with a 500 on the form.
    - **The validation's `SELECT` answers `invalido`, silently and with the row
      right there.** That is the expensive failure: every person who clicks
      their button reads «this link does not look familiar», nobody ever reaches
      the panel, and there is not one error in any log.

    That is, the eight bites `CLAUDE.md` documents describe the READING half of
    the problem. What has to be checked is still the same —that the switch is
    there— but the symptom you look for while debugging is not the same in the
    two directions.
    """
    try:
        # 1. The insert, with no switch: it blows up.
        with pytest.raises(Exception) as exc:
            async with owner_engine.begin() as conn:
                await conn.execute(
                    text(
                        f"SELECT {clones_without_the_switch['app_contact_submit']}"
                        "('Ana', :e, 'hola', :t, 72, 15, 'test', 'consentido', 'es')"
                    ),
                    {"e": address, "t": _h("sonda")},
                )
        assert "row-level security policy" in str(exc.value).lower()
        assert await _rows(owner_engine, address) == []

        # 2. With the switch —the real function— it writes.
        async with owner_engine.begin() as conn:
            real = (
                await conn.execute(
                    text(
                        "SELECT app_contact_submit"
                        "('Ana', :e, 'hola', :t, 72, 15, 'test', 'consentido', 'es')"
                    ),
                    {"e": address, "t": _h("real")},
                )
            ).scalar_one()
        assert real == "nueva"
        assert len(await _rows(owner_engine, address)) == 1

        # 3. And the validation with no switch LIES about a token that exists.
        async with owner_engine.begin() as conn:
            ciega = (
                await conn.execute(
                    text(f"SELECT {clones_without_the_switch['app_contact_validate']}(:t)"),
                    {"t": _h("real")},
                )
            ).scalar_one()
        assert ciega == "invalido"

        # 4. The real one, over the SAME token, says yes.
        async with owner_engine.begin() as conn:
            buena = (
                await conn.execute(text("SELECT app_contact_validate(:t)"), {"t": _h("real")})
            ).scalar_one()
        assert buena == "ok"
    finally:
        await _clean(owner_engine, address)
