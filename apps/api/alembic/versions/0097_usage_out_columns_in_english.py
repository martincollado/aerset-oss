# SPDX-License-Identifier: AGPL-3.0-or-later
"""The four Spanish OUT columns of the usage functions, moved TOGETHER.

Issue **#222, phase 4**, the debt tramo 3 counted and did not pay. Migration 0095
renamed the two Spanish names that PostgreSQL holds on their own —
`app_platform_usage_periodo` and `waitlist_signup.baja_token_hash` — and wrote
down, in its own header, why these four were left behind:

    calls_con_coste   coste_conocido   primer_evento   ultimo_evento

They are **not one function's vocabulary**. `app_platform_usage_detail` (0074,
the analytical ledger) publishes the first two, and `app_platform_usage_period`
(0077, the financial ledger) publishes all four with the same meaning. Moving one
function leaves the same fact with two names across the two ledgers of ADR-037,
which is strictly worse than leaving both in Spanish. So this migration moves
**both or neither**, and that is the only reason it is one migration and not two.

## The mechanics, measured before a line was written (local, 2026-08-20)

**An OUT column name cannot be moved in place. Neither form exists.**

    CREATE OR REPLACE FUNCTION app_platform_usage_detail(...)
      RETURNS TABLE (..., calls_with_cost bigint, ...)
    -> ERROR: cannot change return type of existing function
       DETAIL: Row type defined by OUT parameters is different.
       HINT:  Use DROP FUNCTION ... first.

    ALTER FUNCTION app_platform_usage_detail(...) RENAME COLUMN ... TO ...
    -> ERROR: syntax error at or near "COLUMN"

That is the difference with 0095's cheap half: `ALTER FUNCTION ... RENAME TO`
moves a function's NAME keeping `prosrc` and `proacl` byte for byte, and there is
no equivalent for what it returns. So both go through `DROP` + `CREATE` and pay
the belt below — the same price 0095 paid for the two waitlist definers, and for
the same underlying reason (an argument name and an OUT column are both part of
the function's signature, not of its body).

**What each one held before the swap**, read out of the catalogue rather than out
of 0074 and 0077's source, because what has to come back is what IS granted:

    app_platform_usage_detail   md5(prosrc)=0fabe1e1...  proacl={aerset=X/aerset}
    app_platform_usage_period   md5(prosrc)=b27059f7...  proacl={aerset=X/aerset}

**Nobody but the owner may execute them, and that is not an omission to fix
here.** 0074 and 0077 revoked `PUBLIC` and granted nothing, which is right: both
readers — `analitica.py` and `finanzas.py`, in the back office — connect as the
owner. `aerset_app` has no `EXECUTE` and must not get one in passing; a
migration that renames columns is not where a privilege is widened. So the
re-issue below is a `REVOKE ... FROM PUBLIC` and no `GRANT` at all, which
reproduces the ACL above exactly.

## The names

`calls_with_cost` and `known_cost` are word-for-word, because that pair is a
DENOMINATOR and its numerator (0074's whole argument: `count(<column>)` counts
the non-nulls, so `coalesce(sum(...), 0)` means «the cost of what could be
priced» and not «the cost»). Renaming one of the two and not the other would
break the pair that makes the zero honest.

`first_event_at` / `last_event_at` carry the `_at` suffix this repository puts on
every `timestamptz` (`created_at`, `revoked_at`, `reviewed_at`, `last_used_at`;
`flown_on` for a date). `first_event` would have been the only bare one, and a
rename is the cheapest moment to stop that — it changes no meaning and no shape.

## What does NOT move, and it is the trap this tramo already knows

**The payload keys.** `analitica.py`'s `CosteDeAccion.llamadas_con_coste` is read
by `apps/backoffice-web/src/lib/api.ts` and painted by `analitica.astro`, so it
is COPY FOR A SCREEN and moves only when the screen moves with it — the wire seam
tramo 3 wrote down for `Advisory.field` behind `OperatorWarningOut.campo`. It
happens to be spelled differently from the column already (`llamadas_` against
`calls_`), and this migration makes that a DECISION instead of a coincidence:
there is a comment at the seam in `analitica.py` saying which side is which.

**The rest of `usage_events`.** The `kind` values (`agent_query`, `map_load`, …)
are DATA — the vocabulary the API writes and the panel reads — and this phase does
not touch data. Nor does 0052's `app_platform_usage()`, whose columns are already
English.
"""

import sqlalchemy as sa
from alembic import op

