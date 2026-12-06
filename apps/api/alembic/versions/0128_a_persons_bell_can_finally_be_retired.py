# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person's bell can finally be RETIRED: one policy, `FOR DELETE`, as the person.

Revision ID: 0128
Revises: 0127

Wave **83a**, and it closes §7 bis.4 of `docs/decisiones/borrado-dossier.md`, which
is the one item of that section that was not about the store at all: a bell of
`user_notifications` whose `dedupe_key` is `job:<id>` has **no foreign key to the
posting** —the bell is a person's and the posting is a studio's— so it survives the
posting and **nothing retired it**. Measured locally on 2026-09-12: 1.549 bells with
an `href` to a 404 against 2 honest ones.

**ONE policy and not one row of schema.** No column, no function, no grant.

## 1 · The migration was AVOIDED first, and the measurement is why it exists

The encargo said «prefer a job that deletes as the person; write this only if
unavoidable». It is unavoidable, and the reason is the trap this repository has now
written down fourteen times — with a variant that matters:
`history_export_jobs` got away without a migration (§7 ter.7) because its
`tenant_isolation` is `FOR ALL, TO public`, so `DELETE` was already covered for
anybody who could name the tenant. **`user_notifications` has no such policy.** 0099
wrote three, and every one of them names its command:

    user_notifications_propios          FOR SELECT  USING (user_id = app_current_user())
    user_notifications_marcar           FOR UPDATE  USING/CHECK (user_id = app_current_user())
    user_notifications_platform_insert  FOR INSERT  WITH CHECK (app_platform_read())

There is **no `FOR DELETE` policy at all**, and the table is `FORCE`, and the worker
connects as the OWNER. Measured on 2026-09-13 with a role shaped like the cluster's
(`NOSUPERUSER NOBYPASSRLS`, a MEMBER of the owner — on a laptop the connection role
is a superuser and `FORCE` does not apply to it, and a `SET ROLE` to that superuser
owner does not reproduce the cluster either, which is the first thing this probe got
wrong):

| what was tried, with `app.user_id` set to that person | what happened            |
|-------------------------------------------------------|--------------------------|
| `SELECT count(*)`                                     | **12 rows** (`propios`)  |
| `DELETE FROM user_notifications WHERE user_id = …`    | **0 rows, no error**     |

A retention pass on that would have closed green every night while the table grew
with bells pointing at things that no longer exist — the silent zero, on the one
table where the symptom is a badge counting for ever.

## 2 · As the PERSON, and never a platform door

Three shapes were possible and two were rejected on what they would GRANT:

1. **A `FOR DELETE` policy behind `app_platform_read()`**, the 0052 switch. That is a
   platform path capable of deleting anybody's bells, and 0099 refused this table a
   platform READER on purpose — «no haberla es una fuga menos». Handing it a platform
   DELETER instead would be strictly worse: it could not list them and could destroy
   them.
2. **A `SECURITY DEFINER` that turns `FORCE` off around its own statement** (the 0076
   move). `FORCE` binds the definer too, so the function would still need a policy —
   and turning `FORCE` off is a lock on the table that authenticates every request of
   every phone. Ceremony bought, nothing paid for.
3. **`FOR DELETE USING (user_id = app_current_user())`, chosen.** It is the same
   predicate `propios` and `marcar` already carry, written the same way, so there is
   ONE definition of «this row is that person's» on this table and not a second one
   that can drift. The sweep sets `app.user_id` per person exactly as `notice_mail`
   does to READ them, so the read and the delete are bound by the same setting.

