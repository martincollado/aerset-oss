# SPDX-License-Identifier: AGPL-3.0-or-later
"""The import says WHICH FLIGHT it became, and a record read twice is not read twice (#242, #243).

Migration 0105 built the black box and left three things unfinished, each of them
written down at the place that could not do its job without them. This is those
three, plus the two columns the replay screen needs to name a flight.

## 1 · `flight_import_jobs.flight_id`, and what it UNBLOCKS is an access rule

`routes/replay.py`'s header says it in full: the pilot's own position (RCGPS /
AppGPS) is seen by «the author and the owner», and **the author could not be
established**, so the rule shipped failing CLOSED — the owner of the studio and
nobody else. The reason was one missing reference: `flights` has no column saying
which account typed a row (correctly — a flight is signed by a `crew_members`
ficha and not by an account), and `flight_import_jobs`, which DOES carry
`user_id`, kept nothing pointing at the flight its confirmation produced. So
there was nothing to join, and a member who imported their own record could not
see their own trace.

This column is that join, and `app_confirm_flight_import` writes it in the SAME
statement that marks the job `confirmed`. Not from the application role: that
role has no `UPDATE` on this table at all (0105) and gains none here.

**The foreign key is SIMPLE and not composite, which breaks the pattern of the
three payload tables on purpose.** Those hang off `(flight_id, tenant_id)` because
0061's lesson is that a simple FK lets a row of tenant A hang off a flight of B
and a referential action then crosses the frontier without meeting a policy. Here
the composite version is IMPOSSIBLE rather than merely unnecessary: the action is
`ON DELETE SET NULL`, and a composite `(flight_id, tenant_id)` FK would have to
null `tenant_id` too — a `NOT NULL` column that the tenant policy itself is
written on. Postgres would refuse the delete, i.e. deleting a flight would start
failing because an import once mentioned it.

So the frontier is written where it can be: `app_confirm_flight_import` only ever
writes the flight the request just created inside `tenant_id =
app_current_tenant()`, and the `CHECK` below refuses a `flight_id` on any status
but the two that can have one. What that leaves possible in theory is an owner
connection writing a cross-tenant link by hand, which is the same thing every
`SECURITY DEFINER` in this schema leaves possible and is why there are only four
of them on this table.

## 2 · `duplicate_of` and the `duplicate` state: a second read is not paid twice

`log_sha256` has been on the row since 0105 with its reason written — «it is what
lets two imports of one flight be recognised as one without keeping a copy of
anything» — and nothing read it. Decrypting is two requests against a quota DJI
documents nowhere, so a pilot who drags the same file in twice, or presses the
button again on a slow connection, was paying for it twice.

**A duplicate ends in `duplicate` and never in a second `done`, and that is the
decision that could have gone the other way.** Copying the first job's payload
onto the second and answering `done` was the cheaper shape and it is the wrong
one: two confirmable proposals for one record means two `flights` rows, which
doubles that aircraft's accumulated minutes and therefore MOVES THE DATE OF ITS
NEXT SERVICE. That is the exact failure 0105's own header names when it explains
why `confirmed` had to exist.

So `duplicate` is a terminal state that always POINTS SOMEWHERE, and the `CHECK`
is what makes «always» true rather than customary:

- the earlier job was `confirmed`, so there is a flight → `flight_id` names it and
  the screen offers the logbook entry;
- the earlier job was `done`, so there is a proposal and no flight yet →
  `duplicate_of` names that job and the screen offers the proposal.

A state that pointed at neither would be a dead end: a pilot told «you already
uploaded this» with nothing to open.

## 3 · `flights.display_name` and `flights.color`

For the replay screen (wave 56b). Both nullable, and `NULL` is the normal state:
a flight is identified by its date and its aircraft, and a name it was never
given must not read as an empty one. `color` is `#rrggbb` and the `CHECK` accepts
either case, because a colour picker emits `#FF0000` and refusing that at the
schema would be the database having an opinion about typography; the API
lowercases so what is stored has one shape. Refused is what is not a colour.

## Who reads the new columns, enumerated before it is written

| Column | Who | Role | Through |
|---|---|---|---|
| `flight_import_jobs.flight_id` | the studio, opening a replay | app | tenant policy, `SELECT` (the author's `OR`) |
| `flight_import_jobs.flight_id` | the studio, confirming | app | `app_confirm_flight_import()`, definer |
| `flight_import_jobs.flight_id` | the studio, on a duplicate's status | app | tenant policy, `SELECT` |
| `flight_import_jobs.duplicate_of` | the studio, on a duplicate's status | app | tenant policy, `SELECT` |
| `flight_import_jobs.duplicate_of` | the worker, recognising a repeat | owner | `app_platform_dedupe_flight_import()` |
| `flights.display_name` / `color` | the studio, list and replay | app | tenant policy, `SELECT`/`INSERT`/`UPDATE` |

**Neither of the two tables gains a platform path it did not have**, and that is
why no policy is created here: `flight_import_jobs` already has the three
platform policies 0105 wrote (`SELECT`, `UPDATE`, `DELETE` to the owner, behind
the 0052 switch), which is exactly what the new definer needs, and `flights` has
none and needs none — the panel does not read anybody's logbook.

## The `FORCE` trap, fifteenth time, and here it is a COLUMN and not a table

No table is created, so nothing is enabled: `flight_import_jobs` and `flights`
are already `ENABLE` + `FORCE ROW LEVEL SECURITY` and a new column inherits the
table's policies whole. What does NOT inherit is a `GRANT`: 0105 revoked table
`INSERT` from the application role and granted it six columns by name, so
`flight_id` and `duplicate_of` are un-insertable by that role the moment they
exist, with nothing written here to make it so. That is a property worth reading
back rather than assuming, and the third check at the bottom does.

Revision ID: 0106
Revises: 0105
Create Date: 2026-09-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0106"
down_revision = "0105"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: The application role, written and not read from a setting: a migration is the
#: photograph of the schema on a date, and deriving this would make what it did
#: depend on what the environment says today. Same as 0098, 0100, 0102 and 0105.
_APP_ROLE = "aerset_app"

_JOBS = "flight_import_jobs"
_FLIGHTS = "flights"

#: The life of an import, 0105's five plus the one this migration adds. Written
#: out rather than imported from the domain, for 0105's own reason: a migration
#: has to go on applying the same way to a database that already ran it.
_JOB_STATUS = ("queued", "running", "done", "failed", "confirmed", "duplicate")
_JOB_STATUS_0105 = ("queued", "running", "done", "failed", "confirmed")

#: The two states that may name a flight. `duplicate` is in here as well as
#: `confirmed` because a repeat of a record that already became a flight points
#: AT that flight — which is the whole of what makes the state actionable.
_STATUS_WITH_A_FLIGHT = ("confirmed", "duplicate")

#: `#rrggbb`, either case. See the header for why uppercase is not refused here.
_COLOUR = "^#[0-9a-fA-F]{6}$"


def _quoted(values: Sequence[str]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


# ---------------------------------------------------------------------------
# The door the CONFIRM goes through, now naming the flight it produced
# ---------------------------------------------------------------------------
#
# **The signature CHANGES, so this is a `DROP` and a `CREATE` and not a
# `CREATE OR REPLACE`.** Postgres cannot add a parameter in place; what it can do
# is create an OVERLOAD, which would be worse than either — two functions of the
# same name, one of them writing no `flight_id`, and the caller's argument count
# deciding silently which access rule the product ends up with. The `DROP` costs
# a window with no function inside one transaction and the ACL, which is
# re-granted three lines below; 0105 paid the same price for `app_delete_account`
# by refusing to change ITS signature, and the difference is that there the four
# output columns had callers and here the input has exactly one.

_CONFIRM = """
CREATE FUNCTION app_confirm_flight_import(p_job_id uuid, p_flight_id uuid)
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
    UPDATE public.flight_import_jobs
       SET status = 'confirmed',
           confirmed_at = now(),
           -- The whole point of 0106: the job says which flight it became, so
           -- the person who imported a record can see their own pilot trace.
           flight_id = p_flight_id,
           proposal = NULL,
           events = NULL,
           photos = NULL,
           telemetry = NULL,
           pilot_telemetry = NULL
     WHERE id = p_job_id
       AND tenant_id = public.app_current_tenant()
       AND status = 'done';
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN n;
END
$$
"""
_CONFIRM_SIGNATURE = "app_confirm_flight_import(uuid, uuid)"

#: 0105's, transcribed for the downgrade. A migration does not import another.
_CONFIRM_0105 = """
CREATE FUNCTION app_confirm_flight_import(p_job_id uuid)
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
    UPDATE public.flight_import_jobs
       SET status = 'confirmed',
           confirmed_at = now(),
           proposal = NULL,
           events = NULL,
           photos = NULL,
           telemetry = NULL,
           pilot_telemetry = NULL
     WHERE id = p_job_id
       AND tenant_id = public.app_current_tenant()
       AND status = 'done';
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN n;
END
$$
"""
_CONFIRM_SIGNATURE_0105 = "app_confirm_flight_import(uuid)"


# ---------------------------------------------------------------------------
# The worker's FOURTH door: is this record one we have already read?
# ---------------------------------------------------------------------------
#
# It both ASKS and CLOSES, in one statement, and that is deliberate. Two calls —
# one to look and one to write — would leave a window in which the row is
# `running`, known to be a duplicate, and still claimable by nothing; and the
# answer it returns is what the job needs in order to log and notify. Same shape
# as `app_platform_finish_flight_import`, which also decides nothing and reports
# what it moved.
#
# `ORDER BY (status = 'confirmed') DESC` prefers an earlier job that became a
# FLIGHT over one that is merely `done`: both are duplicates, but only the first
# can hand the pilot something to open.
#
# **`queued` and `running` are deliberately NOT matched.** A record whose twin is
# still being read is not a duplicate of anything yet: there is no result to
# reuse, so the two exits would be refusing it (a dead end if the twin then
# fails) or waiting for it (a queue that waits on itself). What this buys is
# stated exactly: a RETRY and a re-upload never pay DJI twice; two copies of one
# file dropped in the very same instant can still both be read once.
_DEDUPE = """
CREATE FUNCTION app_platform_dedupe_flight_import(p_job_id uuid)
RETURNS TABLE (matched boolean, earlier uuid, flight uuid)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    v_earlier uuid;
    v_flight uuid;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    matched := false;
    earlier := NULL;
    flight := NULL;

    SELECT j.id, j.flight_id
      INTO v_earlier, v_flight
      FROM public.flight_import_jobs j
      JOIN public.flight_import_jobs me ON me.id = p_job_id
     WHERE j.id <> me.id
       AND j.tenant_id = me.tenant_id
       AND j.log_sha256 IS NOT NULL
       AND j.log_sha256 = me.log_sha256
       AND j.status IN ('done', 'confirmed')
     ORDER BY (j.status = 'confirmed') DESC, j.created_at, j.id
     LIMIT 1;

    IF v_earlier IS NOT NULL THEN
        UPDATE public.flight_import_jobs
           SET status = 'duplicate',
               duplicate_of = v_earlier,
               flight_id = v_flight,
               -- The `.txt` is deleted by the job whatever happens (ADR-026), so
               -- the key stops naming anything and saying so is the difference
               -- between «it is gone» and «nobody has swept it».
               object_key = NULL,
               finished_at = now(),
               -- Nothing of DJI's work is copied here: it is on the earlier job,
               -- which is what `duplicate_of` names. A second copy of somebody's
               -- position waiting for a sweep is what 0105 refused to keep.
               proposal = NULL,
               events = NULL,
               photos = NULL,
               telemetry = NULL,
               pilot_telemetry = NULL
         WHERE id = p_job_id;
        matched := true;
        earlier := v_earlier;
        flight := v_flight;
    END IF;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN NEXT;
