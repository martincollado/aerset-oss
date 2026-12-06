# SPDX-License-Identifier: AGPL-3.0-or-later
"""The device credential stops being eternal: short access, rotating refresh, one-time link code.

Revision ID: 0120
Revises: 0119

Carril **B1** of `docs/decisiones/acceso-movil-dossier.md`, and with it the debt
carril **A1** wrote down and could not pay: **the four refusal reasons stop being
one class.** Wave 75's only migration.

## What the dossier measured, in one paragraph

Five things give access to this product and only one of them lives on a phone
(§1.1). That one —the `llx_`— is **more solid than it looks**: RLS under it since
0060, it dies with the membership since #184, it is never cached so revoking it
bites on the NEXT request, and it never reaches a log. And it is **weak in three
places**, of which two were closed by carril A on 2026-09-10/11. The third is
§2.2 and no amount of care closes it: `app_use_extension_token` does
`SET last_used_at = now()`, **one** timestamp that is overwritten, so a credential
copied off a phone and used from somewhere else looks exactly like one busy
phone. **Nothing could see a copy.**

The recommendation (§3.4) was to keep the QR grant and steal OAuth's *ideas*
rather than its apparatus: a short access token, a rotating refresh with reuse
detection, and a standard revocation. That is columns and three routes, and this
file is the columns.

## 1 · The columns, and the two that are not in the dossier's list

`expires_at`, `refresh_hash`, `family_id`, `replaced_by` and `token_version` are
B1's list. `attestation jsonb` **is deliberately NOT added** and that is said
rather than forgotten: it belongs to carril C (App Attest / Play Integrity),
which is blocked on a native build, and a column nothing writes is a column whose
shape is decided by whoever gets there first. C1 adds it in the migration that
also writes it.

`link_code_hash` and `link_code_expires_at` **are not in B1's list and are added
here**, because B2 cannot exist without them: the point of B2 is that the QR
stops carrying the credential and starts carrying a one-time code, and a code has
to be stored somewhere. Two alternatives were weighed and written down:

- **A table of its own.** It would need its own RLS, its own policies, its own
  grants and a second `SECURITY DEFINER` to be redeemed with no tenant context —
  the whole 0060 apparatus, to hold a value that lives ten minutes.
- **Overloading `token_hash` with `token_version = 0` meaning «pending».** One
  column instead of two, and one trap: `app_use_extension_token` would have to
  remember to exclude version 0, and forgetting that makes **the link code a
  working bearer**. A state that is safe because of a clause somebody remembered
  is the class of failure this repository hunts.

So: two columns, and a pending row is unreachable as a bearer **by construction**
— `token_hash IS NULL`, and `NULL` matches no `WHERE token_hash = :h`.

**`token_hash` therefore loses `NOT NULL`.** That is the one narrowing this file
gives up, and it is what makes the two rows that have no access token —a pending
link and a tombstone— honest instead of carrying a placeholder that looks like a
credential.

## 2 · Rotation happens IN PLACE, and the tombstone is the receipt

The obvious shape of a refresh family is a new row per rotation with the old one
pointing at it. **It was measured against what this table is wired to and
rejected**, because the row's `id` is load-bearing in three places:

- `device_push_tokens.extension_token_id` (0118) is `NOT NULL` and the point of
  that table: a new row per rotation would orphan the handset's registration
  every five minutes, and moving it would mean writing to a `FORCE` table from
  inside a definer — i.e. flipping `app_platform_read()`'s switch for a
  transaction the application role controls, which is an escalation dressed as
  bookkeeping.
- `DELETE /v1/extension-tokens/{token_id}` and the studio's list would be talking
  about an id that changes under them.
- The phone stores that id (`tokenId`), and `PushGate` uses it as the trigger to
  re-register.

So the **head keeps its `id` for ever** and rotation is an `UPDATE` on it. What
gets inserted instead is a **tombstone**: a sibling row carrying only the SPENT
`refresh_hash`, already `revoked_at`, `token_hash IS NULL`, with `replaced_by`
pointing back at the head. It is a receipt and never a credential.

That is what makes reuse detection a lookup: a refresh presented that matches a
tombstone is **the copy showing itself**, and the answer is to revoke the whole
`family_id`, the live head included. A refresh that matches nothing is `invalid`
and says nothing about whether it ever existed.

`replaced_by IS NULL` is therefore «this row is current», which is what the
studio's list filters on so a phone that has refreshed four hundred times shows
as one credential and not four hundred. Tombstones are revoked from birth, so the
worker's existing sweep purges them at `EXTENSION_TOKEN_PURGE_DAYS` with no
change to the worker at all.

## 3 · `app_use_extension_token` again, and the trap 0118 already wrote

`RETURNS TABLE` **cannot be widened with `CREATE OR REPLACE`**: it has to be
dropped and recreated, and **dropping a function drops its `REVOKE`/`GRANT`
pair**, which has to be written again (0118 §4, and its `:524-525`). Missing that
leaves `EXECUTE` at PostgreSQL's default, which is `PUBLIC`, on a
`SECURITY DEFINER` over the credentials table — worse than not having put the RLS
there in the first place.

It gains **`refusal text`**, and that column is the A1 debt being paid. The
amendment of 2026-09-10 named the three ways of separating the four reasons
outside a migration and why each is worse:

1. a second query against `extension_tokens` answers **zero and no error** (RLS,
   no tenant context yet) — the silent trap dressed as a diagnosis;
2. calling the definer again with a wide `p_idle_days` would **resurrect an
   expired credential** by stamping `last_used_at` on it, to write a log line;
3. a `LEFT JOIN "member"` is the exact one-word change #184 closed.

None of the three is used here. The reason is computed **inside the same
statement that already reads the row**, off the columns that are already there,
and the row is read in the same snapshot the `UPDATE` did not touch — so nothing
is resurrected and no second door is opened.

**The membership check moves INTO the `WHERE` as an `EXISTS`**, and `auth.py`
keeps its `JOIN "member"` unchanged. Two evaluations of one fact, on purpose:
the `JOIN` is still the door —it is what produces the role, and if the two ever
disagreed it is the one that wins, because it fails closed— and the `EXISTS` is
what lets the definer say `no-longer-member` instead of leaving the log with one
word for four events. One behaviour does change and it is an improvement: a
credential whose owner has been removed no longer gets `last_used_at` stamped, so
it goes idle and the sweep reaps it instead of looking eternally fresh.

## 4 · Three new definers, and why each one has to be one

`extension_tokens` has RLS since 0060, and **the three new routes run with no
tenant context at all** — that is what they are for: an unauthenticated phone
redeeming a code, refreshing, or revoking. A plain query from the application
role there returns **zero rows and no error**, which is this repository's most
expensive shape of bug. So:

- `app_redeem_link_code` — B2. One-time by construction: redemption **clears**
  `link_code_hash`, so a second scan of the same photograph finds no row.
- `app_rotate_extension_token` — B3. Rotation, and the reuse branch that revokes
  the family.
- `app_revoke_extension_family` — B4. RFC 7009 shape: the phone hands over the
  secret it holds, access or refresh, and never a row id.

All four are `SET search_path = ''` with everything qualified (an open
`search_path` on a definer can be hijacked by planting a table in a schema of
one's own), all four `REVOKE ALL … FROM PUBLIC` and `GRANT EXECUTE` to the
application role and to nobody else.

**The LEGACY upgrade (B5b) has no definer and that is deliberate**: it happens
behind `current_principal`, which means `set_config('app.tenant_id', …)` has
already run, so the tenant policy of 0060 is exactly the boundary that should
apply to it. Ordinary `UPDATE` through the ORM, ordinary RLS.

## 5 · What does NOT change

The `llx_` of the extension and of every phone linked before this wave. A row
with `refresh_hash IS NULL` and `expires_at IS NULL` matches the same `WHERE` it
always did — no absolute expiry, ninety days of idle. That is rule (a) of B5 and
it is why nothing on the owner's desk breaks on the day this deploys.

Create Date: 2026-09-11
"""

