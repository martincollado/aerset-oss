# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a worker test OWNS, and the two shapes that make it own it.

The root `conftest.py` stops a SECOND pytest from sharing this database. It says so
itself: it is **not** a guard against the local `worker` container, nor against the
developer's own `dev-tenant` rows, and «a test that must survive it isolates its rows
instead». This file is that isolation, written once instead of six times.

## What was measured, on 2026-09-12, with the container UP

A canary was planted — one studio of its own (`canary-tenant`), one account, one
notice per `kind`, one published spot, one queued import, one `dji:keychain` window —
and then one test of each suite was run. What each suite ate:

| suite | statement | the canary lost |
|---|---|---|
| `test_dji_import.py` | `DELETE FROM flight_import_jobs WHERE status='queued'` | its queued import **and `dev-tenant`'s** |
| `test_dji_import.py` | `DELETE FROM rate_limit WHERE bucket LIKE 'dji:keychain%'` | the platform's DJI brake |
| `test_battery_health_sweep.py` | `DELETE FROM notifications WHERE kind = 'BATTERY_HEALTH'` | its battery notice |
| `test_fleet_alerts.py` | `DELETE FROM notifications WHERE kind = 'FLEET_ALERT'` | its fleet notice |
| `test_training_currency.py` | `… WHERE kind = 'TRAINING_CURRENCY'` (both bells) | its studio notice **and the person's** |
| `test_spot_suggestions.py` | `DELETE FROM spots WHERE slug LIKE 'probe-%'` | its published spot |

None of those columns can name the rows of the test that wrote them: `status`, `kind`
and `bucket` are what the PRODUCT selects by, which is the whole point of a platform
job — and a prefix (`probe-%`, `uf-%`) is a convention and not an owner, which the
same measurement showed by naming its canary `uf-canary-user` and watching it go.

## And a second measurement, which is the other half of the bill

`SELECT count(*) FROM organization` answered **8.472** on the day this was written:
2.664 `dji-…`, 1.396 `bat-…`, 1.085 `fleet-…`, 865 `field-…`, 856 `crew-…` — five of
the six suites above had never removed a studio they made. That is not only debris:
these jobs walk EVERY tenant, so one test of `test_battery_health_sweep.py` took
**71 s** against that pile. Owning the rows buys the speed back.

## The two shapes

* **`owning_factory`** — for a job that is per TENANT (`check_battery_health`,
  `check_fleet_alerts`, `check_training_currency`, `suggest_spots`). The rows live in
  `public` because the job reads them there; what makes them the test's own is that
  the studio, the account and the spot are REMEMBERED as they are written and removed
  by id on the way out. `DELETE FROM organization` cascades to every tenant table
  (`notifications`, `equipment`, `flights`, `crew_members`, `locations`,
  `flight_import_jobs`, …) and `DELETE FROM "user"` to `user_notifications`, so the
  teardown is three statements and not thirty. Assertions in those four files were
  already `WHERE tenant_id = :t` / `WHERE user_id = :u`, so a stranger's notice is
  invisible to them anyway — which is why the broad `DELETE` bought nothing.

* **`private_queue_factory`** — for a job that reads a QUEUE (`import_dji_logs`,
  `export_histories`). A queue is global to the database and so is a doorbell, so
  ownership here means a SCHEMA of its own: the table rebuilt from `public`'s own
  definition (`LIKE … INCLUDING ALL`), its RLS replayed out of `pg_policy`, and every
  `SECURITY DEFINER` door copied out of `pg_get_functiondef` with one schema
  substituted — so the statements under test are still the real ones. This is 77d's
  shape from `test_history_export.py`, moved here because a second copy of it would
  be a second definition that drifts (which is that fixture's own argument for
  reading every piece out of the catalogue instead of writing it down).
