# SPDX-License-Identifier: AGPL-3.0-or-later
"""A shoot says whether it needs a mobile network, and the pilot notes what there was.

Revision ID: 0145
Revises: 0144

Issue #305, phase 1 of the mobile-coverage study (#291,
`docs/decisiones/cobertura-movil-dossier.md` §9). Phase 1 carries NO third-party
data: the shoot links to the ministry's official map, and these three columns
are the only thing the product stores. Phase 2 (ingesting the ministry's raster)
waits for the reuse request of §10 and is not here.

## The three columns, on `shoots` and nowhere else

- **`connectivity_needs text[] NOT NULL DEFAULT '{}'`** — what the crew needs a
  network FOR at the pilot's point: RTK over the network, a live stream,
  telemetry, downloads in the field. Empty is the ordinary state and means «not
  said», which is why it is not nullable: two spellings of «nothing» (`NULL` and
  `{}`) are how two screens come to disagree. It changes only WHAT the shoot
  reminds the pilot of; it is never an input of the permit engine, never a layer
  of the traffic light (#278) and never a gate (dossier §7.4: a lack of signal is
  not a legal reason not to fly, and a mandatory layer would leave every shoot
  outside the covered area stuck for ever).
- **`mobile_coverage_observed text NULL`** — after the shoot, what the pilot found:
  `present`, `intermittent` or `absent`. `NULL` = not noted.
- **`mobile_coverage_note text NULL`** — a free note (operator, 4G/5G, where). At most
  500 characters, which is the width of the form field and not a measurement.

## The CHECKs are the backstop, the route is the door

The vocabulary lives in `aerset_domain/mobile_coverage.py` and the route
validates against it first, with a readable 422. These constraints are what
stops any other writer — a script, a future import, the owner role by hand —
from storing a need nobody can paint. They are written here as literals because
a migration never imports the domain (it would re-run with whatever the domain
says on the day it is replayed); `test_mobile_coverage.py` crosses the two.

`connectivity_needs <@ ARRAY[...]` alone would let a `NULL` ELEMENT through —
containment compares elements with `=`, so `ARRAY[NULL]` is not «contained» and
fails, but that is an accident of the operator and not a rule anybody wrote —
so `array_position(…, NULL) IS NULL` says it out loud. Duplicates are not
refused here (a CHECK cannot run a subquery); the route folds them into the
canonical order before writing.

## Privacy: tenant data, and it stays there (dossier §10, decision 5 PENDING)

The note is the pilot's account of a third party's network at a place, i.e.
tenant data under the table's `FORCE`d policy, exactly as isolated as `notes`.
**It is never aggregated nor shown outside the studio**: turning it into
community data (the `spots` class) is the owner's pending decision 5 of the
dossier, and nothing in this migration or in the code prepares it. No
`app_platform_*` function returns `SETOF shoots` (measured: none does), so the
panel cannot read it either.

## Grants: measured, not widened

`aerset_app` holds `SELECT, INSERT, UPDATE, DELETE` on `shoots` as TABLE-level
privileges and `aerset_agent` holds `SELECT` the same way (0129), so both reach
a column added later — the assistant can read what a shoot needs, like every
other field of it, and still cannot write. `apps/api/tests/test_shoot_connectivity.py`
reads the column privileges back rather than trusting this paragraph.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0145"
down_revision = "0144"
branch_labels = None
depends_on = None

#: The literal vocabularies. Crossed with `aerset_domain.mobile_coverage` by a
#: test; never imported from it (see the header).
_NEEDS = ("network_rtk", "live_stream", "telemetry", "field_downloads")
_OBSERVED = ("present", "intermittent", "absent")
_NOTE_MAX_CHARS = 500


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    op.add_column(
        "shoots",
        sa.Column(
            "connectivity_needs",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
            comment=(
                "What the crew needs a mobile network for at the pilot's point "
                "(issue #305). Empty = not said. Informational only: never an "
                "engine input, never a gate."
            ),
        ),
    )
    op.add_column(
        "shoots",
        sa.Column(
            "mobile_coverage_observed",
            sa.Text(),
            nullable=True,
            comment="After the shoot, the network the pilot found. NULL = not noted.",
        ),
    )
    op.add_column(
        "shoots",
        sa.Column(
            "mobile_coverage_note",
            sa.Text(),
            nullable=True,
            comment=(
                "The pilot's private note on the coverage found (issue #305). Tenant "
                "data: never aggregated nor shared (dossier #291, decision 5 pending)."
            ),
        ),
    )
    op.create_check_constraint(
        "ck_shoots_connectivity_needs",
        "shoots",
        f"connectivity_needs <@ ARRAY[{_quoted(_NEEDS)}]::text[] "
        "AND array_position(connectivity_needs, NULL) IS NULL",
    )
    op.create_check_constraint(
        "ck_shoots_mobile_coverage_observed",
        "shoots",
        f"mobile_coverage_observed IS NULL OR mobile_coverage_observed IN ({_quoted(_OBSERVED)})",
    )
    op.create_check_constraint(
        "ck_shoots_mobile_coverage_note",
        "shoots",
        "mobile_coverage_note IS NULL "
        f"OR char_length(mobile_coverage_note) BETWEEN 1 AND {_NOTE_MAX_CHARS}",
    )


def downgrade() -> None:
    # The notes go with the columns. They are the pilots' own data, so on a
    # database where somebody wrote them this is a real loss — the same trade
    # every `drop_column` downgrade in this directory makes, written down so it
    # is a decision and not a surprise.
    op.drop_constraint("ck_shoots_mobile_coverage_note", "shoots", type_="check")
    op.drop_constraint("ck_shoots_mobile_coverage_observed", "shoots", type_="check")
    op.drop_constraint("ck_shoots_connectivity_needs", "shoots", type_="check")
    op.drop_column("shoots", "mobile_coverage_note")
    op.drop_column("shoots", "mobile_coverage_observed")
    op.drop_column("shoots", "connectivity_needs")