import sqlalchemy as sa
from alembic import op

revision = "0120"
down_revision = "0119"
branch_labels = None
depends_on = None

_TABLE = "extension_tokens"
_APP_ROLE = "aerset_app"

#: The columns of §1. `attestation` is NOT here — carril C adds it with the code
#: that writes it. `token_version` defaults to 1 so every row that already exists
#: reads as «generation one», which is true: they have rotated zero times.
_COLUMNS = (
    f"ALTER TABLE {_TABLE} ADD COLUMN expires_at timestamptz",
    f"ALTER TABLE {_TABLE} ADD COLUMN refresh_hash text",
    f"ALTER TABLE {_TABLE} ADD COLUMN family_id uuid",
    f"ALTER TABLE {_TABLE} ADD COLUMN replaced_by uuid",
    f"ALTER TABLE {_TABLE} ADD COLUMN token_version integer NOT NULL DEFAULT 1",
    f"ALTER TABLE {_TABLE} ADD COLUMN link_code_hash text",
    f"ALTER TABLE {_TABLE} ADD COLUMN link_code_expires_at timestamptz",
    f"ALTER TABLE {_TABLE} ALTER COLUMN token_hash DROP NOT NULL",
)

#: UNIQUE and not just indexed, on both secrets. A hash collision is not the
#: worry — 256 bits of CSPRNG make that arithmetic, not a risk (§2.10). What the
#: constraint buys is that «this refresh belongs to exactly one row» is enforced
#: by the database and not by the three functions that write it: a rotation bug
#: that pointed two rows at one refresh would make reuse detection answer
#: whichever row the planner reached first.
_CONSTRAINTS = (
    f"CREATE UNIQUE INDEX uq_{_TABLE}_refresh_hash ON {_TABLE} (refresh_hash)",
    f"CREATE UNIQUE INDEX uq_{_TABLE}_link_code_hash ON {_TABLE} (link_code_hash)",
    # The family is swept whole on reuse, so it is read by `family_id` and never
    # by a scan. Partial on NOT NULL: legacy rows have no family and there is no
    # reason to carry them in this index for ever.
    f"CREATE INDEX ix_{_TABLE}_family ON {_TABLE} (family_id) WHERE family_id IS NOT NULL",
)

