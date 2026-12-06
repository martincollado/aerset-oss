# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rodando lives on a socket: who is watching a shoot, and the feeder's last answers.

Revision ID: 0159
Revises: 0158
Create Date: 2026-10-02

## Why

The owner (2026-10-02): «todo tiene que ser muchísimo más realtime […] para saber que
el rodaje empezó en el móvil desde el ipad tuve que salir del rodaje y volver a
entrar para verlo». The screens of «Rodando» move to ONE WebSocket per device
(`routes/live_socket.py`, ADR-059): every write rings `pg_notify` in its own
transaction and each socket re-reads what changed through RLS. Two things that live
in no table yet are needed for that, and both are tables because the API runs on
more than one replica — a socket on replica A must see what replica B knows:

- **`shoot_live_watchers`** — one row per OPEN SOCKET: who is watching this shoot,
  from which device, in which language and whether the screen is in front. It is
  the presence line of the screen («Martín · iPad, Ana · web»), the per-person cap
  (`live_socket.MAX_SOCKETS_PER_USER`), and what the feeder reads to know whether
  anybody is looking and in which languages to compute. A row is refreshed by its
  socket's heartbeat (`seen_at`) and deleted when the socket closes; a row whose
  process died goes stale after `WATCHER_TTL_S` and is filtered out, then deleted by
  the next socket that opens on that shoot. It is NOT `shoot_session_presence`
  (0158): that one needs an open session, and the tablet that must notice a session
  starting is watching BEFORE there is one.
- **`shoot_live_feed`** — the last `/live` and `/traffic` answer per shoot and per
  language, written by the shoot's FEEDER (the one process holding its advisory
  lock, `live_socket.feed_lock_key`). The feeder computes once and rings; every
  socket of every replica reads the stored answer in its reader's language. Without
  it each replica would have to compute its own — the cost the single feeder exists
  to avoid (measured in the decision document: adsb.lol's platform bucket is 12 a
  minute and one process alone takes six).

## Whose data: the STUDIO's

Both are about a shoot, so both are the ordinary tenant class: `tenant_id` +
`ENABLE` + `FORCE` + `tenant_isolation` both ways, and the keys are COMPOSITE —
`(shoot_id, tenant_id)` → `shoots (id, tenant_id)` (0068's target) — so a row of
tenant A cannot hang off B's shoot whoever writes it (0039, 0061, 0150, 0158).
Deleting the shoot takes both (`CASCADE`); a watcher row is a person's state and goes
with the person (`user_id` `CASCADE`); deleting the studio takes everything.

## Grants, narrowed and READ BACK

- `shoot_live_watchers`: `SELECT, INSERT, DELETE` and `UPDATE (seen_at, visible)`
  — a socket opens its row, beats it, turns it away and closes it. Nothing else of a
  row moves.
- `shoot_live_feed`: `SELECT, INSERT` and `UPDATE (body, generated_at)` — the
  feeder's upsert. No `DELETE`: a stored answer goes with its shoot.
- The agent's role: nothing on either (its tables are a written list, 0129).
- `pg_notify` and `pg_try_advisory_lock` need no grant at all.

No probe inserts here: both tables are born empty, and the cluster's migration role
(`NOSUPERUSER NOBYPASSRLS`) would need a tenant to write as.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0159"
down_revision = "0158"
branch_labels = None
depends_on = None

_WATCHERS = "shoot_live_watchers"
_FEED = "shoot_live_feed"
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

#: The vocabularies, as literals — THE SAME LISTS as `aerset_domain/live_socket.py`
#: (`DEVICES`) and `language.py` (the served locales), crossed by
#: `test_live_socket.py`. A migration imports from neither.
_DEVICES = ("web", "phone", "tablet")
_LOCALES = ("es", "en")
_FEED_KINDS = ("live", "traffic")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _held(conn: sa.Connection, role: str, table: str) -> set[str]:
    return {
        privilege
        for privilege in _ALL
        if conn.execute(
            sa.text("SELECT has_table_privilege(:role, :tbl, :priv)"),
            {"role": role, "tbl": f"public.{table}", "priv": privilege},
        ).scalar_one()
    }


def _column_update(conn: sa.Connection, role: str, table: str) -> set[str]:
    """The columns `role` may UPDATE: column grants are invisible to the table check."""
    rows = conn.execute(
        sa.text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :t"
        ),
        {"t": table},
    ).scalars()
    return {
        column
        for column in rows
        if conn.execute(
            sa.text("SELECT has_column_privilege(:role, :tbl, :col, 'UPDATE')"),
            {"role": role, "tbl": f"public.{table}", "col": column},
        ).scalar_one()
    }


def _role_exists(conn: sa.Connection, role: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).scalar_one_or_none()
    )


def _isolate(table: str) -> None:
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON "{table}"
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )


