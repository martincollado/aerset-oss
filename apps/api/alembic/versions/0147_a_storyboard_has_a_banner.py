# SPDX-License-Identifier: AGPL-3.0-or-later
"""A storyboard has a BANNER, drawn by the same model as its frames (issue #311).

## Why

The owner, on `/studio/storyboards` in production (2026-09-28): the storyboard
takes a third of the row with its name and the rest is blank — «ahí va un banner
generado con IA que represente el storyboard». One wide image per project that
sums the film up, drawn with the plan's storyboard model and charged as ONE
sketch against the plan's storyboard quota (`enforce_storyboard`), so it costs
what a frame costs (0,041 €, measured in #135) and never more than the plan allows.

## What this adds

Four nullable columns on `projects` — the object key, its size, when and with
which model it was drawn — the same four a frame's sketch carries on
`storyboard_frames`. No new table: a project has at most one banner, and the row
it belongs to is already tenant data under RLS.

## And the sweep has to see it

`stored_objects` is what the orphan sweep crosses the bucket with; a key column
that is not unioned there is an object every sweep would denounce as an orphan
(`test_object_keys_are_swept.py` fails first). The branch reuses the kind
`storyboard`: the banner lives under the same key prefix as the sketches and a
single search has to find both. The view is restated WITH `security_invoker`
and the option is READ BACK — a bare `CREATE OR REPLACE VIEW` drops it in
silence, which is exactly how 0116 lost it (0125).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0147"
down_revision = "0146"
branch_labels = None
depends_on = None

_VIEW = r"""
CREATE OR REPLACE VIEW stored_objects WITH (security_invoker = true) AS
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
    'spot_photos'::text AS kind,
    p.display_key AS storage_key,
    p.display_bytes AS size_bytes,
    p.created_at
   FROM spot_photos p
  WHERE p.display_key IS NOT NULL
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
 SELECT a.tenant_id,
    'documentos'::text AS kind,
    a.storage_key,
    a.size_bytes,
    a.created_at
   FROM occurrence_attachments a
UNION ALL
 SELECT pr.tenant_id,
    'storyboard'::text AS kind,
    pr.banner_storage_key AS storage_key,
    pr.banner_size_bytes AS size_bytes,
    pr.banner_generated_at AS created_at
   FROM projects pr
  WHERE pr.banner_storage_key IS NOT NULL
"""

#: 0125's definition, byte for byte, for the way down.
_VIEW_0125 = r"""
CREATE OR REPLACE VIEW stored_objects WITH (security_invoker = true) AS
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
    'spot_photos'::text AS kind,
    p.display_key AS storage_key,
    p.display_bytes AS size_bytes,
    p.created_at
   FROM spot_photos p
  WHERE p.display_key IS NOT NULL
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
 SELECT a.tenant_id,
    'documentos'::text AS kind,
    a.storage_key,
    a.size_bytes,
    a.created_at
   FROM occurrence_attachments a
"""


def _reloptions(conn: sa.Connection) -> str:
    row = conn.execute(
        sa.text("SELECT reloptions::text FROM pg_class WHERE relname = 'stored_objects'")
    ).scalar()
    return row or ""


def upgrade() -> None:
    conn = op.get_bind()
    op.add_column("projects", sa.Column("banner_storage_key", sa.String(500), nullable=True))
    op.add_column("projects", sa.Column("banner_size_bytes", sa.Integer(), nullable=True))
    op.add_column(
        "projects", sa.Column("banner_generated_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("projects", sa.Column("banner_model", sa.String(100), nullable=True))

    op.execute(_VIEW)
    op.execute("GRANT SELECT ON stored_objects TO aerset_app")

    options = _reloptions(conn)
    if "security_invoker=true" not in options:
        raise RuntimeError(
            f"stored_objects came out WITHOUT security_invoker (reloptions={options!r})"
        )
    reads_banner = conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_views "
            " WHERE viewname = 'stored_objects' AND definition ILIKE '%banner_storage_key%'"
        )
    ).scalar()
    if reads_banner != 1:
        raise RuntimeError("stored_objects does not read projects.banner_storage_key")
    print(
        "0147 · projects.banner_*: 4 columns; stored_objects unions the banner, security_invoker on."
    )


def downgrade() -> None:
    op.execute(_VIEW_0125)
    op.execute("GRANT SELECT ON stored_objects TO aerset_app")
    for column in (
        "banner_model",
        "banner_generated_at",
        "banner_size_bytes",
        "banner_storage_key",
    ):
        op.drop_column("projects", column)