#: The `replaced_by` pointer, as a real FK so a purge cannot leave it dangling.
#: `ON DELETE SET NULL` and not `CASCADE`: the worker's purge deletes revoked rows
#: seven days on, and a `CASCADE` there would take the LIVE head with the
#: tombstone that points at it — a credential deleted by the cleanup of its own
#: receipt, which is exactly the kind of silence this file family keeps finding.
_FK = (
    f"ALTER TABLE {_TABLE} ADD CONSTRAINT fk_{_TABLE}_replaced_by "
    f"FOREIGN KEY (replaced_by) REFERENCES {_TABLE}(id) ON DELETE SET NULL"
)

#: The door, widened. Pure SQL as 0060 and 0118 left it, because it runs on the
#: hot path of every request the phone and the extension make and a plpgsql frame
#: per request buys nothing here.
#:
#: `used` is the statement that was always there plus two clauses: the absolute
#: expiry (`expires_at`) and the membership `EXISTS` (§3). `refused` reads the
#: SAME snapshot — the one the `UPDATE` did not touch, because `NOT EXISTS (SELECT
#: 1 FROM used)` is only true when it matched nothing — and names the reason off
#: the columns that are already in hand. Nothing is stamped, nothing is revived.
#:
#: The `CASE` is ordered by strength and not by likelihood: a row that is both
#: revoked and expired reports `revoked`, which is the fact somebody acted on.
#: `no-longer-member` is the fall-through because it is the only one of the four
#: that is not a property of this table.
_USE_TOKEN_0120 = """
CREATE FUNCTION app_use_extension_token(p_hash text, p_idle_days integer)
RETURNS TABLE (id uuid, user_id text, tenant_id text, refusal text)
LANGUAGE sql
SECURITY DEFINER
SET search_path = ''
AS $$
    WITH used AS (
        UPDATE public.extension_tokens et
           SET last_used_at = now()
         WHERE et.token_hash = p_hash
           AND et.revoked_at IS NULL
           AND (et.expires_at IS NULL OR et.expires_at > now())
           AND coalesce(et.last_used_at, et.created_at) > now() - make_interval(days => p_idle_days)
           AND EXISTS (
                 SELECT 1 FROM public."member" m
                  WHERE m."userId" = et.user_id
                    AND m."organizationId" = et.tenant_id
               )
        RETURNING et.id, et.user_id, et.tenant_id
    ),
    refused AS (
        SELECT et.id, et.user_id, et.tenant_id,
               CASE
                   WHEN et.revoked_at IS NOT NULL THEN 'revoked'
                   WHEN et.expires_at IS NOT NULL AND et.expires_at <= now() THEN 'expired'
                   WHEN coalesce(et.last_used_at, et.created_at)
                        <= now() - make_interval(days => p_idle_days) THEN 'expired'
                   ELSE 'no-longer-member'
               END AS refusal
          FROM public.extension_tokens et
         WHERE et.token_hash = p_hash
           AND NOT EXISTS (SELECT 1 FROM used)
    )
    SELECT u.id, u.user_id, u.tenant_id, NULL::text FROM used u
    UNION ALL
    SELECT r.id, r.user_id, r.tenant_id, r.refusal FROM refused r
$$
"""

