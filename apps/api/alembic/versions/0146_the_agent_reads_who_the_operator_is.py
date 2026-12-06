# SPDX-License-Identifier: AGPL-3.0-or-later
"""The assistant reads WHO the operator and the pilot are (issue #313).

## Why

The owner, drafting in production the letter to Cantabria's Dirección General de
Biodiversidad for a shoot at Ucieda (2026-09-28), asked the assistant to fill in
his details. It answered «en nuestras fuentes no constan tu nombre, teléfono,
correo ni número de registro de operador» — and every one of them is on his
`tenant_settings` row (the MIR block, migration 0006), measured non-null in pro
the same day. The agent could not see them: `tenant_settings` is not among the
eighteen tables of 0129.

## What this grants, and what it does NOT

`SELECT` on a LIST OF COLUMNS of `tenant_settings`, never the table:

* the operator's name, address, phone and AESA registration number;
* the pilot's name, phone, email, certificates and insurance;
* `contact_email`, and `tenant_id` so the tool can filter on it.

Left out on purpose, and asserted below as NOT readable:

* `plan`, `subscription_status`, the Stripe ids, `current_period_end` — the
  price is the API's (ADR-057) and a model has no business with a customer id;
* `op_doc_number`, `pil_doc_number` and their types — an identity document
  number is not needed to write to an authority (the AESA registration number
  is what identifies an operator) and a model turn is traced;
* the public portfolio columns, which have their own public route.

`tenant_settings` is `FORCE`d with a tenant policy, so with `app.tenant_id` set
by `session_for` the role reads its own studio's row and nothing else — the same
frontier as the other twelve tenant tables.

## The read-back

Column privileges are what 0100 learned to read with `has_column_privilege`:
`has_table_privilege` answers «no» on a column-scoped grant, so a table-level
check here would say nothing either way. Both directions are demanded: each
granted column is readable, each withheld one is not.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0146"
down_revision = "0145"
branch_labels = None
depends_on = None

_AGENT_ROLE = "aerset_agent"
_TABLE = "tenant_settings"

_GRANTED = (
    "tenant_id",
    "contact_email",
    "op_legal_name",
    "op_first_surname",
    "op_second_surname",
    "op_address",
    "op_city",
    "op_province",
    "op_postal_code",
    "op_phone",
    "op_registration_number",
    "pil_first_name",
    "pil_first_surname",
    "pil_second_surname",
    "pil_phone",
    "pil_email",
    "pil_province",
    "pil_competency_cert",
    "pil_training_accreditation",
    "pil_insurer",
    "pil_insurance_policy",
    "pil_insurance_valid_until",
)

_WITHHELD = (
    "plan",
    "subscription_status",
    "stripe_customer_id",
    "stripe_subscription_id",
    "current_period_end",
    "op_doc_type",
    "op_doc_number",
    "pil_doc_type",
    "pil_doc_number",
)


def _can_read(conn: sa.Connection, column: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT has_column_privilege(:r, :t, :c, 'SELECT')"),
            {"r": _AGENT_ROLE, "t": _TABLE, "c": column},
        ).scalar_one()
    )


def upgrade() -> None:
    conn = op.get_bind()
    exists = conn.execute(
        sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": _AGENT_ROLE}
    ).scalar()
    if not exists:
        # 0129 creates it when missing; a database where it still is not there has
        # no agent to widen, and failing here would stall the deployment for nothing.
        print(f"0146: role {_AGENT_ROLE} does not exist here — nothing to grant.")
        return

    op.execute(f"REVOKE ALL ON {_TABLE} FROM {_AGENT_ROLE}")
    op.execute(f"GRANT SELECT ({', '.join(_GRANTED)}) ON {_TABLE} TO {_AGENT_ROLE}")

    missing = [c for c in _GRANTED if not _can_read(conn, c)]
    leaked = [c for c in _WITHHELD if _can_read(conn, c)]
    if missing or leaked:
        raise RuntimeError(
            f"0146: {_AGENT_ROLE} on {_TABLE}: "
            + (
                f"cannot read {missing} (the assistant would ask for data it has). "
                if missing
                else ""
            )
            + (
                f"CAN read {leaked}, which this migration withholds — a privilege arriving by "
                "another route (PUBLIC, a membership, a default privilege)."
                if leaked
                else ""
            )
        )
    print(
        f"0146: {_AGENT_ROLE} reads {len(_GRANTED)} columns of {_TABLE} "
        f"(operator and pilot block) and none of {list(_WITHHELD)}."
    )


def downgrade() -> None:
    conn = op.get_bind()
    if conn.execute(
        sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": _AGENT_ROLE}
    ).scalar():
        op.execute(f"REVOKE ALL ON {_TABLE} FROM {_AGENT_ROLE}")