def upgrade() -> None:
    conn = op.get_bind()

    op.create_table(
        _WATCHERS,
        # The socket's own id, minted by the API process that holds it.
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("shoot_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id",
            sa.Text(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("device", sa.Text(), nullable=False),
        sa.Column("locale", sa.Text(), nullable=False),
        # The screen is in front. A hidden tab keeps its socket (crew calls still
        # arrive) and stops asking the feeder for a forecast and a traffic call.
        sa.Column("visible", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "connected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["shoot_id", "tenant_id"],
            ["shoots.id", "shoots.tenant_id"],
            name="fk_shoot_live_watchers_shoot",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(f"device IN ({_in(_DEVICES)})", name="ck_shoot_live_watchers_device"),
        sa.CheckConstraint(f"locale IN ({_in(_LOCALES)})", name="ck_shoot_live_watchers_locale"),
    )
    op.create_index("ix_shoot_live_watchers_shoot", _WATCHERS, ["shoot_id", "seen_at"])
    op.create_index("ix_shoot_live_watchers_user", _WATCHERS, ["user_id", "seen_at"])
    op.create_index("ix_shoot_live_watchers_tenant", _WATCHERS, ["tenant_id"])

    op.create_table(
        _FEED,
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("shoot_id", UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("locale", sa.Text(), nullable=False),
        sa.Column("body", JSONB(), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("shoot_id", "kind", "locale", name="pk_shoot_live_feed"),
        sa.ForeignKeyConstraint(
            ["shoot_id", "tenant_id"],
            ["shoots.id", "shoots.tenant_id"],
            name="fk_shoot_live_feed_shoot",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(f"kind IN ({_in(_FEED_KINDS)})", name="ck_shoot_live_feed_kind"),
        sa.CheckConstraint(f"locale IN ({_in(_LOCALES)})", name="ck_shoot_live_feed_locale"),
    )
    op.create_index("ix_shoot_live_feed_tenant", _FEED, ["tenant_id"])

    _isolate(_WATCHERS)
    _isolate(_FEED)

    # --- the grants, narrowed and read back ------------------------------------
    op.execute(f'REVOKE ALL ON "{_WATCHERS}" FROM {_APP_ROLE}')
    op.execute(f'GRANT SELECT, INSERT, DELETE ON "{_WATCHERS}" TO {_APP_ROLE}')
    op.execute(f'GRANT UPDATE (seen_at, visible) ON "{_WATCHERS}" TO {_APP_ROLE}')
    op.execute(f'REVOKE ALL ON "{_FEED}" FROM {_APP_ROLE}')
    op.execute(f'GRANT SELECT, INSERT ON "{_FEED}" TO {_APP_ROLE}')
    op.execute(f'GRANT UPDATE (body, generated_at) ON "{_FEED}" TO {_APP_ROLE}')

    expected = {
        _WATCHERS: ({"SELECT", "INSERT", "DELETE"}, {"seen_at", "visible"}),
        _FEED: ({"SELECT", "INSERT"}, {"body", "generated_at"}),
    }
    held_by_app: dict[str, set[str]] = {}
    for table, (privileges, columns) in expected.items():
        held = _held(conn, _APP_ROLE, table)
        update = _column_update(conn, _APP_ROLE, table)
        held_by_app[table] = held
        if held != privileges or update != columns:
            raise RuntimeError(
                f"0159: {_APP_ROLE} holds {sorted(held)} and UPDATE on {sorted(update)} of "
                f"{table}; expected {sorted(privileges)} and UPDATE on {sorted(columns)} only."
            )

    if _role_exists(conn, _AGENT_ROLE):
        for table in (_WATCHERS, _FEED):
            op.execute(f'REVOKE ALL ON "{table}" FROM {_AGENT_ROLE}')
            agent = _held(conn, _AGENT_ROLE, table)
            if agent:
                raise RuntimeError(
                    f"0159: {_AGENT_ROLE} can {sorted(agent)} on {table}; the agent's "
                    "tables are a written list (0129) and this is not on it."
                )

    forced = conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_class WHERE relname = ANY(:t) "
            "AND relrowsecurity AND relforcerowsecurity"
        ),
        {"t": [_WATCHERS, _FEED]},
    ).scalar_one()
    if forced != 2:
        raise RuntimeError("0159: both tables must come out with ENABLE and FORCE RLS")
    print(
        f"0159 · {_WATCHERS} + {_FEED}: FORCE RLS, composite keys ON DELETE CASCADE; "
        f"{_APP_ROLE}: {sorted(held_by_app[_WATCHERS])} + UPDATE (seen_at, visible) / "
        f"{sorted(held_by_app[_FEED])} + UPDATE (body, generated_at); {_AGENT_ROLE}: nothing."
    )


def downgrade() -> None:
    # Both tables are state of the moment (who is watching NOW, the last answer of a
    # feeder): dropping them loses nothing a socket will not rebuild in seconds.
    op.drop_table(_FEED)
    op.drop_table(_WATCHERS)
