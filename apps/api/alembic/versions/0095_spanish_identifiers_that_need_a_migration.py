# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two Spanish names that live in the SCHEMA, and therefore cost a migration.

Issue **#222, phase 4, tramo 3.** Every other rename in this issue is a text
edit; these two are not, because they are names PostgreSQL holds: a function
somebody calls and a column somebody queries. Phase 1 inventoried them and
recommended NO on both, with the reasoning that a rename buys one word. The
owner reopened them for this tramo, so what follows is the mechanics measured
rather than assumed.

* `app_platform_usage_periodo` -> **`app_platform_usage_period`** (0077), the
  only one of the 57 SQL functions in this tree carrying a Spanish word.
* `waitlist_signup.baja_token_hash` -> **`waitlist_signup.unsubscribe_token_hash`**
  (0067), the only one of the 304 columns.

## What was measured before a line was written (local, 2026-08-20)

**`ALTER FUNCTION ... RENAME TO` keeps the body AND the permissions.** Checked
by comparing `md5(prosrc)` and `proacl` across the rename: `b27059f7...` and
`{aerset=X/aerset}` on both sides, so the function comes out of it with the
same code and the same `REVOKE ... FROM PUBLIC` that 0077 issued. That is the
whole of what the usage function needs — one line, no window, no ACL to re-issue,
nothing to transcribe by hand.

**The waitlist pair cannot use it, and the reason is the argument names.**
`CREATE OR REPLACE` refuses them out loud: *«cannot change name of input
parameter "p_baja_hash"»*, and `ALTER FUNCTION` has no form that touches them.
There is exactly one way to move an argument name and it is to drop the function
— so those two, whose bodies have to be rewritten for the column anyway, go
through `DROP` + `CREATE` and pay the belt below.

**`ALTER TABLE ... RENAME COLUMN` does NOT rewrite plpgsql bodies, and it fails
LOUD rather than silent.** With the column renamed and the 0067 bodies left
alone, `SELECT app_waitlist_unsubscribe('nope')` answers

```
ERROR:  column "baja_token_hash" does not exist
CONTEXT:  PL/pgSQL function public.app_waitlist_unsubscribe(text) line 9
```

That is the good half of the news — it is the shape 0085 measured for a `WITH
CHECK` that does not match, not the silent zero this file documents eight times
over. A deployment that renamed the column and forgot the definers would break
the unsubscribe link in everybody's inbox on day one, in the open. It is still
not allowed to happen, so **the bodies move in this same migration**.

**Which bodies, taken from the catalogue and not from memory.** `SELECT oid::regprocedure
FROM pg_proc WHERE prosrc ILIKE '%baja_token_hash%'` answers exactly two —
`app_waitlist_join` and `app_waitlist_unsubscribe` — and no view names it.
`app_platform_waitlist()` returns `SETOF public.waitlist_signup`, so its row type
follows the rename with nothing to edit; its reader (`backoffice/waitlist.py`)
projects columns by name and moves with it.

## What is deliberately NOT renamed, so tramo 4 does not rediscover it

**The four Spanish OUT columns of the usage function** — `calls_con_coste`,
`coste_conocido`, `primer_evento`, `ultimo_evento`. They look like they belong in
this migration and they do not, because **they are not this function's
vocabulary: they are shared with `app_platform_usage_detail` (0074)**, which
publishes `calls_con_coste` and `coste_conocido` under the same meaning and is
read by `analitica.py`, `test_analytics_db.py` and `test_analytics.py`. Moving
one of the two functions leaves the same fact with two names across the two
ledgers of ADR-037, which is strictly worse than leaving both in Spanish. They
move together or not at all, and together is another `DROP` + `CREATE`, another
three modules and a fifth caller — a tramo, not a line. Counted, not done.

