# SPDX-License-Identifier: AGPL-3.0-or-later
"""The handsets that can be rung: `device_push_tokens` under FORCE (0118, #263).

Sibling of `test_user_notifications_rls.py`, and it pins the four properties the
push channel is built on. Three of them fail SILENTLY when they break, which is
why they are measured against the live database and not against the routes:

  - **a person sees and forgets their OWN handsets and nobody else's**, and with
    no `app.user_id` at all, nothing;
  - **the application role cannot INSERT**: registration goes through
    `app_register_push_token`, because the upsert has to overwrite a row the
    caller cannot see — the same handset linked to somebody else yesterday;
  - **revoking the credential takes the handset out of the sweep** even though it
    does NOT delete the row (`routes/extension.py`: «revoked, not deleted»), and
    DELETING the credential row does delete it, through the cascade;
  - **the definer refuses a credential that is gone**, with `NULL` and not an
    error, because the route reads that as «link again».

Requires the local stack (`docker compose up -d postgres` and
`alembic upgrade head`). Skips when a role is unreachable — never passes silently.
"""

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from test_user_notifications_rls import ADMIN_URL, APP_URL

from aerset_domain.persistence.database import build_engine

pytestmark = pytest.mark.asyncio

TOKEN = "ExponentPushToken[test-{}]"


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
async def app_engine():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def studio(owner_engine):
    """One studio, two people in it, one extension credential each.

    Two people of the SAME studio on purpose: the tenant half of the policy is the
    ordinary one and would hide a colleague of another studio anyway. What has to
    be measured is that the PERSON half bites where the tenant does not.
    """
    mark = uuid.uuid4().hex[:8]
    tenant = f"dpt-{mark}"
    ana, luis = f"dpt-ana-{mark}", f"dpt-luis-{mark}"
    credentials: dict[str, str] = {}
    async with owner_engine.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": tenant},
        )
        for who in (ana, luis):
            await conn.execute(
                text(
                    'INSERT INTO "user" (id, name, email) '
                    "VALUES (:id, :id, :id || '@example.test')"
                ),
                {"id": who},
            )
            await conn.execute(
                text(
                    'INSERT INTO "member"(id,"organizationId","userId",role,"createdAt") '
                    "VALUES (:id,:org,:u,'member', now())"
                ),
                {"id": f"m-{who}", "org": tenant, "u": who},
            )
            credentials[who] = str(
                (
                    await conn.execute(
                        text(
                            "INSERT INTO extension_tokens(tenant_id, user_id, token_hash, name) "
                            "VALUES (:t, :u, :h, 'Teléfono') RETURNING id"
                        ),
                        {"t": tenant, "u": who, "h": uuid.uuid4().hex * 2},
                    )
                ).scalar_one()
            )
    yield tenant, ana, luis, credentials
    async with owner_engine.begin() as conn:
        # `organization` cascades to `member`, `extension_tokens` and
        # `device_push_tokens`; `"user"` cascades to the last one too.
        await conn.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": tenant})
        await conn.execute(text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [ana, luis]})


async def _register(conn, credential: str, token: str, platform: str = "ios") -> str | None:
    """Through the ONE door, exactly as `routes/devices.py` does it."""
    written = (
        await conn.execute(
            text("SELECT app_register_push_token(CAST(:c AS uuid), :t, :p, '0.1.0')"),
            {"c": credential, "t": token, "p": platform},
        )
    ).scalar()
    return str(written) if written is not None else None


async def _as(conn, tenant: str | None, user_id: str | None) -> None:
    await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant or ""})
    await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": user_id or ""})


# ─────────────────────────────────────────────────── the person frontier ──


async def test_a_person_sees_only_their_own_handset(app_engine, owner_engine, studio):
    tenant, ana, luis, credentials = studio
    async with owner_engine.begin() as conn:
        await _register(conn, credentials[ana], TOKEN.format("ana"))
        await _register(conn, credentials[luis], TOKEN.format("luis"))

    async with app_engine.begin() as conn:
        await _as(conn, tenant, ana)
        mine = (
            (await conn.execute(text("SELECT push_token FROM device_push_tokens"))).scalars().all()
        )
    assert mine == [TOKEN.format("ana")]

    async with app_engine.begin() as conn:
        await _as(conn, tenant, luis)
        theirs = (
            (await conn.execute(text("SELECT push_token FROM device_push_tokens"))).scalars().all()
        )
    assert theirs == [TOKEN.format("luis")]