revision = "0097"
#: 0096 belongs to another slice of this same wave. Chained behind it and not in
#: parallel: two migrations hanging off 0095 are two heads, and `alembic upgrade
#: head` refuses to choose.
down_revision = "0096"
branch_labels = None
depends_on = None


_DETAIL = "app_platform_usage_detail(timestamptz, timestamptz)"
_PERIOD = "app_platform_usage_period(timestamptz, timestamptz)"


# --- 0074, the analytical ledger: per tenant and per kind --------------------
#
# The body is 0074's, transcribed with its comments translated and NOTHING else
# changed: same aggregation, same half-open window, same switch turned on and
# restored. A `DROP` + `CREATE` is the only way to move the two column names, so
# the body travels with them whether or not it needed to.

_DETAIL_FUNCTION = """
CREATE FUNCTION app_platform_usage_detail(p_since timestamptz, p_until timestamptz)
RETURNS TABLE (
    tenant_id text,
    kind varchar,
    calls bigint,
    calls_with_cost bigint,
    known_cost bigint
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT u.tenant_id,
               u.kind,
               count(*)::bigint,
               -- `count(<column>)` counts the NON-NULLS. This is the whole of
               -- migration 0074: without it, the sum below reads as «the cost»
               -- when it is «the cost of what could be priced».
               count(u.cost_nanoeuros)::bigint,
               coalesce(sum(u.cost_nanoeuros), 0)::bigint
        FROM public.usage_events u
        WHERE u.created_at >= p_since
          AND u.created_at < p_until
        GROUP BY u.tenant_id, u.kind;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

#: 0074's body verbatim, for `downgrade()`.
_DETAIL_FUNCTION_0074 = """
CREATE FUNCTION app_platform_usage_detail(p_since timestamptz, p_until timestamptz)
RETURNS TABLE (
    tenant_id text,
    kind varchar,
    calls bigint,
    calls_con_coste bigint,
    coste_conocido bigint
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT u.tenant_id,
               u.kind,
               count(*)::bigint,
               count(u.cost_nanoeuros)::bigint,
               coalesce(sum(u.cost_nanoeuros), 0)::bigint
        FROM public.usage_events u
        WHERE u.created_at >= p_since
          AND u.created_at < p_until
        GROUP BY u.tenant_id, u.kind;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""


# --- 0077, the financial ledger: per kind, no tenant -------------------------
#
# The absence of `tenant_id` is this function's signature made into a frontier
# (ADR-037) and it stays absent. Returning it here would invite building the
# analytical split from the wrong ledger.

_PERIOD_FUNCTION = """
CREATE FUNCTION app_platform_usage_period(p_since timestamptz, p_until timestamptz)
RETURNS TABLE (
    kind varchar,
    calls bigint,
    calls_with_cost bigint,
    known_cost bigint,
    first_event_at timestamptz,
    last_event_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT u.kind,
               count(*)::bigint,
               -- 0074's denominator, kept: `count(<column>)` counts the
               -- NON-NULLS, and without it the cost below reads as the total.
               count(u.cost_nanoeuros)::bigint,
               coalesce(sum(u.cost_nanoeuros), 0)::bigint,
               min(u.created_at),
               -- Migration 0077's column. A date that stops moving is a counter
               -- that stopped writing, and that raises no error anywhere.
               max(u.created_at)
        FROM public.usage_events u
        WHERE u.created_at >= p_since
          AND u.created_at < p_until
        GROUP BY u.kind;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

#: 0077's body verbatim (under the name 0095 gave it), for `downgrade()`.
_PERIOD_FUNCTION_0077 = """
CREATE FUNCTION app_platform_usage_period(p_since timestamptz, p_until timestamptz)
RETURNS TABLE (
    kind varchar,
    calls bigint,
    calls_con_coste bigint,
    coste_conocido bigint,
    primer_evento timestamptz,
    ultimo_evento timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT u.kind,
               count(*)::bigint,
               count(u.cost_nanoeuros)::bigint,
               coalesce(sum(u.cost_nanoeuros), 0)::bigint,
               min(u.created_at),
               max(u.created_at)
        FROM public.usage_events u
        WHERE u.created_at >= p_since
          AND u.created_at < p_until
        GROUP BY u.kind;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""


def _recreate(signature: str, body: str) -> None:
    """Drop, create and re-issue the ACL — the three as one step.

    They are not three a reader may reorder: between the `DROP` and the `REVOKE`
    the function is executable by `PUBLIC`, which is PostgreSQL's default for
    anything freshly created. Inside Alembic's transaction nobody can observe
    that, and keeping the three together is what stops a later edit moving the
    `DROP` and leaving the grants behind. Same shape as 0095's `_recreate`, with
    no `GRANT` loop because these two are the owner's alone.
    """
    op.execute(f"DROP FUNCTION {signature}")
    op.execute(body)
    op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")


def _check_no_public_execute(conn, signatures: tuple[str, ...]) -> None:
    """The belt, borrowed whole from 0095 and for the same reason.

    `DROP` + `CREATE` is the only way to move an OUT column, and its price is
    that the ACL reverts to the default — `EXECUTE` to `PUBLIC`. On a
    `SECURITY DEFINER` that turns `app.platform` on over `usage_events`, that is
    every tenant's metered consumption served to whoever holds the app role's
    connection: the hole 0063 found on `app_tenant_by_domain`, whose `proacl` was
    NULL while this repository cited it as the model of «`EXECUTE` revoked from
    `PUBLIC`».

    So it is read back rather than asserted in prose, and `PUBLIC` is read the
    way PostgreSQL writes it: an entry with an EMPTY grantee (`=X/aerset`). A
    `proacl` of NULL says the same thing by omission — «defaults», i.e. PUBLIC —
    so NULL fails here too.
    """
    for signature in signatures:
        acl = conn.execute(
            # `CAST(... AS regprocedure)` and not `:sig::regprocedure`: the `::`
            # right after a bind parameter is read as part of the placeholder.
            sa.text("SELECT proacl::text FROM pg_proc WHERE oid = CAST(:sig AS regprocedure)"),
            {"sig": signature},
        ).scalar_one()
        entries = [] if acl is None else acl.strip("{}").split(",")
        if acl is None or any(entry.startswith("=") for entry in entries):
            raise RuntimeError(
                f"0097: `{signature}` came out of DROP+CREATE executable by PUBLIC "
                f"(proacl={acl!r}). A SECURITY DEFINER that reads usage_events across "
                f"tenants, open to PUBLIC, is every tenant's spend served to whoever asks."
            )


#: The four names that had to disappear from the catalogue, and the two that had
#: to appear in both functions. Checked after the swap, because the whole reason
#: this is one migration is that a half-done rename leaves one fact with two
#: names across the two ledgers — and a half-done one raises no error: the
#: function that kept the old column keeps working perfectly for its own reader.
_GONE = ("calls_con_coste", "coste_conocido", "primer_evento", "ultimo_evento")
_SHARED = ("calls_with_cost", "known_cost")


def _check_the_vocabulary_moved_whole(conn) -> None:
    """Both functions, one vocabulary. Read out of `pg_proc`, not asserted."""
    rows = conn.execute(
        sa.text(
            "SELECT p.proname, coalesce(array_to_string(p.proargnames, ' '), '') "
            "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'public' "
            "  AND p.proname IN ('app_platform_usage_detail', 'app_platform_usage_period')"
        )
    ).all()
    if len(rows) != 2:
        raise RuntimeError(f"0097: expected both usage functions, found {rows!r}")
    for name, argnames in rows:
        for old in _GONE:
            if old in argnames.split():
                raise RuntimeError(
                    f"0097: `{name}` still publishes `{old}`. The two ledgers of ADR-037 "
                    f"would name the same fact two ways, and nothing would fail."
                )
        for shared in _SHARED:
            if shared not in argnames.split():
                raise RuntimeError(f"0097: `{name}` does not publish `{shared}` after the rename")


def upgrade() -> None:
    conn = op.get_bind()

    _recreate(_DETAIL, _DETAIL_FUNCTION)
    _recreate(_PERIOD, _PERIOD_FUNCTION)

    _check_no_public_execute(conn, (_DETAIL, _PERIOD))
    _check_the_vocabulary_moved_whole(conn)

    print(
        "0097: app_platform_usage_detail and app_platform_usage_period now publish "
        "calls_with_cost / known_cost (and the period one first_event_at / last_event_at); "
        "EXECUTE is the owner's alone on both."
    )


def downgrade() -> None:
    conn = op.get_bind()
    _recreate(_DETAIL, _DETAIL_FUNCTION_0074)
    _recreate(_PERIOD, _PERIOD_FUNCTION_0077)
    # The belt is not symmetric prose: going back also goes through DROP+CREATE,
    # so it can also come out open to PUBLIC.
    _check_no_public_execute(conn, (_DETAIL, _PERIOD))
