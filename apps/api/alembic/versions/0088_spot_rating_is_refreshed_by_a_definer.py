# SPDX-License-Identifier: AGPL-3.0-or-later
"""`rating_avg` is recomputed by ONE writer, and the voter is not it.

Issue **#227**. Rating a spot ran `UPDATE spots SET rating_avg, rating_count`
under the VOTER's session. `spots_edicion` (0029) is
`created_by = app_current_user()` and the voter is never the author — rating your
own spot is refused three lines earlier — so the statement matched no row, raised
nothing, and the route answered **204**. `rating_avg` was never updated, by
construction, in every environment.

**Tenth instance of the pattern this repository documents** (an operation the
`GRANT` allows and RLS denies answers zero instead of failing), and the first on
the aggregate that orders the public map: `/v1/public/spots` sorts by
`rating_count DESC` and `hobby_score` weighs `rating_avg`.

## Measured before a line was written (local, 2026-08-14)

With the `aerset_app` role and `app.user_id` set to a NON-author:

```
INSERT INTO spot_ratings (...)      →  INSERT 0 1
UPDATE spots SET rating_avg = ...   →  UPDATE 0        ← no error, no warning
SELECT rating_avg, rating_count     →  NULL, 0         ← with 2 ratings in front
```

Same statement, same role, with the AUTHOR in the context: `UPDATE 1`. And
`has_table_privilege('aerset_app','spots','UPDATE')` is `true`, which is the
whole shape of the trap: the privilege is there, the policy is what says no, and
a policy says no by matching nothing.

The damage was already on disk: «Faro del Caballo» carried `rating_count = 0`
with a real 4-star rating against it.

## The way out: a definer, not a computation at serving time

The two options in the issue were weighed with the measurement in hand.

**Computing on read** — dropping the denormalised columns and aggregating in
every query — was rejected on three counts, and none of them is «it is more
work». It touches every reader (`/v1/public/spots`, the author page, the panel,
`/v1/spots/{slug}`, the search, `spots.py::hobby_score`) so the blast radius is
the whole map rather than one route; the public map sorts by `rating_count`,
which would turn a bounded index scan into a `GROUP BY` over `spot_ratings` on
the one endpoint with no session in front of it; and `app_delete_account()`
(0039/0063/0069) already recomputes those columns, so «not storing the
aggregate» would mean rewriting the deletion path as well **and** dropping two
columns, which is irreversible, in order to fix a route.

**`app_refresh_spot_rating(spot_id)`**, chosen. It is the same shape as the seven
definers this repository already has: `SECURITY DEFINER`, `SET search_path`,
`EXECUTE` revoked from `PUBLIC` and granted to `aerset_app`, `app.platform`
turned on and restored. Its signature is the frontier — one `uuid` in, a row
count out — so it cannot be used to write anything else or to read a spot around
`spots_lectura`. It **returns the row count**, exactly like
`app_apply_subscription()` (0021), so a write that hit nothing gets logged
instead of being answered with a 204.

## And it is the ONLY writer, which is why `app_delete_account` is rewritten

The recompute existed in two places — the route and `app_delete_account` — and
the second one was the correct one. Leaving both would keep two copies of a rule
that is not obvious (recompute, never decrement; `NULL` and not `0` when the last
vote goes), and the day one of them learns something the other does not, a spot's
average would change formula depending on whether the last thing that touched it
was a vote or an account deletion. Nothing would fail.

So `app_delete_account` stops carrying its copy and calls this function once per
spot. Three things about that decision, because rewriting a `SECURITY DEFINER`
over `FORCE` tables is not free (the precedent that says so is `app_award_points`
in 0079, which was deliberately NOT rewritten):

  - It is `CREATE OR REPLACE` and not `DROP` + `CREATE`: the signature and the
    `OUT` columns do not move, so the ACL is preserved and there is no window in
    which the function does not exist.
  - The **loop replaces two statements with N calls**, and N is the number of
    spots the departing person voted on. It is not a set operation any more, and
    that is acceptable here and only here: it runs once, inside the transaction
    that deletes an account.
  - The two statements it replaces were the `UPDATE ... FROM (GROUP BY)` and the
    `UPDATE ... SET rating_avg = NULL` for spots left with no votes. **One
    statement covers both**: an aggregate with no `GROUP BY` always returns one
    row, so with zero ratings `AVG` is `NULL` and `COUNT` is `0`. That is a
    simplification, not a change of behaviour, and it is pinned twice — by
    `test_definer_under_force.py::test_deleting_an_account_recalculates_ANOTHER
    _persons_spot`, which asserts `NULL` / `0`, and by
    `test_spot_rating_refresh.py::test_the_last_vote_leaving_puts_the_average_back
    _to_NULL`.

`app_delete_account` no longer names `spots` textually, so
`test_definer_under_force.py`'s sweep no longer looks at it for that table — it
still does for `tenant_settings` and `documents`, which it still names and for
which it still turns the switch on. The write it delegates is covered because the
function it delegates to names `public.spots` in its own body, which is the only
thing that sweep can see.

## THE `FORCE` TRAP AGAIN, and this time on the REPAIR

`spots` is `ENABLE` + `FORCE ROW LEVEL SECURITY` (0029) and this migration runs
as the owner. `FORCE` binds the owner too, so with no precautions the repair
`UPDATE` matches **no row, raises nothing and returns zero** — the deployment
goes green with every stale average intact. That is 0086's finding, one migration
ago, and it is invisible on a laptop because the local owner is a superuser.

`FORCE` is lifted for the repair, exactly as 0076 and 0086 did, and the lift is
**verified against `pg_class`** rather than assumed: a count taken with the guard
still on would be another lie with better prose. The alternative — turning
`app.platform` on and leaning on `spots_platform_select`/`_update` (0052), which
is what 0087 does one migration ago — was rejected for one reason: if those
policies were ever dropped, the repair AND the count that checks it would both be
capped to published rows, so the check would pass vacuously. `relforcerowsecurity`
is read straight from the catalogue and cannot lie that way.

**The belt is the leftover count.** After repairing, with the guard still lifted,
zero rows may remain out of sync; otherwise the migration raises. Unlike 0086 —
where a zero is legitimate and the belt had to be a `CHECK` — here the invariant
is directly checkable. A `CHECK` was not available anyway: the constraint would
have to compare a row against another table.

**The repair goes through the function**, one call per spot, so the recompute is
written once in this file too and a broken function fails the migration loudly.

## The three numbers, measured in local on 2026-08-14 and PRINTED at deploy

7 spots, 2 with ratings, **1 out of sync** («Faro del Caballo»: stored
`NULL / 0`, real `4.00 / 1`). stg and production hold no spots at all (#62), so
there the three numbers are zeros and that is correct — which is why this
migration does NOT fail on a zero. What it fails on is a leftover.

## Going down

The function is dropped and `app_delete_account` goes back to the 0069 body,
verbatim. The repaired rows are NOT unrepaired: the previous values were wrong
and there is nothing to restore them to.

Revision ID: 0088
Revises: 0087
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0088"
down_revision = "0087"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# --- 1. The one writer -------------------------------------------------------

_REFRESH = """
CREATE FUNCTION app_refresh_spot_rating(p_spot_id uuid)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    n integer;
BEGIN
    -- The switch of 0052. Without it this runs as the owner under `FORCE`,
    -- `spots_edicion` asks for `created_by = app_current_user()` and the UPDATE
    -- takes ZERO rows with no error at all — which is literally the issue.
    PERFORM set_config('app.platform', 'on', true);

    -- RECOMPUTED, never incremented. An average adjusted by hand drifts the
    -- moment somebody edits their vote, and drift in a number people choose
    -- where to drive by is not something anybody notices until it is badly
    -- wrong.
    --
    -- One statement covers both cases: an aggregate with no `GROUP BY` always
    -- returns one row, so with no votes `AVG` is NULL and `COUNT` is 0 — which
    -- is exactly what has to be written when the last vote goes.
    --
    -- `updated_at` is deliberately absent, and that absence is the decision:
    -- that column says when THE PLACE changed, and somebody rating it does not
    -- change the place. Same criterion as renaming an assistant conversation
    -- (#139).
    UPDATE public.spots s SET
        rating_avg = sub.avg,
        rating_count = sub.count
    FROM (
        SELECT AVG(r.rating)::numeric(3,2) AS avg, COUNT(*)::int AS count
        FROM public.spot_ratings r WHERE r.spot_id = p_spot_id
    ) sub
    WHERE s.id = p_spot_id;

    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN n;
END
$$
"""

_REFRESH_DROP = "DROP FUNCTION IF EXISTS app_refresh_spot_rating(uuid)"


# --- 2. `app_delete_account`, delegating the recompute -----------------------
#
# The 0069 body with ONE change: the two `UPDATE spots` and the switch block that
# wrapped them are replaced by a loop over `app_refresh_spot_rating`. Everything
# else — the brake, the organisations, the subscriptions, the file keys and their
# comments — is kept word for word, because it explains decisions that still
# stand. Those comments are Spanish because they are a TRANSCRIPTION of 0069;
# rewriting them here would make the two bodies harder to diff, which is the one
# thing this file needs to be easy.

_DELETE_ACCOUNT_0088 = """
CREATE OR REPLACE FUNCTION app_delete_account(p_user_id text)
RETURNS TABLE (
    orgs_borradas int,
    spots_recalculados int,
    suscripciones text[],
    claves_de_fichero text[]
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_bloqueada text;
    v_orgs text[];
    v_spots uuid[];
    v_spot uuid;
    v_subs text[];
    v_claves text[];
    prev text;
BEGIN
    -- El freno, antes de tocar nada. Organizaciones donde esta persona
    -- es propietaria, hay más miembros y no hay otro propietario.
    -- `member` y `organization` son de Better Auth y no llevan RLS.
    SELECT o.id INTO v_bloqueada
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id AND m.role = 'owner'
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) > 1
      AND NOT EXISTS (
            SELECT 1 FROM public.member x
            WHERE x."organizationId" = o.id AND x.role = 'owner'
              AND x."userId" <> p_user_id
      )
    LIMIT 1;

    IF v_bloqueada IS NOT NULL THEN
        RAISE EXCEPTION 'sole_owner_with_members'
            USING DETAIL = v_bloqueada;
    END IF;

    -- Las organizaciones que se van con la persona: aquellas en las que
    -- está sola. Donde hay más gente, solo se marcha ella (su fila de
    -- `member` cae por CASCADE al borrar el usuario).
    SELECT coalesce(array_agg(o.id), '{}') INTO v_orgs
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) = 1;

    -- Qué spots ha votado. Se anota AHORA porque el borrado del usuario
    -- se lleva sus votos por CASCADE, y después ya no habría forma de
    -- saber a cuáles hay que recalcularles la media.
    --
    -- Esta lectura NO necesita el interruptor: `spot_ratings_lectura` es
    -- `USING (true)`. Si esa política se aprieta algún día, esto vuelve a salir
    -- vacío en silencio — y `spot_ratings` no tiene política de plataforma que
    -- encender, así que haría falta escribirla.
    SELECT coalesce(array_agg(DISTINCT spot_id), '{}') INTO v_spots
    FROM public.spot_ratings WHERE user_id = p_user_id;

    -- Lo que hay que cancelar y lo que hay que borrar del bucket, anotado
    -- mientras las filas existen y por la MISMA función que las borra (#158).
    -- Las dos tablas llevan `FORCE`, así que sin el interruptor esto devuelve
    -- cero filas y ningún error donde el dueño es un rol ordinario. Cuando lo
    -- preguntaba la ruta —bajo la sesión de la petición, con el contexto puesto
    -- en una sola organización— devolvía la activa y ninguna más.
    prev := current_setting('app.platform', true);
    PERFORM set_config('app.platform', 'on', true);

    SELECT coalesce(array_agg(ts.stripe_subscription_id::text), '{}') INTO v_subs
    FROM public.tenant_settings ts
    WHERE ts.tenant_id = ANY(v_orgs)
      AND ts.stripe_subscription_id IS NOT NULL;

    SELECT coalesce(array_agg(d.storage_key::text), '{}') INTO v_claves
    FROM public.documents d
    WHERE d.tenant_id = ANY(v_orgs);

    PERFORM set_config('app.platform', coalesce(prev, ''), true);

    DELETE FROM public.organization WHERE id = ANY(v_orgs);
    DELETE FROM public."user" WHERE id = p_user_id;

    -- A partir de aquí se tocan spots DE OTRAS PERSONAS, que es el punto de esta
    -- función: `spots_edicion` pide `created_by = app_current_user()` y ninguno
    -- de estos lo cumple.
    --
    -- Desde la 0088 el recálculo NO se escribe aquí: lo hace
    -- `app_refresh_spot_rating`, que es el único escritor de esas dos columnas
    -- en todo el producto. Antes había dos copias de la misma regla —ésta y la
    -- de la ruta de valorar— y la de la ruta llevaba desde la 0029 sin escribir
    -- nada. Una regla con dos copias se separa, y la que se separó aquí es la
    -- que decide qué media enseña el mapa.
    --
    -- La función enciende y restaura `app.platform` por su cuenta, así que este
    -- bucle no necesita envolverse en nada.
    FOREACH v_spot IN ARRAY v_spots LOOP
        PERFORM public.app_refresh_spot_rating(v_spot);
    END LOOP;

    orgs_borradas := coalesce(array_length(v_orgs, 1), 0);
    spots_recalculados := coalesce(array_length(v_spots, 1), 0);
    suscripciones := v_subs;
    claves_de_fichero := v_claves;
    RETURN NEXT;
END
$$
"""

#: The 0069 body, for the `downgrade`. It is a transcription and cannot be
#: anything else: a migration does not import from another one.
_DELETE_ACCOUNT_0069 = """
CREATE OR REPLACE FUNCTION app_delete_account(p_user_id text)
RETURNS TABLE (
    orgs_borradas int,
    spots_recalculados int,
    suscripciones text[],
    claves_de_fichero text[]
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_bloqueada text;
    v_orgs text[];
    v_spots uuid[];
    v_subs text[];
    v_claves text[];
    prev text;
BEGIN
    SELECT o.id INTO v_bloqueada
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id AND m.role = 'owner'
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) > 1
      AND NOT EXISTS (
            SELECT 1 FROM public.member x
            WHERE x."organizationId" = o.id AND x.role = 'owner'
              AND x."userId" <> p_user_id
      )
    LIMIT 1;

    IF v_bloqueada IS NOT NULL THEN
        RAISE EXCEPTION 'sole_owner_with_members'
            USING DETAIL = v_bloqueada;
    END IF;

    SELECT coalesce(array_agg(o.id), '{}') INTO v_orgs
    FROM public.member m
    JOIN public.organization o ON o.id = m."organizationId"
    WHERE m."userId" = p_user_id
      AND (SELECT count(*) FROM public.member x WHERE x."organizationId" = o.id) = 1;

    SELECT coalesce(array_agg(DISTINCT spot_id), '{}') INTO v_spots
    FROM public.spot_ratings WHERE user_id = p_user_id;

    prev := current_setting('app.platform', true);
    PERFORM set_config('app.platform', 'on', true);

    SELECT coalesce(array_agg(ts.stripe_subscription_id::text), '{}') INTO v_subs
    FROM public.tenant_settings ts
    WHERE ts.tenant_id = ANY(v_orgs)
      AND ts.stripe_subscription_id IS NOT NULL;

    SELECT coalesce(array_agg(d.storage_key::text), '{}') INTO v_claves
    FROM public.documents d
    WHERE d.tenant_id = ANY(v_orgs);

    PERFORM set_config('app.platform', coalesce(prev, ''), true);

    DELETE FROM public.organization WHERE id = ANY(v_orgs);
    DELETE FROM public."user" WHERE id = p_user_id;

    prev := current_setting('app.platform', true);
    PERFORM set_config('app.platform', 'on', true);

    UPDATE public.spots s SET
        rating_avg = sub.avg,
        rating_count = sub.count
    FROM (
        SELECT spot_id, AVG(rating)::numeric(3,2) AS avg, COUNT(*) AS count
        FROM public.spot_ratings WHERE spot_id = ANY(v_spots)
        GROUP BY spot_id
    ) sub
    WHERE s.id = sub.spot_id;

    UPDATE public.spots SET rating_avg = NULL, rating_count = 0
    WHERE id = ANY(v_spots)
      AND NOT EXISTS (SELECT 1 FROM public.spot_ratings r WHERE r.spot_id = spots.id);

    PERFORM set_config('app.platform', coalesce(prev, ''), true);

    orgs_borradas := coalesce(array_length(v_orgs, 1), 0);
    spots_recalculados := coalesce(array_length(v_spots, 1), 0);
    suscripciones := v_subs;
    claves_de_fichero := v_claves;
    RETURN NEXT;
END
$$
"""


# --- 3. The repair -----------------------------------------------------------

#: The spots whose aggregate does NOT match what their votes say. The `LEFT JOIN`
#: and the `coalesce` are needed in both directions: a spot with no votes has to
#: end up `NULL / 0`, and one left at `NULL / 0` while having votes is exactly
#: the case being fixed.
_STALE = """
SELECT s.id
  FROM public.spots s
  LEFT JOIN (
        SELECT spot_id,
               AVG(rating)::numeric(3,2) AS avg,
               COUNT(*)::int AS count
          FROM public.spot_ratings
         GROUP BY spot_id
  ) sub ON sub.spot_id = s.id
 WHERE s.rating_avg IS DISTINCT FROM sub.avg
    OR s.rating_count IS DISTINCT FROM coalesce(sub.count, 0)
"""


def _repair(conn) -> None:
    """Recompute what is already stale, counting the truth and not what RLS shows."""
    # 1. The LIE, taken before touching anything: what the obvious query would
    #    have answered. In production that is whatever RLS allows; on a laptop it
    #    matches the truth, because there the owner is a superuser.
    apparent = conn.execute(sa.text(f"SELECT count(*) FROM ({_STALE}) t")).scalar_one()

    # 2. Lift `FORCE`. ACCESS EXCLUSIVE, inside Alembic's transaction.
    op.execute("ALTER TABLE spots NO FORCE ROW LEVEL SECURITY")

    # 3. And CHECK it against the catalogue. A count taken with the guard still
    #    on would be another lie with better prose.
    still_forced = conn.execute(
        sa.text("SELECT relforcerowsecurity FROM pg_class WHERE oid = 'public.spots'::regclass")
    ).scalar_one()
    if still_forced:
        raise RuntimeError(
            "0088: could not lift FORCE ROW LEVEL SECURITY on `spots`, so every "
            "count from here on would be the one RLS allows rather than the real "
            "one. Aborting before touching any row."
        )

    rated = conn.execute(
        sa.text("SELECT count(DISTINCT spot_id) FROM public.spot_ratings")
    ).scalar_one()
    ids = list(conn.execute(sa.text(_STALE)).scalars().all())

    # 4. Repair THROUGH THE FUNCTION, which is what makes it the only writer: a
    #    broken one takes this migration down instead of leaving the drift.
    repaired = sum(
        conn.execute(
            sa.text("SELECT public.app_refresh_spot_rating(:s)"), {"s": spot_id}
        ).scalar_one()
        for spot_id in ids
    )

    left = conn.execute(sa.text(f"SELECT count(*) FROM ({_STALE}) t")).scalar_one()

    # 5. Put the guard back BEFORE asserting anything, so a failing assertion
    #    cannot leave the table without `FORCE`.
    op.execute("ALTER TABLE spots FORCE ROW LEVEL SECURITY")

    print(
        f"0088: spot averages — {rated} spots with ratings, RLS showed "
        f"{apparent} stale, there were {len(ids)}, repaired {repaired}."
    )

    # The belt. A legitimate zero exists (stg and production hold no spots at
    # all, #62), so this does NOT fail on a zero: it fails on a leftover.
    if left or repaired != len(ids):
        raise RuntimeError(
            f"0088: the repair does not add up. There were {len(ids)} stale, "
            f"{repaired} were repaired and {left} remain."
        )


def upgrade() -> None:
    conn = op.get_bind()

    op.execute(_REFRESH)
    # `PUBLIC` does not execute it: PostgreSQL's default is to grant it to
    # everybody, which is what ADR-006 wrote down and what 0063 found unenforced
    # on `app_tenant_by_domain`.
    op.execute("REVOKE ALL ON FUNCTION app_refresh_spot_rating(uuid) FROM PUBLIC")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                GRANT EXECUTE ON FUNCTION app_refresh_spot_rating(uuid) TO aerset_app;
            END IF;
        END
        $$
        """
    )

    op.execute(_DELETE_ACCOUNT_0088)

    _repair(conn)


def downgrade() -> None:
    # The caller first, or the `DROP` below leaves a dangling dependency and
    # account deletion would blow up inside its loop.
    op.execute(_DELETE_ACCOUNT_0069)
    op.execute(_REFRESH_DROP)
    # The repaired rows are NOT unrepaired: the previous values were wrong and
    # there is nothing to restore them to.