"""

from __future__ import annotations

import os
import re
import uuid
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

#: The URL every worker suite already agrees on.
URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)

#: `pg_policy.polcmd` spelled the way `CREATE POLICY` wants it back.
_COMMANDS = {"*": "ALL", "r": "SELECT", "a": "INSERT", "w": "UPDATE", "d": "DELETE"}


class Owned:
    """The session factory, plus the rows this file wrote.

    It is CALLED exactly like the `async_sessionmaker` it wraps, so the job under
    test cannot tell the difference — `check_battery_health` and `import_dji_logs`
    receive this object and only ever call it. What it adds is the three registers
    the teardown needs, because nothing else in the database can tell a test's studio
    apart from a stranger's.
    """

    def __init__(self, sessions, *, schema: str | None = None, channel: str | None = None) -> None:
        self._sessions = sessions
        #: Studios, and therefore —by cascade— their equipment, flights, crew,
        #: locations, notices and queued imports.
        self.studios: list[str] = []
        #: Accounts, and therefore their `user_notifications`.
        self.accounts: list[str] = []
        #: Community spots as `(slug, author)`: `spots` has no `tenant_id` and its
        #: DELETE policy is `created_by = app_current_user()`, so the author is not
        #: decoration — without it the removal is a no-op anywhere the connection
        #: role is not a superuser, i.e. everywhere but a laptop.
        self.spots: list[tuple[str, str]] = []
        #: The schema the queue lives in, when there is one.
        self.schema = schema
        #: The doorbell this file rings, when it has one of its own.
        self.channel = channel

    def __call__(self, *args, **kwargs):
        return self._sessions(*args, **kwargs)

    def studio(self, tenant: str) -> str:
        self.studios.append(tenant)
        return tenant

    def account(self, user_id: str) -> str:
        self.accounts.append(user_id)
        return user_id

    def spot(self, slug: str, author: str) -> str:
        self.spots.append((slug, author))
        return slug


async def an_owner(owned: Owned, tenant: str) -> str:
    """One account INSIDE `tenant`, remembered, so the six per-tenant jobs open it.

    Since wave 80 every per-tenant sweep asks `aerset_worker.tenants.studios_to_walk`
    which studios to visit, and that answer is «the ones somebody is inside»: a studio
    with no `member` row is skipped and counted. So a fixture that writes an
    `organization` and nothing else builds a studio the job under test will never
    open — the suite goes green on zero findings, which is the shape of a passing test
    that proves nothing.

    The account is REGISTERED with the factory (`DELETE FROM "user"` is what removes
    its `user_notifications`) and the `member` row needs no register of its own: it
    hangs off `organization` by CASCADE and the studio is already remembered.

    **It takes no language, and that is not an omission.** The account's language
    column has exactly one writer in this repository and it is Node; the list of
    Python files allowed even to NAME it is written down in
    `test_account_language_web.py` and **may only shrink**. A suite that needs a
    person with a language writes it itself and joins that list; this helper only
    needs somebody to BE inside the studio.
    """
    user_id = owned.account(f"u-owner-{uuid.uuid4().hex[:12]}")
    async with owned() as session:
        await session.execute(
            sql(
                'INSERT INTO "user" (id, name, email, "emailVerified", "createdAt", '
                '  "updatedAt") '
                "VALUES (:id, 'Responsable', :mail, true, now(), now())"
            ),
            {"id": user_id, "mail": f"{user_id}@example.test"},
        )
        await session.execute(
            sql(
                'INSERT INTO member (id, "organizationId", "userId", role, "createdAt") '
                "VALUES (gen_random_uuid()::text, :t, :u, 'owner', now())"
            ),
            {"t": tenant, "u": user_id},
        )
        await session.commit()
    return user_id


async def forget(conn, owned: Owned) -> None:
    """Remove exactly what `owned` remembers, and nothing a stranger wrote.

    The order is the cascade's: the spots first —`spots.created_by` is `ON DELETE SET
    NULL`, so a spot SURVIVES its author and would be left behind by the two
    statements below— then the studios, then the accounts.
    """
    for slug, author in owned.spots:
        await conn.execute(sql("SELECT set_config('app.user_id', :u, true)"), {"u": author})
        await conn.execute(sql("DELETE FROM spots WHERE slug = :s"), {"s": slug})
    await conn.execute(sql("SELECT set_config('app.user_id', '', true)"))
    if owned.studios:
        await conn.execute(
            sql("DELETE FROM organization WHERE id = ANY(:ids)"), {"ids": owned.studios}
        )
    if owned.accounts:
        await conn.execute(sql('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": owned.accounts})


async def _reachable(engine, probes: tuple[str, ...]) -> bool:
    try:
        async with engine.connect() as conn:
            await conn.execute(sql("SELECT 1"))
            for probe in probes:
                await conn.execute(sql(probe))
    except Exception:
        return False
    return True


@asynccontextmanager
async def owning_factory(*, probes: tuple[str, ...] = (), reason: str):
    """A factory for a per-TENANT job, whose rows are removed by id on the way out.

    `probes` are the statements that say «this migration is applied»: each suite has
    its own and they are the difference between skipping and a traceback nobody can
    read. They are run once, on the way in.
    """
    engine = create_async_engine(URL, poolclass=None)
    if not await _reachable(engine, probes):
        await engine.dispose()
        pytest.skip(reason)
    owned = Owned(async_sessionmaker(engine, expire_on_commit=False))
    try:
        yield owned
    finally:
        try:
            async with engine.begin() as conn:
                await forget(conn, owned)
        finally:
            await engine.dispose()


async def a_private_schema(
    conn,
    schema: str,
    *,
    tables: tuple[str, ...],
    doors: tuple[str, ...],
    unprotected: tuple[str, ...] = (),
):
    """`public`'s tables, rebuilt in `schema` from `public`'s own definition.

    Every piece is READ from the catalogue rather than written out here, and that is
    the point: a column, a check, an index, a policy or a definer added to the feature
    arrives in the copy on its own. A hand-written duplicate would be a second
    definition that drifts, and the drift would show up as a bench passing against a
    queue production no longer has.

    What `LIKE … INCLUDING ALL` does NOT copy is the foreign keys and the row-level
    security. The keys are deliberately left out —the studios these files make live in
    `public` and are removed by `forget`— and the security is replayed below, because
    it is the trap the arrangement is about: `FORCE ROW LEVEL SECURITY` on a queue the
    worker reads as the OWNER is a `SELECT` that answers zero rows and no error.
    """
    await conn.execute(sql(f'CREATE SCHEMA "{schema}"'))
    for table in tables:
        await conn.execute(
            sql(f'CREATE TABLE "{schema}".{table} (LIKE public.{table} INCLUDING ALL)')
        )
        policies = (
            (
                await conn.execute(
                    sql(
                        "SELECT polname, CAST(polcmd AS text) AS polcmd, "
                        "       pg_get_expr(polqual, polrelid) AS qual, "
                        "       pg_get_expr(polwithcheck, polrelid) AS check_, "
                        "       array_to_string(polroles::regrole[], ',') AS roles "
                        "  FROM pg_policy WHERE polrelid = CAST(:t AS regclass)"
                    ),
                    {"t": f"public.{table}"},
                )
            )
            .mappings()
            .all()
        )
        if not policies:
            # A table with no policy has to be DECLARED as such, and that assertion is
            # 77d's: a queue copied without its RLS is a bench proving nothing, and the
            # trap it exists for —`FORCE` answering zero rows and no error— would be
            # copied away. `rate_limit` (0036) is the one measured exception: its
            # isolation was never RLS's job, and it is copied anyway because the brake
            # is PLATFORM-wide, so a bench sharing it with the local container would be
            # counting the container's requests as its own.
            assert table in unprotected, (
                f"public.{table} has no policy and is not declared in `unprotected`: "
                "either RLS was just removed from it, or this copy is about to prove "
                "nothing."
            )
            continue
        await conn.execute(sql(f'ALTER TABLE "{schema}".{table} ENABLE ROW LEVEL SECURITY'))
        await conn.execute(sql(f'ALTER TABLE "{schema}".{table} FORCE ROW LEVEL SECURITY'))
        for policy in policies:
            roles = policy["roles"] or "-"
            clauses = [
                f'CREATE POLICY "{policy["polname"]}" ON "{schema}".{table}',
                f"FOR {_COMMANDS[policy['polcmd']]}",
                f"TO {'PUBLIC' if roles == '-' else roles}",
            ]
            if policy["qual"]:
                clauses.append(f"USING ({policy['qual']})")
            if policy["check_"]:
                clauses.append(f"WITH CHECK ({policy['check_']})")
            await conn.execute(sql(" ".join(clauses)))

    for door in doors:
        definition = (
            await conn.execute(
                sql("SELECT pg_get_functiondef(oid) FROM pg_proc WHERE proname = :n"),
                {"n": door},
            )
        ).scalar_one()
        mine = definition.replace(f"FUNCTION public.{door}", f'FUNCTION "{schema}".{door}')
        for table in tables:
            mine = mine.replace(f"public.{table}", f'"{schema}".{table}')
        # What may still say `public.` is a HELPER — `app_current_tenant()`,
        # `app_platform_read()` — and what may not is a RELATION: a table left
        # pointing at `public` would make the copy read this bench's rows and
        # production's at the same time. So the question is asked of the catalogue
        # rather than of the spelling, which is also what `to_regclass` answers for
        # the statements themselves.
        for name in sorted(set(re.findall(r"\bpublic\.([a-z_][a-z0-9_]*)", mine))):
            leaked = (
                await conn.execute(
                    sql("SELECT to_regclass(:n) IS NOT NULL"), {"n": f"public.{name}"}
                )
            ).scalar_one()
            assert not leaked, (
                f"{door} still names the table `public.{name}` — the copy would read this "
                "bench's tables and that table's production rows at the same time. Add it "
                "to `tables` on purpose, or say why it is safe."
            )
        # `search_path` is set for the CREATE and not only inside the function: a
        # `RETURNS SETOF <queue>` is UNQUALIFIED in `pg_get_functiondef`'s own output,
        # so what resolves it is this.
        await conn.execute(sql(f'SET LOCAL search_path TO "{schema}", public'))
        await conn.execute(sql(mine))


@asynccontextmanager
async def private_queue_factory(
    *,
    prefix: str,
    tables: tuple[str, ...],
    doors: tuple[str, ...],
    unprotected: tuple[str, ...] = (),
    channel: str | None = None,
    probes: tuple[str, ...] = (),
    reason: str,
):
    """A factory whose QUEUE is a schema of its own, and whose studios still are not.

    The studios stay in `public` because that is what the job reads through
    `search_path` and what a proposal or an archive is made of; they are removed by
    `forget` like anywhere else. What moves is only the table the PLATFORM selects
    from by `status` or by `bucket`, which is the one no `WHERE` can make private.
    """
    schema = f"{prefix}_{uuid.uuid4().hex[:10]}"
    admin = create_async_engine(URL, poolclass=None)
    if not await _reachable(admin, probes):
        await admin.dispose()
        pytest.skip(reason)
    try:
        async with admin.begin() as conn:
            await a_private_schema(
                conn, schema, tables=tables, doors=doors, unprotected=unprotected
            )
    except Exception:
        # A half-built schema left behind is exactly the debris this fixture exists to
        # stop, and the failure below is the one worth reading.
        async with admin.begin() as conn:
            await conn.execute(sql(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await admin.dispose()
        raise

    engine = create_async_engine(
        URL,
        poolclass=None,
        connect_args={"server_settings": {"search_path": f"{schema},public"}},
    )
    owned = Owned(
        async_sessionmaker(engine, expire_on_commit=False),
        schema=schema,
        channel=None if channel is None else f"{channel}_{schema}",
    )
    try:
        yield owned
    finally:
        await engine.dispose()
        try:
            async with admin.begin() as conn:
                await conn.execute(sql(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
                await forget(conn, owned)
        finally:
            await admin.dispose()