**`TO public` and NOT `TO <owner>`, and that is measured rather than copied.** 0099's
header records a real asymmetry of PostgreSQL: a `TO <owner>` policy on `INSERT`
(`WITH CHECK`) does **not** reach a role that is a MEMBER of the owner, while a
`SELECT` one (`USING`) does. `DELETE` is a `USING` policy, so `TO aerset` would
work — and it would make nothing safer, because what excludes the application role
here is not the policy's role: it is the **absence of the privilege**. `REVOKE
INSERT, DELETE` from 0099 stands untouched (read back below), and without `DELETE`
PostgreSQL cuts `aerset_app` off before it looks at any policy, whatever it sets.

## 3 · What it cannot do, and it is structural rather than careful

Measured in the same session, with the policy in place:

| what was tried                                            | rows |
|-----------------------------------------------------------|------|
| `app.user_id = 'dev-user'`, delete that person's          | **12** |
| **no context at all**, `DELETE FROM user_notifications`   | **0** |
| `app.user_id = 'dev-user'`, delete `'u-bolsa-b'`'s        | **0** |

So the widest thing a pass can delete is ONE person's bells, whatever its `WHERE`
says, and with the context forgotten it deletes nothing — fails closed, which is the
0099 sentence («`NULL = NULL` es NULL y no casa ninguna fila») arriving on the fourth
command.

## 4 · Why nothing is granted and nothing is counted here

No `GRANT`: the only role that needs this is the owner, which the worker connects as.
No repair pass and no figure printed: **this migration deletes nothing**, it only
makes a deletion possible, so there is no row whose absence could be miscounted.
What counts is `user_notice_sweep`, and it counts three numbers in one transaction
with `user_notice_sweep_sin_efecto` at ERROR — because on this table «I deleted 0
because nothing was due» and «I deleted 0 because the `DELETE` sees no rows» are the
two halves of section 1.

What IS read back is the belt: the policy exists, it is `FOR DELETE`, and
`aerset_app` still has no `DELETE` privilege. A `CREATE POLICY` that ran is not
evidence that the application role stayed out.

## 5 · The studio's bell is NOT touched, and that ausencia is measured

`notifications` (0013) has no retention either, and it does not need this migration
to get one: its `tenant_isolation` is `FOR ALL, TO public`, so `DELETE` is already
covered for anybody who can name the tenant — the `history_export_jobs` shape. It is
a different frontier (a studio's, not a person's), a different decision about how
long a studio keeps its own warnings, and it is left out with its name rather than
swept in because a period nobody argued is a period nobody can defend.
"""

from alembic import op

revision = "0128"
down_revision = "0127"
branch_labels = None
depends_on = None


#: The predicate is `propios`'s and `marcar`'s, written the same way on purpose: one
#: definition of «this row is that person's» per table. See section 2.
_DELETE_POLICY = (
    "CREATE POLICY user_notifications_purgar ON public.user_notifications "
    "FOR DELETE USING (user_id = app_current_user())"
)


def upgrade() -> None:
    op.execute(_DELETE_POLICY)

    # --- The belt, read BACK from the catalogue -------------------------------
    #
    # A `CREATE POLICY` that ran says the statement was accepted; it does not say
    # which command it covers, and it says nothing at all about the application
    # role. The second half is the one that matters: 0099 revoked `DELETE` from
    # `aerset_app` and this migration must not have handed it back — and a
    # privilege can also arrive through `PUBLIC` or through role membership, which
    # is why it is asked with `has_table_privilege` and not by reading the grant
    # this migration did not write (the lesson 0098 paid for).
    bind = op.get_bind()
    covers = bind.exec_driver_sql(
        # `polcmd` is a `"char"`, which asyncpg/psycopg hand back as BYTES: the first
        # version of this guard compared it against 'd' and aborted the deployment over a
        # policy that was perfectly correct. Cast in SQL, where the type is known.
        "SELECT polcmd::text FROM pg_policy "
        "WHERE polrelid = 'public.user_notifications'::regclass "
        "AND polname = 'user_notifications_purgar'"
    ).scalar()
    if covers != "d":
        raise RuntimeError(
            f"user_notifications_purgar cubre «{covers}» y no DELETE: la retención de "
            "§7 bis.4 no podría borrar nada y cerraría en verde."
        )
    if bind.exec_driver_sql(
        "SELECT has_table_privilege('aerset_app', 'public.user_notifications', 'DELETE')"
    ).scalar():
        raise RuntimeError(
            "aerset_app puede BORRAR user_notifications. El REVOKE de la 0099 es lo que "
            "excluye al rol de la aplicación de esta política (la política es TO public a "
            "propósito, ver §2), así que ese privilegio abre la puerta a cualquier ruta."
        )
    print(
        "0128 · política user_notifications_purgar creada (FOR DELETE, "
        "USING user_id = app_current_user()); aerset_app sigue SIN DELETE"
    )


def downgrade() -> None:
    # Dropping it puts the table back to «the owner deletes nothing and is told
    # nothing», which is where 0099 left it. The retention pass then reports
    # `user_notice_sweep_sin_efecto` at ERROR as soon as anything is due, which is
    # the correct behaviour for a cluster running this schema: loud, not silent.
    op.execute("DROP POLICY IF EXISTS user_notifications_purgar ON public.user_notifications")
