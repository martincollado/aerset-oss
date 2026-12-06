# SPDX-License-Identifier: AGPL-3.0-or-later
"""An occurrence report can carry a file, and closing one tells the reporter.

Revision ID: 0116
Revises: 0115

Wave 65a wrote the routes for the report's attachments and the state machine, and
could not write a migration (65c had the wave's only one). Two things here, both
copied from the DDL 65a left in `aerset_domain/occurrences.py::ATTACHMENTS_SCHEMA`
and in its report, not re-derived:

1. **`occurrence_attachments`**, a table of its own and not rows of `documents`,
   because the projection of 0109 (article 16(2): the de-identified half of a
   report circulates in the studio, the identified half is the reporter's and the
   handler's) has to be a POLICY on the file's row: a `documents` row is readable
   by the whole studio the moment it is written, and a photograph of the aircraft
   at a place on a day is the de-identification undone. The composite reference
   `(occurrence_id, tenant_id)` needs `UNIQUE (id, tenant_id)` on `occurrences`,
   which 0109 did not add (its primary key is `id` alone). No platform policy and
   no definer, for 0109's own reason (article 15(2)). The sweep's view gains the
   table, or every attachment is reported as an orphan nightly.
2. **`app_notify_member`**: the one door through which the API may ring ONE person
   of its own studio. `app_platform_notify_user` (0099) is the owner's and is
   granted to nobody, so closing a report could not tell the reporter; this
   definer checks membership in the current tenant first and returns 0 rather than
   raising, so the blast radius stays «a person of my studio». It names no
   `occurrences`: `test_no_function_in_the_catalogue_names_occurrences` keeps that.

Probes as a TENANT (the cluster's migration role is NOSUPERUSER NOBYPASSRLS).
"""

import sqlalchemy as sa
from alembic import op

revision = "0116"
down_revision = "0115"
branch_labels = None
depends_on = None

_STATEMENTS = [
    'CREATE TABLE occurrence_attachments (\n    id            uuid PRIMARY KEY DEFAULT uuidv7(),\n    tenant_id     text NOT NULL REFERENCES organization(id) ON DELETE CASCADE,\n    occurrence_id uuid NOT NULL,\n    created_by    text REFERENCES "user"(id) ON DELETE SET NULL,\n    storage_key   varchar(500) NOT NULL,\n    filename      varchar(255) NOT NULL,\n    content_type  varchar(120) NOT NULL,\n    size_bytes    integer NOT NULL,\n    created_at    timestamptz NOT NULL DEFAULT now(),\n    CONSTRAINT fk_occurrence_attachments_report\n        FOREIGN KEY (occurrence_id, tenant_id)\n        REFERENCES occurrences (id, tenant_id) ON DELETE CASCADE,\n    CONSTRAINT ck_occurrence_attachments_size CHECK (size_bytes > 0)\n)',
    "CREATE INDEX ix_occurrence_attachments_report\n    ON occurrence_attachments (tenant_id, occurrence_id, created_at)",
    "ALTER TABLE occurrence_attachments ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE occurrence_attachments FORCE ROW LEVEL SECURITY",
    "CREATE POLICY occurrence_attachments_read ON occurrence_attachments FOR SELECT\n    USING (\n        tenant_id = app_current_tenant()\n        AND (\n            created_by = app_current_user()\n            OR EXISTS (\n                SELECT 1 FROM occurrences o\n                 WHERE o.id = occurrence_id AND o.tenant_id = occurrence_attachments.tenant_id\n                   AND (o.created_by = app_current_user()\n                        OR o.handler_user_id = app_current_user())\n            )\n            OR app_current_user() = app_occurrence_handler()\n        )\n    )",
    "CREATE POLICY occurrence_attachments_write ON occurrence_attachments FOR INSERT\n    WITH CHECK (tenant_id = app_current_tenant() AND created_by = app_current_user())",
    "CREATE POLICY occurrence_attachments_delete ON occurrence_attachments FOR DELETE\n    USING (tenant_id = app_current_tenant() AND created_by = app_current_user())",
    "REVOKE ALL ON occurrence_attachments FROM aerset_app",
    "GRANT SELECT, DELETE ON occurrence_attachments TO aerset_app",
    "GRANT INSERT (tenant_id, occurrence_id, created_by, storage_key, filename,\n              content_type, size_bytes) ON occurrence_attachments TO aerset_app",
]