#: 0118's body, verbatim, for the downgrade. It is a transcription and cannot be
#: anything else: the point of a downgrade is the shape that was there before.
_USE_TOKEN_0118 = """
CREATE FUNCTION app_use_extension_token(p_hash text, p_idle_days integer)
RETURNS TABLE (id uuid, user_id text, tenant_id text)
LANGUAGE sql
SECURITY DEFINER
SET search_path = ''
AS $$
    UPDATE public.extension_tokens et
       SET last_used_at = now()
     WHERE et.token_hash = p_hash
       AND et.revoked_at IS NULL
       AND coalesce(et.last_used_at, et.created_at) > now() - make_interval(days => p_idle_days)
    RETURNING et.id, et.user_id, et.tenant_id
$$
"""
_USE_TOKEN_SIGNATURE = "app_use_extension_token(text, integer)"

#: B2's door. Redeems the one-time code for a pair and, in the SAME statement,
#: clears the code — which is what «one-time» means here. There is no
#: `link_code_used_at`: keeping the spent hash around would let a second scan be
#: told apart from a code that never existed, and telling those apart is an oracle
#: nobody needs (§1.2's rule about what a refusal may teach).
#:
#: It refuses a code whose owner has left the studio, for the same reason the door
#: above does: a credential is worth exactly the membership behind it.
_REDEEM = """
CREATE FUNCTION app_redeem_link_code(
    p_code_hash text,
    p_access_hash text,
    p_refresh_hash text,
    p_access_ttl_s integer
)
RETURNS TABLE (id uuid, user_id text, tenant_id text, refusal text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_id uuid;
    v_user text;
    v_tenant text;
    v_reason text;
BEGIN
    SELECT et.id, et.user_id, et.tenant_id,
           CASE
               WHEN et.revoked_at IS NOT NULL THEN 'revoked'
               WHEN et.link_code_expires_at IS NULL
                 OR et.link_code_expires_at <= now() THEN 'expired'
               WHEN NOT EXISTS (
                     SELECT 1 FROM public."member" m
                      WHERE m."userId" = et.user_id
                        AND m."organizationId" = et.tenant_id
                   ) THEN 'no-longer-member'
               ELSE NULL
           END
      INTO v_id, v_user, v_tenant, v_reason
      FROM public.extension_tokens et
     WHERE et.link_code_hash = p_code_hash;

    IF NOT FOUND THEN
        RETURN QUERY SELECT NULL::uuid, NULL::text, NULL::text, 'invalid'::text;
        RETURN;
    END IF;
    IF v_reason IS NOT NULL THEN
        RETURN QUERY SELECT v_id, v_user, v_tenant, v_reason;
        RETURN;
    END IF;

    UPDATE public.extension_tokens et
       SET token_hash = p_access_hash,
           refresh_hash = p_refresh_hash,
           expires_at = now() + make_interval(secs => p_access_ttl_s),
           family_id = et.id,
           link_code_hash = NULL,
           link_code_expires_at = NULL,
           token_version = 1,
           last_used_at = now(),
           updated_at = now()
     WHERE et.id = v_id;

    RETURN QUERY SELECT v_id, v_user, v_tenant, NULL::text;
END
$$
"""
_REDEEM_SIGNATURE = "app_redeem_link_code(text, text, text, integer)"