async def test_with_no_person_context_nothing_is_seen(app_engine, owner_engine, studio):
    """The tenant alone is not enough, and this is the trap the whole file is for:
    a route that forgets `set_user_context` reads zero rows and no error."""
    tenant, ana, _, credentials = studio
    async with owner_engine.begin() as conn:
        await _register(conn, credentials[ana], TOKEN.format("ana-2"))
    async with app_engine.begin() as conn:
        await _as(conn, tenant, None)
        rows = (await conn.execute(text("SELECT count(*) FROM device_push_tokens"))).scalar_one()
    assert rows == 0


async def test_a_person_cannot_forget_anothers_handset(app_engine, owner_engine, studio):
    tenant, ana, luis, credentials = studio
    async with owner_engine.begin() as conn:
        await _register(conn, credentials[ana], TOKEN.format("ana-3"))

    # Luis aims at Ana's token by name: the policy hides it, so zero rows and no
    # error — the shape of a DELETE that fails closed, and the reason
    # `DELETE /v1/devices/push-token/{token}` answers 204 either way.
    async with app_engine.begin() as conn:
        await _as(conn, tenant, luis)
        gone = (
            await conn.execute(
                text("DELETE FROM device_push_tokens WHERE push_token = :t"),
                {"t": TOKEN.format("ana-3")},
            )
        ).rowcount
    assert gone == 0

    async with app_engine.begin() as conn:
        await _as(conn, tenant, ana)
        mine = (
            await conn.execute(
                text("DELETE FROM device_push_tokens WHERE push_token = :t"),
                {"t": TOKEN.format("ana-3")},
            )
        ).rowcount
    assert mine == 1


async def test_the_app_role_cannot_register_by_hand(app_engine, studio):
    """`INSERT` is revoked, so this fails LOUDLY before any policy is consulted.

    It is the half that makes the definer meaningful: with the grant in place a
    route could plant a handset without going through the door that reads who the
    credential belongs to.
    """
    tenant, ana, _, credentials = studio
    async with app_engine.begin() as conn:
        await _as(conn, tenant, ana)
        with pytest.raises((ProgrammingError, DBAPIError)):
            await conn.execute(
                text(
                    "INSERT INTO device_push_tokens "
                    "(tenant_id, user_id, extension_token_id, push_token, platform) "
                    "VALUES (:t, :u, CAST(:c AS uuid), :k, 'ios')"
                ),
                {"t": tenant, "u": ana, "c": credentials[ana], "k": TOKEN.format("by-hand")},
            )


# ──────────────────────────────────────────── the credential is the anchor ──


async def test_the_door_moves_a_handset_between_people(owner_engine, app_engine, studio):
    """The same phone, re-linked to a colleague. This is why the upsert is a
    definer: the row Luis has to overwrite is one his own policy hides."""
    tenant, ana, luis, credentials = studio
    handed_over = TOKEN.format("handed-over")
    async with owner_engine.begin() as conn:
        first = await _register(conn, credentials[ana], handed_over)
        second = await _register(conn, credentials[luis], handed_over)
    # ONE row, and it is the same row: the identity of a handset is its token.
    assert first is not None and first == second

    async with app_engine.begin() as conn:
        await _as(conn, tenant, ana)
        assert (
            await conn.execute(text("SELECT count(*) FROM device_push_tokens"))
        ).scalar_one() == 0
    async with app_engine.begin() as conn:
        await _as(conn, tenant, luis)
        assert (
            (await conn.execute(text("SELECT push_token FROM device_push_tokens"))).scalars().all()
        ) == [handed_over]


