# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every object key in this schema is swept by somebody, or exempt with a reason.

Wave **79a**. Two questions this repository had no mechanical answer to, and it
had already paid for both.

## 1 · «Can a sweep SEE this object?»

`spot_photos.display_key` was invisible to every cross for four waves, and the
repository knew: `routes/spots.py` says so twice, `test_spot_media_ghost.py` and
`test_spot_media_delete_blackout.py` once each — «no sweep denounces that orphan
and this log line is the only thing in the system that can name it». Four
comments are not a guard; the column after it would get none. So this walks the
CATALOG for every column that could hold an object key and demands that each one
be either unioned into `stored_objects` or written into `NOT_A_SWEPT_OBJECT` with
its reason.

The registry may GROW — a table that is not an object store is not debt — but
every entry has to say what the column really is, and a second test empties an
entry that has stopped protecting anything.

## 2 · «Is the view still reading as its INVOKER?»

Migration 0043 created `stored_objects` `WITH (security_invoker = true)` and
argued for it in its header; **0116 dropped the option in silence**, because
`CREATE OR REPLACE VIEW` resets `reloptions` when no `WITH` clause is given, and
0116's subject was a new table. Nothing noticed for four waves, and the reason
nothing noticed is the interesting half: FOUR places cite the option as a premise
in their own reasoning — `test_definer_under_force.py` extends its `FORCE` walk
to the views «since `stored_objects` is `security_invoker`»,
`test_reference_data_is_read_only.py` says the same, `test_platform_cross_tenant.py`
explains a zero by it, and `storage_sweep.py` explains its whole door by it — and
not one of them reads it. **A premise four guards reason from is the premise
worth checking**, which is what migration 0125 restored and what this asserts.