#: B3's door, and the whole point of the carril.
#:
#: Three endings and they are not three flavours of «no»:
#:
#: - **the head answered** — rotate in place, leave a tombstone for the refresh
#:   just spent, hand back a new pair;
#: - **a TOMBSTONE answered** (`replaced_by IS NOT NULL`) — that refresh has
#:   already been spent, so there are two holders of this credential and one of
#:   them is not the phone. `reused`, and **the whole family is revoked, the live
#:   head included**: the copy and the original both stop working, which is the
#:   only safe answer when we cannot tell which is which;
#: - **nothing answered** — `invalid`, and it says nothing about whether that
#:   string ever existed.
#:
#: The idle window applies to the FAMILY through the head's `last_used_at`, which
#: every access use and every rotation bumps. `expires_at` is deliberately NOT
#: consulted here: it is the ACCESS token's clock, and refreshing after it has run
#: out is precisely what a refresh token is for.
_ROTATE = """
CREATE FUNCTION app_rotate_extension_token(
    p_refresh_hash text,
    p_access_hash text,
    p_new_refresh_hash text,
    p_access_ttl_s integer,
    p_idle_days integer
)
RETURNS TABLE (id uuid, user_id text, tenant_id text, refusal text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_id uuid;
    v_user text;
    v_tenant text;
    v_family uuid;
    v_replaced uuid;
    v_revoked timestamptz;
    v_last timestamptz;
    v_created timestamptz;
    v_name text;
    v_version integer;
BEGIN
    SELECT et.id, et.user_id, et.tenant_id, et.family_id, et.replaced_by,
           et.revoked_at, et.last_used_at, et.created_at, et.name, et.token_version
      INTO v_id, v_user, v_tenant, v_family, v_replaced,
           v_revoked, v_last, v_created, v_name, v_version
      FROM public.extension_tokens et
     WHERE et.refresh_hash = p_refresh_hash;

    IF NOT FOUND THEN
        RETURN QUERY SELECT NULL::uuid, NULL::text, NULL::text, 'invalid'::text;
        RETURN;
    END IF;

    -- A spent refresh come back. Two holders, and we cannot tell which is the
    -- phone: everything in the family dies, the replacement included.
    IF v_replaced IS NOT NULL THEN
        UPDATE public.extension_tokens et
           SET revoked_at = now(), updated_at = now()
         WHERE et.family_id = coalesce(v_family, v_id)
           AND et.revoked_at IS NULL;
        RETURN QUERY SELECT v_id, v_user, v_tenant, 'reused'::text;
        RETURN;
    END IF;

    IF v_revoked IS NOT NULL THEN
        RETURN QUERY SELECT v_id, v_user, v_tenant, 'revoked'::text;
        RETURN;
    END IF;
    IF coalesce(v_last, v_created) <= now() - make_interval(days => p_idle_days) THEN
        RETURN QUERY SELECT v_id, v_user, v_tenant, 'expired'::text;
        RETURN;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public."member" m
         WHERE m."userId" = v_user AND m."organizationId" = v_tenant
    ) THEN
        RETURN QUERY SELECT v_id, v_user, v_tenant, 'no-longer-member'::text;
        RETURN;
    END IF;

    -- **The head is written FIRST and the receipt second, and that order is not
    -- taste: it was a UniqueViolation the migration's own probe fired on the
    -- first run.** `refresh_hash` is UNIQUE across the whole table, and until
    -- the head gives up the refresh it is spending, the tombstone cannot take
    -- it. Written the obvious way round —receipt, then head— rotation raises on
    -- every single refresh, which is a phone that can never renew.
    --
    -- The head keeps its id. Everything that points at this credential —the push
    -- registration of 0118, the revocation route, the phone's own memory— goes on
    -- pointing at the same row.
    UPDATE public.extension_tokens et
       SET token_hash = p_access_hash,
           refresh_hash = p_new_refresh_hash,
           expires_at = now() + make_interval(secs => p_access_ttl_s),
           family_id = coalesce(v_family, v_id),
           token_version = v_version + 1,
           last_used_at = now(),
           updated_at = now()
     WHERE et.id = v_id;

    -- The receipt for the refresh just spent. It carries no access token and is
    -- revoked from birth, so the worker's ordinary purge takes it away seven days
    -- on with no change to the worker.
    INSERT INTO public.extension_tokens
        (tenant_id, user_id, token_hash, name, refresh_hash, family_id, replaced_by,
         token_version, revoked_at, created_at, updated_at)
    VALUES
        (v_tenant, v_user, NULL, v_name, p_refresh_hash, coalesce(v_family, v_id), v_id,
         v_version, now(), now(), now());

    RETURN QUERY SELECT v_id, v_user, v_tenant, NULL::text;
END
$$
"""
_ROTATE_SIGNATURE = "app_rotate_extension_token(text, text, text, integer, integer)"

