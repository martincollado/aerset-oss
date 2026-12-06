# SPDX-License-Identifier: AGPL-3.0-or-later
"""An application freezes the advert's PUBLIC facts, so a closed one keeps its context.

Issue **#231**, the half F2 left open in writing. `/studio/bolsa/candidaturas`
says it in its own header: *«una candidatura a un anuncio ya cerrado se queda sin
contexto — la fila dice "este anuncio ya no está publicado" — y cerrarlo de verdad
es congelar los hechos públicos del anuncio en la candidatura (una columna, o sea
migración) o ensanchar la política de lectura para quien se postuló (otra
migración). Ninguna de las dos es decisión de una pantalla.»*

## The gap, mechanically

An application is read by its AUTHOR — that is the `OR` half of
`job_applications_read` (0093) — but a posting is readable only while it is
`published`, or by the studio that owns it (`job_postings_read`). Accepting
somebody marks the advert `filled`, so **the person who was just accepted stops
being able to read the advert they applied to**, and so does everybody else on
that advert. The row survives; its context does not.

## FREEZE, and not a wider read policy

Widening `job_postings_read` to «whoever applied, for ever» was the other exit
and it is the wrong one. What the product owes a candidate is **what they saw
when they applied**, not a live read of a row that goes on existing. Today a
published advert cannot be edited (`job_postings_edicion` plus
`NO_EDITING_ONCE_PUBLISHED`, and a `PATCH` on a published one is a 409), so the
two would coincide in practice — which is precisely why the principle has to be
the thing that decides rather than the current behaviour: the day editing a
published advert becomes possible, a widened policy would quietly start showing
people something other than what they answered.

It is also the symmetry the feature already has in the other direction. The
candidate's projection is frozen at apply time so that the offerer sees what was
SENT that day rather than what the candidate's documents say now (dossier §2.5).
This is the same rule applied to the other side of the same row.

## The column, and why `jsonb`

**Measured against how the screen reads it**: `/studio/bolsa/candidaturas` paints
the advert as a block — the date as the row's heading, the region and the
workload underneath, the requirements as tags — and nothing sorts, filters,
groups or joins by any of it. That is the same shape as `job_applications.profile`
right beside it, as `spots.classification` and as `usage_events.unit_prices`, and
this file's own header wrote the rule for it: *frozen detail nobody sorts or
filters by*. Eight columns would buy an index nobody would use and would make
«exactly the board's fields and not one more» a rule spread over eight `ALTER`s.

## NULLABLE, and the `NULL` is a fact

**The existing rows have no facts to freeze and this migration invents none.**
`job_applications` is `FORCE`d and this runs as the owner, so a backfill would be
the trap this file has recorded thirteen times — but that is not why there is no
backfill. There is no backfill because **there is nothing true to write**: the
advert's facts today are not the advert's facts on the day somebody applied, and
copying today's would be manufacturing a snapshot that was never taken. Rule 0066
in one line: what is stored is not reclassified.

So the column is nullable with no server default, and `NULL` reads as «this row
predates 0104». The screen keeps answering «este anuncio ya no está publicado»
for those, which is exactly what it answered before — no regression, no
invention.

Corollary, and it is the reason this migration contains no `UPDATE` at all:
**the `FORCE` trap does not apply here, and saying so is better than leaving it
implicit.** There is no repair, so there is nothing that could match zero rows
and finish green. The one place it WOULD have applied is the read-back below,
which is a catalogue query (`information_schema`, `pg_constraint`) and does not
go through RLS.

## The row stays IMMUTABLE, which is what makes «frozen» a fact

0093 did `REVOKE UPDATE, DELETE ON job_applications FROM aerset_app`, so the
application role cannot rewrite this column after the insert by any path. Nothing
here gives it back. A frozen fact that the freezer can edit is a cache.

## RLS: the write, checked rather than assumed

`job_applications_insert` is `created_by = app_current_user() AND EXISTS (…the
posting is published…)`. **RLS is per ROW**, so a new column needs no policy of
its own and none is added — adding one would be a second, narrower statement of
the same frontier. What DOES have column granularity is the `GRANT`: PostgreSQL
can scope `INSERT` to a column list, and 0026's `ALTER DEFAULT PRIVILEGES` grants
it at table level, which covers columns added later. That is read back below
rather than trusted, because it is exactly the kind of thing that is true until
somebody scopes a grant and then fails silently at the next insert.

## Retention: no new deadline, and that is a decision

The ninety-day rule that EMPTIES a `jsonb` is the REVEAL's (owner decision 4),
and what it protects is a pin, access notes and both sides' contact details — the
most sensitive thing this feature stores and the one with the shortest useful
life. **These are public board facts about a shoot that has already happened.**
Every pilot with a session could read them while the advert was up; expiring them
would cost the candidate their context back and protect nobody.

So they live exactly as long as the row that carries them, which already has its
deadlines: thirty days after a withdrawal, three hundred and sixty five after the
posting finishes, and the cascade of a deleted posting takes them with it.
`app_platform_job_board_purge` is not touched, and
`apps/worker/tests/test_job_board_sweep.py` pins that the purge does not empty
this column — so the absence of a rule is a decision something checks rather than
an omission nobody wrote down.

## «Not one field more», as a CHECK and not as a habit

The public facts are `job_board.POSTING_PUBLIC_FACTS`, which is the field list of
a board card: date, region, workload, day/night, operation type, ceiling,
description and the requested slots. What must never arrive is what the snapshot
deliberately never had — the pin, the place name, the access notes and the exact
window (owner decisions 1 and 2; those columns do not exist on `job_postings` at
all) — plus `source_shoot_id`, which the API serves only to the offering studio
and which the dossier files under «nunca».

A route builds this object, and a route is where a `**row` gets written one
tired afternoon. `ck_job_applications_posting_facts_are_public` makes the rule a
property of the rows: no snapshot may carry any of those seven keys at the top
level. Added VALIDATED — the table is small and the constraint is true of
everything in it (there is nothing in this column yet, anywhere) — so
`NOT_VALIDATED_WITH_REASON` in `test_validated_constraints.py` stays empty.

**Three-valued logic, deliberately**: `posting_facts IS NULL OR NOT (… ?| …)`.
A `CHECK` only rejects FALSE, so writing just the `NOT (…)` half would let every
`NULL` through by accident rather than by decision — the trap 0094 paid for with
a probe that refused to go red.

## Down

Drops the constraint and the column. It is a real loss of data and it is the
honest `down`: the facts frozen while this was applied are not derivable from
anything else, which is the whole reason the column exists. Nothing outside this
column reads it, so nothing else has to be undone.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0104"
down_revision = "0103"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: The role the API runs as. Written out rather than read from a setting: a
#: migration is a photograph of the schema on a date, and deriving this would
#: make what it did depend on what the environment says today. Same as 0098,
#: 0100 and 0102.
_APP_ROLE = "aerset_app"

_TABLE = "job_applications"
_COLUMN = "posting_facts"
_CHECK = "ck_job_applications_posting_facts_are_public"

#: Keys a snapshot may never carry. A COPY of
#: `job_board.POSTING_FACTS_FORBIDDEN_KEYS` — a migration does not import from
#: the domain, which is the same reason 0093 spells out the nineteen regions and
#: 0090 mirrors `normalize_eas_class` in SQL — and the two are crossed by
#: `packages/shared-domain/tests/test_job_board_frozen_facts.py`.
#:
#: The first six name columns `job_postings` does not have and must never gain;
#: the seventh is the internal identifier the API serves only to the offerer.
_FORBIDDEN_KEYS = (
    "lat",
    "lon",
    "place_name",
    "access_notes",
    "start_time",
    "end_time",
    "source_shoot_id",
)


def _forbidden_array() -> str:
    return ", ".join(f"'{key}'" for key in _FORBIDDEN_KEYS)


def upgrade() -> None:
    op.add_column(
        _TABLE,
        # Nullable and with NO server default. `'{}'::jsonb` would have made
        # «nobody froze anything» and «the advert had nothing public» the same
        # object, which is the distinction `revealed_purged_at` exists for one
        # table over.
        sa.Column(_COLUMN, JSONB, nullable=True),
        schema=None,
    )
    op.execute(
        f"""
        ALTER TABLE {_TABLE}
          ADD CONSTRAINT {_CHECK}
          CHECK (
            {_COLUMN} IS NULL
            OR NOT ({_COLUMN} ?| ARRAY[{_forbidden_array()}]::text[])
          )
        """
    )

    conn = op.get_bind()

    # ---------------------------------------------------------------- read-back
    # Three catalogue reads, because each answers a different question and a
    # migration that only checks it did not raise checks nothing (0095, 0098).
    # None of them goes through RLS: `information_schema` and `pg_constraint` are
    # catalogues, so the `FORCE` on this table is irrelevant here — which is also
    # why this file contains no `set_config('app.platform', …)`.
    nullable = conn.execute(
        sa.text(
            "SELECT is_nullable FROM information_schema.columns "
            "WHERE table_name = :t AND column_name = :c"
        ),
        {"t": _TABLE, "c": _COLUMN},
    ).scalar_one()
    if nullable != "YES":
        raise RuntimeError(
            f"{_TABLE}.{_COLUMN} came out NOT NULL. Existing rows have no facts to "
            "freeze and this migration invents none (rule 0066)."
        )

    validated = conn.execute(
        sa.text("SELECT convalidated FROM pg_constraint WHERE conname = :n"),
        {"n": _CHECK},
    ).scalar_one()
    if not validated:
        raise RuntimeError(
            f"{_CHECK} is NOT VALID. `test_validated_constraints.py` keeps that list "
            "empty, and an unvalidated CHECK is an assertion about rows nobody read."
        )

    # The write privilege on the NEW column. 0026's default grants `INSERT` at
    # table level, which covers a column added later — but a table-level grant
    # and a column-scoped one are indistinguishable from the outside until
    # somebody inserts, and then the failure is a 500 on a form that was just
    # filled in. `has_column_privilege` is the only thing that answers it.
    may_write = conn.execute(
        sa.text("SELECT has_column_privilege(:r, :t, :c, 'INSERT')"),
        {"r": _APP_ROLE, "t": _TABLE, "c": _COLUMN},
    ).scalar_one()
    if not may_write:
        raise RuntimeError(
            f"{_APP_ROLE} cannot INSERT {_TABLE}.{_COLUMN}. The RLS policy is per ROW "
            "and needs nothing new; the GRANT is per COLUMN and evidently does."
        )

    # And the half that must NOT have changed: the row stays immutable. 0093
    # revoked UPDATE precisely so a frozen snapshot cannot be rewritten by the
    # thing that froze it.
    may_update = conn.execute(
        sa.text("SELECT has_column_privilege(:r, :t, :c, 'UPDATE')"),
        {"r": _APP_ROLE, "t": _TABLE, "c": _COLUMN},
    ).scalar_one()
    if may_update:
        raise RuntimeError(
            f"{_APP_ROLE} can UPDATE {_TABLE}.{_COLUMN}. The application row is "
            "immutable (0093) and a frozen fact its writer can edit is a cache."
        )

    print(
        f"0104 · {_TABLE}.{_COLUMN}: nullable, {_CHECK} validated, "
        f"{_APP_ROLE} may INSERT and may not UPDATE."
    )


def downgrade() -> None:
    op.execute(f"ALTER TABLE {_TABLE} DROP CONSTRAINT IF EXISTS {_CHECK}")
    op.drop_column(_TABLE, _COLUMN)