_VIEW = r"""
CREATE OR REPLACE VIEW stored_objects AS
SELECT d.tenant_id,
    'documentos'::text AS kind,
    d.storage_key,
    d.size_bytes,
    d.created_at
   FROM documents d
  WHERE d.storage_key IS NOT NULL
UNION ALL
 SELECT f.tenant_id,
    'storyboard'::text AS kind,
    f.sketch_storage_key AS storage_key,
    f.sketch_size_bytes AS size_bytes,
    f.sketch_generated_at AS created_at
   FROM storyboard_frames f
  WHERE f.sketch_storage_key IS NOT NULL
UNION ALL
 SELECT NULL::text AS tenant_id,
    'spot_photos'::text AS kind,
    p.storage_key,
    p.size_bytes,
    p.created_at
   FROM spot_photos p
  WHERE p.storage_key IS NOT NULL
UNION ALL
 SELECT NULL::text AS tenant_id,
    'spot_tracks'::text AS kind,
    t.storage_key,
    t.size_bytes,
    t.created_at
   FROM spot_tracks t
  WHERE t.storage_key IS NOT NULL
UNION ALL
 SELECT fp.tenant_id,
    'flight_photos'::text AS kind,
    fp.storage_key,
    fp.size_bytes,
    fp.created_at
   FROM flight_photos fp
  WHERE fp.storage_key IS NOT NULL
UNION ALL
SELECT tenant_id, 'documentos'::text AS bucket, storage_key, size_bytes, created_at
  FROM occurrence_attachments
"""

_NOTIFY = """
CREATE FUNCTION app_notify_member(
    p_user_id text, p_kind text, p_title text, p_body text, p_href text, p_dedupe_key text
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    -- 0 and never an error when the person is not of this studio: the caller
    -- cannot use this door to find out who exists.
    IF NOT EXISTS (
        SELECT 1 FROM public."member"
         WHERE "organizationId" = public.app_current_tenant()
           AND "userId" = p_user_id
    ) THEN
        RETURN 0;
    END IF;
    RETURN public.app_platform_notify_user(
        p_user_id, p_kind, 'INFO', p_title, p_body, p_href, p_dedupe_key
    );
END
$$
"""
_NOTIFY_SIGNATURE = "app_notify_member(text, text, text, text, text, text)"


def upgrade() -> None:
    conn = op.get_bind()
    op.execute(
        "ALTER TABLE occurrences ADD CONSTRAINT uq_occurrences_id_tenant UNIQUE (id, tenant_id)"
    )
    for statement in _STATEMENTS:
        op.execute(statement)
    op.execute(_VIEW)
    op.execute("GRANT SELECT ON stored_objects TO aerset_app")
    op.execute(_NOTIFY)
    op.execute(f"REVOKE ALL ON FUNCTION {_NOTIFY_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {_NOTIFY_SIGNATURE} TO aerset_app")

    # Probes, as a tenant and a person.
    conn.execute(sa.text("SELECT set_config('app.tenant_id', 'probe-0116', true)"))
    conn.execute(sa.text("SELECT set_config('app.user_id', 'probe-0116-user', true)"))
    for size, expected, why in ((0, "ck_occurrence_attachments_size", "an empty file"),):
        try:
            with conn.begin_nested():
                conn.execute(
                    sa.text(
                        "INSERT INTO occurrence_attachments"
                        "(tenant_id, occurrence_id, created_by, storage_key, filename, content_type, size_bytes) "
                        "VALUES ('probe-0116', uuidv7(), 'probe-0116-user', 'k', 'f.jpg', 'image/jpeg', :s)"
                    ),
                    {"s": size},
                )
        except sa.exc.IntegrityError as exc:
            # The FK to `occurrences` may fire first (there is no report); both
            # name a real constraint, and neither is the RLS trap.
            if expected not in str(exc) and "fk_occurrence_attachments_report" not in str(exc):
                raise RuntimeError(
                    f"{why} was refused, but not by a constraint of this table: {str(exc)[:200]}"
                ) from exc
            continue
        except sa.exc.ProgrammingError as exc:
            raise RuntimeError(
                f"the probe for {why} never reached a constraint: {str(exc)[:160]}"
            ) from exc
        raise RuntimeError(f"{why} got into occurrence_attachments: the CHECK does not bite.")
    can_app = conn.execute(
        sa.text("SELECT has_function_privilege('aerset_app', :f, 'EXECUTE')"),
        {"f": _NOTIFY_SIGNATURE},
    ).scalar()
    if not can_app:
        raise RuntimeError(
            "aerset_app cannot EXECUTE app_notify_member: closing a report would tell nobody."
        )
    n_view = conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_views WHERE viewname = 'stored_objects' AND definition ILIKE '%occurrence_attachments%'"
        )
    ).scalar()
    if n_view != 1:
        raise RuntimeError(
            "stored_objects does not read occurrence_attachments: the sweep would report every attachment as an orphan."
        )
    print(
        "0116 · occurrence_attachments under the report's projection, stored_objects reads it, app_notify_member granted to the app role."
    )


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {_NOTIFY_SIGNATURE}")
    op.execute(
        "CREATE OR REPLACE VIEW stored_objects AS\n"
        + _VIEW.split("UNION ALL\nSELECT tenant_id, 'documentos'::text AS bucket")[0].split(
            "AS\n", 1
        )[1]
    )
    op.execute("GRANT SELECT ON stored_objects TO aerset_app")
    op.execute("DROP TABLE IF EXISTS occurrence_attachments")
    op.execute("ALTER TABLE occurrences DROP CONSTRAINT IF EXISTS uq_occurrences_id_tenant")
