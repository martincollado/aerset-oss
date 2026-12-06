# SPDX-License-Identifier: AGPL-3.0-or-later
"""An insurance policy can NAME the pieces of kit it covers (issue #281).

Revision ID: 0142
Revises: 0141

Until now a `documents` row of kind `INSURANCE` said who insures (`issuer`), the
policy number (`doc_number`) and until when (`expires_on`), and nothing about
WHICH aircraft. A policy names its aircraft by serial on its conditions page,
and a studio with three drones and two policies could not say on any screen
which drone is named by which. This table is that sentence: «this policy names
this unit». Many to many on purpose — a fleet policy names several aircraft, and
an aircraft can be named by an RC policy and by a hull policy at the same time.

## What it asserts, and what it does NOT

It records what the OWNER says the paper names. It does not read the PDF, it
does not assert that the aircraft «is insured» and it feeds no permit rule: the
permit engine never reads a `DocumentKind` (CLAUDE.md, «El tipo de un papel es
lo que el motor puede distinguir») and the flight manual still crosses rules
against papers exactly as before. What the API derives from it is ADVISORY — the
state of the policies that name a unit, and «ninguna póliza registrada nombra
esta aeronave» when none does, never «no está asegurada» (#223).

## Data class: TENANT, with `FORCE`

A policy and an inventory are the studio's, so the link between them is too:
`tenant_id` + `ENABLE` + `FORCE` + `tenant_isolation` in both directions, the
0065 shape. It is not reference data and it is not the author's third class.

## Both foreign keys are COMPOSITE, and that is the whole of the reason 0065 gives

`(document_id, tenant_id)` → `documents (id, tenant_id)` and `(equipment_id,
tenant_id)` → `equipment (id, tenant_id)`. With simple keys a row carrying
tenant A could hang off B's policy or B's drone and **no policy would look**:
referential actions do not go through RLS (measured in 0039, repeated in 0061,
0065, 0068 and 0072). With the composite keys that state cannot be written, not
even by the owner role. `equipment` already has its `(id, tenant_id)` target
(0072); `documents` did not, so this migration adds `uq_documents_id_tenant`.

## `ON DELETE CASCADE` on both, decided and not defaulted

- **Deleting the document** takes its links: the policy is gone, so nothing is
  named by it any more. A `NO ACTION` would refuse to delete somebody's own PDF
  until they had unticked every aircraft by hand, which protects nothing.
- **Deleting the piece of kit** takes its links: a sold drone is deleted from
  the inventory while the policy that named it still exists and still covers
  the others. Refusing (`NO ACTION`/`RESTRICT`) would make the inventory hostage
  to a paper; `SET NULL` is impossible (the column is half of the primary key)
  and would leave a link naming nothing.
- **The account cascade** (`app_delete_account()`, 0039 → 0117) drops the
  organization and lets PostgreSQL take `documents`, `equipment` and this table
  in whatever order it likes. With CASCADE on all three paths every order ends
  in the same place; the trap 0065 wrote down is RESTRICT firing mid-cascade,
  and there is none here. The function itself needs no change: this table holds
  no object key, so there is nothing for it to hand back to the store.

None of the three is NO ACTION or RESTRICT, so `test_fk_ondelete_is_decided.py`
has nothing to register — the reasons live here.

## «Who else reads this table?» (CLAUDE.md, «RLS: ¿quién más lee?»)

Enumerated before enabling the policy, because a forgotten reader answers zero
rows and no error:

- `routes/documents.py` and `routes/equipment.py`, under the request's tenant
  context — the only two readers and the only writer.
- `app_delete_account()` — never reads it; the cascade skips RLS.
- The worker, the back office and the agent — none reads it. The agent's role
  holds NOTHING here, read back below: coverage is not one of its eighteen
  tables, and adding it is a decision for whoever widens that list.
- `documents.equipment_id` (0012) is an older, SINGLE tie of a paper to one
  machine that no route writes — its readers are `dossier.py` and
  `flight_papers.py`, which are untouched. It is not migrated into this table:
  nothing writes it, and copying it would put words in the owner's mouth.

## Grants: narrowed and READ BACK

0026's default privileges hand `aerset_app` SELECT, INSERT, UPDATE and DELETE.
A link row has nothing to update — changing which aircraft a policy names is a
DELETE plus an INSERT — so UPDATE is revoked, and the result is read back with
`has_table_privilege`, because a `REVOKE` that removes nothing is not an error
(0100). Exactly `{SELECT, INSERT, DELETE}`, in both directions: too much is the
grant nobody uses, too little is a PUT that 500s.

## What the database does NOT enforce, said

That the document is an `INSURANCE`. A `CHECK` cannot look at another table and
a trigger for one enum value is more machinery than the rule is worth; the route
refuses to name kit on any other kind (`document.coverage_needs_an_insurance`),
the `PATCH` that moves a paper off `INSURANCE` drops its links in the same
transaction, and the coverage query filters on the kind as a belt.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0142"
down_revision = "0141"
branch_labels = None
depends_on = None

_TABLE = "document_equipment"

#: Written out, like 0098 and 0100: a migration is a photograph of the schema on
#: a date, and deriving the role would make what it did depend on today's
#: environment.
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"

#: What the API needs on the link table and nothing else. See the header.
_APP_NEEDS = {"SELECT", "INSERT", "DELETE"}

_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


def _held(conn: sa.Connection, role: str) -> set[str]:
    """What `role` can IN FACT do to the table, resolving PUBLIC and membership.

    No column-level grant exists on a table created here, so the table-level
    function answers the whole question (0100 explains why that is not true in
    general).
    """
    return {
        privilege
        for privilege in _ALL
        if conn.execute(
            sa.text("SELECT has_table_privilege(:role, :tbl, :priv)"),
            {"role": role, "tbl": f"public.{_TABLE}", "priv": privilege},
        ).scalar_one()
    }


def _role_exists(conn: sa.Connection, role: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).scalar_one_or_none()
    )


def upgrade() -> None:
    conn = op.get_bind()

    # The target of the composite key. `documents.id` is already unique; what a
    # composite FK needs is `(id, tenant_id)` to be. Same line 0072 wrote for
    # `equipment`.
    op.create_unique_constraint("uq_documents_id_tenant", "documents", ["id", "tenant_id"])

    op.create_table(
        _TABLE,
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("document_id", UUID(as_uuid=True), nullable=False),
        sa.Column("equipment_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        # One row per (policy, unit): naming the same drone twice says nothing
        # more, and the key is what makes the PUT idempotent.
        sa.PrimaryKeyConstraint("document_id", "equipment_id", name="pk_document_equipment"),
        # Composite, both. See the header for why a simple key is a leak.
        sa.ForeignKeyConstraint(
            ["document_id", "tenant_id"],
            ["documents.id", "documents.tenant_id"],
            name="fk_document_equipment_document",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["equipment_id", "tenant_id"],
            ["equipment.id", "equipment.tenant_id"],
            name="fk_document_equipment_equipment",
            ondelete="CASCADE",
        ),
    )
    # «Which policies name THIS unit» is the question the inventory asks for
    # every row, so the lookup from the equipment side gets its own index; the
    # primary key already serves the document side.
    op.create_index("ix_document_equipment_tenant_equipment", _TABLE, ["tenant_id", "equipment_id"])

    op.execute(f'ALTER TABLE "{_TABLE}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{_TABLE}" FORCE ROW LEVEL SECURITY')
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON "{_TABLE}"
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )

    # --- the grants, narrowed and read back ------------------------------------
    op.execute(f'REVOKE ALL ON "{_TABLE}" FROM {_APP_ROLE}')
    op.execute(f'GRANT SELECT, INSERT, DELETE ON "{_TABLE}" TO {_APP_ROLE}')
    held = _held(conn, _APP_ROLE)
    if held != _APP_NEEDS:
        raise RuntimeError(
            f"0142: {_APP_ROLE} holds {sorted(held)} on {_TABLE}, expected "
            f"{sorted(_APP_NEEDS)}. Too much is a grant nobody uses arriving by another "
            "route (PUBLIC or a role membership); too little is the coverage PUT "
            "answering 500."
        )

    agent_held: set[str] = set()
    if _role_exists(conn, _AGENT_ROLE):
        # The agent reads a WHITELIST (0129). A table it is not on must be one it
        # cannot read, and saying so here is cheaper than finding out in a trace.
        op.execute(f'REVOKE ALL ON "{_TABLE}" FROM {_AGENT_ROLE}')
        agent_held = _held(conn, _AGENT_ROLE)
        if agent_held:
            raise RuntimeError(
                f"0142: {_AGENT_ROLE} can {sorted(agent_held)} on {_TABLE}; the agent's "
                "tables are a written list (0129) and this is not on it."
            )

    print(
        f"0142: {_TABLE} created (FORCE RLS, two composite keys ON DELETE CASCADE); "
        f"{_APP_ROLE} can {sorted(held)}; {_AGENT_ROLE} can {sorted(agent_held) or 'nothing'}."
    )


def downgrade() -> None:
    # The links go with the table. They are the owner's own statements, so this is
    # a real loss on a database where somebody ticked the boxes — the trade every
    # `drop_table` downgrade in this directory makes, written down.
    op.drop_table(_TABLE)
    op.drop_constraint("uq_documents_id_tenant", "documents", type_="unique")
