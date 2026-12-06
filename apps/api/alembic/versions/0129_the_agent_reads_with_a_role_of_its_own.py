# SPDX-License-Identifier: AGPL-3.0-or-later
"""The agent reads with a role of ITS OWN: `SELECT` on eighteen tables and nothing else — and, since 0130, DML on the one counter table `rate_limit`.

Revision ID: 0129
Revises: 0128

Wave **89, lane A** (ADR-057). The assistant moves out of `apps/api` into
`apps/agent`, and the first thing that has to move with it is the credential: a
process that runs a language model's tool loop must not hold the role that can
write the whole product.

## 1 · What this role may do, and the list is not from memory

`SELECT`, on the eighteen tables the nine tools and the briefing actually read.
Enumerated by reading the code on 2026-09-17, not by recalling it:

| where it is read | tables |
|---|---|
| `agent/tools.py` | `projects`, `shoots`, `locations`, `equipment`, `documents`, `flights`, `aerodromes`, `aerodrome_frequencies`, `equipment_models` |
| `agent/flight.py` | `flights`, `locations`, `equipment`, `flight_context`, `flight_events`, `flight_photos`, `flight_telemetry` |
| `agent/retrieval.py` | `corpus_chunks`, `corpus_documents` |
| `agent/context.py` (the briefing's ground truth) | `shoots`, `locations`, `projects`, `equipment`, `shoot_equipment`, `permit_requests`, `protected_areas` |

**And NO `INSERT` on `usage_events`, deliberately.** `retrieval.py` calls
`record_usage` today for the query embedding (`AGENT_EMBEDDING`), and lane 89c is
parameterising that call out; in this service the counter is **not written**. The
authority over persistence and price stays in the API — that is the whole argument
of the `TurnEvent` in `aerset_domain.agent_events`, which carries the tokens back
so the API prices them. A role that could write that table would make the price
two writers' opinion, and the second one would be a process a model drives.

Nothing else: no `INSERT`, no `UPDATE`, no `DELETE`, no `TRUNCATE`, no sequence.

## 2 · The FORCE trap, and why this role is EXACTLY the shape that wants it

Measured against the local database on 2026-09-17, over the eighteen:

* **twelve are tenant tables**: `documents`, `equipment`, `flight_context`,
  `flight_events`, `flight_photos`, `flight_telemetry`, `flights`, `locations`,
  `permit_requests`, `projects`, `shoot_equipment`, `shoots` — all
  `relrowsecurity = t` **and `relforcerowsecurity = t`**, with their
  `tenant_id = app_current_tenant()` policies.
* **six are reference tables with no RLS at all** (`relrowsecurity = f`, zero
  policies): `aerodromes`, `aerodrome_frequencies`, `corpus_documents`,
  `corpus_chunks`, `equipment_models`, `protected_areas`. They are the same rows
  for every tenant, and `SELECT`-only for a non-owner role is what 0018, 0019,
  0022 and 0100 already established for them.

So on the first twelve **this role sees zero rows unless somebody sets the
context**, and that is exactly what is wanted rather than a hazard to work around:
`aerset_agent/db.py::session_for` sets `app.tenant_id` and `app.user_id` on every
transaction before a tool runs. The failure mode if it ever stops doing so is the
one this repository has now written down more than a dozen times — **zero rows and
no error**, an assistant telling a pilot their studio is empty, fluently. There is
no `BYPASSRLS` here and there never will be.

`FORCE` binds the OWNER too, and that is why this role is NOT a member of
`aerset` and must never become one.

## 3 · Who CREATES the role, which is three places and none of them is only this file

* **In the cluster**: CNPG, `infra/database/base/cluster.yaml`
  `spec.managed.roles`, with `passwordSecret: aerset-agent-credentials`.
* **In local**: `infra/db/init/01-app-role.sql`, on a fresh volume.
* **Here**: only `CREATE ROLE … IF NOT EXISTS`, **with no password and without
  `LOGIN`**.

That third one exists because **the order can go the other way round**. The
migration Job is a PreSync hook of the APPS' Application (`aerset-{env}`) and the
database cluster is a DIFFERENT Application (`aerset-db-{env}`), so this can run
before CNPG has reconciled the new role. A `GRANT … TO aerset_agent` against a
role that does not exist raises, ArgoCD retries the hook three times, and the whole
deployment jams. An empty role created here is completed by CNPG (or by the init
script) when it reconciles: `ensure: present` on an existing role sets its
attributes, it does not fail.

**No password is written here on purpose.** A migration is in the repository for
ever; a credential in it is a credential in git. The role this file creates cannot
log in at all until whoever owns the environment gives it one.

## 4 · The belt: read the privilege BACK, and print the numbers

The shape of 0095, 0098 and 0100. **A `GRANT` that grants nothing and a `REVOKE`
that removes nothing are both silent successes in PostgreSQL**, and a privilege
arriving through `PUBLIC` or a role membership survives a `REVOKE` aimed at the
role. So nothing here trusts the statement: `has_table_privilege` /
`has_any_column_privilege` are asked afterwards, per table, in both directions —
`SELECT` present, and the other six absent. The Job is an ArgoCD PreSync hook, so a
grant that did not take jams the deployment instead of letting a pod start with a
role that can read nothing.

## 5 · The downgrade is honest

It revokes what it granted and drops the role **only if this migration created
it** — which it cannot know after the fact, so it does not drop it at all. Dropping
a role CNPG declares would have the operator recreate it on the next reconcile,
and dropping one the local init script created would break a laptop's compose on
the next `up`. Going down leaves a role with `CONNECT`, `USAGE` and no table
privilege: unable to read anything, which is the correct state for a service that
is not deployed.

Create Date: 2026-09-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0129"
down_revision = "0128"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: The role the agent service runs as. Written out rather than read from a
#: setting: a migration is a photograph of the schema on a date, and deriving this
#: would make what it did depend on what the environment says today. Same as 0098
#: and 0100.
_AGENT_ROLE = "aerset_agent"

#: The eighteen tables, read out of `apps/api/src/aerset_api/agent/` on
#: 2026-09-17. Grouped as they are measured, because the two groups fail
#: differently: the first twelve answer ZERO with no context, the last six answer
#: the same rows to everybody.
_TENANT_TABLES = (
    "documents",
    "equipment",
    "flight_context",
    "flight_events",
    "flight_photos",
    "flight_telemetry",
    "flights",
    "locations",
    "permit_requests",
    "projects",
    "shoot_equipment",
    "shoots",
)

_REFERENCE_TABLES = (
    "aerodrome_frequencies",
    "aerodromes",
    "corpus_chunks",
    "corpus_documents",
    "equipment_models",
    "protected_areas",
)

_READABLE = tuple(sorted(_TENANT_TABLES + _REFERENCE_TABLES))

#: The table this role must NOT be able to write, named rather than merely
#: omitted. See section 1: the price is the API's.
_FORBIDDEN = "usage_events"

#: Privileges PostgreSQL can grant per COLUMN. `has_table_privilege` answers about
#: the WHOLE table for these and therefore says `false` on a column-scoped grant,
#: which is how a read-back comes out green over an unchanged database (0100's
#: finding on `community_profile`).
_BY_COLUMN = ("SELECT", "INSERT", "UPDATE", "REFERENCES")

#: Privileges with no column granularity.
_BY_TABLE = ("DELETE", "TRUNCATE", "TRIGGER")


def _held(conn: sa.Connection, role: str, table: str) -> set[str]:
    """What `role` can IN FACT do to `table`, resolving PUBLIC and membership.

    The point of asking the catalog rather than trusting the statement is that a
    grant or a revoke of a privilege arriving by another route succeeds and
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


