# SPDX-License-Identifier: AGPL-3.0-or-later
"""The orbits of four navigation constellations, kept by the worker (issue #288).

Revision ID: 0143
Revises: 0142

`GET /v1/geo/gnss` and the GNSS layer of the shoot's traffic light propagate
GPS, Galileo, GLONASS and BeiDou satellites with SGP4 (`aerset_domain/gnss.py`).
What they propagate are CelesTrak's GP element sets, and this table is where the
worker leaves them.

## Why a table, and not a download per request

CelesTrak's usage policy (read 2026-09-23, https://celestrak.org/usage-policy.php)
asks every machine to «only download data once per update», says «For GP data,
updates are once every 2 hours», and puts in its firewall an IP that keeps
getting non-200 answers. A request of ours that fetched the orbits would multiply
our downloads by our traffic, from every API pod of two environments. So ONE
process downloads — the worker, every twelve hours (`jobs/gnss_elements.py`) —
and everybody else reads here. ~150 rows, a few kilobytes: a download is four
small CSVs, and the API never talks to CelesTrak at all.

## Data class: REFERENCE, the `aerodromes` shape

Nobody's: no `tenant_id`, no author, no RLS. One copy for the platform,
maintained by the OWNER (the worker connects as the owner) and read by
everybody. So `aerset_app` holds `SELECT` and nothing else — revoked and
granted explicitly, because 0026's default privileges would have handed it
full DML, and READ BACK, because a `REVOKE` that removes nothing is not an error
(0100). A write path from the API process to this table would be a way for one
tenant's request to change the sky every other tenant is shown.
`test_reference_data_is_read_only.py` classifies it as `REFERENCE_DATA`.

The agent's role (`aerset_agent`, 0129) reads a written whitelist; this table
is not on it, and that is read back too.

## What is stored, and what is NOT derived here

The OMM fields as CelesTrak published them (`omm`, jsonb), plus the three
facts the API filters on — the constellation (from the GROUP it came in, never
from the name), the epoch, and when WE downloaded it (`fetched_at`, the
freshness the traffic light reads). Positions are computed per request; nothing
propagated is stored, because a stored position is a position of one instant.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0143"
down_revision = "0142"
branch_labels = None
depends_on = None

_TABLE = "gnss_elements"

#: Written out, like 0098, 0100 and 0142: a migration is a photograph of the
#: schema on a date.
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"

#: The vocabulary of `aerset_domain.gnss.Constellation`, copied because a
#: migration does not import the domain (its meaning must not move under it).
#: `test_gnss_elements_table.py` crosses the two.
_CONSTELLATIONS = ("GPS", "GALILEO", "GLONASS", "BEIDOU")

_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


def _held(conn: sa.Connection, role: str) -> set[str]:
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
    allowed = ", ".join(f"'{c}'" for c in _CONSTELLATIONS)
    op.create_table(
        _TABLE,
        # The NORAD catalogue number. Nine digits fit: CelesTrak ran out of five
        # on 2026-07-11 and new objects are 6-digit and up.
        sa.Column("norad_id", sa.Integer(), primary_key=True),
        sa.Column("constellation", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("epoch", sa.DateTime(timezone=True), nullable=False),
        sa.Column("omm", JSONB(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(f"constellation IN ({allowed})", name="ck_gnss_elements_constellation"),
        sa.CheckConstraint("jsonb_typeof(omm) = 'object'", name="ck_gnss_elements_omm_object"),
    )
    op.create_index("ix_gnss_elements_constellation", _TABLE, ["constellation"])

    # --- the grants, narrowed and read back ------------------------------------
    op.execute(f'REVOKE ALL ON "{_TABLE}" FROM {_APP_ROLE}')
    op.execute(f'GRANT SELECT ON "{_TABLE}" TO {_APP_ROLE}')
    held = _held(conn, _APP_ROLE)
    if held != {"SELECT"}:
        raise RuntimeError(
            f"0143: {_APP_ROLE} holds {sorted(held)} on {_TABLE}, expected ['SELECT']. "
            "Reference data is read by the app and written by the owner only."
        )

    agent_held: set[str] = set()
    if _role_exists(conn, _AGENT_ROLE):
        op.execute(f'REVOKE ALL ON "{_TABLE}" FROM {_AGENT_ROLE}')
        agent_held = _held(conn, _AGENT_ROLE)
        if agent_held:
            raise RuntimeError(
                f"0143: {_AGENT_ROLE} can {sorted(agent_held)} on {_TABLE}; the agent's "
                "tables are a written list (0129) and this is not on it."
            )

    print(
        f"0143: {_TABLE} created (reference data, no RLS); {_APP_ROLE} can "
        f"{sorted(held)}; {_AGENT_ROLE} can {sorted(agent_held) or 'nothing'}."
    )


def downgrade() -> None:
    # Nothing is lost that the next worker run does not download again.
    op.drop_table(_TABLE)
