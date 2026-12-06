# SPDX-License-Identifier: AGPL-3.0-or-later
"""Block a community member: the frontier is a RESTRICTIVE policy, not a WHERE.

Revision ID: 0121
Revises: 0120

App Review guideline **1.2 (User-Generated Content)** asks an app that carries
user-generated content for three things: a way to report offensive content, a
way to **block abusive users**, and a contact. The community map has had the
first since 0029 (`spot_reports`, worked in the back office) and the third since
the contact page. The second did not exist — the owner's words, 2026-09-11: «no
hay "bloquear usuario"». This is the second.

## 1 · Third data class, and the ONLY table of this wave that is one

`community_blocks` is community data in the sense 0029 defined: **it has no
`tenant_id` and its frontier is the author** (`app_current_user()`), because a
person who blocks somebody blocks them on the map, not inside the organisation
they happen to be billing under. Blocking is not an act of a studio and an
`admin` does not block on a colleague's behalf, exactly as they do not
administer their colleagues' spots or their support tickets.

It is also the **narrowest** row in that class: only its own author may read it.
`spots` are read by everybody, `community_profile` is read by everybody, and a
block is read by one person — the one who made it. That asymmetry is the whole
privacy argument of the feature and it is in the policies below rather than in a
route.

## 2 · The effect lives in a RESTRICTIVE policy, and that is the decision

The requirement is that a blocked author's spots, photos, tracks, ratings and
job adverts stop being visible **to the blocker**. Three shapes were weighed:

- **A `NOT EXISTS` in each query.** Measured first, because it is what the
  encargo allows: the walk over `routes/spots.py`, `routes/jobs.py` and the
  worker found **sixteen** reader queries against those five tables. Sixteen
  places to remember, and the seventeenth — written next month by somebody who
  did not read this file — is a silent leak that no test can see unless the test
  enumerates readers by hand. That is the shape `feedback_rls_who_else_reads`
  names: it never errors, it fails in silence.
- **A `SECURITY DEFINER` view per table.** Five views, five sets of grants, five
  places where `FORCE` has to be reasoned about again, and every existing reader
  rewritten to name the view instead of the table — a rename that the compiler
  cannot check and that the next `SELECT s.* FROM spots s` undoes.
- **A RESTRICTIVE policy per table.** PostgreSQL ANDs restrictive policies with
  whatever permissive set already applies, so **every reader is covered by
  construction, including the ones that do not exist yet**, and not one existing
  policy has to be rewritten. `spots_lectura`, `spot_photos_lectura`,
  `spot_ratings_lectura`, `spot_tracks_lectura`, `community_profile_lectura` and
  `job_postings_read` are untouched, which also keeps true every header that
  quotes them — 0063 and 0117 both say in writing that `spot_ratings_lectura` is
  `USING (true)`, and it still is.

So: RESTRICTIVE, `FOR SELECT`, one per table.

**`FOR SELECT` and never `FOR ALL`**, and that is not tidiness. A restrictive
policy with no command scope also ANDs into `UPDATE` and `DELETE`, and the two
tables whose writes travel under another person's context —none today, but
`app_delete_account()` walks spots that are not the caller's— would start losing
rows to a boundary that was never meant to reach them.

### The platform half of the OR, and why it is first

Every one of the six reads `app_platform_read() OR NOT EXISTS (…)`. The back
office moderates through 0052's switch, and a moderator who cannot see a spot
because the person they are impersonating blocked its author is a moderation
queue that lies. With the switch off the left half is `false` and the block
decides; with it on the panel sees everything, which is what a panel is for.

### What the NULL does, and why the public map needs no branch

`app_current_user()` is NULL with no session — the **normal** state of the
public map (0029). `b.blocker_user_id = NULL` matches no row, so `NOT EXISTS` is
true and the map without a session sees everything, blocks included. There is no
`IS NULL` branch in these policies because there does not need to be one: the
absence of a session is already the absence of blocks.

### Measured, because a policy on the map's hot path is a cost

`EXPLAIN (ANALYZE, COSTS OFF)` of the bounding-box query of `GET /v1/public/spots`
(the country view, 500-pin ceiling), as `aerset_app` with `app.user_id` set,
2026-09-11:

    Filter: (… AND (app_platform_read() OR NOT (ANY (created_by = (hashed SubPlan 2).col1))))
    SubPlan 2
      ->  Bitmap Heap Scan on community_blocks b (actual … rows=0.00 loops=1)
            ->  Bitmap Index Scan on ix_community_blocks_blocker

**`loops=1`.** The planner turns the `NOT EXISTS` into a HASHED subplan and runs
it **once per query, not once per pin** — `app_current_user()` is STABLE, so the
whole of «who have I blocked» is read through `ix_community_blocks_blocker` into
a hash and every row is then a hash probe. The cost of this feature on the map's
hot path is therefore one index scan of one person's block list, whatever the
number of pins, which is the shape that made a policy affordable here at all.
The timing is deliberately not quoted: the local table has no rows, and a
millisecond figure off an empty table would be a number pretending to be
evidence.

And the effect itself, measured the same day as `aerset_app` (NOSUPERUSER,
NOBYPASSRLS) inside a transaction that was rolled back, with one block written
against the author of six of the nine local spots: **9 spots → 3, three
community profiles → two**, and with `app.user_id` set back to empty, **9 again**.
That last number is the public map, and it is the one that would have been easy
to break.

## 3 · Six tables, and the three that are NOT here

**In**: `spots` (`created_by`), `spot_photos` (`created_by`), `spot_ratings`
(`user_id`), `spot_tracks` (`created_by`), `community_profile` (`user_id`) and
`job_postings` (`created_by`). Photos, ratings and tracks carry their OWN author
and not the spot's: a blocked person's photograph on a third party's spot has to
go too, and hiding only the spot would have left exactly that hole.

**`job_postings` carries an extra half — `OR tenant_id = app_current_tenant()`**
— and it is the trap of putting this on a table that is not community data. An
advert is a tenant row with a `created_by`, so blocking a colleague would have
deleted **your own studio's adverts** from your own screens. The board's public
half is what a block is about; the studio's own list is not.

**Out, and each one said rather than forgotten:**

- `point_events` and `spot_reports` are already readable only by their own
  author (`user_id = app_current_user()`), so a block can subtract nothing from
  them. A policy there would be decoration that the next reader takes for a
  boundary.
- `job_applications`. An application is a transaction between two named parties
  that the candidate started, not a public feed. Hiding a blocked candidate's
  application would break a flow the other party is already inside, without
  telling either of them — the report queue is the answer to an abusive
  applicant, and it exists.

## 3 bis · What the walk found BEHIND those six policies, and the four doors

Narrowing a `USING (true)` is the move `routes/spots.py` warns about in writing:
«if that policy is ever narrowed, the way out is a `SECURITY DEFINER` function in
the same migration that narrows it». So the readers were walked before this was
written, and three of them turned out to be reading somebody else's rows **for a
purpose that has nothing to do with what the reader is shown**:

1. **`app_refresh_spot_rating` (0088) — already immune, and that is luck worth
   writing down.** It recomputes `spots.rating_avg` from every vote on a spot. If
   it ran under a blocker's context with the restrictive policy on
   `spot_ratings`, the blocker rating a spot would have rewritten the PUBLIC
   average with the blocked person's vote missing — one person's block altering
   what everybody else reads. It does not, because 0088 wraps its whole body in
   `app.platform = 'on'` for a different reason (the `UPDATE` needed it), and the
   `app_platform_read()` half of §2 is satisfied by exactly that.
2. **The photo cap.** `POST /v1/spots/{id}/photos` allows anybody with a session
   to add a photograph to anybody's spot and bounds it with
   `count(*) FROM spot_photos WHERE spot_id = …`. Under the blocker's context
   that count comes back SHORT, which is a ceiling being raised by a privacy
   feature — the one thing this wave is not allowed to do.
3. **The blobs of a deleted spot.** `DELETE /v1/spots/{id}` reads the
   `storage_key`/`display_key` of every photo and track on the spot **in order to
   delete them from the bucket**. A blocked person's photograph on the blocker's
   own spot would have kept its bytes for ever, with no error, and the orphan
   sweep would not have denounced it either because the row is gone.

4. **The list of blocks itself**, and it is the snake biting its own tail:
   `community_profile_block` hides a blocked person's profile from the blocker,
   so «who have I blocked» would have come back as rows with no name and no
   handle on them — the one screen whose job is to UNDO a block unable to say
   what it is undoing.
5. **The SECOND press**, and it is that same tail one route further along.
   Blocking is reached from the spot sheet and from the author page, so the
   referent is a slug or a handle — and **the moment the block lands, the
   referent itself disappears**, because both resolve through the very policies
   that were just narrowed. The route could therefore never answer a second
   press idempotently: it answered **404 over a spot the person is looking at**,
   which is exactly the «second device telling somebody their block did not
   work» that the `ON CONFLICT` of §2 exists to avoid. Measured the first time
   this ran, not feared.

So four doors, all four `SECURITY DEFINER` turning `app.platform` on —
`test_definer_under_force.py::WITHOUT_THE_SWITCH_WITH_REASON` is empty and stays
empty:

- **`app_spot_counts(uuid)`** — photos, tracks and ratings of one spot, as three
  integers. No ownership check because it needs none: three numbers about a
  public place disclose nothing that the sheet does not already print, and the
  cap has to be the same number for everybody or it is not a cap.
- **`app_spot_blobs(uuid)`** — the object keys of one spot, and it DOES check
  that the spot is the caller's, because it is one of the two things here that
  return something other than a number.
- **`app_community_blocks()`** — the caller's own list, with the handle and the
  name of each person on it. It takes **no argument and cannot be pointed at
  anybody**: the `WHERE` is `app_current_user()` evaluated inside, so with no
  session it returns nothing and with one it returns that person's rows and
  nobody else's. That is exactly why it can be granted to the application role
  while the platform door of §7 cannot be.
- **`app_block_target(text, text)`** — the referent resolved to a person, for
  point 5. It hands a user id back **into the route and never into a response**,
  so the observables of `POST /v1/spots/blocks` are exactly what they were: 201,
  404 or a keyed 422. It writes out the visibility of `spots_lectura` by hand
  (published, or the caller's own) so that stepping around the block does not
  step around anything else.

**What is left inconsistent on purpose**: the sheet prints the average from
`spots.rating_avg` (all of them) while the list below it shows one review fewer.
The average is a fact about THE PLACE and blocking somebody does not re-rate a
place; recomputing it per reader would be a second, private average with no way
to tell which one is the one the map pins are coloured by.

## 4 · One direction, and no oracle

Only the **blocker** stops seeing. The blocked person's map does not change,
they are not told, and nothing in any response says a block exists. A symmetric
hide would be a signal —«his spots vanished from my map, so he blocked me»— and
the whole point of this feature for the person who needs it is that using it is
not an announcement.

The price is written down: the blocked person can still read the blocker's
spots and still rate them. That is a REPORT, and reporting stays exactly where
it was, immediate and one press, as the guideline also asks.

## 5 · No `reason` column

The encargo asked the question with a question mark and the answer is no. The
block screen is a button with an in-row confirm and no text field, so nothing
would write it — and 0120 already wrote the rule this file is obeying: a column
nothing writes is a column whose shape is decided by whoever gets there first.
The day blocking grows a reason, the migration that adds it is the one that
writes it.

## 6 · The grants, and the one that is NOT given

The routes `INSERT` a block, `SELECT` the list and `DELETE` a row. There is no
edit: unblocking is a `DELETE` and blocking again is a new row. So `UPDATE` is
revoked, and 0100's rule is why — `ALTER DEFAULT PRIVILEGES` (0026) hands
`aerset_app` all four on every new table, and an `UPDATE` with no policy to
match is the silent `UPDATE 0` that `test_grants_have_a_policy.py` exists to
catch. The privilege is read back after the `REVOKE`, because a `REVOKE` that
removes nothing succeeds.

## 7 · One platform door, and it returns a NUMBER

`app_platform_blocks_received(text[])` — how many blocks each of these authors
has collected. The moderation queue shows it beside a report as a **signal and
never an action**: a spot reported once by somebody whose author nine people
have blocked is not the same queue item as a spot reported once.

**A count and not a `SETOF`, and the distinction is the whole of §7.** The table
does get `community_blocks_platform_select` — it has to, and that is the FORCE
trap read correctly rather than wished away: a `SECURITY DEFINER` owned by the
table's owner is still bound by `FORCE ROW LEVEL SECURITY`, so with no platform
policy this door would have returned **zeros and no error**, which is the
silence this repository has paid for eight times. The policy is the MECHANISM.

What it deliberately does NOT get is a `app_platform_community_blocks() RETURNS
SETOF public.community_blocks` beside 0052's family. That reader is what would
have handed the panel **who blocked whom** — the one fact this table exists to
keep private and which no moderation decision needs — and the frontier is the
door, exactly as 0113 states it: what cannot be selected is what the door never
returns. `apps/backoffice-api/tests/test_blocks_are_a_number.py` is what keeps
that true, because a policy cannot: it walks the panel's SQL and fails if
`community_blocks` is ever named outside this function.

Granted to nobody — the back office connects as the owner — and `EXECUTE` is
read back for `aerset_app`, because PostgreSQL's default is `PUBLIC` and a
definer that turns `app.platform` on with that default is the table served to
the application role (0063/0095/0098/0113).

Create Date: 2026-09-11
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0121"
down_revision = "0120"
branch_labels = None
depends_on = None

_APP_ROLE = "aerset_app"
_TABLE = "community_blocks"

#: The six readers the block reaches, and the column that holds THEIR author.
#: `job_postings` carries its own extra clause (see §3) and is therefore not in
#: this tuple: a loop that hid it from its own studio would be one line shorter
#: and wrong.
_HIDDEN: tuple[tuple[str, str], ...] = (
    ("spots", "created_by"),
    ("spot_photos", "created_by"),
    ("spot_ratings", "user_id"),
    ("spot_tracks", "created_by"),
    ("community_profile", "user_id"),
)

#: The name every restrictive policy of this migration carries, so the guard in
#: `test_blocking_hides_an_author.py` can walk them by name instead of by list.
_POLICY = "{table}_block"

_DOOR = "app_platform_blocks_received(text[])"

#: The two of §3 bis. They are granted to the application role — unlike the door
#: above — because they are what the ROUTES use, and each one turns the switch on
#: inside and puts it back, so what the caller gains is the answer and never the
#: switch.
_ROUTE_DOORS = (
    "app_spot_counts(uuid)",
    "app_spot_blobs(uuid)",
    "app_community_blocks()",
    "app_block_target(text, text)",
)

_ROUTE_DOOR_BODIES = (
    # 1 · The three numbers. The photo cap of `POST /v1/spots/{id}/photos` and
    # the line `spot_deleted` writes to the log both come from here, so the cap
    # is the same for the person who has blocked somebody and for the person who
    # has not.
    """
    CREATE FUNCTION app_spot_counts(p_spot_id uuid)
    RETURNS TABLE (photos integer, tracks integer, ratings integer)
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path = ''
    AS $$
    DECLARE prev text := current_setting('app.platform', true);
    BEGIN
        PERFORM set_config('app.platform', 'on', true);
        RETURN QUERY
            SELECT (SELECT count(*)::integer FROM public.spot_photos WHERE spot_id = p_spot_id),
                   (SELECT count(*)::integer FROM public.spot_tracks WHERE spot_id = p_spot_id),
                   (SELECT count(*)::integer FROM public.spot_ratings WHERE spot_id = p_spot_id);
        PERFORM set_config('app.platform', coalesce(prev, ''), true);
    END
    $$
    """,
    # 2 · The bytes to delete. `kind` is the `stored_objects` column, so an
    # orphan logged by the route and one denounced by the dawn sweep are looked
    # for with the same word — that is `routes/spots.py`'s own rule and this
    # function must not change it.
    #
    # The ownership check is what makes this the only door here that returns
    # something other than a number and still discloses nothing new: with no
    # matching spot it returns no rows, which is what `RETURN` does in a
    # `RETURNS TABLE`. The blocker cannot have blocked themselves, so their own
    # spot is always visible to this `EXISTS` (§2's CHECK is what guarantees it).
    """
    CREATE FUNCTION app_spot_blobs(p_spot_id uuid)
    RETURNS TABLE (kind text, blob_key text)
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path = ''
    AS $$
    DECLARE prev text := current_setting('app.platform', true);
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM public.spots s
             WHERE s.id = p_spot_id AND s.created_by = public.app_current_user()
        ) THEN
            RETURN;
        END IF;
        PERFORM set_config('app.platform', 'on', true);
        RETURN QUERY
            SELECT 'spot_photos'::text, p.storage_key FROM public.spot_photos p
             WHERE p.spot_id = p_spot_id
            UNION ALL
            SELECT 'spot_photos'::text, p.display_key FROM public.spot_photos p
             WHERE p.spot_id = p_spot_id
            UNION ALL
            SELECT 'spot_tracks'::text, t.storage_key FROM public.spot_tracks t
             WHERE t.spot_id = p_spot_id;
        PERFORM set_config('app.platform', coalesce(prev, ''), true);
    END
    $$
    """,
    # 3 · The blocker's own list (§3 bis, point 4).
    #
    # It takes NO argument and cannot be pointed at anybody: the `WHERE` is
    # `app_current_user()`, evaluated inside, so with no session it returns
    # nothing and with one it returns that person's rows and nobody else's.
    # That is why it can be granted to the application role while the platform
    # door of §7 cannot.
    """
    CREATE FUNCTION app_community_blocks()
    RETURNS TABLE (id uuid, handle text, name text, created_at timestamptz)
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path = ''
    AS $$
    DECLARE
        prev text := current_setting('app.platform', true);
        me text := public.app_current_user();
    BEGIN
        IF me IS NULL THEN
            RETURN;
        END IF;
        PERFORM set_config('app.platform', 'on', true);
        RETURN QUERY
            SELECT b.id,
                   CASE
                     WHEN p.public_profile
                      AND p.display_name IS NOT NULL AND p.display_name <> ''
                     THEN p.handle
                   END,
                   coalesce(nullif(p.display_name, ''), u.name),
                   b.created_at
              FROM public.community_blocks b
              LEFT JOIN public."user" u ON u.id = b.blocked_user_id
              LEFT JOIN public.community_profile p ON p.user_id = b.blocked_user_id
             WHERE b.blocker_user_id = me
             ORDER BY b.created_at DESC;
        PERFORM set_config('app.platform', coalesce(prev, ''), true);
    END
    $$
    """,
    # 4 · Who the referent names (§3 bis, point 5). The SECOND press.
    #
    # It is the ONE door here whose whole reason is to step around the policies
    # this migration wrote: a slug and a handle resolve through `spots_lectura`
    # and `community_profile_lectura`, so once the block lands the button that
    # made it can no longer name anybody. The visibility of `spots_lectura` is
    # written out by hand inside, minus the block and nothing else.
    """
    CREATE FUNCTION app_block_target(p_spot text, p_handle text)
    RETURNS text
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path = ''
    AS $$
    DECLARE
        prev text := current_setting('app.platform', true);
        me text := public.app_current_user();
        target text;
    BEGIN
        IF me IS NULL THEN
            RETURN NULL;
        END IF;
        PERFORM set_config('app.platform', 'on', true);
        IF p_spot IS NOT NULL THEN
            -- `coalesce(..., '')` and not the bare column: `created_by` is
            -- `ON DELETE SET NULL`, so a spot whose author deleted their account
            -- would come back as NULL — indistinguishable from «no such spot»,
            -- and the route has two different answers for those two facts. The
            -- empty string is «the spot is there and nobody owns it».
            SELECT coalesce(s.created_by, '') INTO target
              FROM public.spots s
             WHERE s.slug = p_spot
               AND (s.status = 'published' OR s.created_by = me);
        ELSE
            SELECT p.user_id INTO target
              FROM public.community_profile p
             WHERE lower(p.handle) = lower(p_handle)
               AND p.public_profile
               AND p.display_name IS NOT NULL AND p.display_name <> '';
        END IF;
        PERFORM set_config('app.platform', coalesce(prev, ''), true);
        RETURN target;
    END
    $$
    """,
)


def _restrictive(table: str, author_column: str, extra: str = "") -> str:
    """The one expression, written once.

    `app_platform_read()` first: the back office moderates through 0052's
    switch and must not lose rows to somebody else's block (§2).
    """
    return f"""
        CREATE POLICY {_POLICY.format(table=table)} ON {table}
        AS RESTRICTIVE FOR SELECT
        USING (
            app_platform_read()
            {extra}
            OR NOT EXISTS (
                SELECT 1 FROM {_TABLE} b
                 WHERE b.blocker_user_id = app_current_user()
                   AND b.blocked_user_id = {table}.{author_column}
            )
        )
    """


def upgrade() -> None:
    conn = op.get_bind()

    # ------------------------------------------------------------- the table --
    op.create_table(
        _TABLE,
        # An opaque id, and it is load-bearing rather than habit: unblocking is
        # `DELETE /v1/spots/blocks/{id}` because this API never exposes a user
        # id — `author_handle` is deliberately NULL for anyone with their public
        # profile switched off, and those people can be blocked too. Keying the
        # list on a handle would have made exactly them unblockable.
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "blocker_user_id",
            sa.Text(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # CASCADE on both sides: a block is meaningless once either person is
        # gone, and `app_delete_account()` already runs as the owner, so the
        # cascade reaches these rows without needing RLS (0029's rule for
        # `community_profile`).
        sa.Column(
            "blocked_user_id",
            sa.Text(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        # Nobody blocks themselves, and this is not politeness: the restrictive
        # policies above would hide the author's OWN rows from them, which is a
        # person losing their own spots by pressing a button meant for somebody
        # else. The route refuses it too; the database is what makes the refusal
        # true for every future route.
        sa.CheckConstraint(
            "blocker_user_id <> blocked_user_id", name="ck_community_blocks_not_yourself"
        ),
        # Blocking twice is one block. The route relies on this to answer the
        # second press idempotently instead of with a 409 — an error there would
        # be a two-device race telling somebody their block did not work.
        sa.UniqueConstraint("blocker_user_id", "blocked_user_id", name="uq_community_blocks_pair"),
    )
    # The list screen: «who have I blocked», newest first.
    op.create_index("ix_community_blocks_blocker", _TABLE, ["blocker_user_id", "created_at"])
    # The platform door of §7 counts by the OTHER side, which `uq_…_pair` cannot
    # serve: its leading column is the blocker.
    op.create_index("ix_community_blocks_blocked", _TABLE, ["blocked_user_id"])

    # --------------------------------------------------------------- its RLS --
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    # Read, write and withdraw — only your own, and nobody else's at all. There
    # is deliberately no policy that lets the blocked person see the row: the
    # whole feature is that using it is not an announcement (§4).
    op.execute(
        f"""
        CREATE POLICY {_TABLE}_propios ON {_TABLE} FOR SELECT
        USING (blocker_user_id = app_current_user())
        """
    )
    op.execute(
        f"""
        CREATE POLICY {_TABLE}_alta ON {_TABLE} FOR INSERT
        WITH CHECK (blocker_user_id = app_current_user())
        """
    )
    op.execute(
        f"""
        CREATE POLICY {_TABLE}_baja ON {_TABLE} FOR DELETE
        USING (blocker_user_id = app_current_user())
        """
    )
    # §6. No edit exists, so the privilege 0026 hands out by default is removed
    # before it can become an `UPDATE 0` that nothing reports.
    op.execute(f"REVOKE UPDATE ON {_TABLE} FROM {_APP_ROLE}")
    # §7. The MECHANISM, not the frontier: without it the door below is bound by
    # `FORCE` like anybody else and counts zeros in silence. Targeted at the
    # owner, like 0052's family, so `test_grants_have_a_policy.py` does not
    # count it for `aerset_app` — which is the point of scoping it.
    op.execute(
        f"""
        CREATE POLICY {_TABLE}_platform_select ON {_TABLE} FOR SELECT
        TO aerset
        USING (app_platform_read())
        """
    )

    # ----------------------------------------------------------- the effect ---
    for table, author_column in _HIDDEN:
        op.execute(_restrictive(table, author_column))
    # The advert keeps its studio (§3). The extra half is an OR and not an AND:
    # inside your own tenant a block subtracts nothing.
    op.execute(
        _restrictive("job_postings", "created_by", extra="OR tenant_id = app_current_tenant()")
    )

    # -------------------------------------------------- the door of §7 --------
    op.execute(
        """
        CREATE FUNCTION app_platform_blocks_received(p_user_ids text[])
        RETURNS TABLE (user_id text, blocks bigint)
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = ''
        AS $$
        DECLARE prev text := current_setting('app.platform', true);
        BEGIN
            -- The switch is what lets the owner past `FORCE` on a table whose
            -- only permissive SELECT policy names a person. It is turned on for
            -- one statement and put back, exactly as 0052 and 0113 do.
            PERFORM set_config('app.platform', 'on', true);
            RETURN QUERY
                SELECT a.id, count(b.id)::bigint
                  FROM unnest(p_user_ids) AS a(id)
                  LEFT JOIN public.community_blocks b ON b.blocked_user_id = a.id
                 GROUP BY a.id;
            PERFORM set_config('app.platform', coalesce(prev, ''), true);
        END
        $$
        """
    )
    # Wait — the door reads a table whose permissive policy is
    # `blocker_user_id = app_current_user()`, and `app.platform` alone does not
    # satisfy it: `community_blocks` has no platform policy and is not getting
    # one (§7, a count and not a policy). What lets this function read is that it
    # is SECURITY DEFINER owned by the table's owner AND that `FORCE` is the only
    # thing standing in the way — so the switch is not the mechanism here, the
    # ownership is. It is set anyway because the RESTRICTIVE policies of §2 sit on
    # nothing this function touches today and on whatever it touches tomorrow.
    op.execute(f"REVOKE ALL ON FUNCTION {_DOOR} FROM PUBLIC")

    # ------------------------------------------- the two doors of §3 bis ------
    for body in _ROUTE_DOOR_BODIES:
        op.execute(body)
    for signature in _ROUTE_DOORS:
        # REVOKE first and GRANT afterwards, in that order: PostgreSQL hands
        # EXECUTE to PUBLIC by default, and a `GRANT` on top of that default
        # leaves the default underneath.
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {_APP_ROLE}")

    _probe(conn)


def _probe(conn: sa.engine.Connection) -> None:
    """What was written, read back — privileges, policies and one real refusal.

    The migration role is `NOSUPERUSER NOBYPASSRLS` in the cluster, so `FORCE`
    binds it too and every write below sets `app.user_id` first. That is the
    trap of 2026-09-09 (0107, 0108): a probe that writes into a FORCE table with
    no context dies in the PreSync hook with «new row violates row-level
    security policy», ArgoCD retries three times and the environment silently
    stays on the previous release.
    """
    # --- 1 · the grants, read back and not assumed --------------------------
    for op_name, expected in (
        ("SELECT", True),
        ("INSERT", True),
        ("DELETE", True),
        ("UPDATE", False),
    ):
        lookup = "has_table_privilege" if op_name == "DELETE" else "has_any_column_privilege"
        held = conn.execute(
            sa.text(f"SELECT {lookup}(:r, :t, :p)"),
            {"r": _APP_ROLE, "t": _TABLE, "p": op_name},
        ).scalar()
        if bool(held) is not expected:
            raise RuntimeError(
                f"{_APP_ROLE} {'lacks' if expected else 'still holds'} {op_name} on {_TABLE}: "
                "the routes and the policies disagree about what this table is for. "
                "Refusing to finish."
            )

    # --- 2 · the door is not served to the application role -----------------
    if conn.execute(
        sa.text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
        {"r": _APP_ROLE, "f": _DOOR},
    ).scalar():
        raise RuntimeError(
            f"{_APP_ROLE} can EXECUTE {_DOOR} after the REVOKE: a door that turns "
            "`app.platform` on would be reachable from the API. Refusing to finish."
        )

    # --- 2 bis · the two route doors ARE reachable from the application -----
    # The mirror of the check above, and it has to be here for the same reason:
    # a `GRANT` that did not land turns the photo cap and the blob sweep into a
    # `permission denied` on a path nobody exercises until somebody deletes a
    # spot in production.
    for signature in _ROUTE_DOORS:
        if not conn.execute(
            sa.text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
            {"r": _APP_ROLE, "f": signature},
        ).scalar():
            raise RuntimeError(
                f"{_APP_ROLE} cannot EXECUTE {signature}: the photo cap and the blob "
                "sweep of a deleted spot would fail closed. Refusing to finish."
            )

    # --- 3 · the six policies are RESTRICTIVE and they are SELECT-only ------
    # A restrictive policy written permissive by accident is the most expensive
    # typo available here: it would OR with `USING (true)` and hide nothing at
    # all, with every test of the feature still green on the table it DOES
    # cover. `pg_policies.permissive` is the only place that says which it is.
    for table in [t for t, _ in _HIDDEN] + ["job_postings"]:
        row = conn.execute(
            sa.text(
                "SELECT permissive, cmd FROM pg_policies "
                "WHERE schemaname = 'public' AND tablename = :t AND policyname = :p"
            ),
            {"t": table, "p": _POLICY.format(table=table)},
        ).first()
        if row is None:
            raise RuntimeError(f"the block policy of {table} was not created.")
        if row[0] != "RESTRICTIVE" or row[1] != "SELECT":
            raise RuntimeError(
                f"{_POLICY.format(table=table)} is {row[0]}/{row[1]} and must be "
                "RESTRICTIVE/SELECT: a permissive one ORs with the read policy and "
                "hides nothing; a FOR ALL one reaches writes it was never meant to."
            )

    # --- 4 · one row, refused for the RIGHT reason --------------------------
    # Blocking yourself. The CHECK is what must answer; if the policy answers
    # first (cluster, where the role is NOBYPASSRLS and `app.user_id` is a
    # person who does not exist) that is the same refusal by another name, and
    # anything else is this probe measuring something other than the boundary.
    conn.execute(sa.text("SELECT set_config('app.user_id', 'probe-0121-user', true)"))
    try:
        with conn.begin_nested():
            conn.execute(
                sa.text(
                    f"INSERT INTO {_TABLE} (blocker_user_id, blocked_user_id) "
                    "VALUES ('probe-0121-user', 'probe-0121-user')"
                )
            )
    except sa.exc.IntegrityError as exc:
        named = str(exc)
        if (
            "ck_community_blocks_not_yourself" not in named
            and "blocker_user_id_fkey" not in named
            and "blocked_user_id_fkey" not in named
        ):
            raise RuntimeError(
                f"blocking yourself was refused by something else: {named[:200]}"
            ) from exc
    except sa.exc.ProgrammingError as exc:
        if "row-level security" not in str(exc):
            raise RuntimeError(
                f"the self-block probe never reached a boundary: {str(exc)[:160]}"
            ) from exc
    else:
        raise RuntimeError(
            "a person blocked themselves: ck_community_blocks_not_yourself does not bite, "
            "and the restrictive policies would hide their own spots from them."
        )
    conn.execute(sa.text("SELECT set_config('app.user_id', '', true)"))

    print(
        "0121 · community_blocks with FORCE RLS, six RESTRICTIVE read policies "
        f"({', '.join(t for t, _ in _HIDDEN)}, job_postings), UPDATE revoked from "
        f"{_APP_ROLE}, and one platform door that returns counts. "
        "NOT measurable on a laptop: the owner is a superuser locally and ignores "
        "RLS, so what the probe proves here is the CHECK and the catalogue, not FORCE."
    )


def downgrade() -> None:
    for signature in reversed(_ROUTE_DOORS):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    op.execute(f"DROP FUNCTION IF EXISTS {_DOOR}")
    for table in ["job_postings"] + [t for t, _ in reversed(_HIDDEN)]:
        op.execute(f"DROP POLICY IF EXISTS {_POLICY.format(table=table)} ON {table}")
    op.drop_table(_TABLE)
