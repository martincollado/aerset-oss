# SPDX-License-Identifier: AGPL-3.0-or-later
"""Three grants the application role holds and nothing in the product uses.

Findings of the wave-50 security pass, executed with the shape migration 0098
established: **revoke the privilege nobody uses, and read it back**, because a
`REVOKE` that removes nothing is not an error in PostgreSQL. They are three
because they are the same mistake in three costumes — a privilege that arrived
by a default nobody re-reads, defended by a header describing the grant somebody
meant to write.

Two of them are inert in the silent way this file's neighbours document nine
times over (`UPDATE 0` / `DELETE 0`, no error, the row in front of the query);
the first is inert in **no** way at all, and that is the one that matters.

## (a) `protected_areas` — and the header of 0022 was FALSE in local

Migration 0022 says, in as many words: «`protected_areas` and `aerodromes`
already followed the rule that central data is **SELECT-only for the app role**,
with the importer running as the owner — which is stronger than a policy,
because there is no policy to get wrong.» For `aerodromes` that is true and
0018 wrote it (`REVOKE ALL` + `GRANT SELECT`, and 0019 the same for
`aerodrome_frequencies`). For `protected_areas` it was **not**: 0002 wrote a
bare `GRANT SELECT ON protected_areas TO aerset_app` with no `REVOKE` in front
of it, and a `GRANT` only adds.

In production that reads correct **by migration order and by nothing else**: the
table is created in 0002, and 0026's `ALTER DEFAULT PRIVILEGES` — which hands
`SELECT, INSERT, UPDATE, DELETE` to `aerset_app` on every table the owner
creates — runs twenty-four migrations later, so it never reached this one. In
LOCAL the same defaults are set by `infra/db/init/01-app-role.sql` **before any
table exists**, so the table was born with all four. CLAUDE.md already wrote the
drift down; what nobody had done is measure what it lets you do.

Measured against the local database on 2026-08-25, connected as `aerset_app`
(`NOSUPERUSER NOBYPASSRLS`), inside a transaction that was rolled back:

    table_privileges for aerset_app on protected_areas → DELETE, INSERT, SELECT, UPDATE
    relrowsecurity / relforcerowsecurity                 → f / f      (no RLS at all)
    SELECT count(*) FROM protected_areas                 → 3.796
    UPDATE protected_areas SET name = 'x'                → **UPDATE 3796**

Not a silent zero: **the write succeeds**. There is no `tenant_id` and no policy
to stop it, which is exactly the property that makes reference data reference
data — one copy, shared by every tenant — and exactly why 0022 closed the other
three central tables when an agent started running inside the API process under
this role. A write path reachable from there is a way for one tenant's session
to change what every other tenant is told.

So this is not «tidying production up». Production is (almost certainly) already
SELECT-only here and this migration is a no-op there; what it buys is that the
invariant stops depending on an accident of ordering, becomes true in the
environment where the code is written, and gets **read back** in every
environment — including the two this laptop cannot see, which answer in the
Job's log.

The same `REVOKE ALL` + `GRANT SELECT` shape as 0018, 0019 and 0022, so a fourth
reader does not have to hold four spellings of one rule in their head.

## (b) `spot_reports` — `UPDATE` and `DELETE`, and the obvious fix is ESCALATION

`spot_reports` (0029) has `spot_reports_alta` (INSERT) and
`spot_reports_propias` (SELECT), plus the two `TO aerset` platform policies of
the moderation path. It has **no `UPDATE` policy and no `DELETE` policy**, while
0026's default handed the app role both. Measured the same day, as the app role
with `app.user_id` set to the report's own author:

    SELECT count(*) FROM spot_reports        → 1     (the author CAN see it)
    UPDATE spot_reports SET status='closed'  → UPDATE 0
    DELETE FROM spot_reports                 → DELETE 0

committing cleanly, the row untouched. The visible count is the half that makes
the zero mean something: it is not a visibility artefact, it is a policy saying
no by **not matching**.

**The reflex on reading «`spot_reports` has no UPDATE policy» is to add the
author-side one, `user_id = app_current_user()`, by symmetry with
`spots_edicion`. That would be a privilege escalation, and it is measured:**
`spot_reports.status` carries no `CHECK`, and the moderation queue is
`GET /v1/spots/reports` with `only_open: bool = True`, so a reporter able to
`UPDATE` their own row could write `status = 'closed'` and take their own
denuncia **out of the default view of the screen that exists to read it**.
Retracting a denuncia is a product decision nobody has taken; a policy grants it
by accident, silently, and to everyone.

`DELETE` is the same argument one step further along: the retraction, whole.

So the direction is the cheap one — take the privilege away. What survives is
what the product actually does: the author still creates a report
(`spot_reports_alta`) and still reads their own (`spot_reports_propias`), and
moderation still closes them through `app_platform_spot_reports()` as the owner.

## (c) `community_profile` — `DELETE`

Same shape, one operation. `community_profile` (0029, 0037, 0038) is governed by
`community_profile_alta` (INSERT), `_lectura` (SELECT) and `_propio` (UPDATE),
with the update further narrowed **by column** so the app role cannot write
`points_total` or `credits_balance`. There is no `DELETE` policy, and there is
no reason for one: measured, `community_profile.user_id` is
`ON DELETE CASCADE` from `"user"`, so a profile dies with the account through
the cascade that `app_delete_account()` triggers as the owner — a cascade
ignores RLS, which is why that path never needed the app role at all.

Measured as the author: `DELETE FROM community_profile WHERE user_id = …` →
`DELETE 0`, with the row visible.

## What this migration deliberately does NOT do

- **It does not touch 0026's `ALTER DEFAULT PRIVILEGES`.** The next table the
  owner creates is still born with full DML for `aerset_app`. Narrowing the
  default is a change whose blast radius is every future table and every
  migration that has leaned on that default since 0026 — its own decision, with
  its own measurement, not a side effect of closing three tables. The corollary
  is the trap for whoever comes next: **a `REVOKE` is permanent for that table
  and says nothing about the following one.** The forward-looking half of this
  finding is not a migration at all, it is
  `apps/api/tests/test_reference_data_is_read_only.py`, which fails when a table
  with no boundary of any kind is left unclassified.
- **It adds no policy.** See (b): on this pair of tables the missing policy is
  the capability, not the fix.
- **It does not close the other two local-only drifts it uncovered**, `job_runs`
  and `worker_heartbeat` — 0026's header says both are deliberately closed to
  the app role, and locally both carry full DML by the same init-script default.
  They are written down as measured debt in that test's
  `WRITE_GRANT_NOBODY_USES` rather than swept in here, because they are the
  worker's and the back office's tables and closing them is that lane's call.

## The belt is reading the privilege BACK, and on both sides

`REVOKE … FROM aerset_app` removes the DIRECT grant and nothing else: a
privilege that actually arrives through `PUBLIC` or through a role membership
survives it, and the statement still returns without complaining. So the
assertion is `has_table_privilege` / `has_any_column_privilege`, which resolve
all three routes at once — the split between the two is not decoration, it is
that `community_profile` grants `UPDATE` **by column** (0029, 0037, 0038) and
`has_table_privilege(…, 'UPDATE')` answers `false` for it while the role can
still write `display_name`. Asking the wrong one would have read as «already
revoked» and left the read-back green over an unchanged database.

And it is checked on the other side too, because a `REVOKE` that bit harder than
intended is the failure this cannot afford: the app role must KEEP its
`SELECT`/`INSERT` on `spot_reports`, its column `INSERT`/`UPDATE` on
`community_profile` and its `SELECT` on `protected_areas`, and the OWNER must
keep the writes the importer, the moderation queue and the account deletion
need. Both halves fail LOUD: the `Job` is an ArgoCD PreSync hook, so a revoke
that did not bite — or one that bit the wrong thing — jams the deployment
instead of letting the database go on contradicting this file.

## The numbers are printed where it runs

Local, 2026-08-25: 3.796 protected areas, 0 reports, 3 profiles; the privileges
before and after are printed per table. Staging and production could not be read
from here and that is said instead of guessed — the two of them are answered in
the Job's log by the only thing that can see them. Same discipline as 0076,
0088, 0089, 0090 and 0098.

## The downgrade is honest, and it is NOT symmetric

For `spot_reports` and `community_profile` the restore is exact: both tables
were created by 0029, i.e. **after** 0026, so the privileges this migration
takes away have exactly one source (that default) and were granted to exactly
one role. Going down puts back what was there.

For `protected_areas` it cannot be, and pretending otherwise would be the lie
this migration exists to remove: the state before it is **not one state**. It is
`SELECT` in production (0002 predates the default) and full DML in local (the
init script's default predates every table). A downgrade cannot restore both,
and of the two the one worth restoring is neither — nothing has ever used those
writes, in any environment. So going down re-asserts `SELECT` and says so out
loud, the way 0070's downgrade says a validated constraint cannot be
un-validated.

Revision ID: 0100
Revises: 0099
Create Date: 2026-08-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0100"
down_revision = "0099"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: The role the API runs as. Written out rather than read from a setting: a
#: migration is a photograph of the schema on a date, and deriving this would
#: make what it did depend on what the environment says today. Same as 0098.
_APP_ROLE = "aerset_app"

#: Privileges PostgreSQL can grant per COLUMN. For these, `has_table_privilege`
#: answers about the whole table and therefore says `false` on a table whose
#: grant is column-scoped — `community_profile.UPDATE` is exactly that case
#: (0029 revoked the table-level UPDATE and granted `display_name`,
#: `updated_at`, then 0037 `bio` and 0038 `handle`/`public_profile`). Asking the
#: wrong function is how a read-back comes out green over an unchanged database.
_BY_COLUMN = ("SELECT", "INSERT", "UPDATE", "REFERENCES")

#: Privileges with no column granularity.
_BY_TABLE = ("DELETE", "TRUNCATE", "TRIGGER")


def _held(conn: sa.Connection, role: str, table: str) -> set[str]:
    """What `role` can IN FACT do to `table`, resolving PUBLIC and membership.

    The point of asking the catalog rather than trusting the `REVOKE` is that a
    revoke of a privilege arriving via `PUBLIC` or via a role membership
    succeeds and changes nothing.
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


