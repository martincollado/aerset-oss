# SPDX-License-Identifier: AGPL-3.0-or-later
"""Manufacturer operating limits, so the weather verdict is about YOUR aircraft.

The forecast already told an operator that nothing crossed "the generic
thresholds". Generic is the problem: those numbers approximate a typical
consumer multirotor, and a 3.4 kg Inspire 2 and a 135 g Neo do not share a
usable wind limit. "Nada cruza los umbrales genéricos" is a sentence nobody can
plan with.

So the limits the manufacturer publishes become data:

- `max_wind_ms`   — wind resistance, NOT max flight speed (manufacturers publish
                    both and they are different numbers; DJI often gives wind as
                    a Beaufort level, whose lower bound is recorded here).
- `temp_min_c` /
  `temp_max_c`    — operating temperature range.
- `ip_rating`     — published ingress protection, where there is one. Most
                    consumer drones have none, and NULL says exactly that.

They land in BOTH tables, and that is deliberate rather than duplication:

- `equipment_models` is the shared platform catalog — the reference figure, used
  to autofill when someone picks a model from the list.
- `equipment` is the tenant's own aircraft. A limit belongs there because it is
  the aircraft that flies: an operator may hold a model the catalog does not
  cover, or may have reason to fly to a tighter limit than the datasheet. The
  engine reads the aircraft, never the catalog, so the value it uses is always
  the one the operator can see and correct.

NULLABLE ON PURPOSE, EVERYWHERE. A missing limit means "not published / not
recorded", and the engine falls back to the generic thresholds and says so. It
must never be read as "no limit", and a guessed number here would be worse than
the generic one it replaced: it would carry a specific aircraft's name.
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

# (table, needs_reviewed_columns)
_TABLES = ("equipment_models", "equipment")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(table, sa.Column("max_wind_ms", sa.Numeric(4, 1)))
        op.add_column(table, sa.Column("temp_min_c", sa.SmallInteger()))
        op.add_column(table, sa.Column("temp_max_c", sa.SmallInteger()))
        op.add_column(table, sa.Column("ip_rating", sa.String(12)))

    # The tenant's own aircraft need the app role to be able to write these:
    # `equipment` is a plain tenant table, so its privileges come from
    # ALTER DEFAULT PRIVILEGES and no GRANT is required here. `tenant_settings`
    # is the one table with column-level grants — this migration touches neither.
    #
    # `equipment_models` stays read-only for the app role: it is platform
    # reference data maintained by the owner role, like `permit_rules`.


def downgrade() -> None:
    for table in _TABLES:
        op.drop_column(table, "ip_rating")
        op.drop_column(table, "temp_max_c")
        op.drop_column(table, "temp_min_c")
        op.drop_column(table, "max_wind_ms")