#: B4's door. RFC 7009's shape: the client hands over **the token it holds** and
#: is told nothing about it. The phone therefore no longer has to know the row's
#: id to give its access back, which is the wart §3.1 named and the reason the id
#: used to travel inside the QR.
#:
#: It accepts an access token OR a refresh token, because RFC 7009 does and
#: because the phone may hold either at the moment somebody presses «desenlazar».
#: It returns how many rows it revoked — read by the route only to decide whether
#: this was a presented credential that matched nothing, which is what gets
#: counted against the failed-bearer buckets. **The ANSWER to the caller is 200
#: either way**, which is the RFC and is also the right refusal: telling «that
#: token does not exist» apart from «revoked» is an oracle.
_REVOKE_FAMILY = """
CREATE FUNCTION app_revoke_extension_family(p_hash text)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_id uuid;
    v_family uuid;
    v_count integer;
BEGIN
    SELECT et.id, coalesce(et.family_id, et.id)
      INTO v_id, v_family
      FROM public.extension_tokens et
     WHERE et.token_hash = p_hash OR et.refresh_hash = p_hash;

    IF NOT FOUND THEN
        RETURN 0;
    END IF;

    UPDATE public.extension_tokens et
       SET revoked_at = now(), updated_at = now()
     WHERE (et.id = v_id OR et.family_id = v_family)
       AND et.revoked_at IS NULL;
    GET DIAGNOSTICS v_count = ROW_COUNT;
    RETURN v_count;
END
$$
"""
_REVOKE_FAMILY_SIGNATURE = "app_revoke_extension_family(text)"

_NEW_DEFINERS = (
    (_REDEEM, _REDEEM_SIGNATURE),
    (_ROTATE, _ROTATE_SIGNATURE),
    (_REVOKE_FAMILY, _REVOKE_FAMILY_SIGNATURE),
)


def _assert_the_door_says_why(conn: sa.engine.Connection) -> None:
    """`app_use_extension_token` returns four columns and `refusal` is one of them.

    Without it `_refuse_bearer` goes on writing one word for four events, which is
    the limitation carril A1 wrote down and this migration exists to pay. It is
    checked rather than trusted because the failure is silent in the worst
    direction: the API would select a column that is not there and every device
    credential in the product would stop resolving.
    """
    columns = (
        conn.execute(
            sa.text(
                "SELECT pg_get_function_result(p.oid) FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'public' AND p.proname = 'app_use_extension_token'"
            )
        )
        .scalar_one()
        .lower()
    )
    for name in ("id uuid", "user_id text", "tenant_id text", "refusal text"):
        if name not in columns:
            raise RuntimeError(
                f"app_use_extension_token does not return `{name}`: it answers {columns}. "
                "Every `llx_` and every `lla_` in the field stops resolving on the next request."
            )


def _assert_the_definers_are_not_public(conn: sa.engine.Connection) -> None:
    """The four doors execute for the application role and for PUBLIC never.

    Dropping a function drops its `REVOKE`/`GRANT` pair (0118 §4), so the pair is
    rewritten below — and this is what says the rewrite happened. A
    `SECURITY DEFINER` over the credentials table left at PostgreSQL's default is
    `EXECUTE TO PUBLIC`, i.e. strictly worse than never having enabled the RLS.
    """
    for signature in (
        _USE_TOKEN_SIGNATURE,
        _REDEEM_SIGNATURE,
        _ROTATE_SIGNATURE,
        _REVOKE_FAMILY_SIGNATURE,
    ):
        for role, expected in (("public", False), (_APP_ROLE, True)):
            has = conn.execute(
                sa.text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
                {"r": role, "f": signature},
            ).scalar()
            if has is not expected:
                raise RuntimeError(
                    f"EXECUTE on {signature} for {role} is {has}, expected {expected}: "
                    "a definer over the credentials table is open, or the API cannot call it."
                )


