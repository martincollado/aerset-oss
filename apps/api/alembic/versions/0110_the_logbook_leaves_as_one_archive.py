# SPDX-License-Identifier: AGPL-3.0-or-later
"""The logbook leaves as one archive: the queue behind `POST /v1/flights/history-export`.

Revision ID: 0110
Revises: 0109

Wave 59b wrote the routes, the worker job and the exact DDL it needed
(`routes/flight_export.py::HISTORY_EXPORT_SCHEMA`) — and could not write a
migration, because one wave has one migration writer. This is that DDL, made a
revision by the consolidation, with the discipline of 0105's `flight_import_jobs`
copied rather than re-derived:

- **The queue is claimed across every studio**, so claiming it is the one thing
  that cannot be done by setting `app.tenant_id`. Two `SECURITY DEFINER`
  functions do it behind 0052's platform switch and are granted to nobody: the
  worker connects as the owner. Everything the job reads AFTERWARDS can set the
  tenant, because the row names its studio.
- **The application role gets `INSERT` on two columns and `SELECT`, nothing
  else.** The status, the key, the counts and the expiry are the worker's, and a
  column-scoped `GRANT` enforces that rather than a convention.
- **The probe writes as a tenant.** In the cluster the migration role is
  `NOSUPERUSER NOBYPASSRLS`; the 0107 and 0108 hooks both died three times on a
  probe that forgot that (`d339714`, `0c94769`). `CLAUDE.md` now carries the rule.
- The archive is an EPHEMERAL object (`KIND_HISTORY_EXPORT`, seven days): it
  stays out of `stored_objects` on purpose, because `is_ephemeral_key()` already
  keeps ephemerals out of the orphan count, and a view recreated for a file with
  a lifetime decided in advance would be the noise 0052 removed.

Who reads the table: the API (`routes/flight_export.py`, tenant policy), the
worker (`jobs/history_export.py`, through the two definers only), and
`app_delete_account()` through the FK cascade. Nobody else.
"""

import sqlalchemy as sa
from alembic import op

revision = "0110"
down_revision = "0109"
branch_labels = None
depends_on = None

_TABLE = "history_export_jobs"
_APP_ROLE = "aerset_app"
_STATUSES = ("queued", "running", "done", "failed")
_COLUMNS_THE_API_WRITES = ("tenant_id", "user_id")