**The local variables and the remaining parameter names of the OTHER migrations.**
`fila`, `veredicto`, `borradas`, `direccion` and their kin live inside string
literals in 94 migration modules; `test_code_is_english` never looks inside a
string, so moving them moves no number, and every one of them costs a
`DROP`/`CREATE` of a `SECURITY DEFINER` over a `FORCE` table — the fifth trap of
`CLAUDE.md` bought for nothing. The four functions this migration has to rewrite
ANYWAY get their interior cleaned because it is free; nothing else does.

**Not one string literal moves.** The verdicts (`'nueva'`, `'suprimida'`,
`'ya_confirmada'`, `'en_espera'`, `'reenviada'`, `'ya_estaba'`, `'de_baja'`,
`'caducado'`, `'invalido'`, `'ok'`) are the vocabulary the API and two screens
read; they are DATA, and this phase does not touch data.

## The belt

`DROP` + `CREATE` loses the ACL, and PostgreSQL's default for a fresh function is
`EXECUTE` **granted to PUBLIC**. On a `SECURITY DEFINER` over `waitlist_signup`
that is the list of everybody's email address served to whoever asks — literally
the hole `CLAUDE.md` records against `app_tenant_by_domain` (0063). So the grants
are re-issued here AND the result is read back out of `pg_proc`: a function that
comes out of this migration executable by `PUBLIC` aborts the deployment instead
of shipping. `NOT_VALIDATED_WITH_REASON` of #174 has the same shape — a decision
you can forget is not a decision.
"""

import sqlalchemy as sa
from alembic import op

revision = "0095"
down_revision = "0094"
branch_labels = None
depends_on = None


# --- 0077: the period totals of the finance book -----------------------------
#
# One line each way. The body is not transcribed here on purpose: `ALTER FUNCTION
# RENAME` does not touch `prosrc`, so a copy in this file would be a second place
# where 0077's aggregation lives, free to drift from the one that runs.

_PERIOD_ARGS = "(timestamptz, timestamptz)"
_PERIOD_OLD = f"app_platform_usage_periodo{_PERIOD_ARGS}"
_PERIOD_NEW = f"app_platform_usage_period{_PERIOD_ARGS}"


# --- 0067: the two public doors that name the renamed column -----------------
#
# Both keep every property 0067 argued for and this migration is not the place to
# revisit any of them: the switch is turned on and restored (they are
# `SECURITY DEFINER`, so `FORCE` binds them), they return a VERDICT as a string
# and never rows, and the unsubscribe token is never rotated.

_JOIN_OLD = "app_waitlist_join(text, text, text, integer, integer, text, text)"
_JOIN_NEW = _JOIN_OLD

_JOIN_FUNCTION = """
CREATE FUNCTION app_waitlist_join(
    p_email text,
    p_token_hash text,
    p_unsubscribe_hash text,
    p_ttl_hours integer,
    p_resend_minutes integer,
    p_source text,
    p_consent_text text
)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    signup public.waitlist_signup%ROWTYPE;
    verdict text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    SELECT * INTO signup FROM public.waitlist_signup WHERE email = p_email;

    IF NOT FOUND THEN
        INSERT INTO public.waitlist_signup (
            email, source, consent_text,
            token_hash, token_expires_at, unsubscribe_token_hash,
            confirmation_sent_at, confirmations_sent
        ) VALUES (
            p_email, nullif(p_source, ''), p_consent_text,
            p_token_hash, now() + make_interval(hours => p_ttl_hours), p_unsubscribe_hash,
            now(), 1
        );
        verdict := 'nueva';

    -- Unsubscribing outranks everything else and NOTHING is written: no new
    -- token, no date. Signing up again does not resurrect a suppressed address.
    ELSIF signup.unsubscribed_at IS NOT NULL THEN
        verdict := 'suprimida';

    -- Already in. Another mail is not needed and sending it would be noise.
    ELSIF signup.confirmed_at IS NOT NULL THEN
        verdict := 'ya_confirmada';

    -- Pending and just told: the amplifier brake. See
    -- `waitlist.REENVIO_MINUTOS`. The window travels as a PARAMETER so that
    -- changing it in the domain really changes who gets mail — baked in here,
    -- the Python constant would silently stop deciding the day this migration
    -- was applied.
    ELSIF signup.confirmation_sent_at > now() - make_interval(mins => p_resend_minutes) THEN
        verdict := 'en_espera';

    ELSE
        UPDATE public.waitlist_signup
           SET token_hash = p_token_hash,
               token_expires_at = now() + make_interval(hours => p_ttl_hours),
               -- The unsubscribe one is NOT rotated: the previous mail is still
               -- in somebody's inbox and its link has to keep working.
               unsubscribe_token_hash = coalesce(unsubscribe_token_hash, p_unsubscribe_hash),
               confirmation_sent_at = now(),
               confirmations_sent = confirmations_sent + 1,
               source = coalesce(nullif(p_source, ''), source),
               -- They have just ticked the box again, so what they consented to
               -- is TODAY's text.
               consent_text = p_consent_text
         WHERE id = signup.id;
        verdict := 'reenviada';
    END IF;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN verdict;