def _probe_the_new_shape(conn: sa.engine.Connection) -> None:
    """Three facts the columns alone do not state, measured against the real rows.

    **The probe writes as a TENANT** (`set_config('app.tenant_id', …)`), which is
    the house rule since 0107 and 0108 died in the PreSync hook: in the cluster
    the migration role is `NOSUPERUSER NOBYPASSRLS`, so a policy refuses the row
    before any `CHECK` sees it and the probe fails for the wrong reason. This
    table is `ENABLE` and not `FORCE` (0060, with its reason), so locally the
    owner never meets the policy — which is exactly why the context is set anyway
    rather than «measured» on a laptop that cannot measure it.

    Everything written here is rolled back: the probe asserts behaviour, it does
    not leave rows behind.
    """
    tenant = "probe-0120"
    with conn.begin_nested() as probe:
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        conn.execute(
            sa.text(
                'INSERT INTO "user" (id, name, email) '
                "VALUES ('probe-0120-user', 'probe', 'probe-0120@example.invalid')"
            )
        )
        conn.execute(
            sa.text(
                'INSERT INTO organization (id, name, slug, "createdAt") VALUES (:t, :t, :t, now())'
            ),
            {"t": tenant},
        )
        conn.execute(
            sa.text(
                'INSERT INTO "member" (id, "organizationId", "userId", role, "createdAt") '
                "VALUES ('probe-0120-member', :t, 'probe-0120-user', 'owner', now())"
            ),
            {"t": tenant},
        )
        row_id = conn.execute(
            sa.text(
                f"INSERT INTO {_TABLE} "
                "(tenant_id, user_id, token_hash, name, created_at, updated_at) "
                "VALUES (:t, 'probe-0120-user', :h, 'probe', now(), now()) RETURNING id"
            ),
            {"t": tenant, "h": "0" * 64},
        ).scalar_one()

        # 1 · A pending row — the shape B2 mints — carries NO access token, and
        # that is what makes a link code unusable as a bearer. If `token_hash`
        # were still NOT NULL this insert would fail and the whole of B2 would
        # have to invent a placeholder that looks like a credential.
        conn.execute(
            sa.text(
                f"INSERT INTO {_TABLE} "
                "(tenant_id, user_id, token_hash, name, link_code_hash, "
                " link_code_expires_at, created_at, updated_at) "
                "VALUES (:t, 'probe-0120-user', NULL, 'probe', :c, "
                "        now() + interval '10 minutes', now(), now())"
            ),
            {"t": tenant, "c": "1" * 64},
        )
        pending = conn.execute(
            sa.text("SELECT count(*) FROM app_use_extension_token(:c, 90)"),
            {"c": "1" * 64},
        ).scalar_one()
        if pending != 0:
            raise RuntimeError(
                "a link code answered the bearer door: a pending row is reachable as a "
                "credential, which is the trap `token_version = 0` was rejected to avoid."
            )

        # 2 · The door says WHY, which is the A1 debt. A revoked row reports
        # `revoked` and NOT the same word an unknown string gets.
        conn.execute(
            sa.text(f"UPDATE {_TABLE} SET revoked_at = now() WHERE id = :i"), {"i": row_id}
        )
        said = conn.execute(
            sa.text("SELECT refusal FROM app_use_extension_token(:h, 90)"), {"h": "0" * 64}
        ).scalar_one_or_none()
        if said != "revoked":
            raise RuntimeError(
                f"a revoked credential reports {said!r} and not 'revoked': the four reasons "
                "are still one class and carril A1's debt is unpaid."
            )
        unknown = conn.execute(
            sa.text("SELECT count(*) FROM app_use_extension_token(:h, 90)"), {"h": "f" * 64}
        ).scalar_one()
        if unknown != 0:
            raise RuntimeError(
                "an unknown hash got a row back from the door: it has started to enumerate."
            )

        # 3 · Reuse revokes the family, the live head included. The one property
        # the whole carril exists for, asserted against the real function.
        head = conn.execute(
            sa.text(
                f"INSERT INTO {_TABLE} "
                "(tenant_id, user_id, token_hash, name, refresh_hash, expires_at, "
                " family_id, token_version, created_at, updated_at) "
                "VALUES (:t, 'probe-0120-user', :a, 'probe', :r, now() + interval '5 minutes', "
                "        NULL, 1, now(), now()) RETURNING id"
            ),
            {"t": tenant, "a": "2" * 64, "r": "3" * 64},
        ).scalar_one()
        conn.execute(sa.text(f"UPDATE {_TABLE} SET family_id = id WHERE id = :i"), {"i": head})
        first = conn.execute(
            sa.text("SELECT refusal FROM app_rotate_extension_token(:r, :a, :nr, 300, 90)"),
            {"r": "3" * 64, "a": "4" * 64, "nr": "5" * 64},
        ).scalar_one()
        if first is not None:
            raise RuntimeError(f"a live refresh could not rotate: {first!r}")
        again = conn.execute(
            sa.text("SELECT refusal FROM app_rotate_extension_token(:r, :a, :nr, 300, 90)"),
            {"r": "3" * 64, "a": "6" * 64, "nr": "7" * 64},
        ).scalar_one()
        if again != "reused":
            raise RuntimeError(
                f"a spent refresh came back and the door said {again!r}: reuse detection, "
                "which is the ONE thing this carril buys that nothing else can, is not armed."
            )
        alive = conn.execute(
            sa.text(f"SELECT count(*) FROM {_TABLE} WHERE family_id = :f AND revoked_at IS NULL"),
            {"f": head},
        ).scalar_one()
        if alive != 0:
            raise RuntimeError(
                f"{alive} rows of a reused family are still alive: the replacement survived "
                "the reuse, so a copied credential goes on working."
            )
        probe.rollback()


