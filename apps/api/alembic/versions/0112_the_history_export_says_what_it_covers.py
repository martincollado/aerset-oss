# SPDX-License-Identifier: AGPL-3.0-or-later
"""The history export says WHAT it covers: a format and three filters on the queue row.

Revision ID: 0112
Revises: 0111

Issue #241, phase 3. Until now `history_export_jobs` (0110) held one kind of
request — «the whole book, as a ZIP» — so the row needed nothing but a studio and
an author. This phase adds the second one: the same book as a **PDF**, and either
of them narrowed by dates, by pilot and by aircraft.

## Why the request is on the ROW and not in the URL of a re-read

The worker claims a job and composes it minutes later, in another process. If the
filters were not written down, the only thing the job could compose is «whatever
matches now» — and the book moves: a flight imported between the request and the
claim would silently join an export somebody asked for with a closed range. What
is stored is what was ASKED, so the archive is reproducible from its own row and
the download's file name can be derived from it without asking the book again.

## The range stored is the RESOLVED one, and that is deliberate

`routes/flight_export.py` already counts the flights that match before it queues
anything (an empty export is a refusal, not an empty file). That count is a
`min(flown_on)`/`max(flown_on)` away from the real span, so the route stores the
span it measured rather than the possibly-empty request: asking for «everything»
writes the book's own first and last day. Two things fall out of it — the PDF's
cover prints a range that is true rather than «(sin límite)», and
`libro-de-vuelo-<from>-<to>.pdf` is named from two columns instead of from a
second query that could answer differently a minute later.

## The aircraft is a foreign key and it CASCADES

`flights.equipment_id` is `ON DELETE RESTRICT`, so an aircraft with flights
cannot be deleted at all and this case is nearly unreachable. Written as a
cascade for the one path that reaches it — an aircraft that never flew, filtered
on and then removed — because the alternative (`SET NULL`) turns a request for
one aircraft into a request for the whole book, i.e. an export that quietly
covers more than it was asked to. Losing a seven-day job row is recoverable by
asking again; handing somebody a wider book than they asked for is not visible at
all.

## The pilot is a NAME, because that is what a flight carries

`flights.pilot_name` is free text (`String(200)`) and not a crew foreign key: a
flight is signed by whoever typed it. So the filter is the same free text, with
the same width, and the route checks it against the names that are really in that
studio's book — a filter that matches nothing is a refusal there, not an empty
PDF here.

## Grants and probes

The column-scoped `INSERT` of 0110 grows by the five columns the route writes and
by nothing else: the status, the key, the counts and the deadline stay the
worker's. And the probes write **as a tenant** (`set_config('app.tenant_id', …)`),
because the table is `FORCE ROW LEVEL SECURITY` and in the cluster the migration
role is `NOSUPERUSER NOBYPASSRLS` — without it the `INSERT` is refused by the
policy before any `CHECK` is looked at and the probe passes for the wrong reason.
0110's own header carries the two hooks that died learning it.
"""

import sqlalchemy as sa
from alembic import op

revision = "0112"
down_revision = "0111"
branch_labels = None
depends_on = None

_TABLE = "history_export_jobs"
_APP_ROLE = "aerset_app"

#: The two shapes a logbook can leave in. `zip` is 0110's and stays the default,
#: so every row written before this revision keeps meaning what it meant.
_FORMATS = ("zip", "pdf")

#: What the route writes, and it is the whole list. 0110 granted two columns for
#: the reason written there; these five are the REQUEST, which is also the
#: route's. Everything the worker decides is still outside the grant.
_COLUMNS_THE_API_WRITES = (
    "tenant_id",
    "user_id",
    "format",
    "covers_from",
    "covers_to",
    "pilot_name",
    "equipment_id",
)


def upgrade() -> None:
    conn = op.get_bind()

    op.execute(
        f"""
        ALTER TABLE {_TABLE}
            ADD COLUMN format       varchar(4) NOT NULL DEFAULT 'zip',
            ADD COLUMN covers_from  date,
            ADD COLUMN covers_to    date,
            ADD COLUMN pilot_name   varchar(200),
            ADD COLUMN equipment_id uuid REFERENCES equipment(id) ON DELETE CASCADE
        """
    )
    op.execute(
        f"ALTER TABLE {_TABLE} ADD CONSTRAINT ck_{_TABLE}_format "
        f"CHECK (format IN ({', '.join(repr(f) for f in _FORMATS)}))"
    )
    # A range that runs backwards is not a narrow export, it is an export of
    # nothing — and it would be composed, stored and notified before anybody
    # found out. The route refuses it with a sentence; this is the floor under
    # that sentence, and it is what a job written by anything else also meets.
    op.execute(
        f"ALTER TABLE {_TABLE} ADD CONSTRAINT ck_{_TABLE}_range "
        "CHECK (covers_from IS NULL OR covers_to IS NULL OR covers_from <= covers_to)"
    )

    op.execute(f"GRANT INSERT ({', '.join(_COLUMNS_THE_API_WRITES)}) ON {_TABLE} TO {_APP_ROLE}")

    # --- The probes, as a TENANT (see the header; three hooks bitten) ---------
    conn.execute(sa.text("SELECT set_config('app.tenant_id', 'sonda-0112', true)"))
    for values, expected, why in (
        ("'sonda-0112', 'xml', NULL, NULL", f"ck_{_TABLE}_format", "a format nobody writes"),
        (
            "'sonda-0112', 'pdf', DATE '2026-05-01', DATE '2026-04-01'",
            f"ck_{_TABLE}_range",
            "a range that runs backwards",
        ),
    ):
        try:
            with conn.begin_nested():
                conn.execute(
                    sa.text(
                        f"INSERT INTO {_TABLE}(tenant_id, format, covers_from, covers_to) "
                        f"VALUES ({values})"
                    )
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
        f"0112 · {_TABLE} carries its format and its three filters, both CHECKs biting, "
        "INSERT on five more columns for the app role."
    )


def downgrade() -> None:
    """The columns go, and with them every PDF request that was queued.

    Said out loud rather than left implicit: a `queued` row asking for a PDF
    becomes, after this, a row asking for a ZIP of the whole book — the default
    the column is dropped back to. Nothing is lost that cannot be asked for
    again (an export is ephemeral by design, seven days), and the alternative —
    refusing to downgrade while a job is queued — would make a rollback depend on
    a queue being empty.
    """
    op.execute(f"REVOKE INSERT ON {_TABLE} FROM {_APP_ROLE}")
    op.execute(f"GRANT INSERT (tenant_id, user_id) ON {_TABLE} TO {_APP_ROLE}")
    op.execute(f"ALTER TABLE {_TABLE} DROP CONSTRAINT IF EXISTS ck_{_TABLE}_range")
    op.execute(f"ALTER TABLE {_TABLE} DROP CONSTRAINT IF EXISTS ck_{_TABLE}_format")
    op.execute(
        f"ALTER TABLE {_TABLE} "
        "DROP COLUMN IF EXISTS equipment_id, "
        "DROP COLUMN IF EXISTS pilot_name, "
        "DROP COLUMN IF EXISTS covers_to, "
        "DROP COLUMN IF EXISTS covers_from, "
        "DROP COLUMN IF EXISTS format"
    )