It is asserted HERE and not in those four files on purpose: each of them would
then be checking something it does not own, and the day the option moves they
would all go red together saying four different things.
"""

from __future__ import annotations

import os

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

pytestmark = pytest.mark.asyncio

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: A column name that COULD be an object key. Deliberately wider than the truth:
#: the point is to catch the column somebody adds next, so the net is cast on the
#: NAME and the verdict is written down here rather than guessed from the name.
_SUSPECT = (
    "SELECT c.table_name, c.column_name"
    "  FROM information_schema.columns c"
    "  JOIN pg_class cl ON cl.relname = c.table_name"
    "  JOIN pg_namespace n ON n.oid = cl.relnamespace AND n.nspname = 'public'"
    " WHERE c.table_schema = 'public' AND cl.relkind = 'r'"
    "   AND (c.column_name LIKE %(k)s OR c.column_name LIKE %(p)s"
    "        OR c.column_name IN ('key', 'object_key', 'storage_key', 'path'))"
    " ORDER BY c.table_name, c.column_name"
)

#: Columns whose name matches and which are NOT an object in a bucket we sweep.
#: Every entry says what the column actually is; «it is fine» is not a reason.
#:
#: The two `object_key` columns are the ones worth reading twice: they ARE real
#: objects and they are deliberately OUT of the view, because the sweep resolves
#: them by key PREFIX before the cross and deletes them on their own clock
#: (`is_ephemeral_key`, `EPHEMERAL_KINDS`). Unioning them would move them INTO
#: the cross and the sweep would stop deleting them — the fix that breaks the
#: thing it was meant to help.
NOT_A_SWEPT_OBJECT: dict[tuple[str, str], str] = {
    ("webhook_endpoints", "created_by_key"): (
        "reference: the id of the API key (`api_keys.id`) that created the endpoint (0174), "
        "shown to the studio so a leaked key can be traced. A uuid, not a file."
    ),
    ("shoot_session_events", "alert_key"): (
        "vocabulary: the stable key of a «Rodando» alert (`live_alerts`, 0150), "
        "e.g. `wind.now` or `notam.active:E1/26`. Not a file."
    ),
    ("checklist_items", "item_key"): (
        "vocabulary: the stable id of a template line (0094), which is how a "
        "house point keeps its per-tenant switch and its translation across a "
        "rewrite. Not a file."
    ),
    ("tenant_checklist_item_overrides", "item_key"): (
        "vocabulary: the same stable line id, on the tenant's off-switch (0094)."
    ),
    ("notifications", "dedupe_key"): (
        "idempotency: one notice per studio per subject (0013). Not a file."
    ),
    ("user_notifications", "dedupe_key"): (
        "idempotency: one notice per PERSON per subject (0099). Not a file."
    ),
    ("spot_suggestion_dismissals", "key"): (
        "the identity of a dismissed suggestion, so it is not offered again. Not a file."
    ),
    ("support_tickets", "path"): (
        "the screen the person was on when they wrote to us. A route, not an object key."
    ),
    ("equipment_models", "image_path"): (
        "a real object, in the CATALOG bucket, and swept by the OTHER half of "
        "`storage_sweep` (#131) with a DIRECT column read: `equipment_models` is "
        "reference data with no RLS (`relrowsecurity = f`), so that half needs "
        "neither this view nor a platform definer. Unioning it here would make "
        "each half denounce the other's files as orphans."
    ),
    ("equipment_models", "model_source_path"): (
        "a real object in the CATALOG bucket — the 3D model's source as the panel "
        "stored it (#273) — swept by the same catalog half as `image_path`, through "
        "`storage_sweep.CATALOG_OBJECT_COLUMNS`, for the same reason: reference "
        "data with no RLS, read directly. A ghost of it is `catalog_model_ghost`."
    ),
    ("equipment_models", "model_path"): (
        "a real object in the CATALOG bucket — the worker's optimised derivative "
        "(#273), the one the product serves — swept by the catalog half beside "
        "`image_path` and `model_source_path`, and named with its column on the "
        "ghost line so the remedy is the right one of two."
    ),
    ("flight_import_jobs", "object_key"): (
        "a real object, and EPHEMERAL on purpose: the DJI `.txt` ADR-026 says is "
        "never kept. `is_ephemeral_key` resolves it by key prefix BEFORE the "
        "cross and `storage_sweep` deletes it after `KIND_FLIGHT_LOG`'s lifetime. "
        "Unioning it would move it into the cross and the sweep would stop "
        "deleting it."
    ),
    ("media_items", "object_key"): (
        "a real object, in the MEDIA bucket (ADR-060, #383), swept by the THIRD half "
        "of `storage_sweep` through `app_platform_media_objects()`. Not in "
        "`stored_objects` on purpose: that view is the DOCUMENTS bucket's, and its half "
        "would denounce every photo of the library as a ghost."
    ),
    ("media_items", "poster_key"): (
        "the client-drawn poster of a media original, in the MEDIA bucket beside it; "
        "the same third half crosses it (`kind = media_poster`)."
    ),
    ("media_uploads", "object_key"): (
        "the object a client may have half-uploaded under an open RESERVATION, in the "
        "MEDIA bucket. Not a ghost while it is missing (the upload may not have begun); "
        "freed with its reservation by `app_platform_expire_media_uploads()`, the one "
        "ephemeral of that bucket."
    ),
    ("history_export_jobs", "object_key"): (
        "a real object, and EPHEMERAL for the other reason: the logbook archive "
        "is a derivative that can be composed again. Same mechanism as the DJI "
        "record, longer clock (`KIND_HISTORY_EXPORT`)."
    ),
}


@pytest_asyncio.fixture
async def owner_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    yield engine
    await engine.dispose()


async def _view_definition(conn) -> str:
    row = await conn.execute(
        text("SELECT definition FROM pg_views WHERE viewname = 'stored_objects'")
    )
    definition = row.scalar_one_or_none()
    if definition is None:  # pragma: no cover - environment guard
        pytest.skip("stored_objects is not there: run `alembic upgrade head`")
    return definition


async def _suspects(conn) -> list[tuple[str, str]]:
    rows = await conn.execute(text(_SUSPECT % {"k": "'%\\_key'", "p": "'%\\_path'"}))
    return [(t, c) for t, c in rows.all()]


async def test_every_object_key_column_is_swept_or_written_down(owner_engine):
    """The walk. A column that is neither in the view nor in the register fails."""
    async with owner_engine.connect() as conn:
        definition = await _view_definition(conn)
        suspects = await _suspects(conn)

    assert suspects, "the walk found no candidate column at all: its query has stopped working"

    unaccounted: list[str] = []
    for table, column in suspects:
        if (table, column) in NOT_A_SWEPT_OBJECT:
            continue
        # In the view, and read off the TABLE it belongs to: a definition that
        # merely mentions the word somewhere else is not coverage.
        if column in definition and table in definition:
            continue
        unaccounted.append(f"{table}.{column}")

    assert not unaccounted, (
        "these columns could hold an object key and nothing sweeps them: "
        f"{', '.join(unaccounted)}. Either union them into `stored_objects` (a "
        "migration) or add them to NOT_A_SWEPT_OBJECT saying what they really "
        "are. An object no cross can see is an orphan nobody can ever name — "
        "which is exactly what `spot_photos.display_key` was until 0125."
    )


async def test_the_derived_photo_of_a_spot_is_in_the_view(owner_engine):
    """The one the register used to be missing, named so a revert is loud.

    `display_key` is the reduced 1600 px WebP of a community photo (0035). It is
    the case that proves the walk above is not vacuous, so it is also asserted by
    name: a revert of 0125 has to fail on something that says what it broke.
    """
    async with owner_engine.connect() as conn:
        definition = await _view_definition(conn)
    assert "display_key" in definition, (
        "stored_objects does not union spot_photos.display_key: the derived photo "
        "of a spot is invisible to every sweep again, and the only thing left "
        "that can name that orphan is one log line in `delete_photo`."
    )


async def test_the_view_reads_as_its_INVOKER_and_not_as_its_owner(owner_engine):
    """The premise four other files reason from, checked where it is used.

    Without `security_invoker` the view runs with the VIEW OWNER's permissions
    and the view owner's RLS policies, so the application role reads whatever the
    owner can read. Measured on 2026-09-12, before 0125 restored it: as
    `aerset_app` with a tenant context set, `stored_objects` answered **20 rows
    across 3 tenants** where `documents` answered **8 across 1** — another
    studio's document keys, through a view the app role is granted.
    """
    async with owner_engine.connect() as conn:
        options = await conn.execute(
            text("SELECT reloptions FROM pg_class WHERE relname = 'stored_objects'")
        )
        reloptions = list(options.scalar() or ())

    assert "security_invoker=true" in reloptions, (
        f"stored_objects is not security_invoker (reloptions={reloptions!r}). It "
        "then reads with its OWNER's permissions and the OWNER's policies, so the "
        "app role inherits whatever the owner can see. Four places already argue "
        "from this option without checking it — test_definer_under_force.py, "
        "test_reference_data_is_read_only.py, test_platform_cross_tenant.py and "
        "storage_sweep.py — so losing it silently is how it went missing from "
        "0116 to 0125. Restore it with `WITH (security_invoker = true)`: a bare "
        "`CREATE OR REPLACE VIEW` RESETS reloptions."
    )


async def test_the_registry_only_holds_columns_that_still_exist(owner_engine):
    """A register entry that protects nothing has to be deleted, not inherited."""
    async with owner_engine.connect() as conn:
        suspects = set(await _suspects(conn))

    stale = sorted(f"{t}.{c}" for t, c in NOT_A_SWEPT_OBJECT if (t, c) not in suspects)
    assert not stale, (
        f"NOT_A_SWEPT_OBJECT still excuses columns that no longer exist: {stale}. "
        "Delete the entries — a register nobody prunes stops describing the schema "
        "and starts hiding the next column that matches one of those names."
    )


async def test_every_reason_says_what_the_column_IS():
    """A reason is the entry's whole value, so it cannot be a shrug."""
    for (table, column), reason in NOT_A_SWEPT_OBJECT.items():
        assert len(reason) > 40, f"{table}.{column} has no real reason written: {reason!r}"