def upgrade() -> None:
    conn = op.get_bind()

    for statement in _COLUMNS:
        op.execute(statement)
    for statement in _CONSTRAINTS:
        op.execute(statement)
    op.execute(_FK)

    # The pair is rewritten because the DROP takes it: 0118's trap, third time.
    op.execute(f"DROP FUNCTION IF EXISTS {_USE_TOKEN_SIGNATURE}")
    op.execute(_USE_TOKEN_0120)
    op.execute(f"REVOKE ALL ON FUNCTION {_USE_TOKEN_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {_USE_TOKEN_SIGNATURE} TO {_APP_ROLE}")
    for body, signature in _NEW_DEFINERS:
        op.execute(body)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {_APP_ROLE}")

    _assert_the_door_says_why(conn)
    _assert_the_definers_are_not_public(conn)
    _probe_the_new_shape(conn)

    # What this migration is walking into, as numbers rather than as a promise:
    # how many credentials exist, how many of them are alive, and how many are
    # LEGACY — which is the set that keeps working untouched (B5 rule (a)) and
    # therefore the set somebody has to be told about before a deploy.
    #
    # **It cannot say how many are phones and how many are extensions, and it does
    # not guess**: both mint through `POST /v1/extension-tokens`, the row only
    # carries a `name` chosen by the screen, and counting by that string would be
    # counting a translation.
    total, alive, legacy = conn.execute(
        sa.text(
            f"SELECT count(*), "
            f"       count(*) FILTER (WHERE revoked_at IS NULL), "
            f"       count(*) FILTER (WHERE revoked_at IS NULL AND refresh_hash IS NULL) "
            f"FROM {_TABLE}"
        )
    ).one()
    print(
        f"0120 · device credentials: {total} · alive: {alive} · "
        f"alive and LEGACY (no refresh, no absolute expiry, 90 days idle, unchanged): {legacy} · "
        f"rotating families: {alive - legacy} · attestation deferred to carril C."
    )


def downgrade() -> None:
    for _, signature in _NEW_DEFINERS:
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")

    # Back to 0118's body. The API loses the reason column, so `_refuse_bearer`
    # goes back to one word for four events — which is the state before this
    # revision — and every `lla_` in the field stops being told from an `llx_`,
    # which is why the columns go too.
    op.execute(f"DROP FUNCTION IF EXISTS {_USE_TOKEN_SIGNATURE}")
    op.execute(_USE_TOKEN_0118)
    op.execute(f"REVOKE ALL ON FUNCTION {_USE_TOKEN_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {_USE_TOKEN_SIGNATURE} TO {_APP_ROLE}")

    op.execute(f"ALTER TABLE {_TABLE} DROP CONSTRAINT IF EXISTS fk_{_TABLE}_replaced_by")
    op.execute(f"DROP INDEX IF EXISTS ix_{_TABLE}_family")
    op.execute(f"DROP INDEX IF EXISTS uq_{_TABLE}_link_code_hash")
    op.execute(f"DROP INDEX IF EXISTS uq_{_TABLE}_refresh_hash")
    # The tombstones and the pending links have no access token, so they cannot
    # survive `NOT NULL` coming back. They are not credentials: a tombstone is a
    # spent receipt and a pending link is a code nobody redeemed. Deleting them is
    # the only honest way back, and it is said here rather than discovered by a
    # constraint violation halfway down.
    op.execute(f"DELETE FROM {_TABLE} WHERE token_hash IS NULL")
    for column in (
        "link_code_expires_at",
        "link_code_hash",
        "token_version",
        "replaced_by",
        "family_id",
        "refresh_hash",
        "expires_at",
    ):
        op.execute(f"ALTER TABLE {_TABLE} DROP COLUMN IF EXISTS {column}")
    op.execute(f"ALTER TABLE {_TABLE} ALTER COLUMN token_hash SET NOT NULL")
