# SPDX-License-Identifier: AGPL-3.0-or-later
"""Van Westendorp survey on the waitlist confirmation page.

Issue #176, an instrument of the pricing study written in #63. Four price
questions plus three segment questions, answered once, optionally, right after
confirming the email — the moment of highest intent the product has.

## Same fourth data class as `waitlist_signup`, same boundary, one table over

An answer belongs to a person who is not a client yet, so the pattern of 0067
applies verbatim: **`aerset_app` holds not a single privilege on this table,
SELECT included** — the explicit REVOKE below is load-bearing because 0026 left
an `ALTER DEFAULT PRIVILEGES` that grants all four commands to every new table.
The one public door is `app_waitlist_survey_submit()`, a SECURITY DEFINER
function that receives the hash of a CONFIRMATION token and returns a verdict
string, never rows. That is also the anti-abuse: only somebody who confirmed —
i.e. clicked in that mailbox — can write here, and only about their own row.

## Who reads/writes this table, enumerated because that is the rule

| Path | Door |
|---|---|
| Public web: answer the survey | `app_waitlist_survey_submit()` |
| Panel: the aggregate read | owner role, `app_platform_waitlist_survey()` |

Nobody else. A new path needs its function here, which is what it should cost.

## One answer per signup, and the FIRST one wins

`signup_id` is UNIQUE and the submit function inserts with `ON CONFLICT DO
NOTHING`: re-sending the form neither duplicates nor overwrites. The first
answer is the spontaneous one; a second submit is someone re-opening the mail
days later, and letting it overwrite would replace the measurement with the
retake.

## Incoherent numbers are STORED, with a mark

A bargain dearer than the "too expensive" writes the row anyway with
`inconsistent = true` — the repo's rule is that identity/opinion validation
never blocks. The flag is computed INSIDE the same statement that writes, from
the full monotonic order (too cheap <= bargain <= expensive <= too expensive),
so there is exactly one definition of coherent and it lives next to the data.

## The row DIES with its signup, and that is a decision

`ON DELETE CASCADE` on `signup_id`: the panel's "borrar del todo"
(`app_platform_waitlist_forget`) and the worker's retention sweep take the
answer with the row. An answer is four prices and three segments — harmless
alone — but the row it hangs off is an email address, and keeping the answer
after forgetting the person would keep a join key to somebody who asked that
nothing remain. The pricing study reads the aggregate while rows live, and the
decision it feeds is due in weeks, not in the 365-day retention window.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None


def _policy(cmd: str) -> str:
    """The panel policy: bound to the owner role, behind the 0052 switch.

    Copied from 0067 rather than imported, for the same reason as there: a
    migration does not import from another one.
    """
    suffix = cmd.lower()
    if cmd == "INSERT":
        check = "WITH CHECK (public.app_platform_read())"
    elif cmd == "UPDATE":
        check = "USING (public.app_platform_read()) WITH CHECK (public.app_platform_read())"
    else:
        check = "USING (public.app_platform_read())"
    return f"""
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY waitlist_survey_platform_{suffix} ON public.waitlist_survey '
        'FOR {cmd} TO %I {check}',
        current_user
    );
END
$do$
"""


# The one public door. It turns `app.platform` on and restores it, like every
# function of 0067: it is SECURITY DEFINER, it runs as the owner, and with
# FORCE the owner sits inside the policy — without that line it would see zero
# rows and no error (issue #154, the fifth bite in CLAUDE.md).
#
# It cannot enumerate: it enters through the hash of a token the caller must
# already hold, and returns a verdict string, never rows.
#
# The verdict order mirrors `app_waitlist_confirm` on purpose: the unsubscribe
# wins over everything, "already answered" is read before any other complaint,
# and the token's EXPIRY is deliberately not checked — confirming already
# proved the mailbox, `confirmed_at IS NOT NULL` is the actual gate, and the
# confirmation page keeps showing the survey on `ya_estaba`, which is exactly
# the person who opens the mail again after the 72 h.
_SUBMIT_SIGNATURE = (
    "app_waitlist_survey_submit(text, numeric, numeric, numeric, numeric, text, text, text)"
)
_SUBMIT = """
CREATE FUNCTION app_waitlist_survey_submit(
    p_token_hash text,
    p_too_expensive numeric,
    p_expensive numeric,
    p_bargain numeric,
    p_too_cheap numeric,
    p_bills text,
    p_crew text,
    p_jobs text
)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    fila public.waitlist_signup%ROWTYPE;
    escrita integer;
    veredicto text;
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    SELECT * INTO fila FROM public.waitlist_signup WHERE token_hash = p_token_hash;

    IF NOT FOUND THEN
        veredicto := 'invalido';
    ELSIF fila.unsubscribed_at IS NOT NULL THEN
        veredicto := 'de_baja';
    ELSIF fila.confirmed_at IS NULL THEN
        -- Holding the token is not enough: answering is for people who
        -- CONFIRMED. A scanner that fetched the link never posts this form,
        -- but a curl with a stolen unconfirmed token should not count either.
        veredicto := 'sin_confirmar';
    ELSE
        INSERT INTO public.waitlist_survey (
            signup_id,
            price_too_expensive, price_expensive, price_bargain, price_too_cheap,
            bills_with_drone, crew_mode, jobs_per_month,
            inconsistent
        ) VALUES (
            fila.id,
            p_too_expensive, p_expensive, p_bargain, p_too_cheap,
            p_bills, p_crew, p_jobs,
            -- One definition of coherent, computed where the row is written.
            NOT (p_too_cheap <= p_bargain
                 AND p_bargain <= p_expensive
                 AND p_expensive <= p_too_expensive)
        )
        ON CONFLICT (signup_id) DO NOTHING;
        GET DIAGNOSTICS escrita = ROW_COUNT;
        -- The first answer wins: a second submit writes nothing and says so.
        veredicto := CASE WHEN escrita = 1 THEN 'ok' ELSE 'ya_contestada' END;
    END IF;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN veredicto;
