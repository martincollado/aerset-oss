# SPDX-License-Identifier: AGPL-3.0-or-later
"""The release year gets a source OF ITS OWN, because a spec sheet has none.

Revision ID: 0137
Revises: 0136

`equipment_models` has carried `year_released` since 0057 and it has been NULL
on every row of production ever since — 70 out of 70, measured 2026-09-22. That
is not neglect and it is not a gap somebody forgot to fill: it is the rule of
this catalogue working exactly as written, and the rule is in `CLAUDE.md`:

    A catalog row may only carry what its own `source_url` page says […] There
    is one source column per row, so a weight from the maker's spec sheet next
    to a year from a press release leaves half the row unbacked while looking
    backed — hence `year_released` is NULL on all 30 rows migration 0057 seeds.

And issue #134 measured the other half: re-reading all 25 readable sources,
`year_released` came back NO_PUBLICADO **25 times out of 25**. A spec sheet
publishes weights, endurance, speeds and IP ratings. It does not publish when
the thing went on sale. That datum lives in an announcement, a newsroom entry or
a press release — a DIFFERENT page from the one that backs the rest of the row.

So the fix is not to go and fill a column: it is to give that one field a source
of its own, which is what the rule was already pointing at. Owner's call
(2026-09-22): «a todo le falta año… eso digo yo que se puede conseguir online
también». It can, and now it can be cited.

## Why a column and not a note

`notes` is prose. A source has to be checkable by something other than a person
reading carefully, and the panel has to be able to refuse a year that arrives
without one. A column is what a `CHECK` can see.

## The CHECK is validated, and what it does to an unsourced year

`ck_equipment_models_year_needs_a_source`: a row may not carry a year without
the page that says so. Before adding it, any year with no source is CLEARED,
and every one is printed with its brand and model.

That clearing is not this migration inventing or destroying data — it is the
catalogue's own rule applied to a value that was never backed. An unsourced year
is a claim nobody can check, and this table feeds a product that says out loud
that every figure carries its source and its date. Removing it is strictly
honest; leaving it would be the migration declaring a constraint true of rows
that violate it.

Measured before writing this, so the number is not a guess:

- **production: 0 rows to clear** — all 70 years are NULL.
- **stg: 0** — same.
- **local: 1** — `DJI Mavic 3 Pro`, year 2023, source `https://www.dji.com/…`
  which is the SPEC sheet and does not publish a year. Exactly the case the
  constraint exists to stop.

The migration prints its three numbers wherever it runs, so the production
figure is verified in the Job's log at deploy time rather than asserted here.
"""

import sqlalchemy as sa
from alembic import op

revision = "0137"
down_revision = "0136"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()

    op.add_column(
        "equipment_models",
        sa.Column(
            "year_source_url",
            sa.Text(),
            nullable=True,
            comment=(
                "The page that states the release year. A SECOND source on purpose: "
                "`source_url` backs the specifications and a spec sheet does not "
                "publish a year (issue #134: NO_PUBLICADO 25/25)."
            ),
        ),
    )

    total = conn.execute(sa.text("SELECT count(*) FROM equipment_models")).scalar_one()
    with_year = conn.execute(
        sa.text("SELECT count(*) FROM equipment_models WHERE year_released IS NOT NULL")
    ).scalar_one()

    # Cleared one by one and NAMED. A count alone would leave whoever reads the
    # deployment log unable to tell which claim disappeared.
    unsourced = conn.execute(
        sa.text(
            "SELECT id, brand, model, year_released FROM equipment_models "
            "WHERE year_released IS NOT NULL AND year_source_url IS NULL "
            "ORDER BY brand, model"
        )
    ).all()
    for row in unsourced:
        print(
            f"0137: se retira el año {row.year_released} de «{row.brand} {row.model}»: "
            "no lo respalda ninguna página (la del catálogo es la hoja de "
            "especificaciones, que no publica el año)."
        )
    if unsourced:
        conn.execute(
            sa.text(
                "UPDATE equipment_models SET year_released = NULL "
                "WHERE year_released IS NOT NULL AND year_source_url IS NULL"
            )
        )

    print(f"0137: {total} fichas, {with_year} llevaban año, {len(unsourced)} sin fuente retirados.")

    # `NOT VALID` first and `VALIDATE` right after, the shape of 0089: the first
    # takes an ACCESS EXCLUSIVE only to write the catalogue, and the second takes
    # a SHARE UPDATE EXCLUSIVE, which blocks neither reads nor ordinary writes.
    # And `VALIDATE` is DDL, so it does NOT go through RLS and sees rows a
    # SELECT could have hidden — a constraint declared valid over rows nobody
    # looked at is the failure this split exists to prevent.
    op.execute(
        "ALTER TABLE equipment_models ADD CONSTRAINT ck_equipment_models_year_needs_a_source "
        "CHECK (year_released IS NULL OR year_source_url IS NOT NULL) NOT VALID"
    )
    op.execute(
        "ALTER TABLE equipment_models VALIDATE CONSTRAINT ck_equipment_models_year_needs_a_source"
    )


def downgrade() -> None:
    # The years go with the column, and that is the honest direction: without it
    # they are unbacked again, which is the state this migration exists to end.
    op.execute(
        "ALTER TABLE equipment_models DROP CONSTRAINT IF EXISTS "
        "ck_equipment_models_year_needs_a_source"
    )
    op.drop_column("equipment_models", "year_source_url")