END
$$
"""

_UNSUBSCRIBE_OLD = "app_waitlist_unsubscribe(text)"
_UNSUBSCRIBE_NEW = _UNSUBSCRIBE_OLD

_UNSUBSCRIBE_FUNCTION = """
CREATE FUNCTION app_waitlist_unsubscribe(p_unsubscribe_hash text)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    signup public.waitlist_signup%ROWTYPE;
    verdict text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    SELECT * INTO signup FROM public.waitlist_signup
     WHERE unsubscribe_token_hash = p_unsubscribe_hash;

    IF NOT FOUND THEN
        verdict := 'invalido';
    ELSIF signup.unsubscribed_at IS NOT NULL THEN
        -- Idempotent: the unsubscribe token is NEVER cleared, so clicking twice
        -- says the same thing twice instead of blaming the link.
        verdict := 'ya_estaba';
    ELSE
        -- **The confirmation token is NOT cleared**, and that was decided by
        -- looking at the screen. Somebody who unsubscribes and then clicks the
        -- OTHER link of the SAME mail has to read «you asked for nothing», not
        -- «we do not recognise this link» — which is what a token that no longer
        -- exists produces, and it sounds like our fault at the exact moment
        -- somebody has just started to distrust us.
        --
        -- That deletion was not what closed the door anyway: it is closed by the
        -- `unsubscribed_at IS NOT NULL` of `app_waitlist_confirm`, checked
        -- BEFORE anything else. Deleted data protected less and explained worse.
        UPDATE public.waitlist_signup SET unsubscribed_at = now() WHERE id = signup.id;
        verdict := 'ok';
    END IF;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN verdict;
END
$$
"""

#: 0067's two bodies, verbatim except for the comments, for `downgrade()`.
_JOIN_FUNCTION_0067 = """
CREATE FUNCTION app_waitlist_join(
    p_email text,
    p_token_hash text,
    p_baja_hash text,
    p_ttl_horas integer,
    p_reenvio_minutos integer,
    p_source text,
    p_consentimiento text
)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    fila public.waitlist_signup%ROWTYPE;
    veredicto text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    SELECT * INTO fila FROM public.waitlist_signup WHERE email = p_email;

    IF NOT FOUND THEN
        INSERT INTO public.waitlist_signup (
            email, source, consent_text,
            token_hash, token_expires_at, baja_token_hash,
            confirmation_sent_at, confirmations_sent
        ) VALUES (
            p_email, nullif(p_source, ''), p_consentimiento,
            p_token_hash, now() + make_interval(hours => p_ttl_horas), p_baja_hash,
            now(), 1
        );
        veredicto := 'nueva';
    ELSIF fila.unsubscribed_at IS NOT NULL THEN
        veredicto := 'suprimida';
    ELSIF fila.confirmed_at IS NOT NULL THEN
        veredicto := 'ya_confirmada';
    ELSIF fila.confirmation_sent_at > now() - make_interval(mins => p_reenvio_minutos) THEN
        veredicto := 'en_espera';
    ELSE
        UPDATE public.waitlist_signup
           SET token_hash = p_token_hash,
               token_expires_at = now() + make_interval(hours => p_ttl_horas),
               baja_token_hash = coalesce(baja_token_hash, p_baja_hash),
               confirmation_sent_at = now(),
               confirmations_sent = confirmations_sent + 1,
               source = coalesce(nullif(p_source, ''), source),
               consent_text = p_consentimiento
         WHERE id = fila.id;
        veredicto := 'reenviada';
    END IF;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN veredicto;
