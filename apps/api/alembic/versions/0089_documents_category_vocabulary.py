# SPDX-License-Identifier: AGPL-3.0-or-later
"""`documents.category` gets the `CHECK` its sibling `kind` has had since 0066.

Review **#167**, finding 1 of wave 35b. Migration 0012 created the column as a
bare `varchar(30)` and 0066 constrained only `kind`, so for two years the FOLDER
a paper is filed under has taken any string PostgreSQL could fit in thirty
characters. `_validate_slot` (`routes/documents.py`) is the front door and it
refuses an unknown folder on upload — which is why this stayed inert — so the
only way in is a write that does not go through it.

**And one got in.** `scripts/rls_query_audit.py` seeded a row under `OPERATOR`,
a folder this product does not have, and `/studio/documentos` matched its groups
with `d.category === key`: the paper was not drawn, not downloadable, not
deletable, **and nothing errored anywhere**. Measured on 2026-08-14 against the
local database: `GET /v1/documents` answered 8 and the screen painted 7. The
audit script was fixed in `bd97c6a` and the row is gone; what is left is the
column that accepted it.

## What this migration counts, and why the count needs a switch

`documents` is `FORCE ROW LEVEL SECURITY` (0021) and this migration runs as the
OWNER, which `FORCE` binds too. Measured on 2026-08-14 with a
`NOSUPERUSER NOBYPASSRLS` role that is a member of the owner — the shape
production has, and the only one that shows this, because the local owner is a
superuser and ignores RLS entirely:

    count(*) FROM documents, no switch   →  0   (there are 6)
    count(*) FROM documents, switch on   →  6

So a naive count would report «no rows at all» on the exact table where there are
some, and this migration would print a reassuring zero it never looked at. The
door is the one 0052 built: `app.platform` on, the policy scoped `TO` the owner
(`documents_platform_select`), and off again. `FORCE` is **not** lifted (0076,
0086 do that) because nothing here writes a row: only DDL touches the table, and
DDL does not go through RLS.

## The numbers are PRINTED, because the deployment log is where somebody looks

Local, 2026-08-14: **6 rows, 5 `PILOT`, 1 `FLIGHT_PERMIT`, 0 outside the
vocabulary**. Staging and production cannot be read from here, and that is said
rather than guessed: this migration prints its own three numbers wherever it
runs, so the production count is verified **when it is deployed**, in the Job's
log, by the only thing that can see that database.

## A row that violates it FAILS the migration, and does not get reclassified

0066 wrote the criterion for its sibling column and it holds word for word here:
what is already filed is not reclassified by a script, because guessing a folder
from a title or from what the OCR thought propagates a filing error into a
paperwork verdict. So the choice is not between «widen the constraint» and
«rewrite the rows» — it is to **stop and name the rows**, which is the signal
that somebody has to go and ask the person holding the paper.

That is deliberately harsher than 0087, which leaves its constraint `NOT VALID`
when a row disagrees. The difference is the size of the vocabulary: two folders
and one front door that has always refused everything else, so a violating row is
not a plausible legacy value, it is a write nobody has explained.

The consequence is written down rather than discovered: the migration `Job` is an
ArgoCD PreSync hook, so failing here jams the deployment. That is the point. The
alternative is a deployment that goes green with a paper filed where no screen
can reach it, which is the state this closes.

## `NOT VALID` then `VALIDATE`, in the same migration, and the belt is the DDL

`ADD CONSTRAINT` validated takes an `ACCESS EXCLUSIVE` **while it counts every
row**; `NOT VALID` takes it only to write the catalog entry, and
`VALIDATE CONSTRAINT` afterwards takes a `SHARE UPDATE EXCLUSIVE`, which blocks
neither reads nor ordinary writes. Same shape as 0066 + 0070, done in one go
because the counting says it can be.

And the split is what makes the count above unable to lie in the dangerous
direction: `VALIDATE CONSTRAINT` is DDL, so it does **not** go through RLS and
sees rows the `SELECT` may have hidden. If the switch were ever forgotten, the
zero would be wrong and the validation would fail loudly — never a constraint
declared valid over rows nobody checked. Same belt as the `NOT NULL` of 0076.

`test_validated_constraints.py` (#174) keeps `NOT_VALIDATED_WITH_REASON` empty:
this constraint ends up validated or this migration does not apply.

Revision ID: 0089
Revises: 0088
Create Date: 2026-08-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0089"
down_revision = "0088"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_CHECK = "ck_documents_category"

#: A LITERAL copy of `aerset_domain.enums.DocumentCategory`, written out here
#: on purpose. A migration is a photograph of the schema on a date and must not
#: import the domain: retiring a folder tomorrow would rewrite what this
#: migration said today. Same discipline as 0066's `KINDS`, 0087's `_STATUSES`
#: and 0084's `_VOCABULARIO`.
#:
#: The price of freezing it is real and is where the next person will trip: a
#: THIRD folder added to `DocumentCategory` without a migration is refused by
#: this `CHECK`, so every upload into it comes back as an `IntegrityError`, i.e.
#: a 500. That is caught before it ships by
#: `apps/api/tests/test_document_category_check.py`, which writes one row per
#: value of the enum and therefore goes red the moment the enum outgrows this
#: tuple. Same shape as `test_document_kinds.py` for the sibling column.
_CATEGORIES = ("PILOT", "FLIGHT_PERMIT")

_CONDITION = "category IN (" + ", ".join(f"'{c}'" for c in _CATEGORIES) + ")"

#: How many offending rows to name in the failure. Enough to act on, few enough
#: that the message stays readable in a Job's log.
_MAX_NAMED = 20


def upgrade() -> None:
    conn = op.get_bind()

    # The switch of 0052. Without it every count below is what RLS lets the
    # owner see, which with no context is zero — and a zero here reads as
    # «nothing to check» on a table that always has something.
    conn.execute(sa.text("SELECT set_config('app.platform', 'on', true)"))
    total = conn.execute(sa.text("SELECT count(*) FROM documents")).scalar_one()
    by_category = conn.execute(
        sa.text("SELECT category, count(*) FROM documents GROUP BY category ORDER BY 1")
    ).all()
    offenders = conn.execute(
        sa.text(
            f"SELECT id, category FROM documents WHERE NOT ({_CONDITION}) "
            f"ORDER BY created_at LIMIT {_MAX_NAMED + 1}"
        )
    ).all()
    outside = conn.execute(
        sa.text(f"SELECT count(*) FROM documents WHERE NOT ({_CONDITION})")
    ).scalar_one()
    conn.execute(sa.text("SELECT set_config('app.platform', '', true)"))

    breakdown = ", ".join(f"{name}={n}" for name, n in by_category) or "no rows"
    print(
        f"0089: documents.category — {total} rows ({breakdown}); {outside} outside the vocabulary."
    )

    if outside:
        named = "; ".join(f"{row[0]} → {row[1]!r}" for row in offenders[:_MAX_NAMED])
        and_more = "" if outside <= _MAX_NAMED else f" (and {outside - _MAX_NAMED} more)"
        raise RuntimeError(
            f"0089: {outside} document(s) filed under a folder that does not exist: "
            f"{named}{and_more}. This migration does NOT reclassify them — guessing the "
            "folder from the title or from what the OCR read propagates a filing error "
            "into a paperwork verdict (0066's criterion). Ask whoever holds the paper, "
            "one row at a time, and deploy again."
        )

    op.execute(f"ALTER TABLE documents ADD CONSTRAINT {_CHECK} CHECK ({_CONDITION}) NOT VALID")
    # DDL, so it does not go through RLS: this sees every row, including any the
    # SELECT above could not. A count that lied fails here instead of leaving a
    # constraint declared valid over rows nobody looked at.
    op.execute(f"ALTER TABLE documents VALIDATE CONSTRAINT {_CHECK}")
    print(f"0089: {_CHECK} added and VALIDATED over {total} rows.")


def downgrade() -> None:
    op.execute(f"ALTER TABLE documents DROP CONSTRAINT IF EXISTS {_CHECK}")
