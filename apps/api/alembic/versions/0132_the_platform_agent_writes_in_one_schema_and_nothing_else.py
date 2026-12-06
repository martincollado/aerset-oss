# SPDX-License-Identifier: AGPL-3.0-or-later
"""The platform agent gets ONE schema of its own, and nothing anywhere else.

Owner's decisions, 2026-09-17, in the order they were taken and reversed:

1. «El agente NO toca la base, pregunta al back office por HTTP.» That is still
   true of every piece of PRODUCT data: this migration grants nothing at all on
   `public`, and the read back below fails the deployment if it ever does.
2. «`PostgresMemoryStore` con rol propio acotado» — the notes the model keeps
   between sessions live in Postgres, written by the harness's own store.
3. «Igual puede ir a un esquema propio y que lo gestione él.» That is what makes
   (2) implementable, and it was measured rather than assumed.

## What was MEASURED on 2026-09-17, because it decides the shape

`PostgresMemoryStore` bootstraps its own schema at runtime: `CREATE TABLE IF NOT
EXISTS`, `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, `CREATE SEQUENCE IF NOT
EXISTS` on four objects. Against tables in `public` owned by `aerset`, a narrow
role answers three errors, in this order:

    ERROR:  permission denied for schema public      (the CREATE TABLE)
    ERROR:  must be owner of table probe_mem         (the ALTER, even as a no-op)
    ERROR:  permission denied for schema public      (the CREATE SEQUENCE)

The second is the one that surprises: `ADD COLUMN IF NOT EXISTS` on a column that
already exists still demands ownership, so pre-creating the tables in a migration
does NOT make the bootstrap pass. **In its own schema the same four statements run
clean**, the store writes and reads, and `current_schema()` is that schema.

## Which amends a hard rule of this repository, and the amendment is narrow

`CLAUDE.md` says Alembic «owns EVERY table, Better Auth's included». It still owns
every table of the PRODUCT. What this migration hands over is one named schema, to
one role, for one library to manage four objects inside. The carve-out is written
here and in `CLAUDE.md` because an undocumented exception to that rule is how the
next table appears outside a migration.

## Why the role holds nothing on `public`, read back rather than promised

Measured the same day with an ordinary role: `SELECT` on `tenant_settings`,
`documents`, `agent_messages` and `"user"` all answer `permission denied`, and
`CREATE TABLE public.x` answers `permission denied for schema public`. The one
thing it CAN do is `set_config('app.platform','on')` — and that opens nothing,
because the privilege check comes before any policy, which is the same argument
`CLAUDE.md` already makes for `aerset_app`.

Revision ID: 0132
Revises: 0131
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0132"
down_revision = "0131"
branch_labels = None
depends_on = None

#: The role. Created here WITHOUT a password and WITHOUT `LOGIN`, exactly as 0129
#: creates `aerset_agent` and for the same reason: the migration Job is a PreSync
#: hook of the apps' Application and the database is a different one, so this can
#: run before CNPG has reconciled the role. A `GRANT` against a role that does not
#: exist raises, ArgoCD retries three times and the deployment jams.
#:
#: **That fallback is DEAD IN THE CLUSTER and the sentence above only holds on a
#: laptop — measured 2026-09-17.** The migration role there is
#: `rolsuper=false rolcreaterole=false`, so `CREATE ROLE` answers `permission denied
#: to create role`: the branch cannot rescue the ordering it was written for, it just
#: fails one statement earlier. 0129 has the same shape and inherits the same hole.
#: What actually keeps the deployment unjammed is that CNPG reconciles the role from
#: `infra/database/base/cluster.yaml` — verified before this ran, `managedRolesStatus`
#: reporting it under `reconciled` in stg AND in pro. The branch stays because on a
#: laptop, where the owner IS a superuser, it is what creates the role at all.
_ROLE = "aerset_agent_admin"

#: The schema it WRITES IN — it does not own it, see `upgrade()`. Named for what is
#: inside it and not for the role, so that a second thing this agent ever needs to
#: persist does not end up in a schema whose name promised only memory.
_SCHEMA = "agent_memory"


def _role_exists(conn: sa.Connection) -> bool:
    return bool(
        conn.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": _ROLE}).scalar()
    )


def _privileges_in_public(conn: sa.Connection) -> list[str]:
    """Every table in `public` this role can touch. Must be empty, always."""
    rows = conn.execute(
        sa.text(
            "SELECT table_name, string_agg(DISTINCT privilege_type, ',' ORDER BY privilege_type) "
            "FROM information_schema.table_privileges "
            "WHERE grantee = :r AND table_schema = 'public' GROUP BY table_name ORDER BY table_name"
        ),
        {"r": _ROLE},
    ).all()
    return [f"{t}({p})" for t, p in rows]


def upgrade() -> None:
    conn = op.get_bind()

    creado = False
    if not _role_exists(conn):
        op.execute(
            f"CREATE ROLE {_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT"
        )
        creado = True

    # The schema is created by Alembic and the role is GRANTED `CREATE` in it. It is
    # deliberately NOT owned by the role, and that is a correction measured in the
    # cluster on 2026-09-17 — the first version said `AUTHORIZATION {_ROLE}` and the
    # migration Job died with **`must be able to SET ROLE "aerset_agent_admin"`**:
    # `CREATE SCHEMA ... AUTHORIZATION` requires the executing role to be a MEMBER of
    # the role it authorises, and in the cluster the migration role is
    # `NOSUPERUSER NOBYPASSRLS` and is not one. On a laptop it is a SUPERUSER, so it
    # passed there and only there — the local/cluster divergence this repository
    # already has written down for RLS probes, arriving through the next door.
    #
    # **Ownership was never what the store needs, and that was read from the installed
    # package rather than assumed.** `pydantic_ai_harness/memory/_postgres.py`
    # issues exactly `CREATE TABLE IF NOT EXISTS`, `ALTER TABLE ... ADD COLUMN IF NOT
    # EXISTS` and `CREATE INDEX` — and **no `CREATE SCHEMA` anywhere**. So what it
    # needs is `CREATE` *in* a schema; the tables it then creates are ITS OWN, which
    # is what `ADD COLUMN IF NOT EXISTS` demands (that call is a no-op and still
    # requires being the owner — the surprise this schema exists for).
    #
    # Measured the same day against stg, inside a rolled-back transaction: with the
    # schema owned by the migration role and `USAGE, CREATE` granted, the role runs
    # the store's three statements and `pg_tables` reports **the table owned by
    # `aerset_agent_admin`**.
    #
    # And NOT `GRANT CREATE ON DATABASE` either, which is the other obvious fix: it
    # would let this role create ANY schema, and it buys nothing — the store never
    # issues `CREATE SCHEMA`. (Worth knowing if it ever does: measured, `CREATE SCHEMA
    # IF NOT EXISTS` checks the database privilege BEFORE the `IF NOT EXISTS`
    # shortcut, so it fails even when the schema is already there.)
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {_SCHEMA}")

    # One end state whatever this finds. A laptop that applied the first version has
    # the schema owned by the role — `CREATE SCHEMA IF NOT EXISTS` would leave it
    # that way, and then local and cluster would differ in the one property this
    # migration exists to assert.
    op.execute(f"ALTER SCHEMA {_SCHEMA} OWNER TO CURRENT_USER")
    op.execute(f"GRANT USAGE, CREATE ON SCHEMA {_SCHEMA} TO {_ROLE}")

    # **The `search_path` is NOT set here, and that is measured and not a
    # simplification.** This used to be `ALTER ROLE {_ROLE} SET search_path`, and the
    # migration Job died in the cluster with `permission denied to alter role`:
    # setting a role-level option on ANOTHER role needs superuser, or `CREATEROLE`
    # with admin over it, and the migration role is neither — measured 2026-09-17,
    # `rolsuper=false rolcreaterole=false`. It IS the database owner, which is why
    # the `REVOKE ON SCHEMA public` below does work; a laptop passed because there it
    # is a superuser.
    #
    # The property that option bought — unqualified names resolve in this schema and
    # NOWHERE else, so a typo in a table name cannot silently find a product table —
    # now lives where it costs no privilege at all: the CONNECTION, in
    # `capabilities.MEMORY_SERVER_SETTINGS`, which `main.py` hands to
    # `asyncpg.create_pool`. It covers every statement the store issues, including
    # any the library adds later.

    # Belt, and it costs nothing: the role is granted nothing on `public` anywhere
    # in this repository, so this only forecloses a future `GRANT ... TO PUBLIC`
    # from reaching it by inheritance.
    op.execute(f"REVOKE ALL ON SCHEMA public FROM {_ROLE}")

    # --- read back, both directions -------------------------------------------
    missing = [
        p
        for p in ("USAGE", "CREATE")
        if not conn.execute(
            sa.text("SELECT has_schema_privilege(:r, :s, :p)"),
            {"r": _ROLE, "s": _SCHEMA, "p": p},
        ).scalar()
    ]
    if missing:
        raise RuntimeError(
            f"0132: {_ROLE} no tiene {', '.join(missing)} sobre {_SCHEMA}; "
            "el store no podra crear sus tablas"
        )

    sobra = _privileges_in_public(conn)
    if sobra:
        raise RuntimeError(
            f"0132: {_ROLE} tiene privilegios en public y no debe tener NINGUNO: {sobra}"
        )

    print(
        f"0132: rol {_ROLE} {'creado' if creado else 'ya existia'}; USAGE+CREATE sobre {_SCHEMA} (leido de vuelta)."
    )
    print(f"0132: privilegios de {_ROLE} en public: 0 (leido de vuelta).")


def downgrade() -> None:
    """Drops the schema and everything the store put in it. The ROLE stays.

    Asymmetric on purpose, and it is 0129's reasoning: the role may have been
    created by CNPG or by the local init script rather than here, so dropping it
    would delete something this migration did not necessarily make. The schema is
    ours to remove, and with it the notes — which is the honest downgrade: there is
    nowhere else they were being kept.
    """
    op.execute(f"DROP SCHEMA IF EXISTS {_SCHEMA} CASCADE")
    # No `ALTER ROLE ... RESET search_path` here: `upgrade()` no longer sets it, and
    # in the cluster this role cannot alter another role's options anyway. See above.
