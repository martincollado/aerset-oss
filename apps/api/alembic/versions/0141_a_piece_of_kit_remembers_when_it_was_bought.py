# SPDX-License-Identifier: AGPL-3.0-or-later
"""A piece of kit remembers WHEN it was bought, if its owner says so.

Revision ID: 0141
Revises: 0140

Issue #276, owner's call 2026-09-23: the inventory gets an optional purchase
date per unit. It is the one date about an airframe that nothing else in the
product can derive — not the catalogue (that describes a model, never a unit;
see 0090 and `Equipment.class_label_confirmed_at`), not the logbook (the first
flight is not the purchase, and a unit bought and stored has no flights at all)
and not the release year of 0137 (which is the model's, and a 2023 model can be
bought in 2026).

## Why a nullable DATE and nothing else

- **`DATE`, not `timestamptz`.** Nobody knows the minute they bought a drone,
  and an invoice carries a day. A timestamp would invent a time and then a time
  zone to go with it, and the day would move by one for whoever reads it from
  the Canaries.
- **`NULL` means «not recorded», and it is where every existing row stays.**
  There is NO backfill, on purpose: any value written here by a migration would
  be a date its owner never gave — `created_at` is when the row was typed, not
  when the aircraft was paid for, and passing one off as the other is precisely
  the kind of claim this inventory refuses to make about its own figures.
- **No `CHECK (purchased_on <= current_date)`.** A constraint that reads the
  clock is not immutable: it is evaluated once per write, so a dump restored on
  another day, or a row validated in a different zone, answers differently from
  the day it was written. The rule «not in the future» is the ROUTE's
  (`routes/equipment.py::_check_the_purchase_date`), where there is a zone to
  name and a coded refusal to answer with.

## Grants: measured, not widened

`aerset_app` already holds `SELECT, INSERT, UPDATE, DELETE` on `equipment` as
TABLE-level privileges (read from `information_schema.role_table_grants` on the
local database, 2026-09-23), and a table-level grant covers a column added
later. `aerset_agent` holds `SELECT` the same way, so the assistant can read
the date like every other inventory field and still cannot write it. Nothing is
granted here.

RLS is untouched: the column lives in a row that already carries `tenant_id`
under the table's `FORCE`d policy, so it is exactly as isolated as `serial`.
"""

import sqlalchemy as sa
from alembic import op

revision = "0141"
down_revision = "0140"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "equipment",
        sa.Column(
            "purchased_on",
            sa.Date(),
            nullable=True,
            comment=(
                "The day its owner says this unit was bought (issue #276). NULL = not "
                "recorded; never backfilled, because any value a migration wrote would "
                "be a date nobody gave."
            ),
        ),
    )


def downgrade() -> None:
    # The dates go with the column. They are the owner's own data, so this is a
    # real loss on a database where somebody typed them — the same trade every
    # `drop_column` downgrade in this directory makes, written down here so it is
    # a decision and not a surprise.
    op.drop_column("equipment", "purchased_on")