END
$$
"""
_DEDUPE_SIGNATURE = "app_platform_dedupe_flight_import(uuid)"


def upgrade() -> None:
    conn = op.get_bind()

    # --- `flight_import_jobs`: the two references ----------------------------
    op.add_column(
        _JOBS,
        sa.Column(
            "flight_id",
            UUID(as_uuid=True),
            sa.ForeignKey("flights.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        _JOBS,
        sa.Column(
            "duplicate_of",
            UUID(as_uuid=True),
            sa.ForeignKey("flight_import_jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    # The status vocabulary, widened by one.
    op.drop_constraint("ck_flight_import_jobs_status", _JOBS, type_="check")
    op.create_check_constraint(
        "ck_flight_import_jobs_status", _JOBS, f"status IN ({_quoted(_JOB_STATUS)})"
    )

    # A duplicate that points at nothing is a dead end: somebody told «you have
    # already uploaded this» with nothing to open.
    op.create_check_constraint(
        "ck_flight_import_jobs_duplicate_points_somewhere",
        _JOBS,
        "status <> 'duplicate' OR flight_id IS NOT NULL OR duplicate_of IS NOT NULL",
    )
    # And the other direction: a `flight_id` on a job that is still queued would
    # be a claim nothing wrote.
    op.create_check_constraint(
        "ck_flight_import_jobs_flight_has_a_state",
        _JOBS,
        f"flight_id IS NULL OR status IN ({_quoted(_STATUS_WITH_A_FLIGHT)})",
    )

    # The dedupe lookup, and it is PARTIAL: a job with no digest is not a
    # candidate for anything, and `log_sha256` is nullable.
    op.create_index(
        "ix_flight_import_jobs_hash",
        _JOBS,
        ["tenant_id", "log_sha256"],
        postgresql_where=sa.text("log_sha256 IS NOT NULL"),
    )
    # The author's `OR` in `routes/replay.py` runs on every replay that is
    # opened, so the join it needs is indexed. Partial for the same reason: the
    # column is `NULL` on every job that never became a flight, which is most.
    op.create_index(
        "ix_flight_import_jobs_flight",
        _JOBS,
        ["flight_id"],
        postgresql_where=sa.text("flight_id IS NOT NULL"),
    )

    # --- `flights`: what the replay screen calls a flight --------------------
    op.add_column(_FLIGHTS, sa.Column("display_name", sa.String(120)))
    op.add_column(_FLIGHTS, sa.Column("color", sa.String(7)))
    op.create_check_constraint(
        "ck_flights_color_is_a_hex", _FLIGHTS, f"color IS NULL OR color ~ '{_COLOUR}'"
    )

    # --- The definers --------------------------------------------------------
    op.execute(f"DROP FUNCTION {_CONFIRM_SIGNATURE_0105}")
    for body, signature in ((_CONFIRM, _CONFIRM_SIGNATURE), (_DEDUPE, _DEDUPE_SIGNATURE)):
        op.execute(body)
        # A definer open to `PUBLIC` over this table is everybody's telemetry
        # served to whoever holds the application connection — the hole 0063
        # found in `app_tenant_by_domain`.
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    # Only the confirm. The dedupe is the WORKER's: it turns the 0052 switch on
    # and its whole job is to see across studios, so handing it to the
    # application role would hand that role every tenant's job list.
    op.execute(f"GRANT EXECUTE ON FUNCTION {_CONFIRM_SIGNATURE} TO {_APP_ROLE}")

    # --- What is read BACK ---------------------------------------------------
    #
    # Four checks because they answer four different questions, and a migration
    # that only checks it did not raise checks nothing (0095, 0098, 0104, 0105).
    # None of them goes through RLS: they are catalogues and pure expressions.

    may_insert = [
        column
        for column in ("flight_id", "duplicate_of")
        if conn.execute(
            sa.text("SELECT has_column_privilege(:r, :t, :c, 'INSERT')"),
            {"r": _APP_ROLE, "t": _JOBS, "c": column},
        ).scalar_one()
    ]
    if may_insert:
        raise RuntimeError(
            f"{_APP_ROLE} can write {_JOBS}.{may_insert} from a request body. Which "
            "flight an import became is decided by `app_confirm_flight_import`, and "
            "0105's column GRANT is what makes that a property of the database."
        )

    open_to_public = (
        conn.execute(
            sa.text(
                "SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'public' AND p.proname = ANY(:names) "
                "AND (p.proacl IS NULL OR array_to_string(p.proacl, ',') LIKE '%=X/%' "
                "     AND array_to_string(p.proacl, ',') LIKE '%,=X/%')"
            ),
            {"names": ["app_confirm_flight_import", "app_platform_dedupe_flight_import"]},
        )
        .scalars()
        .all()
    )
    if open_to_public:
        raise RuntimeError(
            f"these definers came out executable by PUBLIC: {sorted(open_to_public)}"
        )

    # The old ONE-argument confirm must be GONE and not overloaded beside the new
    # one: two functions of that name would let an argument count decide, in
    # silence, whether the flight link gets written at all.
    confirms = conn.execute(
        sa.text(
            "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'public' AND p.proname = 'app_confirm_flight_import'"
        )
    ).scalar_one()
    if confirms != 1:
        raise RuntimeError(
            f"there are {confirms} `app_confirm_flight_import` functions. Exactly one, "
            "or the caller's argument count decides which access rule the product has."
        )

    # The colour guard, as a pure expression: what it must accept, what it must
    # refuse, and the case question answered out loud rather than left to a
    # reader of the regex.
    accepts, refuses, upper = conn.execute(
        sa.text(f"SELECT '#ff0000' ~ '{_COLOUR}', '#ggg' ~ '{_COLOUR}', '#FF0000' ~ '{_COLOUR}'")
    ).one()
    if not (accepts and upper and not refuses):
        raise RuntimeError(
            "`ck_flights_color_is_a_hex` does not do what its name says: it must take "
            "`#ff0000` and `#FF0000` and refuse anything that is not six hex digits."
        )

    print(
        f"0106 · {_JOBS} names its flight and its duplicate, `duplicate` is in the "
        f"CHECK, {_APP_ROLE} can insert neither reference, one confirm definer, "
        f"{_FLIGHTS} has a name and a colour."
    )


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {_DEDUPE_SIGNATURE}")
    op.execute(f"DROP FUNCTION IF EXISTS {_CONFIRM_SIGNATURE}")
    op.execute(_CONFIRM_0105)
    op.execute(f"REVOKE ALL ON FUNCTION {_CONFIRM_SIGNATURE_0105} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {_CONFIRM_SIGNATURE_0105} TO {_APP_ROLE}")

    op.drop_constraint("ck_flights_color_is_a_hex", _FLIGHTS, type_="check")
    op.drop_column(_FLIGHTS, "color")
    op.drop_column(_FLIGHTS, "display_name")

    op.drop_index("ix_flight_import_jobs_flight", table_name=_JOBS)
    op.drop_index("ix_flight_import_jobs_hash", table_name=_JOBS)
    op.drop_constraint("ck_flight_import_jobs_flight_has_a_state", _JOBS, type_="check")
    op.drop_constraint("ck_flight_import_jobs_duplicate_points_somewhere", _JOBS, type_="check")

    # The rows have to come back INSIDE the older vocabulary before the older
    # `CHECK` is put back, or the constraint is refused by the data it is meant
    # to describe. A `duplicate` is a job that was read and then recognised as a
    # repeat: `done` is the state 0105 has for «read», and the two references go
    # with the columns.
    op.execute(f"UPDATE {_JOBS} SET status = 'done' WHERE status = 'duplicate'")
    op.drop_constraint("ck_flight_import_jobs_status", _JOBS, type_="check")
    op.create_check_constraint(
        "ck_flight_import_jobs_status", _JOBS, f"status IN ({_quoted(_JOB_STATUS_0105)})"
    )

    op.drop_column(_JOBS, "duplicate_of")
    op.drop_column(_JOBS, "flight_id")