END
$$
"""

# The panel's aggregate read. Returns survey rows only — no email, no token:
# the crossing needs four prices and three segments, and joining the address
# back in would hand the caller the very list 0067 exists to hide. The link to
# a person stays possible for the owner (signup_id), which is what "borrar del
# todo" needs, but this function does not perform it.
_PLATFORM_SIGNATURE = "app_platform_waitlist_survey()"
_PLATFORM = """
CREATE FUNCTION app_platform_waitlist_survey()
RETURNS SETOF public.waitlist_survey
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY SELECT * FROM public.waitlist_survey;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""


def upgrade() -> None:
    op.create_table(
        "waitlist_survey",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # One answer per signup (UNIQUE), and the answer dies with the person
        # (CASCADE): "borrar del todo" and the retention sweep must not leave
        # an orphaned opinion keyed to a row that no longer exists.
        sa.Column(
            "signup_id",
            UUID(as_uuid=True),
            sa.ForeignKey("waitlist_signup.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        # €/month. numeric(8,2): nobody prices a SaaS above 999.999,99 €/month,
        # and the API rejects anything that will not fit before it travels.
        sa.Column("price_too_expensive", sa.Numeric(8, 2), nullable=False),
        sa.Column("price_expensive", sa.Numeric(8, 2), nullable=False),
        sa.Column("price_bargain", sa.Numeric(8, 2), nullable=False),
        sa.Column("price_too_cheap", sa.Numeric(8, 2), nullable=False),
        # The three segments. Closed vocabularies — the CHECKs below are the
        # backstop, `aerset_domain/waitlist_survey.py` is the front door, and
        # a test crosses the two (same discipline as `test_document_kinds.py`).
        sa.Column("bills_with_drone", sa.Text(), nullable=False),
        sa.Column("crew_mode", sa.Text(), nullable=False),
        sa.Column("jobs_per_month", sa.Text(), nullable=False),
        # The mark, never the block: incoherent numbers are stored anyway and
        # the reader decides. Computed inside the submit function.
        sa.Column("inconsistent", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "bills_with_drone IN ('habitual', 'a_veces', 'no')",
            name="ck_waitlist_survey_bills",
        ),
        sa.CheckConstraint(
            "crew_mode IN ('solo', 'equipo')",
            name="ck_waitlist_survey_crew",
        ),
        sa.CheckConstraint(
            "jobs_per_month IN ('0', '1_2', '3_8', 'mas')",
            name="ck_waitlist_survey_jobs",
        ),
        # Prices are answers, not invoices: zero is a legitimate opinion
        # ("only free would be suspiciously cheap"), negative is a typo.
        sa.CheckConstraint(
            "price_too_expensive >= 0 AND price_expensive >= 0 "
            "AND price_bargain >= 0 AND price_too_cheap >= 0",
            name="ck_waitlist_survey_precios",
        ),
    )

    # ------------------------------------------------------------------- RLS ---
    #
    # `ENABLE` + `FORCE`, and no policy for the application role: the only
    # policies are bound TO the owner behind the 0052 switch. Nobody reads this
    # table with a query, not even by mistake — same shape as 0067.
    op.execute("ALTER TABLE waitlist_survey ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE waitlist_survey FORCE ROW LEVEL SECURITY")
    for cmd in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        op.execute(_policy(cmd))

    # --------------------------------------------------- app role privileges --
    #
    # THE EXPLICIT REVOKE IS REQUIRED: 0026's `ALTER DEFAULT PRIVILEGES` grants
    # SELECT, INSERT, UPDATE, DELETE to every new table. Without this line the
    # whole header above would be prose describing something that does not
    # happen.
    op.execute("REVOKE ALL ON waitlist_survey FROM aerset_app")

    # ------------------------------------------------------------- the doors --
    op.execute(_SUBMIT)
    op.execute(f"REVOKE ALL ON FUNCTION {_SUBMIT_SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {_SUBMIT_SIGNATURE} TO aerset_app")

    op.execute(_PLATFORM)
    # Granted to nobody: only the owner executes it, and the owner owns it. A
    # SECURITY DEFINER open to PUBLIC over this table would serve the whole
    # answer set to whoever asks.
    op.execute(f"REVOKE ALL ON FUNCTION {_PLATFORM_SIGNATURE} FROM PUBLIC")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {_PLATFORM_SIGNATURE}")
    op.execute(f"DROP FUNCTION IF EXISTS {_SUBMIT_SIGNATURE}")
    # Policies and indexes go with the table.
    op.drop_table("waitlist_survey")
