# SPDX-License-Identifier: AGPL-3.0-or-later
"""The traffic light stops being resettable by whoever counts it.

Issue **#206**, the half its sweep measured and deliberately did not take. That
job's header (`apps/worker/.../jobs/rate_limit_sweep.py`) says it in as many
words: **«the application role cannot delete» is today an intention written in a
header, not a property of the database.** This migration makes it a property.

## What was wrong, and it is not what 0036 says

0036 granted `SELECT, INSERT, UPDATE ON rate_limit TO aerset_app` and nothing
else, on purpose — its header says «se le dan los permisos justos sobre esta
tabla y nada más», and `apps/api/tests/test_rate_limit_api.py` repeated the claim
in a fixture's docstring: «0036 gave it SELECT/INSERT/UPDATE and no DELETE,
deliberately — a traffic light that whoever counts it can reset to zero is not a
traffic light».

It was false. **0026's `ALTER DEFAULT PRIVILEGES` ran ten migrations earlier**,
so every table the owner has created since 2026 is born with
`SELECT, INSERT, UPDATE, DELETE` for `aerset_app` — `rate_limit` included, and
the enumeration 0036 wrote out by hand simply granted a subset of what the
default had already handed over. Measured against the local database on
2026-08-21, before touching anything:

    table_privileges for aerset_app on rate_limit  →  DELETE, INSERT, SELECT, UPDATE
    has_table_privilege('aerset_app','rate_limit','DELETE')  →  t
    relrowsecurity / relforcerowsecurity              →  f / f      (no RLS to lean on)
    pg_policies on rate_limit                         →  0 rows
    rows                                              →  97

That is the whole shape of the bug and it is a familiar one: **a privilege
granted by a default nobody re-reads, defended by a comment that describes the
grant somebody meant to write.** Same family as the eleven tables of 0026 itself,
read from the other end.

## What it costs to take away: nothing, and that was checked and not assumed

The table has exactly three consumers in the whole tree, and the sweep's header
already enumerated them:

  - `app_rate_hit(text, integer)` (0036) — `INSERT … ON CONFLICT DO UPDATE`.
    Called from `/api/geocode`, `/lista-de-espera`, `/contacto` and
    `routes/waitlist.py`.
  - `app_rate_hit_window(text, integer)` (0080) — the same statement, returning
    the seconds left. Called from `apps/api/.../ratelimit.py`.
  - `jobs/rate_limit_sweep.py` — the only `DELETE FROM rate_limit` in the
    product, and it runs in the **worker**, which connects as the OWNER.

Neither function deletes: an expired window is not removed, it is **reset in the
same statement** (`count = 1`), which is exactly why the sweep can throw those
rows away without losing any state. So no path of the application role uses this
grant, and what is not used is not granted.

The two test fixtures that clean up buckets (`test_rate_limit_api.py`,
`test_meteo_usage.py`) already build an ADMIN engine to do it — the first one
because its docstring believed the app role could not, which was wrong for the
right reason and left the code correct.

## What this migration does NOT do, said out loud

**It does not touch 0026's `ALTER DEFAULT PRIVILEGES`.** The next table the owner
creates is still born with `DELETE` for `aerset_app`, and that is deliberate:
narrowing the default is a change whose blast radius is every future table in the
schema and every migration that has leaned on it since 0026 — a decision of its
own, with its own measurement, not a side effect of closing one table. What is
fixed here is the one table where the grant was contradicted in writing.

The corollary is the trap for whoever comes next: **`REVOKE` on a table is
permanent for that table and says nothing about the following one.** A second
traffic light created tomorrow starts out deletable again.

## The belt is reading the privilege BACK, not the `REVOKE` returning

A `REVOKE` that removes nothing is not an error in PostgreSQL: revoking a
privilege the role never had, or revoking from a role when the privilege actually
arrives through `PUBLIC` or through a role membership, succeeds and changes
nothing. So the assertion is `has_table_privilege`, which resolves all three
routes at once and is the only thing that can answer «can it delete, in fact?».
Same shape as 0095 reading `proacl` back out of `pg_proc` after its
`DROP`/`CREATE`: a migration that declares an outcome checks the outcome.

And it fails LOUD rather than green, which is the point — the `Job` is an ArgoCD
PreSync hook, so a `REVOKE` that did not bite jams the deployment instead of
letting the table go on being resettable while this file claims otherwise.

## The numbers are printed where it runs

Local, 2026-08-21: **97 rows, DELETE present before, absent after**. Staging and
production could not be read from here and that is said instead of guessed —
this migration prints its own numbers wherever it runs, so those two are answered
in the Job's log by the only thing that can see those databases. Same discipline
as 0076, 0088, 0089 and 0090.

## The downgrade is honest

`GRANT DELETE ON rate_limit TO aerset_app` puts back exactly the privilege that
was there, because that privilege has one source — 0026's default — and it was
granted to one role. There is no `NOT VALID` to un-validate and no data to
restore: the table is a traffic light with no history. Going down leaves the
database in the state 0097 left it in, byte for byte.

Revision ID: 0098
Revises: 0097
Create Date: 2026-08-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0098"
down_revision = "0097"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: The role the API runs as. Written out rather than derived: a migration is a
#: photograph of the schema on a date, and reading it from a setting would make
#: what this migration did depend on what the environment says today.
_APP_ROLE = "aerset_app"


def _can_delete(conn: sa.Connection) -> bool:
    """Whether the application role can, in fact, delete from `rate_limit`.

    `has_table_privilege` resolves the direct grant, the one arriving through
    `PUBLIC` and the one arriving through a role membership. A `REVOKE … FROM
    aerset_app` only removes the first, so this is the only question whose
    answer means anything.
    """
    return bool(
        conn.execute(
            sa.text("SELECT has_table_privilege(:role, 'rate_limit', 'DELETE')"),
            {"role": _APP_ROLE},
        ).scalar_one()
    )


def _privileges(conn: sa.Connection) -> list[str]:
    return [
        row[0]
        for row in conn.execute(
            sa.text(
                "SELECT privilege_type FROM information_schema.table_privileges "
                "WHERE table_name = 'rate_limit' AND grantee = :role ORDER BY 1"
            ),
            {"role": _APP_ROLE},
        ).all()
    ]


def upgrade() -> None:
    conn = op.get_bind()

    # No switch and no context, and that absence is a measurement rather than an
    # oversight: `rate_limit` carries no RLS at all (`relrowsecurity = f`, zero
    # policies), so the `FORCE` trap this file's neighbours document nine times
    # over cannot apply here. Written down so nobody adds a decorative
    # `app_platform_read()` believing it is needed.
    rows = conn.execute(sa.text("SELECT count(*) FROM rate_limit")).scalar_one()
    before = _privileges(conn)

    op.execute(f"REVOKE DELETE ON rate_limit FROM {_APP_ROLE}")

    after = _privileges(conn)
    print(
        f"0098: rate_limit — {rows} rows; {_APP_ROLE} had [{', '.join(before) or 'nothing'}], "
        f"now has [{', '.join(after) or 'nothing'}]."
    )

    if _can_delete(conn):
        raise RuntimeError(
            f"0098: {_APP_ROLE} can still DELETE FROM rate_limit after the REVOKE. "
            "A REVOKE that removes nothing is not an error in PostgreSQL, so the "
            "privilege is arriving by another route — granted to PUBLIC, or through a "
            "role membership. Find which (\\dp rate_limit, and pg_auth_members for "
            f"{_APP_ROLE}) before deploying: as it stands the traffic light can still be "
            "reset to zero by whoever counts it."
        )

    # The other half, and it is not decoration: the sweep of #206 is the only
    # `DELETE FROM rate_limit` in the product and it runs as the owner. A revoke
    # that also took the owner's delete away would leave the table growing for
    # ever with the job closing green.
    if not conn.execute(
        sa.text("SELECT has_table_privilege(current_user, 'rate_limit', 'DELETE')")
    ).scalar_one():
        raise RuntimeError(
            "0098: the OWNER can no longer delete from rate_limit, so `rate_limit_sweep` "
            "(issue #206) would stop taking anything away while still closing green. "
            "This migration only revokes from the application role."
        )


def downgrade() -> None:
    # Exactly what 0026's default privileges had handed over, put back on the one
    # table this migration narrowed. See the header: the default itself was never
    # touched, so there is nothing else to undo.
    op.execute(f"GRANT DELETE ON rate_limit TO {_APP_ROLE}")
