# SPDX-License-Identifier: AGPL-3.0-or-later
"""`flight_import_jobs.consented_at` becomes nullable: the upload asks for nothing.

Revision ID: 0111
Revises: 0110

ADR-026's **amendment 3, 2026-09-09**. The owner decided that uploading a DJI
record asks for no consent — «importas y lees, punto» — and rejected the
alternative of one acceptance per studio. What is owed to the pilot is the
NOTICE, and the notice lives in `/legal/privacidad`, which is where a notice
belongs. So `routes/logbook.py` stopped writing this column, and migration 0105
had declared it `NOT NULL`: without this revision the very first upload after
that deploy would fail with `null value in column "consented_at"`. The API and
the schema move in one wave or the import is dead.

## The column is KEPT, and that is the decision

Dropping it in the same wave that stops writing it destroys history to save
nothing. The rows written before 2026-09-09 DO carry a stamp, and that stamp is
the evidence that the consent this product used to require was actually given
for those files — the one thing a `DROP COLUMN` cannot be undone from. The
column-scoped `GRANT` of 0105 is left alone for the same reason: the six columns
the application role may write stay six, and the sixth is simply never named by
any statement any more. `routes/logbook.py` carries that paragraph beside the
`INSERT`, so the next reader finds it where the absence is.

## `DROP NOT NULL` and nothing else

`ALTER TABLE … ALTER COLUMN … DROP NOT NULL` takes an `ACCESS EXCLUSIVE` lock
just long enough to write the catalogue: it does not rewrite the table and it
does not scan it, so there is no `NOT VALID`/`VALIDATE` split to make here (the
0089 shape applies to adding a constraint, not to loosening one). Nothing is
back-filled and no row is touched: an existing stamp stays exactly as it was.

## The probe writes as a TENANT, and it BRINGS its own

`flight_import_jobs` is `FORCE ROW LEVEL SECURITY` (0105) and in the cluster the
migration role is `NOSUPERUSER NOBYPASSRLS`, so an `INSERT` with no tenant
context is refused by the policy BEFORE any column constraint is looked at — the
probe would then fail for the wrong reason and stall the ArgoCD PreSync hook, as
the 0107 and 0108 hooks did three times each. `set_config('app.tenant_id', …)`
first, exactly as 0109 and 0110 do.

**And it inserts the `organization` row too**, which 0110's probe did not have to
because its `CHECK` fires before the foreign key does. Here the assertion is that
NOTHING fires, so `tenant_id` has to point at a studio that really exists or the
probe dies on `flight_import_jobs_tenant_id_fkey` and says nothing about the
column this revision is here for. `organization` carries no RLS, so the owner can
write it; both rows go in the same `begin_nested()` and are rolled back, so the
database is left exactly as it was found — no probe studio survives.

What the probe asserts is the property this revision exists for and not the DDL:
that a row with NO `consented_at` — the row the route writes from now on — gets
in.

## Downgrade

Restoring `NOT NULL` would fail on any row written after this revision, which is
every row from 2026-09-09 on. It is therefore written to back-fill those NULLs
with `created_at` before re-adding the constraint — `created_at` is `NOT NULL`
and is the closest true instant the row holds — and the header says so out loud,
because that back-fill INVENTS a consent that was never given. A downgrade is a
schema rollback, never a statement about what a pilot agreed to.
"""

import sqlalchemy as sa
from alembic import op

revision = "0111"
down_revision = "0110"
branch_labels = None
depends_on = None

_TABLE = "flight_import_jobs"
_COLUMN = "consented_at"
_PROBE_TENANT = "sonda-0111"


def _is_nullable(conn) -> bool:
    return (
        conn.execute(
            sa.text(
                "SELECT is_nullable FROM information_schema.columns "
                "WHERE table_name = :t AND column_name = :c"
            ),
            {"t": _TABLE, "c": _COLUMN},
        ).scalar_one()
        == "YES"
    )


def upgrade() -> None:
    conn = op.get_bind()

    stamped = conn.execute(
        sa.text(f"SELECT count(*) FROM {_TABLE} WHERE {_COLUMN} IS NOT NULL")
    ).scalar_one()

    op.execute(f"ALTER TABLE {_TABLE} ALTER COLUMN {_COLUMN} DROP NOT NULL")

    # Read the catalogue back rather than trusting that the DDL did not raise:
    # the 0095 and 0098 lesson — a statement that changes nothing does not fail.
    if not _is_nullable(conn):
        raise RuntimeError(
            f"{_TABLE}.{_COLUMN} is still NOT NULL after the ALTER. The next DJI "
            "upload would fail with a null-value violation."
        )

    # The probe — as a TENANT (see the header; the hook has been bitten by this
    # three times). What it proves is the property, not the DDL: the row the
    # route writes from now on, with no consent at all, gets in.
    conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": _PROBE_TENANT})
    try:
        with conn.begin_nested() as probe:
            conn.execute(
                sa.text("INSERT INTO organization(id, name, slug) VALUES (:t, :t, :t)"),
                {"t": _PROBE_TENANT},
            )
            conn.execute(
                sa.text(
                    f"INSERT INTO {_TABLE}(tenant_id, object_key, original_filename) "
                    "VALUES (:tenant, :key, :name)"
                ),
                {"tenant": _PROBE_TENANT, "key": "probe/0111.txt", "name": "probe.txt"},
            )
            probe.rollback()
    except sa.exc.ProgrammingError as exc:
        raise RuntimeError(
            f"the probe never reached the column: {str(exc)[:200]}. If that is "
            "«row-level security policy», the migration role does not bypass RLS "
            "and the tenant context set just above is missing."
        ) from exc
    except sa.exc.IntegrityError as exc:
        raise RuntimeError(
            f"a row with no {_COLUMN} was refused: {str(exc)[:200]}. That is the "
            "row every DJI upload writes from 2026-09-09 on."
        ) from exc

    print(
        f"0111 · {_TABLE}.{_COLUMN} is nullable; {stamped} row(s) keep the stamp "
        "of the consent that was given before ADR-026's amendment 3."
    )


def downgrade() -> None:
    # This INVENTS a consent for every row written after amendment 3. It exists
    # so the schema can roll back, and it is not a statement about what anybody
    # agreed to — see the header.
    op.execute(f"UPDATE {_TABLE} SET {_COLUMN} = created_at WHERE {_COLUMN} IS NULL")
    op.execute(f"ALTER TABLE {_TABLE} ALTER COLUMN {_COLUMN} SET NOT NULL")
