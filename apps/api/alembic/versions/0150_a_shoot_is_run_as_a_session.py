# SPDX-License-Identifier: AGPL-3.0-or-later
"""The day of a shoot is recorded as a SESSION: `shoot_sessions` + `shoot_session_events` (#341).

Revision ID: 0150
Revises: 0149

«Rodando» — the live view of the shoot — starts a session when the crew begins
and ends it when they pack up. In between it records two kinds of event: an ALERT
the screen raised (its stable key, when, how severe) and a CHECKLIST MARK (which
line of the operational checklist, in which phase, to which state, when). At the
end it proposes what the logbook could hold — it never writes a flight row: the
logbook is written by a person (`checklists.SUGGESTS_THE_LOGBOOK`).

## Whose data: the STUDIO's

A session is part of a shoot and a shoot is the studio's, so this is the ordinary
tenant class: `tenant_id` + `ENABLE` + `FORCE` + `tenant_isolation` in both
directions (the 0142 shape). The person who started it is a trace, not the
boundary: `started_by`/`ended_by`/`created_by` are `ON DELETE SET NULL`, so a
pilot who leaves the studio or deletes their account does not take the studio's
record of a day's work with them (#184's rule: the history keeps saying what was
done, and a deleted account stops being named).

## The keys are COMPOSITE, both

`(shoot_id, tenant_id)` → `shoots (id, tenant_id)` (target from 0068) and
`(session_id, tenant_id)` → `shoot_sessions (id, tenant_id)` (target created
here). With simple keys a row carrying tenant A could hang off B's shoot and no
policy would look: referential actions do not go through RLS (measured in 0039,
repeated in 0061, 0065, 0068, 0072 and 0142).

## Deletion and retention

- **Deleting the shoot** takes its sessions, and the sessions take their events:
  `CASCADE`. A session of a shoot that no longer exists is a record of nothing.
- **Deleting the studio** (`app_delete_account()` → `organization`) cascades to
  all three, in any order, with the same end state: no `RESTRICT` fires mid-cascade.
- **No soft deletion, and no route deletes a session**: the log is append-only
  (the app role holds no `DELETE` on either table, read back below) and it lives
  exactly as long as its shoot — the retention of the logbook it proposes to,
  not a timer of its own.
- `checklist_item_id` carries NO foreign key, on purpose: an event is a LOG line
  saying what was ticked, and an item deleted later must not delete the line that
  says it was ticked, nor be blocked by it. The phase and the state travel on the
  row, so the line still reads whole.

## One OPEN session per shoot

`uq_shoot_sessions_one_open` (partial, `WHERE ended_at IS NULL`): two tablets
pressing «Empezar» at once leave one session and a 409, not two parallel logs of
the same day. The index decides; the route translates the clash (the 0065 shape —
a check beforehand is not atomic).

## Grants, narrowed and READ BACK

- `shoot_sessions`: `SELECT, INSERT` and `UPDATE` on the two columns ending one
  writes (`ended_at`, `ended_by`), nothing else — a session's start cannot be
  moved after the fact. No `DELETE`.
- `shoot_session_events`: `SELECT, INSERT`. An event is never edited.
- The agent's role: nothing on either (its tables are a written list, 0129).
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0150"
down_revision = "0149"
branch_labels = None
depends_on = None

_SESSIONS = "shoot_sessions"
_EVENTS = "shoot_session_events"
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

#: The vocabularies, as literals — THE SAME LISTS as `aerset_domain/shoot_sessions.py`
#: (`EVENT_KINDS`, `SEVERITIES`, `PHASES`) and `enums.ChecklistState`, crossed by
#: `test_shoot_sessions.py`. A migration imports from neither.
_EVENT_KINDS = ("alert", "checklist")
_SEVERITIES = ("advisory", "caution", "warning")
_PHASES = ("before_takeoff", "in_flight", "after_landing", "other")
_STATES = ("TODO", "DONE", "N_A")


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
        _SESSIONS,
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("shoot_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("started_by", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL")),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("ended_by", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL")),
        sa.ForeignKeyConstraint(
            ["shoot_id", "tenant_id"],
            ["shoots.id", "shoots.tenant_id"],
            name="fk_shoot_sessions_shoot",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("id", "tenant_id", name="uq_shoot_sessions_id_tenant"),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at", name="ck_shoot_sessions_ends_after"
        ),
    )
    op.create_index(
        "ix_shoot_sessions_tenant_shoot", _SESSIONS, ["tenant_id", "shoot_id", "started_at"]
    )
    op.create_index(
        "uq_shoot_sessions_one_open",
        _SESSIONS,
        ["shoot_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )

    op.create_table(
        _EVENTS,
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("session_id", UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        # When it happened on the device, and when it reached us: a screen offline in a
        # valley sends its alerts minutes later, and the two times are two facts.
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL")),
        # An alert.
        sa.Column("alert_key", sa.Text()),
        sa.Column("severity", sa.Text()),
        # A checklist mark. No FK: see the header.
        sa.Column("checklist_item_id", UUID(as_uuid=True)),
        sa.Column("phase", sa.Text()),
        sa.Column("state", sa.Text()),
        sa.ForeignKeyConstraint(
            ["session_id", "tenant_id"],
            ["shoot_sessions.id", "shoot_sessions.tenant_id"],
            name="fk_shoot_session_events_session",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(f"kind IN ({_in(_EVENT_KINDS)})", name="ck_shoot_session_events_kind"),
        sa.CheckConstraint(
            f"severity IS NULL OR severity IN ({_in(_SEVERITIES)})",
            name="ck_shoot_session_events_severity",
        ),
        sa.CheckConstraint(
            f"phase IS NULL OR phase IN ({_in(_PHASES)})", name="ck_shoot_session_events_phase"
        ),
        sa.CheckConstraint(
            f"state IS NULL OR state IN ({_in(_STATES)})", name="ck_shoot_session_events_state"
        ),
        sa.CheckConstraint(
            "alert_key IS NULL OR length(alert_key) BETWEEN 1 AND 160",
            name="ck_shoot_session_events_alert_key",
        ),
        # The shape, per kind, so a half-written row cannot exist whoever writes it.
        # `IS NOT NULL` on every side: in three-valued logic a NULL makes the whole
        # predicate NULL, which a `CHECK` lets through (the 0094 lesson).
        sa.CheckConstraint(
            "(kind = 'alert' AND alert_key IS NOT NULL AND severity IS NOT NULL "
            " AND checklist_item_id IS NULL AND phase IS NULL AND state IS NULL) "
            "OR (kind = 'checklist' AND checklist_item_id IS NOT NULL AND phase IS NOT NULL "
            " AND state IS NOT NULL AND alert_key IS NULL AND severity IS NULL)",
            name="ck_shoot_session_events_shape",
        ),
    )
    op.create_index("ix_shoot_session_events_session", _EVENTS, ["session_id", "occurred_at", "id"])

    _isolate(_SESSIONS)
    _isolate(_EVENTS)

    # --- the grants, narrowed and read back ------------------------------------
    op.execute(f'REVOKE ALL ON "{_SESSIONS}" FROM {_APP_ROLE}')
    op.execute(f'GRANT SELECT, INSERT ON "{_SESSIONS}" TO {_APP_ROLE}')
    op.execute(f'GRANT UPDATE (ended_at, ended_by) ON "{_SESSIONS}" TO {_APP_ROLE}')
    op.execute(f'REVOKE ALL ON "{_EVENTS}" FROM {_APP_ROLE}')
    op.execute(f'GRANT SELECT, INSERT ON "{_EVENTS}" TO {_APP_ROLE}')

    sessions_held = _held(conn, _APP_ROLE, _SESSIONS)
    sessions_update = _column_update(conn, _APP_ROLE, _SESSIONS)
    events_held = _held(conn, _APP_ROLE, _EVENTS)
    if sessions_held != {"SELECT", "INSERT"} or sessions_update != {"ended_at", "ended_by"}:
        raise RuntimeError(
            f"0150: {_APP_ROLE} holds {sorted(sessions_held)} and UPDATE on "
            f"{sorted(sessions_update)} of {_SESSIONS}; expected SELECT, INSERT and UPDATE "
            "on ended_at/ended_by only."
        )
    if events_held != {"SELECT", "INSERT"}:
        raise RuntimeError(
            f"0150: {_APP_ROLE} holds {sorted(events_held)} on {_EVENTS}; expected SELECT, "
            "INSERT — an event is never edited or deleted by the app."
        )

    agent: dict[str, set[str]] = {}
    if _role_exists(conn, _AGENT_ROLE):
        for table in (_SESSIONS, _EVENTS):
            op.execute(f'REVOKE ALL ON "{table}" FROM {_AGENT_ROLE}')
            agent[table] = _held(conn, _AGENT_ROLE, table)
            if agent[table]:
                raise RuntimeError(
                    f"0150: {_AGENT_ROLE} can {sorted(agent[table])} on {table}; the "
                    "agent's tables are a written list (0129) and this is not on it."
                )

    print(
        f"0150: {_SESSIONS} and {_EVENTS} created (FORCE RLS, composite keys ON DELETE "
        f"CASCADE); {_APP_ROLE}: sessions {sorted(sessions_held)} + UPDATE "
        f"{sorted(sessions_update)}, events {sorted(events_held)}; {_AGENT_ROLE}: nothing."
    )


def downgrade() -> None:
    # The session log goes with the tables — a real loss on a database where a crew
    # recorded days of work, the trade every `drop_table` downgrade here makes.
    op.drop_table(_EVENTS)
    op.drop_table(_SESSIONS)
