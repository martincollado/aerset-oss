# SPDX-License-Identifier: AGPL-3.0-or-later
"""A durable record of what the worker actually did.

The worker already keeps history — in `dashboard-logs.jsonl`, on a volume inside
its own container. That is fine for reading logs over the shoulder of a running
process and useless for the two questions that matter here:

  Is the worker alive?      The file cannot be read from another service, and a
                            dead worker writes nothing — which is also what a
                            healthy worker with no jobs due writes.
  Did the job succeed?      A redeploy replaces the volume's container and the
                            file starts empty, so "no failures" and "no history"
                            look the same.

So each execution writes a row here instead. Postgres is already the one thing
both the worker and the back office can see.

## Silence is the failure mode this table exists to catch

A scheduled job that stops being scheduled raises nothing. No error, no alert,
no log line — the absence of a log line IS the symptom, and absence is invisible
on a dashboard. `finished_at IS NULL` on an old row means a job started and its
process died mid-run; no row at all for a job that should run daily means the
schedule itself is gone. Both are only detectable against a record of what was
expected, which is why the row is written when the job STARTS, not when it ends.

## No tenant_id, and no RLS

These are platform jobs, not tenant data. `document_expiry` runs across every
tenant by design; attaching it to one would be a lie. The table carries no
tenant column, gets no RLS policy, and the application role gets no grant at
all: nothing a tenant can reach should read it.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_runs",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        # The scheduler's task id (`corpus_health`, `document_expiry`, ...).
        # Deliberately a plain string and not an enum: adding a job must not
        # require a migration, and a job that disappears must still keep its
        # history readable.
        sa.Column("job_id", sa.Text, nullable=False),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        # NULL means running — or crashed. The two are told apart by age, not by
        # a flag: a process that dies cannot write the flag that says it died.
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer, nullable=True),
        # 'running' | 'ok' | 'error'. Text for the same reason as job_id.
        # Ampliado en la 0056 con 'unknown' — una ejecución que corrió y cuyo
        # final no se llegó a escribir. Que esta columna sea `text` es lo que
        # permitió añadirlo sin esquema; lo que sí hubo que tocar es quien la
        # lee, que traducía por «ok» todo lo que no reconocía.
        sa.Column("status", sa.Text, nullable=False, server_default="running"),
        # The exception's message, truncated. NOT the traceback: this is read on
        # a summary page, and a page that prints stack traces is a page nobody
        # reads. The traceback stays in the worker's logs.
        sa.Column("error", sa.Text, nullable=True),
        # Whatever the job wants to say about what it did — documents ingested,
        # notices sent. Free-form because every job counts something different,
        # and forcing a shared shape would mean each job reports the union of
        # everyone's columns, mostly NULL.
        sa.Column("detail", JSONB, nullable=True),
    )
    # The query this table exists to serve: the last run of each job. Descending
    # so the planner can walk straight to the newest row per job_id.
    op.create_index("ix_job_runs_job_started", "job_runs", ["job_id", sa.text("started_at DESC")])

    # Deliberately NOT granted to the application role. The API runs under FORCE
    # RLS as `aerset_app`; giving it a table with no tenant column would be
    # exactly the exemption CLAUDE.md forbids. The worker and the back office
    # both connect as the owner and need no grant.
    op.execute("REVOKE ALL ON job_runs FROM PUBLIC")

    # --- Liveness ------------------------------------------------------------
    # One row, overwritten. `job_runs` answers "did the work happen"; it cannot
    # answer "is the worker running", because a worker with nothing due writes
    # exactly as many rows as a worker that is dead.
    #
    # Overwritten and not appended precisely because it is a heartbeat: a beat
    # every minute is half a million rows a year to answer a question that only
    # ever concerns the latest one.
    op.create_table(
        "worker_heartbeat",
        # A single row, enforced rather than assumed — a second worker replica
        # would otherwise silently double-write and make the beat meaningless.
        # The worker is `replicas: 1` by design (in-memory task store, no leader
        # election), so a conflict here is a real deployment error worth an
        # error rather than a quietly wrong dashboard.
        sa.Column("id", sa.SmallInteger, primary_key=True),
        sa.Column(
            "beat_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        # When the process came up. A heartbeat that is fresh but whose start
        # keeps moving is a worker in a crash loop — which looks perfectly
        # healthy if you only check the beat.
        sa.Column(
            "started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        # What the scheduler believes it has registered. The only way to notice
        # a job that quietly stopped being scheduled: no runs and no error is
        # indistinguishable from no work due, unless you know it was expected.
        sa.Column("jobs", sa.ARRAY(sa.Text), nullable=False, server_default="{}"),
        sa.CheckConstraint("id = 1", name="ck_worker_heartbeat_singleton"),
    )
    op.execute("REVOKE ALL ON worker_heartbeat FROM PUBLIC")


def downgrade() -> None:
    op.drop_table("worker_heartbeat")
    op.drop_index("ix_job_runs_job_started", table_name="job_runs")
    op.drop_table("job_runs")
