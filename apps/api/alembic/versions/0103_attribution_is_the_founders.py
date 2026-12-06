# SPDX-License-Identifier: AGPL-3.0-or-later
"""The commission belongs to whoever brought the ACCOUNT, not to the first link.

Issue **#199**, the limit migration 0078 (#198) wrote down on purpose and did not
fix. 0078 decided that **the first** attribution of the tenant counts
(`ORDER BY t.landed_at, t.id`). With two partners competing that is right and
defensible. The case it leaves open is the one where «the first» and «whoever
brought the account» are **not the same person**:

- the founder signs up **on their own**, through nobody's link → no attribution;
- months later they invite somebody who **did arrive through a partner's
  `?ref=`** → that is the first and only row of the tenant;
- that partner is paid the commission of a studio **they did not bring**.

It is not hypothetical arithmetic: `partner_attributions` matches the tenant
through `t.tenant_id = ts.tenant_id`, and the 0045 unique index is per PERSON
(`ux_partner_attributions_usuario`), so any member's landing attributes the whole
studio.

## The rule: GENESIS MEMBER **and** WINDOW, both, and each covers the other's gap

An attribution counts for a tenant only if the person who landed through the link
is the studio's **genesis member** AND landed **inside the window in which the
studio was created**. Neither indicator on its own is enough, and that is the
whole reason there are two:

- **Genesis alone** says «this is the founder» and says nothing about WHEN the
  link was clicked. A founder who signs up on their own and clicks a partner's
  `?ref=` eight months later is still the genesis member: the attribution would
  be written against the studio they had already founded without anybody's help.
  That is the second failure mode of the dossier and only the window excludes it.
- **The window alone** says «this happened while the studio was being created»
  and says nothing about WHO. A co-founder invited in the same minute — a real
  shape, two people opening a studio together — lands inside any sane window and
  is not the person the account came in with. Only the genesis test excludes it.
- And the third failure mode, the one in the issue's title, is excluded by
  **both**: the late invitee is neither the genesis member nor inside the window.

### The genesis test is `member."createdAt" = organization."createdAt"`

Not `role = 'owner'`, which is what the issue rejected and rightly: a role is
mutable — the founder can stop being `owner`, and since #184 can be removed
outright — and a rule about money resting on a mutable role is a rule that
changes its own answer with nobody deciding anything.

The equality is not a heuristic here, it is **structural**. Every organization in
the product is born in `createPersonalOrganization` (`apps/web/src/lib/auth.ts`),
which inserts `organization`, `member` and `tenant_settings` **inside one
transaction**, and both `createdAt` columns default to `now()`, which is the
TRANSACTION's stamp. So the founder's member row and the organization carry the
same timestamp to the microsecond, by construction, and every later member —
invitation accepted, another session, another day — carries a different one.

**Measured in local on 2026-08-25**, `member."createdAt" - organization."createdAt"`
over every organization that has members: **9 of 10 are exactly `00:00:00`**. The
tenth (`bolsa-b`, a fixture of the job-board lane written earlier the same day)
misses by **3,291 ms** because it inserts the organization and the member in two
separate statements — which is precisely the shape the product does not have, and
is worth writing down as the way this rule could be broken from the outside: a
future writer that splits those two inserts stops paying a legitimate founder's
partner, silently. It fails towards NOT paying, which is the direction chosen
below, but it would be a regression nobody would see.

### The window is ONE HOUR, and the number has a reason

```
t.landed_at <= o."createdAt" + interval '1 hour'
```

An attribution is **not** written at signup: `databaseHooks.user.create.after`
receives the user and not the request, so there is no way to read the cookie the
code travels in (`routes/partners.py`, header). It is written on the **first
authenticated request**, which is the first thing that happens after the studio
exists. The gap between «organization created» and «attribution landed» is
therefore **seconds**, and an hour is three orders of magnitude of slack over it —
enough to absorb a retry, a trip through Google's consent screen, a laptop that
went to sleep on the onboarding form.

What one hour buys on the other side is the exclusion that matters: **the founder
who clicks a partner's link months after founding the studio**. Any window at all
excludes that; an hour excludes it without ever being tight enough to punish a
slow signup. Days would start letting in the first invited employee; minutes
would start dropping real signups. There is no measurement behind «1 hour» —
there is no traffic to measure yet — and saying so is the honest form: it is a
bound chosen against the only two things it has to separate, and the day there
are landings to look at, the query that revisits it is the one this migration
prints.

There is deliberately **no lower bound**. `landed_at` before the organization's
`createdAt` is not a shape the product can produce, and a lower bound would only
add a way to drop a real attribution over clock skew.

## The founder leaving stops the commission — RATIFIED, not a side effect

`JOIN member` means that when the founder is removed from the studio (#184) their
row is gone, the join matches nothing, and the tenant has no attribution: the
commission **stops accruing from that moment**. Already-settled rows are not
touched — `partner_settlements` keeps its history and this function is only asked
at accrual time.

That is the natural consequence of the join and it is also **the decision**: it
fails towards NOT paying. A commission is for having brought a customer that is
still ours to serve, and once the person who brought them is no longer in the
studio there is nobody left whose arrival this rewards. Paying on regardless
would mean the platform keeps a standing debt attached to a relationship that no
longer exists, and the alternative — snapshotting the founder at landing time so
the debt survives them — is a different system with its own table, not a `JOIN`.
It is pinned by a test (`test_deterministic_attribution.py`: remove the member
row, the function stops returning one) so that nobody later reads it as a bug and
«fixes» it.

## What this does NOT do, and it is a decision, not an omission

**It does not repair on write.** `routes/partners.py` keeps writing every
landing, including the ones this function will never count. Attribution stays a
FACT about a person (who arrived through whose link, and when) and the money rule
stays HERE, in one place, where it can be read and changed with one migration.
Filtering at write time would scatter the rule across the route and the function,
make the two able to disagree, and throw away the evidence needed to answer a
claim — «your link did bring this person, on this date; it did not bring the
account». That trade is written down so the next person finds it decided rather
than forgotten.

## The rest of the body is 0078's, on purpose

`SECURITY DEFINER`, `SET search_path = ''`, the 0063 switch where it already was,
and `ORDER BY t.landed_at, t.id LIMIT 1`. The order is now a **belt**: after this
filter at most one attribution per tenant can survive, because at most one member
is the genesis member and the 0045 index gives a person one attribution. It stays
because a belt that costs an index scan is cheaper than rediscovering #198, and
because the day the rule is widened the order is what keeps the answer defined.

**`member` and `organization` carry no RLS** (`relrowsecurity = f`, checked
2026-08-25), so they are joined with no switch to turn on. `tenant_settings` is
still the `FORCE`d door this enters through, and the switch is still the 0063
one, untouched — a definer runs as the OWNER and `FORCE` binds the owner, so
without it this is zero rows and no error in stg and in pro.

## `CREATE OR REPLACE`, and what that preserves

Same pattern as 0088: the signature and the four `OUT` columns do not move, so
the **ACL is preserved** and there is no window in which the function does not
exist. Verified around this migration: `md5(prosrc)` changes, `proacl` does not.

## Measured before touching anything, because this accrues on real charges

Local, 2026-08-25: **0 attributions, 0 agreements, 0 settlements** — the same
zeros #198 measured on 2026-08-12, so nothing that has ever been charged changes
hands. Staging and production cannot be read from here and that is said instead
of assumed: **this migration prints its own three numbers wherever it runs**,
plus how many attributions the new filter drops and the tenants they belong to,
so production is verified in the deploy Job's log. Expected there: 0/0/0.
"""

