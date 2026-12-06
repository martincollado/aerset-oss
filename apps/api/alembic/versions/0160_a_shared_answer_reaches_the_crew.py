# SPDX-License-Identifier: AGPL-3.0-or-later
"""A shared answer reaches the crew: «Preguntar» answers copied into the tower, on purpose.

Revision ID: 0160
Revises: 0159
Create Date: 2026-10-02

## Why

The owner (2026-10-02): in «Rodando» an answer of «Preguntar» is PRIVATE to whoever
asked — it is a turn of their own assistant conversation (#197, migration 0076) —
and they can SHARE it with the crew with an explicit gesture, «Compartir con la
tripulación». Sharing writes ONE row in the session's tower log
(`shoot_session_messages`, 0158) of a fourth kind, `ask`, so it travels the way every
message of the tower travels: `pg_notify` in the writing transaction, every live
socket re-reading it through RLS (ADR-059), the same log, the same order, the same
retention.

## What the row keeps, and why these columns and not `body`

`ask_question` (the question as asked, without the live context Rodando appends),
`ask_answer` (the plain text the card painted), `ask_answered_at` (when the
assistant answered: the stored turn's `created_at`, not the moment of sharing),
`ask_consulted` (the identifiers of the tools the assistant ran, never their
arguments or results) and `ask_message_id` (the assistant turn it was copied from).

`body` is a chat line's 500 characters and its `CHECK` says so; an answer may run
longer (`shared_answer.MAX_ANSWER_CHARS` = 2,000) and a question is a separate thing
from an answer, so they get columns of their own with their own ceilings — and the
shape `CHECK` says, per kind, which columns a row carries, as 0158 did.

`ask_message_id` has NO foreign key, on purpose: it names a row of the asker's
PRIVATE conversation, and the shared copy belongs to the studio's log of the day
(same class as a chat line: the author goes `SET NULL`, the row stays with the
session). Deleting the conversation, or the account, does not reach back into a log
the crew already read — the same trade #184 makes for every trace of the studio's
work — and a key would also make the tower depend on a table the app reads only as
the asker.

## Sharing twice is ONE row

`uq_shoot_session_messages_ask` — `(session_id, ask_message_id)`, partial on
`ask_message_id IS NOT NULL` — so a second «Compartir» (a double tap, a retry after
a lost response) is `ON CONFLICT DO NOTHING` and the route answers the row that is
already there. Without the index a retry would be a duplicate the whole crew reads
twice.

## Grants: unchanged, and READ BACK

`aerset_app` keeps exactly what 0158 gave it — `SELECT, INSERT` and `UPDATE` on the
three transcription columns — so a shared answer can be written once and never
edited; the new columns are covered by the table-level `INSERT` and by NO `UPDATE`.
Read back below. The agent's role: nothing, as before.

No probe as a tenant: nothing is inserted here, the new kind starts empty.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, UUID

revision = "0160"
down_revision = "0159"
branch_labels = None
depends_on = None

_MESSAGES = "shoot_session_messages"
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

#: THE SAME LIST as `aerset_domain/session_channel.py::KINDS` (crossed by
#: `test_live_shared_answer_route.py`). A migration imports from neither.
_KINDS = ("alert", "text", "voice", "ask")
_KINDS_0158 = ("alert", "text", "voice")
#: = `shared_answer.MAX_QUESTION_CHARS`, `MAX_ANSWER_CHARS`, `MAX_CONSULTED`.
_MAX_QUESTION_CHARS = 1_000
_MAX_ANSWER_CHARS = 2_000
_MAX_CONSULTED = 12

#: The columns a row of any OTHER kind must leave empty.
_ASK_COLUMNS = ("ask_message_id", "ask_question", "ask_answer", "ask_answered_at", "ask_consulted")

#: The shape `CHECK` of 0158, verbatim, for the way down.
_SHAPE_0158 = (
    "(kind = 'alert' AND alert_type IS NOT NULL "
    " AND (alert_type = 'custom') = (body IS NOT NULL) "
    " AND (sector IS NULL OR alert_type = 'traffic') "
    " AND audio_key IS NULL AND audio_ms IS NULL AND audio_mime IS NULL "
    " AND audio_expired_at IS NULL AND transcript_status IS NULL) "
    "OR (kind = 'text' AND body IS NOT NULL AND alert_type IS NULL AND sector IS NULL "
    " AND audio_key IS NULL AND audio_ms IS NULL AND audio_mime IS NULL "
    " AND audio_expired_at IS NULL AND transcript_status IS NULL) "
    "OR (kind = 'voice' AND audio_ms IS NOT NULL AND audio_mime IS NOT NULL "
    " AND transcript_status IS NOT NULL AND body IS NULL AND alert_type IS NULL "
    " AND sector IS NULL AND (audio_key IS NOT NULL OR audio_expired_at IS NOT NULL))"
)
#: 0158's three branches plus the shared answer's: question, answer and when, and
#: nothing of a call, a line or a note. `IS NOT NULL` on every side (the 0094 lesson:
#: a NULL makes the predicate NULL, which a `CHECK` lets through).
_SHAPE_0160 = (
    _SHAPE_0158 + " OR (kind = 'ask' AND ask_message_id IS NOT NULL "
    " AND ask_question IS NOT NULL AND ask_answer IS NOT NULL "
    " AND ask_answered_at IS NOT NULL AND body IS NULL AND alert_type IS NULL "
    " AND sector IS NULL AND audio_key IS NULL AND audio_ms IS NULL "
    " AND audio_mime IS NULL AND audio_expired_at IS NULL AND transcript_status IS NULL)"
)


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


def upgrade() -> None:
    conn = op.get_bind()

    op.add_column(_MESSAGES, sa.Column("ask_message_id", UUID(as_uuid=True)))
    op.add_column(_MESSAGES, sa.Column("ask_question", sa.Text()))
    op.add_column(_MESSAGES, sa.Column("ask_answer", sa.Text()))
    op.add_column(_MESSAGES, sa.Column("ask_answered_at", sa.DateTime(timezone=True)))
    op.add_column(_MESSAGES, sa.Column("ask_consulted", ARRAY(sa.Text())))

    op.drop_constraint("ck_shoot_session_messages_kind", _MESSAGES, type_="check")
    op.create_check_constraint(
        "ck_shoot_session_messages_kind", _MESSAGES, f"kind IN ({_in(_KINDS)})"
    )
    op.drop_constraint("ck_shoot_session_messages_shape", _MESSAGES, type_="check")
    op.create_check_constraint("ck_shoot_session_messages_shape", _MESSAGES, _SHAPE_0160)
    op.create_check_constraint(
        "ck_shoot_session_messages_ask_only_on_ask",
        _MESSAGES,
        "kind = 'ask' OR (" + " AND ".join(f"{c} IS NULL" for c in _ASK_COLUMNS) + ")",
    )
    op.create_check_constraint(
        "ck_shoot_session_messages_ask_lengths",
        _MESSAGES,
        f"(ask_question IS NULL OR char_length(ask_question) BETWEEN 1 AND {_MAX_QUESTION_CHARS}) "
        f"AND (ask_answer IS NULL OR char_length(ask_answer) BETWEEN 1 AND {_MAX_ANSWER_CHARS}) "
        f"AND (ask_consulted IS NULL OR cardinality(ask_consulted) <= {_MAX_CONSULTED})",
    )
    op.create_index(
        "uq_shoot_session_messages_ask",
        _MESSAGES,
        ["session_id", "ask_message_id"],
        unique=True,
        postgresql_where=sa.text("ask_message_id IS NOT NULL"),
    )

    # --- the grants: what 0158 gave, and not one column more ----------------------
    held = _held(conn, _APP_ROLE, _MESSAGES)
    update = _column_update(conn, _APP_ROLE, _MESSAGES)
    expected_update = {"transcript", "transcript_status", "transcribed_at"}
    if held != {"SELECT", "INSERT"} or update != expected_update:
        raise RuntimeError(
            f"0160: {_APP_ROLE} holds {sorted(held)} and UPDATE on {sorted(update)} of "
            f"{_MESSAGES}; expected SELECT, INSERT and UPDATE on {sorted(expected_update)} "
            "only — a shared answer is written once and never edited."
        )
    if _role_exists(conn, _AGENT_ROLE):
        agent = _held(conn, _AGENT_ROLE, _MESSAGES)
        if agent:
            raise RuntimeError(
                f"0160: {_AGENT_ROLE} can {sorted(agent)} on {_MESSAGES}; the agent's "
                "tables are a written list (0129) and this is not on it."
            )
    forced = conn.execute(
        sa.text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = :t"),
        {"t": _MESSAGES},
    ).scalar_one()
    if not forced:
        raise RuntimeError(f"0160: {_MESSAGES} must keep ENABLE and FORCE RLS")
    print(
        f"0160 · {_MESSAGES}: kind 'ask' + five ask_* columns, shape CHECK per kind, "
        f"one share per (session, answer); {_APP_ROLE}: {sorted(held)} + UPDATE "
        f"{sorted(update)} (unchanged); FORCE RLS kept."
    )


def downgrade() -> None:
    conn = op.get_bind()
    # The shared answers cannot survive the narrower CHECK, so they go — and the
    # DELETE has to SEE them: the table is FORCE, and as the owner without a tenant
    # context a DELETE removes zero rows and no error (CLAUDE.md, the FORCE trap that
    # bit 0076). `FORCE` is lifted for this one statement inside Alembic's
    # transaction (`ACCESS EXCLUSIVE`, invisible to anybody else) and put back.
    op.execute(f'ALTER TABLE "{_MESSAGES}" NO FORCE ROW LEVEL SECURITY')
    gone = conn.execute(sa.text(f"DELETE FROM \"{_MESSAGES}\" WHERE kind = 'ask'")).rowcount
    op.execute(f'ALTER TABLE "{_MESSAGES}" FORCE ROW LEVEL SECURITY')
    print(f"0160 down · {gone} shared answers removed from the tower logs")

    op.drop_index("uq_shoot_session_messages_ask", table_name=_MESSAGES)
    op.drop_constraint("ck_shoot_session_messages_ask_lengths", _MESSAGES, type_="check")
    op.drop_constraint("ck_shoot_session_messages_ask_only_on_ask", _MESSAGES, type_="check")
    op.drop_constraint("ck_shoot_session_messages_shape", _MESSAGES, type_="check")
    op.create_check_constraint("ck_shoot_session_messages_shape", _MESSAGES, _SHAPE_0158)
    op.drop_constraint("ck_shoot_session_messages_kind", _MESSAGES, type_="check")
    op.create_check_constraint(
        "ck_shoot_session_messages_kind", _MESSAGES, f"kind IN ({_in(_KINDS_0158)})"
    )
    for column in reversed(_ASK_COLUMNS):
        op.drop_column(_MESSAGES, column)