def _ensure_role(conn: sa.Connection) -> bool:
    """Create the role if nobody else has yet. Returns whether it had to.

    **No password and no `LOGIN`.** Section 3 of the header: the attributes and
    the credential belong to CNPG in the cluster and to the init script in local,
    and a password written here would be a password in git. What this buys is that
    the `GRANT`s below cannot raise because of an ordering between two ArgoCD
    Applications.

    `NOSUPERUSER NOBYPASSRLS` is stated even on an empty role, because those two
    are the whole reason this role exists: a `BYPASSRLS` here would ignore every
    policy on the twelve tenant tables, with FORCE on, and no error anywhere.
    """
    exists = conn.execute(
        sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": _AGENT_ROLE}
    ).scalar()
    if exists:
        return False
    op.execute(
        f"CREATE ROLE {_AGENT_ROLE} "
        "NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT"
    )
    return True


def _demand(conn: sa.Connection, table: str, expected: set[str]) -> None:
    """Fail the deployment unless the agent role holds EXACTLY `expected`.

    Both directions on purpose. Too much is the privilege this migration exists to
    withhold; too little is an assistant that answers «no encuentro nada» about a
    studio full of rows — and the second is the one a green deployment hides until
    somebody asks it a question.
    """
    held = _held(conn, _AGENT_ROLE, table)
    if held == expected:
        return
    left_over = sorted(held - expected)
    missing = sorted(expected - held)
    raise RuntimeError(
        f"0129: {_AGENT_ROLE} holds [{_shown(held)}] on {table}, expected "
        f"[{_shown(expected)}]. "
        + (
            f"Held and should not be: {left_over}. A REVOKE that removes nothing is not "
            "an error in PostgreSQL, so the privilege is arriving by another route — "
            f"granted to PUBLIC, or through a role membership (\\dp {table}, and "
            f"pg_auth_members for {_AGENT_ROLE}). "
            if left_over
            else ""
        )
        + (
            f"Missing and should be held: {missing}. The agent would read zero rows from "
            "this table and answer as if the studio had none."
            if missing
            else ""
        )
    )