def _demand(conn: sa.Connection, table: str, expected: set[str]) -> None:
    """Fail the deployment unless the app role holds EXACTLY `expected`.

    Both directions on purpose. Too much left is the finding not fixed; too
    little left is this migration having broken a path that works — and the
    second is the one a green deployment would hide until somebody opens the
    screen, which is the failure 0026 was written to end.
    """
    held = _held(conn, _APP_ROLE, table)
    if held == expected:
        return
    left_over = sorted(held - expected)
    taken_too_far = sorted(expected - held)
    raise RuntimeError(
        f"0100: after the REVOKE, {_APP_ROLE} holds [{_shown(held)}] on {table}, "
        f"expected [{_shown(expected)}]. "
        + (
            f"Still held and should not be: {left_over}. A REVOKE that removes nothing is "
            "not an error in PostgreSQL, so the privilege is arriving by another route — "
            f"granted to PUBLIC, or through a role membership (\\dp {table}, and "
            f"pg_auth_members for {_APP_ROLE}). "
            if left_over
            else ""
        )
        + (
            f"Missing and should be held: {taken_too_far}. This migration revoked more than "
            "it meant to and the product would 500 on the screen that uses it."
            if taken_too_far
            else ""
        )
    )


def _owner_keeps(conn: sa.Connection, table: str, needed: set[str]) -> None:
    """The other half: the owner still has to be able to do its job.

    A revoke aimed at one role that lands on both leaves the importer, the
    moderation queue or the account deletion writing zero rows with the
    migration closing green — the shape this repository has paid for nine times.
    """
    # Resolved rather than spelled `current_user` inside the call: those
    # functions take a role NAME, so the literal would ask about a role called
    # «current_user», which does not exist — and `has_table_privilege` raises on
    # an unknown role, so at least it would fail loud rather than answer about
    # nobody. Resolving it is what makes this an assertion about whoever is
    # running the migration.
    owner = conn.execute(sa.text("SELECT current_user")).scalar_one()
    held = _held(conn, owner, table)
    missing = sorted(needed - held)
    if missing:
        raise RuntimeError(
            f"0100: the OWNER ({owner}) can no longer {missing} on {table}. This migration only "
            f"narrows {_APP_ROLE}; the owner is what the importer "
            "(`import_protected_areas.py`), the moderation queue "
            "(`app_platform_spot_reports()`) and `app_delete_account()` run as."
        )


