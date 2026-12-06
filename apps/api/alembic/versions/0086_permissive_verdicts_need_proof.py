# SPDX-License-Identifier: AGPL-3.0-or-later
"""A stored PERMISSIVE verdict without its proof is degraded, and cannot be written again.

Issue **#221**. `classify()` has always failed closed — an unreachable service
yields `desconocido`, never `libre` — and that was never in doubt. What was
missing is the other end: a ROW can carry `libre` without ever having been
through the classifier, and every screen painted it green.

Measured in local before a line was written: «Faro del Caballo»
(`43,4622 / -3,4489`), `difficulty = 'libre'`, `classification =
{"reasons": [], "complete": true}`, `classified_at` identical to `created_at`
down to the microsecond — i.e. nothing was ever asked — and the point falls
inside **five** overlapping polygons of the Santoña marshes. With #195 (no
scheduled refresh, deliberately) that verdict is permanent.

## The rule, and why it is asymmetric

A permissive verdict (`libre`, `sencillo`) is only shown when its stored detail
carries the three POSITIVE statements the real classifier always leaves:
`covered`, `zones_available` and `protected_available`, all three `true`.
**A missing key degrades to `desconocido`** — «Sin comprobar. No significa que
esté libre» — which is `tax_alarm()`'s rule applied here: absence is not
conformity, it is nobody having said anything, and "nobody said anything" is the
exact shape of all four ways this breaks (a seed, an import, a partial network
failure, an older version of this code).

The restrictive ones (`urbano`, `restringido`, `sin_cobertura`) are NOT touched:
they are shown verbatim. Over-warning is acceptable — it costs a drive — and
degrading a `restringido` for having a thin detail would REMOVE a warning, which
is the very failure all of this exists to prevent. Show less, never something
different.

## What this migration does, in two halves

1. **Degrades** the unproven permissive rows to `desconocido`, counting first.
2. **Adds the VALIDATED `CHECK`** that stops another one being written. That is
   the half that actually closes: `aerset_domain.spots.check_storable` is the
   courtesy — a readable 422 instead of a 500 — but the Faro row did not arrive
   through any route of this product, it arrived through a hand-written
   `INSERT`, and only the database stops that.

**Validated and not `NOT VALID`**, even though 0066 chose the opposite for
`ck_documents_kind`. The difference is that this migration FIXES the offending
rows three lines earlier, so validation cannot fail on old data; and
`NOT_VALIDATED_WITH_REASON` in `test_validated_constraints.py` (#174) is empty and
may only shrink. A validated `ADD CONSTRAINT` takes an `ACCESS EXCLUSIVE` while
it counts: measured, 7 rows in local and **0 spots in stg and production** (#62
measured it and it still holds), so the count is instant.

## THE `FORCE` TRAP, ninth time in this repository and the first over a REPAIR `UPDATE`

`spots` is `ENABLE` + `FORCE ROW LEVEL SECURITY` (0029) and this migration runs
as the OWNER role. `FORCE` binds the owner too, so with no precautions:

- `SELECT count(*) FROM spots` goes through `spots_lectura`
  (`status = 'published' OR created_by = app_current_user()`) — with no context
  set it counts published rows only, so a hidden or draft spot carrying a hollow
  verdict **would not be seen and would not be fixed**.
- `UPDATE spots` goes through `spots_edicion` (`created_by = app_current_user()`),
  and with no context `app_current_user()` is NULL: **the `UPDATE` matches NO
  row, raises nothing and returns zero**. The deployment would go green with
  Faro's verdict untouched.

It is invisible in local, because the `aerset` role the Postgres image creates
is a superuser and superusers ignore RLS entirely; in production the owner is an
ordinary CNPG role. Same blindness documented by migrations 0021, 0048, 0049,
0051, 0052, 0063, 0069 and 0076.

**`FORCE` is lifted for the repair, exactly as 0076 did**, which is the only
option that allows COUNTING the truth: `ALTER TABLE` takes an `ACCESS EXCLUSIVE`,
`FORCE` binds only the owner (`aerset_app` is neither the owner nor a member of
it) and everything runs inside Alembic's transaction, so the window is demonstrably
unobservable. The alternatives are rejected for the same reasons as there: `SET
row_security = off` fails loudly asking for this very `ALTER`, and a new platform
policy would be building a permanent capability to use once.

**And the belt is the VALIDATED `CHECK`, just as it was a `NOT NULL` there.**
`ALTER TABLE ... ADD CONSTRAINT` is DDL and does not go through RLS, so it sees
the rows the `SELECT` hides: had the `UPDATE` taken zero rows because of the
trap, **this migration crashes with `violates check constraint` instead of
finishing green**. Verified in local by adding the offending row and re-adding
the constraint: it fails naming it.

## The three numbers are PRINTED

They go to the migration Job's output, which is what stays in the deployment
record: what RLS let us see, what was really there, and what was degraded.
Without them the repair would be an assumption, and the assumption is exactly
what the `FORCE` trap rewards. A zero here is legitimate (stg and production hold
no spots at all), so what must NOT be done is failing on a zero — the correct
check is about the MECHANISM, and that is the `CHECK`.

## Going down is an honest no-op

`downgrade` drops the constraint and the function and **does not undo the
degradation**: it cannot. The information needed to restore a `libre` is exactly
what those rows never had, which is the whole point. Putting `libre` back by eye
would be inventing the verdict this migration exists not to invent.

Revision ID: 0086
Revises: 0085
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0086"
down_revision = "0085"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: The verdicts that claim the sky is clear. A LITERAL copy of
#: `aerset_domain.spots.PERMISSIVE_VERDICTS`, written here because a migration
#: does not import from the domain: what was applied six months ago cannot change
#: because somebody edits a file today. Same discipline as 0084's `_VOCABULARIO`,
#: and `packages/shared-domain/tests/test_proven_verdict.py` crosses the two
#: copies by reading this file with `ast`.
_PERMISSIVE = ("libre", "sencillo")

#: A literal copy of `aerset_domain.spots.VERDICT_PROOF_KEYS`, for the same reason.
#:
#: **These are the names `community/classification.py` WRITES**, not the
#: parameters of `classify()`: the argument is called `airspace_available` and the
#: stored key is `zones_available`. Reading the wrong name would raise no error at
#: all — it would degrade the entire map to `desconocido`, silently and for ever.
_PROOF_KEYS = ("covered", "zones_available", "protected_available")


def _proven_sql(column: str = "classification") -> str:
    """ "This detail carries all three statements", in SQL.

    `coalesce(..., false)` is not decoration: `classification` can be `'{}'` and
    `'{}'::jsonb -> 'covered'` is NULL, so without it the comparison is NULL, the
    `NOT` is NULL and **the hollow row falls outside the very `WHERE` that exists
    to fix it**. The same NULL inside a `CHECK` reads as "passes", which is the
    opposite direction from the one this file needs.
    """
    return " AND ".join(
        f"coalesce({column} -> '{key}' = 'true'::jsonb, false)" for key in _PROOF_KEYS
    )


def _unproven_sql() -> str:
    """The rows that claim too much: permissive, and without the three marks."""
    listed = ", ".join(f"'{v}'" for v in _PERMISSIVE)
    return f"difficulty IN ({listed}) AND NOT ({_proven_sql()})"


#: Appended to a degraded row's `reasons`. APPENDED and not replaced: a degraded
#: `sencillo` may carry the protected areas that WERE found, and throwing them
#: away would hide information that is still true.
_REASON = (
    "Este veredicto se guardó sin la comprobación completa, así que ya no se "
    "muestra como comprobado (issue #221). Vuelve a comprobarlo."
)


def _degrade(conn) -> None:
    """Both halves, with the guard demonstrably lifted."""
    condition = _unproven_sql()

    # 1. The LIE, taken BEFORE touching anything: what the obvious query would
    #    have answered. In production that is whatever RLS allows; on a laptop it
    #    matches the truth, because there the owner is a superuser.
    apparent = conn.execute(sa.text(f"SELECT count(*) FROM spots WHERE {condition}")).scalar_one()

    # 2. Lift `FORCE`. ACCESS EXCLUSIVE, inside Alembic's transaction.
    op.execute("ALTER TABLE spots NO FORCE ROW LEVEL SECURITY")

    # 3. And CHECK it. A "real" count taken with the guard still on would be
    #    another lie with better prose.
    still_forced = conn.execute(
        sa.text("SELECT relforcerowsecurity FROM pg_class WHERE oid = 'public.spots'::regclass")
    ).scalar_one()
    if still_forced:
        raise RuntimeError(
            "0086: could not lift FORCE ROW LEVEL SECURITY on `spots`, so every "
            "count from here on would be the one RLS allows rather than the real "
            "one. Aborting before touching any row."
        )

    real = conn.execute(sa.text(f"SELECT count(*) FROM spots WHERE {condition}")).scalar_one()

    # 4. Degrade. `complete` goes to `false` because that is literally what
    #    happened — it could not be checked — and it is what the spot sheet
    #    already reads to print the caveat.
    degraded = conn.execute(
        sa.text(
            f"""
            UPDATE spots
               SET difficulty = 'desconocido',
                   classification = classification
                       || jsonb_build_object(
                            'complete', false,
                            'degraded_by', '0086',
                            'reasons',
                              coalesce(classification -> 'reasons', '[]'::jsonb)
                              || to_jsonb(ARRAY[:reason])
                          )
             WHERE {condition}
            """
        ),
        {"reason": _REASON},
    ).rowcount

    left = conn.execute(sa.text(f"SELECT count(*) FROM spots WHERE {condition}")).scalar_one()

    # 5. Put the guard back BEFORE asserting anything, so a failing assertion
    #    cannot leave the table without `FORCE`.
    op.execute("ALTER TABLE spots FORCE ROW LEVEL SECURITY")

    print(
        f"0086: permissive verdicts with no proof — RLS showed {apparent}, "
        f"there were {real}, degraded {degraded}."
    )

    if degraded != real or left:
        raise RuntimeError(
            f"0086: the degradation does not add up. There were {real}, "
            f"{degraded} were degraded and {left} remain."
        )


def upgrade() -> None:
    conn = op.get_bind()

    _degrade(conn)

    # The belt, and the half that really closes. VALIDATED: had the `UPDATE`
    # above taken zero rows because of the `FORCE` trap, this is DDL — it does
    # not go through RLS — and it blows up with «violates check constraint»
    # instead of leaving the deployment green with the hollow verdict intact.
    op.execute(
        f"ALTER TABLE spots ADD CONSTRAINT ck_spots_permissive_verdict_proven "
        f"CHECK (difficulty NOT IN ({', '.join(repr(v) for v in _PERMISSIVE)}) "
        f"OR ({_proven_sql()}))"
    )

    # ── "Volver a comprobar": the only write of a verdict that is NOT the author's
    #
    # Anybody with a session can press that button on the spot sheet, and that
    # decision is the point. `spots_edicion` says `created_by = app_current_user()`,
    # so the author's own write already fits — but the classification is **the one
    # column of that row that is not its author's content**: our engine computes it
    # from ENAIRE and MITECO over a public coordinate. Leaving it to the author
    # alone leaves everybody else staring for ever at a «Sin comprobar» nobody can
    # fix, which is #211's dead end with the crew record all over again.
    #
    # Opening it with a policy would be an error of AXIS: RLS is per ROW, so a
    # `FOR UPDATE USING (true)` policy would hand anyone the whole row — the name,
    # the pin, the cautions. Hence a `SECURITY DEFINER` function that writes THREE
    # columns and no others, with its signature as the frontier.
    #
    # It turns `app.platform` on and restores it, like the other seven: it runs as
    # the owner and `FORCE` binds the owner, so without the switch the `UPDATE`
    # would return zero rows with no error whatsoever. The policy that lets it
    # through is `spots_platform_update` (0052), targeted `TO aerset`: the
    # application role can neither turn that switch on by itself nor match that
    # policy, so this function is the only door.
    #
    # **Its arguments are not trusted**: a caller could ask it to write `libre`
    # with an empty detail. It cannot — the `CHECK` above applies to this `UPDATE`
    # like to any other, and that is precisely why the constraint lives on the
    # table and not in the route.
    #
    # It returns the row count and not the row: the caller already holds the
    # verdict it just computed, and returning `SETOF spots` would turn this into a
    # way of reading a spot around `spots_lectura`.
    op.execute(
        """
        CREATE FUNCTION app_reclassify_spot(
            p_spot_id uuid,
            p_difficulty text,
            p_classified_at timestamptz,
            p_classification jsonb
        ) RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
        AS $$
        DECLARE
            prev text := current_setting('app.platform', true);
            n integer;
        BEGIN
            PERFORM set_config('app.platform', 'on', true);
            UPDATE public.spots
               SET difficulty = p_difficulty,
                   classified_at = p_classified_at,
                   classification = p_classification
             WHERE id = p_spot_id;
            GET DIAGNOSTICS n = ROW_COUNT;
            PERFORM set_config('app.platform', coalesce(prev, ''), true);
            RETURN n;
        END
        $$
        """
    )
    # `PUBLIC` does not execute it: PostgreSQL's default is to grant it to
    # everybody, which is what ADR-006 wrote down and what 0063 found unenforced
    # on `app_tenant_by_domain`.
    op.execute("REVOKE ALL ON FUNCTION app_reclassify_spot FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_reclassify_spot TO aerset_app")

    # `updated_at` is deliberately NOT touched, which is why it is absent from the
    # `UPDATE` above: that column says when the SPOT changed, and re-checking the
    # airspace does not change the place. Same decision as renaming an assistant
    # conversation (#139). The verdict's date is `classified_at`, which is written.


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_reclassify_spot(uuid, text, timestamptz, jsonb)")
    # Only the constraint. The degradation is NOT undone: the data needed to
    # restore a `libre` is exactly what those rows never had.
    op.execute("ALTER TABLE spots DROP CONSTRAINT IF EXISTS ck_spots_permissive_verdict_proven")