_CLAIM = f"""
CREATE FUNCTION app_platform_claim_history_export()
RETURNS SETOF public.{_TABLE}
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        UPDATE public.{_TABLE}
           SET status = 'running', updated_at = now()
         WHERE id = (
                 SELECT j.id
                   FROM public.{_TABLE} j
                  WHERE j.status = 'queued'
                  ORDER BY j.created_at, j.id
                  FOR UPDATE SKIP LOCKED
                  LIMIT 1
               )
        RETURNING *;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""
_CLAIM_SIGNATURE = "app_platform_claim_history_export()"

#: Argument order is the worker's `_FINISH` literally:
#: (:id, :status, :error_code, :object_key, :size_bytes, :flights, :tracks, :expires).
_FINISH = f"""
CREATE FUNCTION app_platform_finish_history_export(
    p_job_id uuid,
    p_status text,
    p_error_code text,
    p_object_key text,
    p_size_bytes bigint,
    p_flight_count integer,
    p_track_count integer,
    p_expires_at timestamptz
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    n integer;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    UPDATE public.{_TABLE}
       SET status = p_status,
           error_code = p_error_code,
           object_key = p_object_key,
           size_bytes = p_size_bytes,
           flight_count = p_flight_count,
           track_count = p_track_count,
           expires_at = p_expires_at,
           updated_at = now()
     WHERE id = p_job_id;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN n;
END
$$
"""
_FINISH_SIGNATURE = "app_platform_finish_history_export(uuid, text, text, text, bigint, integer, integer, timestamptz)"


def _platform_policy(cmd: str) -> str:
    """0105's platform policy, word for word: TO the owner and behind the switch."""
    suffix = cmd.lower()
    if cmd == "UPDATE":
        check = "USING (public.app_platform_read()) WITH CHECK (public.app_platform_read())"
    else:
        check = "USING (public.app_platform_read())"
    return f"""
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY {_TABLE}_platform_{suffix} ON public.{_TABLE} '
        'FOR {cmd} TO %I {check}',
        current_user
    );
END
$do$
"""


def upgrade() -> None:
    conn = op.get_bind()
    op.execute(
        f"""
        CREATE TABLE {_TABLE} (
            id           uuid PRIMARY KEY DEFAULT uuidv7(),
            tenant_id    text NOT NULL REFERENCES organization(id) ON DELETE CASCADE,
            user_id      text REFERENCES "user"(id) ON DELETE SET NULL,
            status       varchar(12) NOT NULL DEFAULT 'queued',
            object_key   varchar(300),
            size_bytes   bigint,
            flight_count integer,
            track_count  integer,
            expires_at   timestamptz,
            error_code   varchar(60),
            created_at   timestamptz NOT NULL DEFAULT now(),
            updated_at   timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_{_TABLE}_status
                CHECK (status IN ({", ".join(repr(s) for s in _STATUSES)})),
            CONSTRAINT ck_{_TABLE}_failure_is_keyed
                CHECK (status <> 'failed' OR error_code IS NOT NULL)
        )
        """
    )
    # The claim walks the queue oldest first; this is its index.
    op.execute(f"CREATE INDEX ix_{_TABLE}_queue ON {_TABLE} (status, created_at, id)")
    op.execute(f"CREATE INDEX ix_{_TABLE}_tenant ON {_TABLE} (tenant_id, created_at)")

    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_tenant_isolation ON {_TABLE} FOR ALL "
        "USING (tenant_id = app_current_tenant()) "
        "WITH CHECK (tenant_id = app_current_tenant())"
    )
    for cmd in ("SELECT", "UPDATE"):
        op.execute(_platform_policy(cmd))

    op.execute(f"REVOKE ALL ON {_TABLE} FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT ON {_TABLE} TO {_APP_ROLE}")
    op.execute(f"GRANT INSERT ({', '.join(_COLUMNS_THE_API_WRITES)}) ON {_TABLE} TO {_APP_ROLE}")

    op.execute(_CLAIM)
    op.execute(_FINISH)
    for signature in (_CLAIM_SIGNATURE, _FINISH_SIGNATURE):
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    # No GRANT EXECUTE: the worker is the owner, and the application role must
    # not be able to claim a queue that spans every studio.

    # The probes — as a TENANT (see the header; twice bitten).
    conn.execute(sa.text("SELECT set_config('app.tenant_id', 'sonda-0110', true)"))
    for status, expected, why in (
        ("weird", f"ck_{_TABLE}_status", "an unknown status"),
        ("failed", f"ck_{_TABLE}_failure_is_keyed", "a failure with no key"),
    ):
        try:
            with conn.begin_nested():
                conn.execute(
                    sa.text(f"INSERT INTO {_TABLE}(tenant_id, status) VALUES ('sonda-0110', :s)"),
                    {"s": status},
                )
        except sa.exc.ProgrammingError as exc:
            raise RuntimeError(
                f"the probe for {why} never reached the CHECK: {str(exc)[:160]}. If that is "
                "«row-level security policy», the migration role does not bypass RLS and the "
                "tenant context set just above is missing."
            ) from exc
        except sa.exc.IntegrityError as exc:
            if expected not in str(exc):
                raise RuntimeError(
                    f"{why} was refused, but NOT by {expected}: {str(exc)[:200]}. A probe that "
                    "passes for the wrong reason leaves the constraint unchecked."
                ) from exc
            continue
        raise RuntimeError(f"{why} got into {_TABLE}: the CHECK does not bite.")

    print(
        f"0110 · {_TABLE} FORCE with tenant and platform policies, two owner-only "
        "definers, INSERT on two columns for the app role, both CHECKs biting."
    )


def downgrade() -> None:
    for signature in (_FINISH_SIGNATURE, _CLAIM_SIGNATURE):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    op.execute(f"DROP TABLE IF EXISTS {_TABLE}")