END
$$
"""

_UNSUBSCRIBE_FUNCTION_0067 = """
CREATE FUNCTION app_waitlist_unsubscribe(p_baja_hash text)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    fila public.waitlist_signup%ROWTYPE;
    veredicto text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    SELECT * INTO fila FROM public.waitlist_signup WHERE baja_token_hash = p_baja_hash;

    IF NOT FOUND THEN
        veredicto := 'invalido';
    ELSIF fila.unsubscribed_at IS NOT NULL THEN
        veredicto := 'ya_estaba';
    ELSE
        UPDATE public.waitlist_signup SET unsubscribed_at = now() WHERE id = fila.id;
        veredicto := 'ok';
    END IF;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN veredicto;
END
$$
"""


def _recreate(signature: str, body: str, grantees: tuple[str, ...]) -> None:
    """Drop, create, and put the grants back — the three as one step.

    They are not three steps a reader may reorder: between the `DROP` and the
    `GRANT` the function is executable by `PUBLIC`, because that is PostgreSQL's
    default for anything freshly created. Inside Alembic's transaction nobody can
    observe that, and keeping the three together is what makes it impossible for
    a later edit to move the `DROP` and leave the grants behind.
    """
    op.execute(f"DROP FUNCTION {signature}")
    op.execute(body)
    op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    for role in grantees:
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {role}")


#: Who may execute each of the two that are dropped. Read out of the live
#: catalogue before writing it (`{aerset=X/aerset,aerset_app=X/aerset}`
#: on both) rather than copied from 0067's source, because what has to be put
#: back is what IS granted and not what was granted three years ago.
_GRANTEES = {
    _JOIN_NEW: ("aerset_app",),
    _UNSUBSCRIBE_NEW: ("aerset_app",),
}


def _check_no_public_execute(conn, signatures: tuple[str, ...]) -> None:
    """The belt: a definer over these tables may not come out open to PUBLIC.

    `DROP` + `CREATE` is the only way to move an OUT column or an argument name,
    and its price is that the ACL goes back to the default. The default is
    `EXECUTE TO PUBLIC`, which on `app_waitlist_*` is the whole mailing list
    served to anyone with the app role's connection — the same hole 0063 found on
    `app_tenant_by_domain`, where `proacl` was NULL and this file cited it as the
    model of «`EXECUTE` revoked from `PUBLIC`».

    So it is not asserted in prose, it is read back, and PUBLIC is read the way
    PostgreSQL writes it: an entry with an EMPTY grantee (`=X/aerset`). A
    `proacl` of NULL is the same thing said by omission — «defaults», i.e. PUBLIC
    — so NULL fails here too.
    """
    for signature in signatures:
        acl = conn.execute(
            # `CAST(... AS regprocedure)` and not `:sig::regprocedure`: the `::`
            # right after a bind parameter is read as part of the placeholder and
            # comes back as «syntax error at or near ":"».
            sa.text("SELECT proacl::text FROM pg_proc WHERE oid = CAST(:sig AS regprocedure)"),
            {"sig": signature},
        ).scalar_one()
        entries = [] if acl is None else acl.strip("{}").split(",")
        if acl is None or any(entry.startswith("=") for entry in entries):
            raise RuntimeError(
                f"0095: `{signature}` came out of DROP+CREATE executable by PUBLIC "
                f"(proacl={acl!r}). A SECURITY DEFINER over a FORCE table open to "
                f"PUBLIC is the mailing list served to whoever asks."
            )


def upgrade() -> None:
    conn = op.get_bind()

    # --- 1. The function of 0077 ------------------------------------------------
    #
    # Body and ACL survive this, measured. Its four Spanish OUT columns do NOT
    # move — see the header: they are 0074's vocabulary too.
    op.execute(f"ALTER FUNCTION {_PERIOD_OLD} RENAME TO app_platform_usage_period")

    # --- 2. The column of 0067, and the two bodies that name it -----------------
    #
    # ORDER MATTERS and it is the cheap direction: the column first, the bodies
    # after. plpgsql does not resolve a name until it runs, so between the two
    # statements nothing is broken that anybody could observe — the whole thing is
    # one transaction. The reverse order would mean writing bodies that name a
    # column which does not exist yet, which is legal and reads like a mistake.
    op.execute(
        "ALTER TABLE waitlist_signup RENAME COLUMN baja_token_hash TO unsubscribe_token_hash"
    )
    # The index follows the column automatically; its NAME does not.
    op.execute("ALTER INDEX ux_waitlist_baja RENAME TO ux_waitlist_unsubscribe")

    _recreate(_JOIN_NEW, _JOIN_FUNCTION, _GRANTEES[_JOIN_NEW])
    _recreate(_UNSUBSCRIBE_NEW, _UNSUBSCRIBE_FUNCTION, _GRANTEES[_UNSUBSCRIBE_NEW])

    # --- 3. The belts -----------------------------------------------------------
    #
    # The renamed one is in the list too. It did not go through `DROP`, so its ACL
    # cannot have been lost — which is exactly why it belongs here: the day
    # somebody turns that `ALTER` into a `DROP` + `CREATE` to move the OUT
    # columns, this catches the grants they forgot.
    _check_no_public_execute(conn, (_PERIOD_NEW, _JOIN_NEW, _UNSUBSCRIBE_NEW))

    # And the catalogue walk that found the two bodies in the first place, run
    # again as an assertion: nothing in this database may still name the old
    # column. A body that does would answer the ERROR quoted in the header the
    # first time somebody clicked their unsubscribe link.
    stragglers = conn.execute(
        sa.text(
            "SELECT string_agg(p.oid::regprocedure::text, ', ') FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'public' AND p.prosrc ILIKE '%baja_token_hash%'"
        )
    ).scalar_one()
    if stragglers:
        raise RuntimeError(
            f"0095: these function bodies still name `baja_token_hash` after the rename: "
            f"{stragglers}. They would fail at runtime, not at deploy time."
        )

    print(
        "0095: renamed app_platform_usage_periodo -> app_platform_usage_period, "
        "waitlist_signup.baja_token_hash -> unsubscribe_token_hash, and rewrote "
        "the 2 definer bodies that named it."
    )


def downgrade() -> None:
    # Mirror image, and the same order: bodies that name the column go back after
    # the column does.
    op.execute("ALTER INDEX ux_waitlist_unsubscribe RENAME TO ux_waitlist_baja")
    op.execute(
        "ALTER TABLE waitlist_signup RENAME COLUMN unsubscribe_token_hash TO baja_token_hash"
    )

    _recreate(_JOIN_OLD, _JOIN_FUNCTION_0067, ("aerset_app",))
    _recreate(_UNSUBSCRIBE_OLD, _UNSUBSCRIBE_FUNCTION_0067, ("aerset_app",))

    op.execute(f"ALTER FUNCTION {_PERIOD_NEW} RENAME TO app_platform_usage_periodo")