async def test_a_revoked_credential_leaves_the_sweep(owner_engine, studio):
    """Revoking does not delete the row, so the JOIN inside
    `app_platform_push_tokens()` is the only thing standing between a credential
    that was taken away this morning and a phone that keeps buzzing."""
    _, ana, _, credentials = studio
    token = TOKEN.format("revoked")
    async with owner_engine.begin() as conn:
        await _register(conn, credentials[ana], token)
        before = (
            (await conn.execute(text("SELECT push_token FROM app_platform_push_tokens()")))
            .scalars()
            .all()
        )
        assert token in before

        await conn.execute(
            text("UPDATE extension_tokens SET revoked_at = now() WHERE id = CAST(:c AS uuid)"),
            {"c": credentials[ana]},
        )
        after = (
            (await conn.execute(text("SELECT push_token FROM app_platform_push_tokens()")))
            .scalars()
            .all()
        )
    assert token not in after
    # The row is still THERE: revoking is not a delete, and asserting that is what
    # stops somebody «simplifying» the JOIN away later.
    async with owner_engine.begin() as conn:
        assert (
            await conn.execute(
                text("SELECT count(*) FROM device_push_tokens WHERE push_token = :t"),
                {"t": token},
            )
        ).scalar_one() == 1


async def test_deleting_the_credential_cascades_the_handset(owner_engine, studio):
    _, ana, _, credentials = studio
    token = TOKEN.format("cascade")
    async with owner_engine.begin() as conn:
        await _register(conn, credentials[ana], token)
        await conn.execute(
            text("DELETE FROM extension_tokens WHERE id = CAST(:c AS uuid)"),
            {"c": credentials[ana]},
        )
        left = (
            await conn.execute(
                text("SELECT count(*) FROM device_push_tokens WHERE push_token = :t"),
                {"t": token},
            )
        ).scalar_one()
    assert left == 0


async def test_the_door_refuses_a_credential_that_is_gone(owner_engine, studio):
    """`NULL` and never an error: the route turns it into «vuelve a enlazar», the
    same answer the three ways a credential dies already get."""
    _, ana, _, credentials = studio
    async with owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE extension_tokens SET revoked_at = now() WHERE id = CAST(:c AS uuid)"),
            {"c": credentials[ana]},
        )
        assert await _register(conn, credentials[ana], TOKEN.format("dead")) is None
        assert await _register(conn, str(uuid.uuid4()), TOKEN.format("invented")) is None


async def test_the_door_refuses_a_platform_it_cannot_ring(owner_engine, studio):
    """The `CHECK` of 0118, reached through the definer. `web` is the value that
    would arrive from `expo start --web`, which is a real surface of this app and
    deliberately not a push target."""
    _, ana, _, credentials = studio
    async with owner_engine.connect() as conn:
        with pytest.raises((ProgrammingError, DBAPIError)):
            async with conn.begin():
                await _register(conn, credentials[ana], TOKEN.format("web"), platform="web")


# ────────────────────────────────────────────────────── the push bookkeeping ──


async def test_the_push_mark_is_not_the_apps_to_write(app_engine):
    """`pushed_at` is the worker's, on BOTH bells.

    0117 narrowed the application role to `UPDATE (read_at)` and a column added
    afterwards is not covered by a column-level grant, so this needed no `REVOKE`
    — which is exactly why it is asserted rather than assumed: a later migration
    that re-grants `UPDATE` on the whole table to fix something else would hand
    the API a column that decides whether a phone rings twice.
    """
    async with app_engine.begin() as conn:
        for table in ("user_notifications", "notifications"):
            readable = (
                await conn.execute(
                    text("SELECT has_column_privilege(current_user, :t, 'pushed_at', 'SELECT')"),
                    {"t": table},
                )
            ).scalar()
            writable = (
                await conn.execute(
                    text("SELECT has_column_privilege(current_user, :t, 'pushed_at', 'UPDATE')"),
                    {"t": table},
                )
            ).scalar()
            assert readable is True, table
            assert writable is False, table


async def test_the_credential_says_which_one_it_is(owner_engine):
    """`app_use_extension_token` returns `id` since 0118.

    Without it `Principal.extension_token_id` is always `None`, every registration
    is a 403 and the push channel is dark with nothing red anywhere.
    """
    async with owner_engine.begin() as conn:
        shape = (
            (
                await conn.execute(
                    text(
                        "SELECT pg_get_function_result(p.oid) FROM pg_proc p "
                        "JOIN pg_namespace n ON n.oid = p.pronamespace "
                        "WHERE n.nspname = 'public' AND p.proname = 'app_use_extension_token'"
                    )
                )
            )
            .scalar_one()
            .lower()
        )
    for column in ("id uuid", "user_id text", "tenant_id text"):
        assert column in shape, shape