import sqlalchemy as sa
from alembic import op

revision = "0103"
down_revision = "0102"
branch_labels = None
depends_on = None


#: 0078's body with the two predicates of #199 and the two joins they need.
#: Everything else —`plpgsql`, the 0063 switch, `search_path = ''`, the
#: qualified names and the `ORDER BY`— is 0078's and is there for what its
#: header explains.
_WITH_THE_FOUNDER = """
CREATE OR REPLACE FUNCTION app_attribution_for_customer(p_customer text)
RETURNS TABLE (
    attribution_id uuid,
    agreement_id uuid,
    rate numeric,
    already_accrued integer
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    RETURN QUERY
        SELECT t.id,
               a.id,
               a.rate,
               (SELECT count(*)::integer FROM public.partner_settlements s
                 WHERE s.attribution_id = t.id AND s.status <> 'reversed')
          FROM public.tenant_settings ts
          -- No switch for these two: `organization` and `member` carry no RLS
          -- at all (`relrowsecurity = f`), so the `FORCE` trap that owns the
          -- line above does not reach them. The door is still `tenant_settings`.
          JOIN public.organization o ON o.id = ts.tenant_id
          JOIN public.partner_attributions t ON t.tenant_id = ts.tenant_id
          JOIN public.member m ON m."organizationId" = t.tenant_id
                              AND m."userId" = t.user_id
          JOIN public.partner_agreements a ON a.id = t.agreement_id
         WHERE ts.stripe_customer_id = p_customer
           -- Solo `outbound`: una factura NUESTRA a un cliente solo puede
           -- generar comisión hacia quien nos trajo a ese cliente.
           AND a.direction = 'outbound'
           -- Y solo si el acuerdo está vivo. Uno pausado deja de devengar
           -- desde ya, que es para lo que sirve pausarlo.
           AND a.status = 'active'
           -- GENESIS MEMBER (#199). Whoever landed through the link has to be
           -- the person the studio was born with. The two timestamps are equal
           -- to the microsecond by construction: `createPersonalOrganization`
           -- writes `organization` and `member` in ONE transaction and both
           -- default to `now()`, which is the transaction's stamp. Not
           -- `role = 'owner'`: a role is mutable and money must not rest on it.
           AND m."createdAt" = o."createdAt"
           -- WINDOW (#199), ONE HOUR. The attribution is written on the first
           -- authenticated request, seconds after the studio exists, so an hour
           -- is three orders of magnitude of slack — and it is what excludes the
           -- founder who clicks a partner's link months later. See the header.
           AND t.landed_at <= o."createdAt" + interval '1 hour'
         -- LA PRIMERA: quien trajo la cuenta. Ver la cabecera de la 0078 — sin
         -- este orden el `LIMIT 1` lo resuelve el planificador. Desde la 0103
         -- es un CINTURÓN: el filtro de arriba deja como mucho una fila.
         ORDER BY t.landed_at, t.id
         LIMIT 1;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

#: Exactly 0078's body. Going down restores «the first attribution of the
#: tenant, whoever it belongs to», which is the honest thing: a `downgrade` that
#: kept the filter would lie about what it does.
_THE_FIRST_ONE = """
CREATE OR REPLACE FUNCTION app_attribution_for_customer(p_customer text)
RETURNS TABLE (
    attribution_id uuid,
    agreement_id uuid,
    rate numeric,
    already_accrued integer
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    RETURN QUERY
        SELECT t.id,
               a.id,
               a.rate,
               (SELECT count(*)::integer FROM public.partner_settlements s
                 WHERE s.attribution_id = t.id AND s.status <> 'reversed')
          FROM public.tenant_settings ts
          JOIN public.partner_attributions t ON t.tenant_id = ts.tenant_id
          JOIN public.partner_agreements a ON a.id = t.agreement_id
         WHERE ts.stripe_customer_id = p_customer
           -- Solo `outbound`: una factura NUESTRA a un cliente solo puede
           -- generar comisión hacia quien nos trajo a ese cliente.
           AND a.direction = 'outbound'
           -- Y solo si el acuerdo está vivo. Uno pausado deja de devengar
           -- desde ya, que es para lo que sirve pausarlo.
           AND a.status = 'active'
         -- LA PRIMERA: quien trajo la cuenta. Ver la cabecera — sin este orden
         -- el `LIMIT 1` lo resuelve el planificador y la comisión se le paga a
         -- quien salga. `t.id` desempata porque `landed_at` es `now()`, o sea
         -- la marca de la transacción, y dos filas escritas juntas empatan.
         ORDER BY t.landed_at, t.id
         LIMIT 1;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

#: The two predicates the function now carries, written once so the report below
#: and the function cannot drift apart.
_STILL_COUNTS = """
    m."createdAt" = o."createdAt"
AND t.landed_at <= o."createdAt" + interval '1 hour'
"""

_FUNCTION = "app_attribution_for_customer"


def _fingerprint(conn: sa.Connection) -> tuple[str, str]:
    """`md5(prosrc)` and `proacl`. The first must move, the second must not."""
    return conn.execute(
        sa.text(
            "SELECT md5(prosrc), coalesce(proacl::text, '(null)') "
            "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'public' AND p.proname = :n"
        ),
        {"n": _FUNCTION},
    ).one()


def _report(conn: sa.Connection) -> None:
    """Print the numbers wherever this runs. In production, expect 0/0/0.

    None of the four tables read here is `FORCE`d — `partner_*` are `ENABLE`
    without `FORCE` (0046/0049) and `member`/`organization` carry no RLS — so the
    owner reads them with no switch and no context. `tenant_settings`, the one
    that would need it, is deliberately not part of this count.
    """
    totals = conn.execute(
        sa.text(
            "SELECT (SELECT count(*) FROM partner_attributions),"
            "       (SELECT count(*) FROM partner_agreements),"
            "       (SELECT count(*) FROM partner_settlements)"
        )
    ).one()
    print(
        f"0103: partner_attributions={totals[0]}, partner_agreements={totals[1]}, "
        f"partner_settlements={totals[2]}."
    )

    dropped = conn.execute(
        sa.text(f"""
        SELECT t.tenant_id, count(*) AS filas
          FROM partner_attributions t
          JOIN organization o ON o.id = t.tenant_id
          LEFT JOIN member m ON m."organizationId" = t.tenant_id
                            AND m."userId" = t.user_id
         WHERE m.id IS NULL OR NOT ({_STILL_COUNTS})
         GROUP BY t.tenant_id
         ORDER BY t.tenant_id
        """)
    ).all()
    if not dropped:
        print("0103: no attribution stops counting — nothing already accrued changes hands.")
        return
    # Not a failure: dropping these IS what the migration is for. It is printed
    # by tenant because it is money, and a number nobody can name is not a
    # measurement.
    for tenant, rows in dropped:
        print(f"0103: tenant {tenant} — {rows} attribution(s) stop counting (genesis+window).")


def upgrade() -> None:
    conn = op.get_bind()
    before_src, before_acl = _fingerprint(conn)

    _report(conn)
    op.execute(_WITH_THE_FOUNDER)

    after_src, after_acl = _fingerprint(conn)
    if after_src == before_src:
        raise RuntimeError(
            "0103: `md5(prosrc)` did not move, so the CREATE OR REPLACE replaced nothing. "
            f"The deployed {_FUNCTION} is not the one this migration writes."
        )
    if after_acl != before_acl:
        raise RuntimeError(
            f"0103: `proacl` changed ({before_acl} -> {after_acl}). A CREATE OR REPLACE keeping "
            "the signature preserves the ACL; if it moved, the signature moved with it and "
            "`aerset_app` may have lost EXECUTE — no commission would ever be accrued, which "
            "is the failure 0048 existed to prevent."
        )
    print(f"0103: {_FUNCTION} replaced — prosrc {before_src[:8]} -> {after_src[:8]}, acl intact.")


def downgrade() -> None:
    op.execute(_THE_FIRST_ONE)
