# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker's ledger stops carrying DML the app role never uses.

The two drifts migration 0100 measured and deliberately left to the worker's
lane (its header names them), now closed. `job_runs` and `worker_heartbeat`
(0025) carry full `SELECT, INSERT, UPDATE, DELETE` for `aerset_app` in local,
against 0026's own header, which lists both as **deliberately closed to the app
role**: they have no `tenant_id` and no RLS, and granting the API's role access
to a boundaryless table would be the cross-tenant exemption CLAUDE.md forbids.

## Why local and not production, and why the REVOKE is a no-op there

Both tables are created by 0025, and 0025 runs BEFORE 0026's `ALTER DEFAULT
PRIVILEGES`. In production that ordering is the whole defence: the tables predate
the default, so the owner's `REVOKE ALL … FROM PUBLIC` (0025) is all they ever
got and the app role holds nothing on either. In local, `infra/db/init/
01-app-role.sql` sets the same default privileges BEFORE any table exists, so a
table 0025 creates is born with the four for `aerset_app` — exactly the shape
`protected_areas` was in (0100, section a), read one lane over.

So this migration removes something in local and nothing in production, and that
asymmetry is honest rather than a smell: a `REVOKE` that removes nothing is not
an error in PostgreSQL. The read-back below is what proves the outcome in BOTH
places — «the app role can, in fact, do nothing here» — instead of trusting the
statement to have bitten.

## What it costs to take away: nothing, and it was walked and not assumed

`job_runs` and `worker_heartbeat` have exactly two consumers in the whole tree,
and neither is the app role:

  - the WORKER writes them — `recording.py` (`INSERT … RETURNING id` and the
    finish `UPDATE` on `job_runs`; the `INSERT … ON CONFLICT DO UPDATE` on
    `worker_heartbeat`) — and it connects as the OWNER (`admin_database_url`);
  - the BACK OFFICE reads them — `metrics.py` — also as the owner.

Walked on 2026-08-25 across `apps/api/src`, `apps/worker/src`,
`apps/backoffice-api/src` and `packages/shared-domain/src`: zero `INSERT`/
`UPDATE`/`DELETE` and zero `SELECT` against either table from the API's role.
`apps/api/src` does not name them at all. What is not used is not granted.

## Unlike `protected_areas`, the app role keeps NOTHING

`protected_areas` is reference data: the app role reads it, so 0100 left it
`SELECT`. These two are neither read nor written by the app role, so the target
is the empty set — the exact state production is already in. `REVOKE ALL` and not
`REVOKE INSERT, UPDATE, DELETE`, so a `TRUNCATE`, a `REFERENCES` or a `TRIGGER`
handed over by that same default goes with them, and so this says the same thing
0025's `REVOKE ALL … FROM PUBLIC` says rather than a second spelling of it.

## What this migration deliberately does NOT do

- **It does not touch 0026's `ALTER DEFAULT PRIVILEGES`.** The next boundaryless
  table the owner creates is still born with full DML for `aerset_app`, in
  production too. Narrowing the default is a change whose blast radius is every
  future table and every migration that has leaned on it since 0026 — its own
  decision, with its own measurement, not a side effect of closing two tables.
  The corollary is the trap for whoever comes next: **a `REVOKE` is permanent for
  its table and says nothing about the following one.** The forward-looking half
  of this finding is not a migration, it is
  `apps/api/tests/test_reference_data_is_read_only.py`, which fails when a
  boundaryless table is left unclassified — and this pair leaves its
  `WRITE_GRANT_NOBODY_USES` debt entries as the same change removes them.

## The belt is reading the privilege BACK, on both sides

`REVOKE … FROM aerset_app` removes the DIRECT grant and nothing else: a
privilege arriving through `PUBLIC` or a role membership survives it and the
statement still returns clean. So the assertion is `has_table_privilege` /
`has_any_column_privilege`, which resolve all three routes at once. And it is
checked on the OWNER too, because a `REVOKE` that bit harder than intended is the
failure this cannot afford: the owner must keep `SELECT`/`INSERT`/`UPDATE` or the
worker stops recording and the panel stops reading, with the migration closing
green — the shape 0026 was written to end. Both halves fail LOUD: the `Job` is an
ArgoCD PreSync hook, so a revoke that did not bite, or one that bit the owner,
jams the deployment instead of letting the database go on contradicting this
file. Same discipline as 0098 and 0100.

## The numbers are printed where it runs

Local: the privileges before and after are printed per table. Staging and
production could not be read from here and that is said instead of guessed — the
two of them are answered in the Job's log, where the app role is expected to hold
`nothing` before and after because the ordering already closed them there.

## The downgrade is honest, and it is NOT symmetric

Like `protected_areas` in 0100, the state before this migration is **not one
state**: nothing in production (0025 predates the default), full DML in local
(the init script's default predates every table). A downgrade cannot restore
both, and the local half is a hole nothing has ever used, in any environment. So
going down RE-ASSERTS the closed state and says so, the way 0100's downgrade
refuses to hand `protected_areas`'s write path back by way of a rollback. Going
down leaves the database in the state production is already in, which is the only
state worth being reversible to.

Revision ID: 0102
Revises: 0101
Create Date: 2026-08-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0102"
down_revision = "0101"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: The role the API runs as. Written out rather than read from a setting: a
#: migration is a photograph of the schema on a date, and deriving this would
#: make what it did depend on what the environment says today. Same as 0098, 0100.
_APP_ROLE = "aerset_app"

#: The worker's owner-only ledger (0025). Both are boundaryless and both are
#: closed to the app role in production by migration ordering; this closes the
#: local drift.
_TABLES = ("job_runs", "worker_heartbeat")

#: Privileges PostgreSQL can grant per COLUMN. For these, `has_table_privilege`
#: answers about the whole table and says `false` on a column-scoped grant, so a
#: read-back would come out green over an unchanged database. Neither of these
#: tables is column-scoped, but the split is kept identical to 0100 so the two
#: files answer the question the same way.
_BY_COLUMN = ("SELECT", "INSERT", "UPDATE", "REFERENCES")

#: Privileges with no column granularity.
_BY_TABLE = ("DELETE", "TRUNCATE", "TRIGGER")

#: What the OWNER has to keep so the worker can still record and the panel read.
#: `recording.py` inserts, updates and reads back (`RETURNING id`); `metrics.py`
#: selects. No path deletes, so DELETE is not demanded of the owner.
_OWNER_NEEDS = frozenset({"SELECT", "INSERT", "UPDATE"})


def _held(conn: sa.Connection, role: str, table: str) -> set[str]:
    """What `role` can IN FACT do to `table`, resolving PUBLIC and membership.

    The point of asking the catalog rather than trusting the `REVOKE` is that a
    revoke of a privilege arriving via `PUBLIC` or a role membership succeeds and
    changes nothing.
    """
    held: set[str] = set()
    for privilege in _BY_COLUMN:
        if conn.execute(
            sa.text("SELECT has_any_column_privilege(:role, :tbl, :priv)"),
            {"role": role, "tbl": table, "priv": privilege},
        ).scalar_one():
            held.add(privilege)
    for privilege in _BY_TABLE:
        if conn.execute(
            sa.text("SELECT has_table_privilege(:role, :tbl, :priv)"),
            {"role": role, "tbl": table, "priv": privilege},
        ).scalar_one():
            held.add(privilege)
    return held


def _shown(held: set[str]) -> str:
    return ", ".join(sorted(held)) or "nothing"


def _demand_app_holds_nothing(conn: sa.Connection, table: str) -> None:
    """Fail the deployment unless the app role holds NOTHING on `table`."""
    held = _held(conn, _APP_ROLE, table)
    if not held:
        return
    raise RuntimeError(
        f"0102: after the REVOKE, {_APP_ROLE} still holds [{_shown(held)}] on {table}, "
        "expected nothing. A REVOKE that removes nothing is not an error in PostgreSQL, so the "
        f"privilege is arriving by another route — granted to PUBLIC, or through a role "
        f"membership (\\dp {table}, and pg_auth_members for {_APP_ROLE}). "
        "This table is owner-only (0025, 0026's header); the app role must reach none of it."
    )


def _owner_keeps(conn: sa.Connection, table: str) -> None:
    """The other half: the owner still has to be able to record and read.

    A revoke aimed at one role that lands on both leaves the worker recording
    zero rows and the panel reading none, with the migration closing green — the
    shape this repository has paid for nine times.
    """
    # Resolved rather than spelled `current_user` inside the call: those functions
    # take a role NAME, so the literal would ask about a role called
    # «current_user», which does not exist. Resolving it makes this an assertion
    # about whoever is running the migration.
    owner = conn.execute(sa.text("SELECT current_user")).scalar_one()
    held = _held(conn, owner, table)
    missing = sorted(_OWNER_NEEDS - held)
    if missing:
        raise RuntimeError(
            f"0102: the OWNER ({owner}) can no longer {missing} on {table}. This migration only "
            f"narrows {_APP_ROLE}; the owner is what `recording.py` writes as and what "
            "`metrics.py` reads as."
        )


def _report(conn: sa.Connection, table: str, before: set[str]) -> None:
    after = _held(conn, _APP_ROLE, table)
    rows = conn.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one()
    print(
        f"0102: {table} — {rows} rows; {_APP_ROLE} could [{_shown(before)}], now can [{_shown(after)}]."
    )


def upgrade() -> None:
    conn = op.get_bind()

    # No switch and no context: neither table carries RLS (0025 gives them none),
    # so the `FORCE` trap this file's neighbours document cannot apply, and a
    # `REVOKE` is DDL on the catalog, which does not go through row security.
    for table in _TABLES:
        before = _held(conn, _APP_ROLE, table)
        op.execute(f"REVOKE ALL ON {table} FROM {_APP_ROLE}")
        _report(conn, table, before)
        _demand_app_holds_nothing(conn, table)
        _owner_keeps(conn, table)


def downgrade() -> None:
    conn = op.get_bind()

    # NOT symmetric, on purpose. See the header: the state before this migration
    # is nothing in production and full DML in local, so there is no single thing
    # to restore — and the local half is a hole nothing has ever used. Re-asserting
    # the closed state keeps this reversible in the only sense that matters (0102
    # can be applied again over it, unchanged) and refuses to hand back a write
    # path by way of a rollback. Same as 0100's `protected_areas`.
    for table in _TABLES:
        op.execute(f"REVOKE ALL ON {table} FROM {_APP_ROLE}")
        _demand_app_holds_nothing(conn, table)
