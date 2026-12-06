# SPDX-License-Identifier: AGPL-3.0-or-later
"""Job alerts: a PERSON says which postings interest them (#231, F3).

The last third of the community job board. F1 (0093) built the postings, the
applications and the reveal; the account-notification unblock (0099) built
`user_notifications` and the one door the platform writes a person's bell
through. This is what fills that hole: the table where a pilot declares the
shape of the offers they want to hear about, so the daily sweep
(`apps/worker/src/aerset_worker/jobs/job_alert_sweep.py`) can cross those
criteria against the postings that turned `published` and drop a notice —and,
if they asked for it, a mail— for each match.

## Third class of data, and the absence of `tenant_id` is the design

The criteria are the PERSON's, not the studio's: whoever belongs to two studios
(#185) does not want two lists of alerts, and a pilot the day the beta opens may
have no active studio at all. So the frontier is the AUTHOR
(`app_current_user()`), there is no `tenant_id`, and that absence is exactly what
made `job_alerts` NOT fit in `notifications` — the whole reason 0099 exists. It
is the class of `job_candidate_prefs` (0093), `user_survey` (#177),
`community_profile` and `support_tickets` (0054).

**One row per person, never one per criterion.** The dossier (§6.1) measured
this: with N rows you need a rule-management screen and a decision about what
happens when two rows match one posting. A single set of array-valued criteria
covers the real case —«avísame de rodajes en Cantabria y Asturias»— and grows
without a migration, because the criteria are arrays.

**Opt-in, and born switched off in BOTH flags.** `active` off means the sweep
skips this person entirely; `email_channel` off means the in-app bell still
fills but no mail goes out. Two flags and not one because the bell and the inbox
are two different promises — «a board that spams gets muted», the issue's own
words — and forgetting either leaves somebody OUT, which is the only acceptable
direction.

## The criteria are the SAME vocabulary the board already speaks

`regions` is crossed against `job_postings.region` and `operation_types` against
`job_postings.operation_type` — the very columns 0093 `CHECK`s — so a match is a
plain array-membership test the sweep can write in SQL, with no translation
layer. An EMPTY array means «all of them», which is why the default is `'{}'`
and not the whole list: «I did not narrow by region» and «I picked all nineteen»
are the same intent and the empty set says it without going stale when a
twentieth community is added.

The vocabularies are transcribed here and NOT imported from
`aerset_domain.job_board`, for the reason 0093 states in as many words: a
migration does not import from the domain, because the domain moves and this
migration has to go on applying identically to a database that already ran it.
`packages/shared-domain/tests/test_job_alert_vocabulary.py` reads THIS file with
`ast` and crosses the two `CHECK`s against the domain, the discipline of 0093's
`test_job_zone_vocabulary.py`.

## Who reads and who writes, enumerated because that is the rule

| Path | How it enters |
|---|---|
| The pilot reads and edits their own alert | rol app, `app.user_id` set, author policy, ordinary upsert |
| The worker reads the active alerts to cross them | rol owner, through `app_platform_job_alerts()` |

**The application role keeps all four commands**, unlike `user_notifications`:
these ARE the person's own rows, written by them, so the author policy over the
default grants of 0026 is the whole guard. There is no platform WRITE path — the
platform never fabricates somebody's alert criteria — only a platform READ, for
the sweep, which runs as the owner and so needs the switch (the table is `FORCE`
and this repository's owner is not a superuser in stg/pro).

## The `FORCE` trap, and the reader is where it bites here

`job_alerts` is `FORCE ROW LEVEL SECURITY`, so `app_platform_job_alerts()` —a
`SECURITY DEFINER` that runs as the owner— would read ZERO rows with no error
under the author policy (the owner is not that person) unless it turns 0052's
switch on. This is the SELECT face of the trap 0085 measured (a capped read is
silent, a rejected write is loud), so the proof lives in
`apps/worker/tests/test_job_alert_sweep.py` and `apps/api/tests/`: a clone of the
reader without the switch returns nothing, and with it returns the rows. The
function copies the shape of 0093's `app_platform_job_postings()` exactly.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0101"
# 0100 is 51a's (`grants_nobody_uses`); this chains onto it, so the single head
# stays 0099 → 0100 → 0101. Ordered dependency, noted for the wave: this
# migration cannot apply before 0100 exists.
down_revision = "0100"
branch_labels = None
depends_on = None


# ---------------------------------------------------------------------------
# The vocabularies, transcribed on purpose (see the header)
# ---------------------------------------------------------------------------
#
# The nineteen autonomous communities, byte for byte `job_board.REGIONS`,
# `forms.ts::SPAIN_REGIONS` and the `CHECK` of 0093's `job_postings.region`. The
# three operation types are `enums.OperationType`. Crossed by
# `test_job_alert_vocabulary.py`.

_REGIONS = (
    "Andalucía",
    "Aragón",
    "Asturias, Principado de",
    "Balears, Illes",
    "Canarias",
    "Cantabria",
    "Castilla y León",
    "Castilla - La Mancha",
    "Cataluña",
    "Comunitat Valenciana",
    "Extremadura",
    "Galicia",
    "Madrid, Comunidad de",
    "Murcia, Región de",
    "Navarra, Comunidad Foral de",
    "País Vasco",
    "Rioja, La",
    "Ceuta",
    "Melilla",
)

_OPERATION_TYPES = ("VLOS", "EVLOS", "BVLOS")


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


#: The worker's read path. SETOF the whole table behind 0052's switch, the exact
#: shape of 0093's `app_platform_job_postings()` and 0099's notify door: turn the
#: switch on, read, put it back. Cerrada a `PUBLIC` below.
_PLATFORM_READER = """
CREATE FUNCTION app_platform_job_alerts()
RETURNS SETOF public.job_alerts
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.job_alerts;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

