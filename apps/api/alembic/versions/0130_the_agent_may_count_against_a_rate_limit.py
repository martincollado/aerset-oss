# SPDX-License-Identifier: AGPL-3.0-or-later
"""The agent role may COUNT against a rate limit: DML on `rate_limit`, and nothing else new.

## Why the agent needs to write ANYTHING

Wave 91 gives the assistant a geocoder (Google Geocoding, paid per call) so «¿puedo
volar en la playa de Somo?» can be turned into a point. A paid third party reached
from a chat box needs a cap before it needs anything else — the dossier
(`docs/decisiones/agente-localizacion-dossier.md`, §5.3) says so and
`rate_limits.GEOCODE_AGENT_PER_TENANT` is the number. The cap is a row per bucket
in `rate_limit`, moved by `app_rate_hit_window(TEXT, INTEGER)` (0080).

**Measured on 2026-09-17 before writing this**: that function is `SECURITY
INVOKER` (`prosecdef = f`) and its `EXECUTE` is already `PUBLIC`'s
(`proacl = {=X/aerset, …}`). So the agent role can CALL it today — and the call
fails, because as an invoker it inserts and updates `rate_limit` with the
CALLER's privileges, and 0129 left `aerset_agent` with `SELECT` on eighteen
tables and nothing on this one. Granting `EXECUTE` would be granting what is
already held; what is missing is the table.

## What is granted, and the two things it is NOT

`SELECT, INSERT, UPDATE` on `rate_limit` — the same three 0036 gave `aerset_app`
and 0098 left it with (DELETE revoked: «the traffic light is not resettable by
whoever counts it»). `rate_limit` is PLATFORM data with no RLS (0036), so there is
no policy to add and no tenant context to set: the bucket name carries the tenant.

It is NOT `usage_events`: that stays revoked, read back below, because the price
is the API's and that negative is the whole argument of ADR-057. And it is NOT a
`SECURITY DEFINER` rewrite of the function: that is the door every API request
walks through, and changing its security model to save one grant would be a blast
radius bought for nothing.

0129's header («SELECT on eighteen tables and nothing else») is amended by this
file and by CLAUDE.md's role table: the sentence is now «…and DML on ONE counter
table, named».

## The belt

Privileges are read BACK from the catalog (`has_table_privilege`), both
directions, exactly as 0129 does: a grant that arrives by another route succeeds
and changes nothing, and a revoke that removes nothing is not an error in
PostgreSQL. Down/up cycled twice with a single head.

Revision ID: 0130
Revises: 0129
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0130"
down_revision = "0129"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_AGENT_ROLE = "aerset_agent"
_COUNTER = "rate_limit"
_FORBIDDEN = "usage_events"
_FUNCTION = "app_rate_hit_window(text, integer)"

#: What the counter's function does to its table (0080): read the row, insert it
#: the first time, update it afterwards. DELETE stays out — 0098's decision, and
#: the same one for this role.
_NEEDED = {"SELECT", "INSERT", "UPDATE"}
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


def _held(conn: sa.Connection, table: str) -> set[str]:
    return {
        privilege
        for privilege in _ALL
        if conn.execute(
            sa.text("SELECT has_table_privilege(:role, :tbl, :priv)"),
            {"role": _AGENT_ROLE, "tbl": table, "priv": privilege},
        ).scalar_one()
    }


def _shown(held: set[str]) -> str:
    return ", ".join(sorted(held)) or "nothing"


def _demand(conn: sa.Connection, table: str, expected: set[str]) -> None:
    held = _held(conn, table)
    if held == expected:
        return
    raise RuntimeError(
        f"0130: {_AGENT_ROLE} holds [{_shown(held)}] on {table}, expected "
        f"[{_shown(expected)}]. Too much is arriving by another route (PUBLIC or a "
        "membership); too little is a geocoder whose cap silently never counts."
    )


def _role_exists(conn: sa.Connection) -> None:
    if not conn.execute(
        sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": _AGENT_ROLE}
    ).scalar():
        raise RuntimeError(
            f"0130: role {_AGENT_ROLE} does not exist. 0129 creates it when nobody else "
            "has; apply that first."
        )


def upgrade() -> None:
    conn = op.get_bind()
    _role_exists(conn)

    before = _held(conn, _COUNTER)
    # `REVOKE ALL` then the three grants, not a bare grant: a bare grant would
    # leave anything already there and read as done (0129's spelling).
    op.execute(f"REVOKE ALL ON {_COUNTER} FROM {_AGENT_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {_COUNTER} TO {_AGENT_ROLE}")
    after = _held(conn, _COUNTER)
    print(f"0130: {_AGENT_ROLE} on {_COUNTER}: [{_shown(before)}] -> [{_shown(after)}]")
    _demand(conn, _COUNTER, _NEEDED)

    # The function was executable already (PUBLIC). Read it back anyway: the day
    # somebody revokes PUBLIC's EXECUTE for a good reason, this is what says the
    # agent lost its cap with it.
    executable = conn.execute(
        sa.text("SELECT has_function_privilege(:role, :fn, 'EXECUTE')"),
        {"role": _AGENT_ROLE, "fn": _FUNCTION},
    ).scalar_one()
    if not executable:
        raise RuntimeError(
            f"0130: {_AGENT_ROLE} cannot EXECUTE {_FUNCTION}. 0080 left it to PUBLIC; "
            "if that was revoked on purpose, grant it to this role explicitly here."
        )

    # And the one negative that must survive every grant to this role.
    _demand(conn, _FORBIDDEN, set())
    print(f"0130: {_AGENT_ROLE} still holds nothing on {_FORBIDDEN} (read back).")


def downgrade() -> None:
    conn = op.get_bind()
    _role_exists(conn)
    op.execute(f"REVOKE ALL ON {_COUNTER} FROM {_AGENT_ROLE}")
    _demand(conn, _COUNTER, set())
    print(f"0130: {_AGENT_ROLE} holds nothing on {_COUNTER} again (read back).")