def _is_not_a_member_of_the_owner(conn: sa.Connection) -> None:
    """`FORCE` binds the owner, so membership would be a way around every policy.

    Not hypothetical in this repository: `test_platform_cross_tenant.py` builds a
    `NOSUPERUSER NOBYPASSRLS` role that IS a member of the owner precisely because
    privileges and policy targeting travel through membership even when attributes
    do not. This asserts the agent is not that.
    """
    member = conn.execute(
        sa.text("SELECT pg_has_role(:r, current_user, 'MEMBER')"), {"r": _AGENT_ROLE}
    ).scalar_one()
    if member:
        owner = conn.execute(sa.text("SELECT current_user")).scalar_one()
        raise RuntimeError(
            f"0129: {_AGENT_ROLE} is a MEMBER of {owner}. That inherits the owner's "
            "privileges and the owner's policy targeting, which is how a role with "
            "SELECT on eighteen tables ends up reading the platform's. Revoke the "
            "membership before applying this."
        )


def upgrade() -> None:
    conn = op.get_bind()

    created = _ensure_role(conn)
    print(
        f"0129: role {_AGENT_ROLE} "
        + ("CREATED here (empty: no password, no LOGIN)" if created else "already existed")
        + " — attributes and credential belong to CNPG in the cluster and to "
        "infra/db/init/01-app-role.sql in local."
    )
    _is_not_a_member_of_the_owner(conn)

    # The database and the schema. Idempotent, and needed in the branch where this
    # file created the role: CNPG grants neither.
    # `current_database()` and not the URL's database name: the two can differ
    # (a search path, a pooler, a `-d` on the command line), and granting CONNECT
    # on the wrong database is a grant that succeeds and does nothing.
    database = conn.execute(sa.text("SELECT current_database()")).scalar_one()
    op.execute(f'GRANT CONNECT ON DATABASE "{database}" TO {_AGENT_ROLE}')
    op.execute(f"GRANT USAGE ON SCHEMA public TO {_AGENT_ROLE}")

    # `REVOKE ALL` then `GRANT SELECT`, and not a bare `GRANT SELECT`. A grant only
    # ADDS: if a default privilege, a PUBLIC grant or an earlier hand-run had left
    # anything on one of these, a bare grant would leave it there and this
    # migration would read as done. It is the same spelling as 0018, 0019, 0022 and
    # 0100, so a fifth reader does not have to hold five versions of one rule.
    for table in _READABLE:
        rows = conn.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one()
        before = _held(conn, _AGENT_ROLE, table)
        op.execute(f"REVOKE ALL ON {table} FROM {_AGENT_ROLE}")
        op.execute(f"GRANT SELECT ON {table} TO {_AGENT_ROLE}")
        after = _held(conn, _AGENT_ROLE, table)
        kind = "tenant, FORCE" if table in _TENANT_TABLES else "reference, no RLS"
        print(
            f"0129: {table} ({kind}) — {rows} rows; {_AGENT_ROLE} could "
            f"[{_shown(before)}], now can [{_shown(after)}]."
        )
        _demand(conn, table, {"SELECT"})

    # The one this role must NOT be able to write, asserted and not merely left
    # out. `REVOKE ALL` because the agent has no business reading the ledger
    # either: what a turn costs travels back to the API in the `turn` event.
    before = _held(conn, _AGENT_ROLE, _FORBIDDEN)
    op.execute(f"REVOKE ALL ON {_FORBIDDEN} FROM {_AGENT_ROLE}")
    print(
        f"0129: {_FORBIDDEN} — {_AGENT_ROLE} could [{_shown(before)}], now can "
        f"[{_shown(_held(conn, _AGENT_ROLE, _FORBIDDEN))}]. The price is the API's "
        "(ADR-057): the agent reports tokens in the `turn` event and writes no row."
    )
    _demand(conn, _FORBIDDEN, set())

    # And nothing else in the schema. A table this role can touch that is not on
    # the list is either a tool nobody wrote down or a default privilege that
    # widened on its own — both are things to see in a deployment's log rather
    # than to discover later.
    #
    # **`AND NOT has_table_privilege('public', …)` is load-bearing and it was
    # measured, not guessed.** PostGIS grants its own catalogue —
    # `spatial_ref_sys`, `geometry_columns`, `geography_columns` — to `PUBLIC`
    # when the extension is created, so without this line the check fires on the
    # first run against those three and says the agent has privileges nobody gave
    # it. They are not ours to revoke (a `REVOKE … FROM PUBLIC` on them would
    # break every role in the database, the owner included) and they hold no
    # tenant data: a projection table and two metadata views. The question worth
    # asking is therefore the narrower one — **what can this role read that a bare
    # role could not** — and that is what this now asks.
    reachable = (
        conn.execute(
            sa.text(
                """
            SELECT c.relname
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relkind IN ('r', 'p', 'v', 'm')
              AND has_table_privilege(:role, c.oid, 'SELECT')
              AND NOT has_table_privilege('public', c.oid, 'SELECT')
            ORDER BY c.relname
            """
            ),
            {"role": _AGENT_ROLE},
        )
        .scalars()
        .all()
    )
    extra = sorted(set(reachable) - set(_READABLE))
    print(
        f"0129: {_AGENT_ROLE} can SELECT {len(reachable)} relations of `public` that are "
        "not readable by PUBLIC already."
    )
    if extra:
        raise RuntimeError(
            f"0129: {_AGENT_ROLE} can also read {extra}, which this migration did not "
            "grant. Either a table was added to the tools without being added here, or "
            "an `ALTER DEFAULT PRIVILEGES` is handing this role every new table — check "
            "`infra/db/init/01-app-role.sql`, which deliberately sets NONE for this role "
            "(migration 0100's finding: defaults set before any table exists reach them "
            "all)."
        )


def downgrade() -> None:
    conn = op.get_bind()

    for table in (*_READABLE, _FORBIDDEN):
        op.execute(f"REVOKE ALL ON {table} FROM {_AGENT_ROLE}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {_AGENT_ROLE}")

    # **The role is NOT dropped**, and the header says why: this file is not its
    # only creator. Dropping one CNPG declares has the operator put it back on the
    # next reconcile; dropping one the local init script created breaks the next
    # `docker compose up` on a laptop. What is left is a role that can log in and
    # read nothing, which is the right state for a service that is not deployed.
    still = conn.execute(
        sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": _AGENT_ROLE}
    ).scalar()
    print(
        f"0129 (downgrade): every table privilege revoked from {_AGENT_ROLE}; the role "
        + ("is still there on purpose" if still else "does not exist")
        + " — it is declared by CNPG in the cluster and by infra/db/init/01-app-role.sql "
        "in local, so dropping it here would be undone by the next reconcile."
    )