_PLATFORM_READER_SIGNATURE = "app_platform_job_alerts()"


#: The platform SELECT policy, WITHOUT which the reader above returns zero.
#:
#: RLS policies are PERMISSIVE and OR together, so a row is visible when
#: `user_id = app_current_user()` (the author) OR `app_platform_read()` (the
#: switch is on). The reader turns the switch on, so the owner sees every row;
#: the application role never can, because this policy is bound `TO` the owner
#: only — even if it set `app.platform`, a policy it is not a `TO` target of does
#: not apply to it. Same shape as 0093's `app_platform_job_postings()`, which is
#: exactly why THAT reader works and this one would not have without this line.
#: The role is resolved with `current_user` and never written: Alembic runs as
#: the owner (`ADMIN_DATABASE_URL`).
_PLATFORM_SELECT_POLICY = """
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY job_alerts_platform_select ON public.job_alerts '
        'FOR SELECT TO %I USING (public.app_platform_read())',
        current_user
    );
END
$do$
"""


def upgrade() -> None:
    op.create_table(
        "job_alerts",
        # The person IS the row: one alert set per account, PK on the author, and
        # it goes with the account on delete (the criteria are worth nothing
        # without the person they belong to). No `tenant_id`, which is the whole
        # point — see the header.
        sa.Column(
            "user_id",
            sa.Text(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        # Both born false: opt-in, and forgetting leaves somebody out.
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("email_channel", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        # Empty = «all of them», never the whole list spelled out (see header).
        sa.Column(
            "regions",
            ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column(
            "operation_types",
            ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        # Night flying is a different job; some pilots want it, some do not. Kept
        # ON by default because the honest default of an alert is «everything»,
        # and the sweep only ever narrows.
        sa.Column("include_night", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        # «Only postings whose shoot is at least N days out» — room to organise.
        # Null = no floor. Never negative.
        sa.Column("min_notice_days", sa.Integer()),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        # The criteria speak the board's vocabulary, so a value that is not one is
        # a row nothing can ever match: refused at the door, not stored to puzzle
        # over later. `<@` is array-subset, the same guard 0093 uses for
        # `required_slots`.
        sa.CheckConstraint(
            f"regions <@ ARRAY[{_quoted(_REGIONS)}]::text[]",
            name="ck_job_alerts_regions",
        ),
        sa.CheckConstraint(
            f"operation_types <@ ARRAY[{_quoted(_OPERATION_TYPES)}]::text[]",
            name="ck_job_alerts_operation_types",
        ),
        sa.CheckConstraint(
            "min_notice_days IS NULL OR min_notice_days >= 0",
            name="ck_job_alerts_min_notice_days",
        ),
    )

    # --- The frontier, in the BASE -------------------------------------------
    #
    # Author, not tenant. With `app.user_id` unset, `app_current_user()` is NULL,
    # `NULL = NULL` is NULL, and nothing matches: zero rows, no error — fails
    # closed, the same as `job_candidate_prefs`.
    op.execute("ALTER TABLE job_alerts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE job_alerts FORCE ROW LEVEL SECURITY")
    # All four commands carry the author frontier (dossier §6.1). The row is the
    # person's own, so —unlike `user_notifications`, which the platform writes on
    # their behalf— the application role keeps every command it was granted and
    # the policy is the whole guard. `WITH CHECK` on INSERT and UPDATE stops a
    # row being written or moved onto another `user_id`.
    op.execute(
        "CREATE POLICY job_alerts_select ON job_alerts FOR SELECT "
        "USING (user_id = app_current_user())"
    )
    op.execute(
        "CREATE POLICY job_alerts_insert ON job_alerts FOR INSERT "
        "WITH CHECK (user_id = app_current_user())"
    )
    op.execute(
        "CREATE POLICY job_alerts_update ON job_alerts FOR UPDATE "
        "USING (user_id = app_current_user()) "
        "WITH CHECK (user_id = app_current_user())"
    )
    op.execute(
        "CREATE POLICY job_alerts_delete ON job_alerts FOR DELETE "
        "USING (user_id = app_current_user())"
    )

    # --- The worker's read path ----------------------------------------------
    #
    # The table is FORCE and the worker connects as the owner, so a bare
    # `SELECT ... FROM job_alerts` there returns zero with no error. The sweep
    # reads through this definer, which turns 0052's switch on — and the switch
    # only does anything because of the platform SELECT policy below (OR'd with
    # the author one). `EXECUTE` is revoked from `PUBLIC` because a definer left
    # open to `PUBLIC` is a door for anybody to read everybody's search-for-work
    # criteria.
    op.execute(_PLATFORM_SELECT_POLICY)
    op.execute(_PLATFORM_READER)
    op.execute(f"REVOKE ALL ON FUNCTION {_PLATFORM_READER_SIGNATURE} FROM PUBLIC")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {_PLATFORM_READER_SIGNATURE}")
    # The policies and the checks go with the table.
    op.drop_table("job_alerts")