def _report(conn: sa.Connection, table: str, before: set[str], rows: int | None = None) -> None:
    after = _held(conn, _APP_ROLE, table)
    count = "" if rows is None else f"{rows} rows; "
    print(
        f"0100: {table} — {count}{_APP_ROLE} could [{_shown(before)}], now can [{_shown(after)}]."
    )


def upgrade() -> None:
    conn = op.get_bind()

    # No switch and no context anywhere in this migration, and that absence is a
    # measurement rather than an oversight. `protected_areas` carries no RLS at
    # all (`relrowsecurity = f`, zero policies), so the `FORCE` trap cannot apply
    # to it; and on the other two nothing is READ or WRITTEN here — a `REVOKE` is
    # DDL on the catalog, which does not go through row security. Written down so
    # nobody adds a decorative `app_platform_read()` believing it is needed.

    # (a) Central reference data, SELECT-only for the app role. `REVOKE ALL` and
    # not `REVOKE INSERT, UPDATE, DELETE`, so that this says the same thing as
    # 0018, 0019 and 0022 rather than a fourth spelling of it — and so that a
    # `TRUNCATE`, a `REFERENCES` or a `TRIGGER` handed over by some future
    # default goes with them.
    rows = conn.execute(sa.text("SELECT count(*) FROM protected_areas")).scalar_one()
    before = _held(conn, _APP_ROLE, "protected_areas")
    op.execute(f"REVOKE ALL ON protected_areas FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT ON protected_areas TO {_APP_ROLE}")
    _report(conn, "protected_areas", before, rows)
    _demand(conn, "protected_areas", {"SELECT"})
    # The importer upserts (`INSERT … ON CONFLICT DO UPDATE`), so it needs both.
    _owner_keeps(conn, "protected_areas", {"INSERT", "UPDATE"})

    # (b) The report the author may write and read, and may NOT close or retract.
    rows = conn.execute(sa.text("SELECT count(*) FROM spot_reports")).scalar_one()
    before = _held(conn, _APP_ROLE, "spot_reports")
    op.execute(f"REVOKE UPDATE, DELETE ON spot_reports FROM {_APP_ROLE}")
    _report(conn, "spot_reports", before, rows)
    _demand(conn, "spot_reports", {"SELECT", "INSERT"})
    # Moderation closes a report through `app_platform_spot_reports()`, which is
    # the owner behind `spot_reports_platform_update`.
    _owner_keeps(conn, "spot_reports", {"SELECT", "UPDATE"})

    # (c) The profile that dies with its account, through a cascade, as the owner.
    rows = conn.execute(sa.text("SELECT count(*) FROM community_profile")).scalar_one()
    before = _held(conn, _APP_ROLE, "community_profile")
    op.execute(f"REVOKE DELETE ON community_profile FROM {_APP_ROLE}")
    _report(conn, "community_profile", before, rows)
    # SELECT/INSERT/UPDATE stay, and UPDATE is the column-scoped one: the whole
    # point of `has_any_column_privilege` is that this line is an assertion and
    # not a coincidence.
    _demand(conn, "community_profile", {"SELECT", "INSERT", "UPDATE"})
    _owner_keeps(conn, "community_profile", {"SELECT", "UPDATE", "DELETE"})


def downgrade() -> None:
    conn = op.get_bind()

    # Exact, because both tables were created by 0029 — after 0026 — so what is
    # being put back has one source (that default) and one grantee.
    op.execute(f"GRANT UPDATE, DELETE ON spot_reports TO {_APP_ROLE}")
    op.execute(f"GRANT DELETE ON community_profile TO {_APP_ROLE}")

    # And NOT for `protected_areas`. See the header: the state before this
    # migration is `SELECT` in production and full DML in local, so there is no
    # single thing to restore — and the local half is a hole nothing has ever
    # used. Re-asserting SELECT keeps this reversible in the only sense that
    # matters (0100 can be applied again over it, unchanged) and refuses to hand
    # back a write path by way of a rollback.
    op.execute(f"REVOKE ALL ON protected_areas FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT ON protected_areas TO {_APP_ROLE}")
    print(
        "0100 (downgrade): spot_reports and community_profile restored exactly; "
        "protected_areas left SELECT-only on purpose — the state before 0100 was "
        "not one state (SELECT in pro, full DML in local) and nothing has ever "
        f"used those writes. Current: [{_shown(_held(conn, _APP_ROLE, 'protected_areas'))}]."
    )
