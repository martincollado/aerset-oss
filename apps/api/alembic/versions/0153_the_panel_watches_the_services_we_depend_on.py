# SPDX-License-Identifier: AGPL-3.0-or-later
"""The panel watches the services we depend on: health checks and providers' usage.

Revision ID: 0153
Revises: 0152

The owner asked for «un panel de status que compruebe cada x tiempo la conexión a
esas APIs o servicios, por si hay caídas o degradación» and for the providers' own
usage figures next to ours. The catalog of what we depend on is code
(`aerset_domain/services_catalog.py`); what changes is DATA, and these two tables
are where the worker leaves it and the panel reads it:

- `service_checks` — one row per health probe (`jobs/service_health.py`), read by
  `/v1/estado`.
- `provider_usage_snapshots` — what a provider's OWN usage API said, read by a
  worker job (`jobs/provider_usage.py`; ElevenLabs today) so the panel reads a
  table and NEVER calls the provider (coordinator's decision, 2026-10-01): the key
  stays in the worker, which faces no one.

**It hangs off 0152 on purpose and lands AFTER the two lanes in flight**: 0151 is
the premium voice of #341 (`feat/live-voice`) and 0152 the panel's count of the
shoot sessions (`feat/backoffice-catchup`), numbers handed out by the coordinator.
Until both are on `main`, alembic cannot build this chain — rebase after they
merge. It touches no table of theirs.

## Which class of data this is

The platform's OPERATION data, the class of `job_runs` and `worker_heartbeat`
(0025/0102): no `tenant_id` (a check of Stripe's status page is nobody's), no
author, and nobody but the owner reads or writes it — the worker as the owner
writes, the back office as the owner reads. So:

- **No RLS**, on purpose. The only reader is the owner and `FORCE` binds the owner:
  a policy would answer the panel ZERO rows with no error — the trap this
  repository has recorded more than a dozen times.
- **`aerset_app` and `aerset_agent` hold NOTHING** on either table, revoked
  explicitly and READ BACK: 0026's default privileges would otherwise hand the
  internet-facing pod full DML, and a `REVOKE` that removes nothing is not an error
  (0100). Registered in `test_reference_data_is_read_only.py::NOT_REFERENCE_WITH_REASON`.

## Short retention, and the jobs apply it

The panel shows 24 h and 7 days of checks; the worker deletes rows older than
`service_health.RETENTION_DAYS` (8) at the end of every pass — at most ~40 services
x 288 passes x 8 days ≈ 92.000 rows, fewer because heavier probes ask less often.
Snapshots are hourly and kept `provider_usage.SNAPSHOT_RETENTION_DAYS` (35): a month to read
a trend, no more. The `checked_at`/`(provider, fetched_at)` indexes make both
DELETEs and «the latest» range scans.

## What a row says, and what it does NOT

`status` is OUR reading and `detail` a short, non-sensitive sentence (a status-page
description, an HTTP code, an exception's class name). Never a credential, never a
response body, never a URL with a query string. A snapshot's `figures` are the few
numbers the panel paints (credits used and left, renewal date) — not the
provider's whole answer.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0153"
down_revision = "0152"
branch_labels = None
depends_on = None

_CHECKS = "service_checks"
_SNAPSHOTS = "provider_usage_snapshots"
_TABLES = (_CHECKS, _SNAPSHOTS)
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
#: The vocabulary of `aerset_domain.service_health.HealthStatus`, copied because
#: a migration does not import the domain. `test_service_health.py` crosses them.
_STATUSES = ("ok", "degraded", "down")
#: `aerset_domain.provider_usage.SnapshotStatus`, copied for the same reason.
_SNAPSHOT_STATUSES = ("ok", "not_configured", "no_access", "error")
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


def _held(conn: sa.Connection, role: str, table: str) -> set[str]:
    return {
        privilege
        for privilege in _ALL
        if conn.execute(
            sa.text("SELECT has_table_privilege(:role, :tbl, :priv)"),
            {"role": role, "tbl": f"public.{table}", "priv": privilege},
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
    statuses = ", ".join(f"'{s}'" for s in _STATUSES)
    op.execute(
        f"""
        CREATE TABLE {_CHECKS} (
            id          uuid PRIMARY KEY DEFAULT uuidv7(),
            service_id  text NOT NULL,
            checked_at  timestamptz NOT NULL DEFAULT now(),
            status      text NOT NULL CONSTRAINT ck_service_checks_status
                        CHECK (status IN ({statuses})),
            latency_ms  integer CONSTRAINT ck_service_checks_latency
                        CHECK (latency_ms IS NULL OR latency_ms >= 0),
            http_status integer,
            probe       text NOT NULL,
            detail      text CONSTRAINT ck_service_checks_detail
                        CHECK (detail IS NULL OR length(detail) <= 300)
        )
        """
    )
    # «The last N checks of THIS service» (the panel, the hysteresis) and «its 24 h /
    # 7 d» are both reads by service and time; the second index is the retention.
    op.execute(f"CREATE INDEX ix_service_checks_service ON {_CHECKS} (service_id, checked_at DESC)")
    op.execute(f"CREATE INDEX ix_service_checks_checked_at ON {_CHECKS} (checked_at)")

    snapshot_statuses = ", ".join(f"'{s}'" for s in _SNAPSHOT_STATUSES)
    op.execute(
        f"""
        CREATE TABLE {_SNAPSHOTS} (
            id          uuid PRIMARY KEY DEFAULT uuidv7(),
            provider    text NOT NULL,
            fetched_at  timestamptz NOT NULL DEFAULT now(),
            status      text NOT NULL CONSTRAINT ck_provider_usage_snapshots_status
                        CHECK (status IN ({snapshot_statuses})),
            detail      text CONSTRAINT ck_provider_usage_snapshots_detail
                        CHECK (detail IS NULL OR length(detail) <= 300),
            figures     jsonb NOT NULL DEFAULT '[]'::jsonb
                        CONSTRAINT ck_provider_usage_snapshots_figures
                        CHECK (jsonb_typeof(figures) = 'array')
        )
        """
    )
    op.execute(
        f"CREATE INDEX ix_provider_usage_snapshots_latest ON {_SNAPSHOTS} (provider, fetched_at DESC)"
    )

    agent = _role_exists(conn, _AGENT_ROLE)
    for table in _TABLES:
        op.execute(f"REVOKE ALL ON {table} FROM {_APP_ROLE}")
        held = _held(conn, _APP_ROLE, table)
        if held:
            raise RuntimeError(
                f"0153: {_APP_ROLE} still holds {sorted(held)} on {table}; operation data is "
                "the owner's only (the worker writes, the back office reads)."
            )
        if agent:
            op.execute(f"REVOKE ALL ON {table} FROM {_AGENT_ROLE}")
            held = _held(conn, _AGENT_ROLE, table)
            if held:
                raise RuntimeError(f"0153: {_AGENT_ROLE} can {sorted(held)} on {table}.")

    print(
        f"0153: {', '.join(_TABLES)} created (operation data, no RLS); "
        f"{_APP_ROLE} and {_AGENT_ROLE} hold nothing on either."
    )


def downgrade() -> None:
    # Nothing is lost that the next passes of the worker do not measure again.
    op.execute(f"DROP TABLE IF EXISTS {_SNAPSHOTS}")
    op.execute(f"DROP TABLE IF EXISTS {_CHECKS}")
