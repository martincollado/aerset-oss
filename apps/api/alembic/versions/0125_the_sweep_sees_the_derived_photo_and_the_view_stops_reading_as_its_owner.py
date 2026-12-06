# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sweep sees the DERIVED photo, and the view stops reading as its OWNER.

Revision ID: 0125
Revises: 0124

Wave **79a**, the deletion audit. Two changes to ONE view, and the second one is
not the one anybody asked for.

## 1 · `security_invoker` came BACK, and it had been gone since 0116

Migration 0043 created `stored_objects` `WITH (security_invoker = true)` and
wrote down why, in its own header: «Una vista sin `security_invoker` corre con
los permisos de quien la creó — el rol dueño— y se saltaría la RLS de
`documents`». 0105 recreated it and kept the option. **0116 recreated it with a
bare `CREATE OR REPLACE VIEW … AS`, and `CREATE OR REPLACE VIEW` RESETS
`reloptions` when no `WITH` clause is given** — so the option was dropped in
silence by a migration whose subject was a new table.

**Measured on 2026-09-12 before touching anything**, `reloptions` on
`pg_class` for `stored_objects`: **NULL**. And as `aerset_app` with
`app.tenant_id = 'dev-tenant'` set, i.e. exactly what a request does:

    SELECT … FROM stored_objects   ->  20 rows, 3 tenants  (bolsa-b's 2 included)
    SELECT … FROM documents        ->   8 rows, 1 tenant

Those two `bolsa-b` document keys are another studio's rows, read by the
application role.

**What it costs in PRODUCTION is smaller than that, and saying so is the honest
half.** The leak above is the local shape: the owner role here is a SUPERUSER,
so it ignores RLS entirely. Probed with an ordinary owner —
`NOSUPERUSER NOBYPASSRLS`, a member of the owner, the production shape and the
only one under which this can be seen — two clones of the same `SELECT`, one
with the option and one without, answer **identically: 8 rows, 0 of another
tenant**. Two things hold that: `documents.tenant_isolation` is `TO public`, so
it binds the ordinary owner too, and `documents_platform_select` is gated behind
`app_platform_read()`, which the application role cannot turn on (0052).

So this is a lost GUARANTEE and not a live production leak, and it is the shape
this repository keeps paying for: **four places cite the option as a premise in
their own reasoning and not one of them checks it** —
`test_definer_under_force.py` (its `FORCE` walk extends to the views «since
`stored_objects` is `security_invoker`»), `test_reference_data_is_read_only.py`,
`test_platform_cross_tenant.py` (which explains a zero by it) and
`storage_sweep.py`. The day `tenant_isolation` is narrowed `TO aerset_app` —
a plausible tightening — the view becomes a cross-tenant read and all four keep
explaining why it cannot be. `test_stored_objects_view.py` now reads the option
off the catalog, so the premise is checked where it is used.

**Restoring it does NOT close the sweep's door, and that was measured too.**
`app_platform_stored_objects()` (0052) is `SECURITY DEFINER` owned by the owner
and it turns `app.platform` on before selecting, so under `security_invoker`
the invoker IS the owner and the platform policies match. Via that door, after
this migration: **2 tenants, 21 objects**, against 20 before — one more, which
is change 2.

## 2 · `spot_photos.display_key` is in the view, so a sweep can finally name it

The derived 1600 px WebP of a community photo (0035). It is a real object in the
documents bucket and **no cross could see it**, which this repository has
written down four separate times — in `routes/spots.py` twice, in
`test_spot_media_ghost.py` and in `test_spot_media_delete_blackout.py`: «no
sweep denounces that orphan and this log line is the only thing in the system
that can name it». A single ERROR line at the moment of deletion is not an
inventory: it cannot answer «what is in the bucket that nothing owns».

- **`kind` is `'spot_photos'` and NOT a new word.** `_delete_or_orphan` already
  reports the derived one as `kind="spot_photos"` with `variant="display"`, and
  the whole point of that column being the sweep's vocabulary is that ONE search
  finds the orphan a route reported and the orphan the sweep reported. A
  `spot_photos_display` kind would split that search in two.
- **`display_bytes` is the size and `created_at` is the photo's.** The derived
  file has no timestamp of its own; it is written in the same request as the
  original, and the sweep only ever compares that date against its one-hour
  grace.
- **It is a SEVENTH branch and not a `coalesce`.** The back office prefers the
  reduced copy with `coalesce(display_key, storage_key)` because it wants ONE
  image per photo; a sweep wants one row per OBJECT, and the two files are two
  objects that can go missing independently — which is exactly why
  `delete_photo` gives each its own `except`.
- **`WHERE display_key IS NOT NULL`**: the column is nullable and NULL is the
  ordinary state of every row written before 0035.

## What is deliberately NOT added, measured rather than assumed

The other `*_key` columns of this schema are covered elsewhere or are not object
keys at all, and `test_object_keys_are_swept.py` holds the same list with the
same reasons:

- `flight_import_jobs.object_key` and `history_export_jobs.object_key` are
  EPHEMERAL by key prefix (`is_ephemeral_key`, `EPHEMERAL_KINDS`), so the sweep
  resolves them BEFORE the cross and deletes them on their own clock. Unioning
  them would move them into the cross and make the sweep stop deleting them.
- `equipment_models.image_path` lives in the CATALOG bucket, which the sweep's
  other half crosses with a direct column read — `equipment_models` is
  reference data with no RLS, so it needs no view and no definer (#131).
- `checklist_items.item_key`, `tenant_checklist_item_overrides.item_key`,
  `notifications.dedupe_key`, `user_notifications.dedupe_key`,
  `spot_suggestion_dismissals.key` and `support_tickets.path` are not object
  keys: they are vocabulary, idempotency keys and a screen path.

The `occurrence_attachments` branch also stops aliasing its literal as `bucket`
(0116 wrote `'documentos'::text AS bucket`). A `UNION ALL` takes its column
names from the first branch, so it surfaced as `kind` anyway and nothing was
broken — but a definition that names the same column two ways is a definition
somebody misreads once.

Probes as a TENANT with `set_config` (the cluster's migration role is
`NOSUPERUSER NOBYPASSRLS`), and they read the OPTION back off the catalog rather
than trusting that the DDL did not fail: this whole migration exists because a
`CREATE OR REPLACE VIEW` that succeeds can still have dropped an option.
"""

import sqlalchemy as sa
from alembic import op

revision = "0125"
down_revision = "0124"
branch_labels = None
depends_on = None

#: Written out in full rather than patched, because a view has no `ALTER … ADD
#: BRANCH`: the only way to add one is to restate the definition. The column
#: types of the existing view are load-bearing — `CREATE OR REPLACE VIEW`
#: refuses to change one — so `storage_key` has to keep resolving to
#: `character varying`, which it does because the first branch is a `varchar`.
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
"""

#: 0116's definition, byte for byte, so `downgrade` puts back what was there and
#: not a reconstruction of it — including the bare `CREATE OR REPLACE`, which is
#: what dropped the option. Going down therefore re-opens the gap, on purpose: a
#: downgrade restores a schema, it does not keep the fix.
_VIEW_0116 = r"""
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


def _reloptions(conn) -> list[str]:
    raw = conn.execute(
        sa.text("SELECT reloptions FROM pg_class WHERE relname = 'stored_objects'")
    ).scalar()
    return list(raw or ())


def upgrade() -> None:
    conn = op.get_bind()

    before = _reloptions(conn)
    objects_before = conn.execute(
        sa.text("SELECT count(*) FROM app_platform_stored_objects()")
    ).scalar()

    op.execute(_VIEW)
    # `CREATE OR REPLACE VIEW` keeps the grants, but 0116 re-granted anyway and a
    # view the worker cannot read is a sweep that reports every file as an
    # orphan, so it is repeated rather than reasoned about.
    op.execute("GRANT SELECT ON stored_objects TO aerset_app")

    # --- Probe 1: the option is ON, read back off the catalog. ---------------
    # The whole reason this migration exists is that a statement which succeeds
    # can still have dropped an option, so «the DDL did not raise» proves
    # nothing here.
    after = _reloptions(conn)
    if "security_invoker=true" not in after:
        raise RuntimeError(
            "stored_objects came out WITHOUT security_invoker "
            f"(reloptions={after!r}): the view would read as its owner and "
            "skip the RLS of documents, flight_photos and the rest."
        )

    # --- Probe 2: the derived photo is in the view. --------------------------
    reads_display = conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_views "
            " WHERE viewname = 'stored_objects' AND definition ILIKE '%display_key%'"
        )
    ).scalar()
    if reads_display != 1:
        raise RuntimeError(
            "stored_objects does not read spot_photos.display_key: the derived "
            "photo of a spot stays invisible to every sweep."
        )

    # --- Probe 3: the platform door still crosses tenants. -------------------
    # Under `security_invoker` the invoker of the view is whoever queries it, and
    # the ONE reader that has to see every studio is the sweep. It comes in
    # through this definer, which turns `app.platform` on, so the platform
    # policies match — but that is a chain of three facts and this asserts the
    # end of it instead of the middle.
    objects_after = conn.execute(
        sa.text("SELECT count(*) FROM app_platform_stored_objects()")
    ).scalar()
    if objects_after < objects_before:
        raise RuntimeError(
            f"the platform door now sees FEWER objects ({objects_after} against "
            f"{objects_before}): restoring security_invoker has blinded the sweep."
        )

    # --- Probe 4: a TENANT does not read another studio's keys. --------------
    # As a tenant and never as the migration role: in the cluster that role is
    # `NOSUPERUSER NOBYPASSRLS`, here it is a superuser, so this probe says what
    # it MEASURED rather than pretending to one answer. Either way it can only
    # fail in the dangerous direction.
    conn.execute(sa.text("SELECT set_config('app.tenant_id', 'probe-0125', true)"))
    conn.execute(sa.text("SELECT set_config('app.user_id', 'probe-0125-user', true)"))
    confined = conn.execute(
        sa.text(
            "SELECT count(*) FROM stored_objects "
            " WHERE tenant_id IS NOT NULL AND tenant_id <> 'probe-0125'"
        )
    ).scalar()
    bypasses = conn.execute(
        sa.text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")
    ).scalar()
    if not bypasses and confined:
        raise RuntimeError(
            f"a tenant reads {confined} object keys of OTHER studios through "
            "stored_objects: security_invoker is not doing its job."
        )
    shape = "confined" if not bypasses else "not confined (this role bypasses RLS)"

    print(
        f"0125 · stored_objects: security_invoker {before or 'MISSING'} -> {after}; "
        f"objects through the platform door {objects_before} -> {objects_after} "
        f"(+display_key); probe role {shape}, foreign keys seen as a tenant: {confined}."
    )


def downgrade() -> None:
    op.execute(_VIEW_0116)
    op.execute("GRANT SELECT ON stored_objects TO aerset_app")
